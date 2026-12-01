"""Calidad Final: indicadores, bitácora, inspección (identificación -> verificaciones -> defectos),
historial de unidades y trazabilidad.

Reglas principales
  * Se inspeccionan unidades en 'Pruebas Funcionales' (nuevas) o 'En retención' (reinspección).
  * 7 controles conformes -> la unidad queda 'Aprobada' (liberada). Si hay hallazgos abiertos de
    inspecciones anteriores hay que confirmar su cierre en la misma reinspección.
  * Un control no conforme guarda la inspección como 'Fallida'; después se documentan los hallazgos y se
    define la disposición (En retención / En retrabajo / Scrap). Ninguna disposición libera la unidad.
  * Nada se sobrescribe: cada inspección y movimiento es una fila nueva y queda en Auditoria.
"""
from datetime import date, datetime, timedelta

import config
import db
from services import ErrorNegocio
from services.comun import (
    auditar, autorizar, codigo_caja, codigo_envio, codigo_inspeccion, mover_pieza, paginar, pagina_valida, parse_fecha,
    pieza_o_error, porcentaje, turnos, ventana_turno,
)

CONFORME, NO_CONFORME = "Conforme", "No conforme"
ACCIONES = ["Registrar inspección", "Registrar hallazgo", "Registrar disposición", "Autorizar disposición", "Liberar unidad",
            "Cerrar hallazgo"]
_APROBADAS = (config.EST_APROBADA, config.EST_EMPACADA, config.EST_EMBARCADA)
_TIPOS = {t for lista in config.CATALOGO_DEFECTOS.values() for t in lista}
_CAUSAS = dict(config.CATALOGO_CAUSAS)
_UN_DIA = timedelta(days=1)


# =========================================================================== indicadores
def indicadores(fecha_txt, id_turno):
    fecha = parse_fecha(fecha_txt, "fecha") or date.today()
    turno, ini, fin = ventana_turno(fecha, id_turno)
    rango = (ini, fin)
    insp = db.scalar(
        "SELECT COUNT(DISTINCT idPieza) FROM InspeccionCalidad WHERE fechaInspeccion >= ? AND fechaInspeccion < ?", rango) or 0
    por_estado = {r["estado"]: r["n"] for r in db.query(
        "SELECT e.Estado AS estado, COUNT(*) AS n FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado "
        "WHERE p.idPieza IN (SELECT idPieza FROM InspeccionCalidad WHERE fechaInspeccion >= ? AND fechaInspeccion < ?) "
        "GROUP BY e.Estado", rango)}
    aprobadas = sum(por_estado.get(e, 0) for e in _APROBADAS)
    retrabajo = por_estado.get(config.EST_RETRABAJO, 0)
    retencion = por_estado.get(config.EST_RETENCION, 0)
    scrap = por_estado.get(config.EST_SCRAP, 0)
    no_aprobadas = retrabajo + retencion + scrap
    otras = max(0, insp - aprobadas - no_aprobadas)   # unidades reinspeccionadas aún en proceso
    defectos = db.query(
        "SELECT h.tipo AS tipo, COUNT(*) AS n FROM HallazgoCalidad h JOIN InspeccionCalidad i ON i.id = h.idInspeccion "
        "WHERE i.fechaInspeccion >= ? AND i.fechaInspeccion < ? GROUP BY h.tipo ORDER BY COUNT(*) DESC", rango)
    tope = max((d["n"] for d in defectos), default=0)
    for d in defectos:
        d["ancho"] = round(100.0 * d["n"] / tope, 1) if tope else 0
    unidades_def = db.scalar(
        "SELECT COUNT(DISTINCT i.idPieza) FROM HallazgoCalidad h JOIN InspeccionCalidad i ON i.id = h.idInspeccion "
        "WHERE i.fechaInspeccion >= ? AND i.fechaInspeccion < ?", rango) or 0
    return {
        "fecha": fecha, "turno": turno, "turnos": turnos(), "inspeccionadas": insp,
        "aprobadas": aprobadas, "pct_aprobadas": porcentaje(aprobadas, insp),
        "no_aprobadas": no_aprobadas, "pct_rechazo": porcentaje(no_aprobadas, insp),
        "estados": [
            ("Aprobadas", aprobadas, "#a855f7"), ("En retrabajo", retrabajo, "#c084fc"),
            ("En retención", retencion, "#d97706"), ("Scrap", scrap, "#dc2626"),
        ],
        "otras": otras, "retrabajo": retrabajo, "retencion": retencion, "scrap": scrap,
        "defectos": defectos[:5], "total_hallazgos": sum(d["n"] for d in defectos), "unidades_def": unidades_def,
    }


# =========================================================================== bitácora
def bitacora(filtros, page):
    sql = """
        SELECT a.idAuditoria, a.FechaAccion, a.Accion, a.Motivo, a.ValorAnterior, a.ValorNuevo,
               COALESCE(u.Nombre, u.Usuario) AS usuario, p.numSerie AS serie
        FROM Auditoria a
        JOIN Usuario u ON u.id = a.idUsuario
        JOIN Pieza p ON p.idPieza = a.registroId
        WHERE a.TablaAfectada = 'Pieza' AND a.Categoria = 'Calidad'
    """
    params = []
    desde, hasta = parse_fecha(filtros.get("desde"), "fecha inicial"), parse_fecha(filtros.get("hasta"), "fecha final")
    if desde:
        sql += " AND a.FechaAccion >= ?"
        params.append(datetime.combine(desde, datetime.min.time()))
    if hasta:
        sql += " AND a.FechaAccion < ?"
        params.append(datetime.combine(hasta, datetime.min.time()) + _UN_DIA)
    if filtros.get("serie"):
        sql += " AND p.numSerie LIKE ?"
        params.append(f"%{filtros['serie'].strip().upper()}%")
    if str(filtros.get("usuario", "")).isdigit():
        sql += " AND a.idUsuario = ?"
        params.append(int(filtros["usuario"]))
    if filtros.get("accion") in ACCIONES:
        sql += " AND a.Accion = ?"
        params.append(filtros["accion"])
    filas, info = paginar(sql, params, pagina_valida(page), "a.FechaAccion DESC, a.idAuditoria DESC",
                          por_pagina=config.POR_PAGINA_TABLAS)
    return filas, info


def usuarios_bitacora():
    return db.query(
        "SELECT DISTINCT u.id, COALESCE(u.Nombre, u.Usuario) AS nombre FROM Auditoria a JOIN Usuario u ON u.id = a.idUsuario "
        "WHERE a.Categoria = 'Calidad' ORDER BY nombre")


# =========================================================================== inspección
def lotes_inspeccionables():
    """Lotes con unidades que ya pasaron la prueba funcional (o en retención) y esperan revisión final."""
    marcas = ",".join("?" for _ in config.ESTADOS_INSPECCIONABLES)
    return db.query(
        f"SELECT o.lote AS lote, COUNT(*) AS n FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado "
        f"JOIN OrdenProduccion o ON o.idOrden = p.idOrden WHERE e.Estado IN ({marcas}) GROUP BY o.lote ORDER BY o.lote",
        tuple(config.ESTADOS_INSPECCIONABLES))


def series_inspeccionables(lote=None, limite=300):
    """Series que pueden inspeccionarse (todas, o solo las del lote elegido)."""
    marcas = ",".join("?" for _ in config.ESTADOS_INSPECCIONABLES)
    params = list(config.ESTADOS_INSPECCIONABLES)
    extra = ""
    if lote:
        extra = " AND o.lote = ?"
        params.append(lote)
    return db.query(
        f"SELECT TOP {int(limite)} p.numSerie AS serie, e.Estado AS estado, m.Nombre AS modelo, d.Color AS color, o.lote AS lote "
        f"FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado JOIN OrdenProduccion o ON o.idOrden = p.idOrden "
        f"JOIN DetallePedido d ON d.idDetalle = p.idDetalle JOIN Modelo m ON m.id = d.idModelo "
        f"WHERE e.Estado IN ({marcas}){extra} ORDER BY p.idPieza", tuple(params))


def unidad_para_inspeccion(serie, exigir_estado=True):
    """Pieza + línea/turno de su ensamble. Con `exigir_estado` valida que pueda inspeccionarse."""
    p = pieza_o_error(serie)
    if exigir_estado and p["estado"] not in config.ESTADOS_INSPECCIONABLES:
        raise ErrorNegocio(
            f"La unidad {p['numSerie']} está en '{p['estado']}'. Solo se inspeccionan unidades en "
            f"{' o '.join(config.ESTADOS_INSPECCIONABLES)}.", 409)
    ens = db.query_one(
        "SELECT pr.idTurno AS idTurno, l.NombreLinea AS linea FROM Ensamble en "
        "JOIN Produccion pr ON pr.idProduccion = en.idProduccion JOIN Linea l ON l.idLinea = pr.idLinea "
        "WHERE en.idPieza = ?", (p["idPieza"],))
    corto = {t["idTurno"]: t["corto"] for t in turnos()}
    p["linea_turno"] = f"{ens['linea']} · {corto.get(ens['idTurno'], '')}" if ens else p["linea"]
    p["hallazgos_abiertos"] = hallazgos_abiertos(p["idPieza"])
    ult = db.query_one(
        "SELECT id, resultado, apariencia, etiqueta, accesorios FROM InspeccionCalidad WHERE idPieza = ? ORDER BY id DESC",
        (p["idPieza"],))
    p["ultima_inspeccion"] = ult
    return p


def hallazgos_abiertos(id_pieza):
    return db.scalar(
        "SELECT COUNT(*) FROM HallazgoCalidad h JOIN InspeccionCalidad i ON i.id = h.idInspeccion "
        "WHERE i.idPieza = ? AND h.estatus <> ?", (id_pieza, "Cerrado")) or 0


def hallazgos_unidad(id_pieza):
    return db.query(
        "SELECT h.id, h.tipo, h.causa, h.gravedad, h.estatus, h.descripcion, i.id AS idInspeccion "
        "FROM HallazgoCalidad h JOIN InspeccionCalidad i ON i.id = h.idInspeccion WHERE i.idPieza = ? ORDER BY h.id",
        (id_pieza,))


def registrar_inspeccion(datos, usuario):
    p = unidad_para_inspeccion(datos.get("serie"))
    controles = datos.get("controles")
    if not isinstance(controles, dict):
        raise ErrorNegocio("Faltan los resultados de los controles.")
    valores = {}
    for campo, _et, _d in config.CONTROLES_CALIDAD:
        v = controles.get(campo)
        if v not in (CONFORME, NO_CONFORME):
            raise ErrorNegocio(f"El control '{campo}' debe ser '{CONFORME}' o '{NO_CONFORME}'.")
        valores[campo] = v
    conformes = sum(v == CONFORME for v in valores.values())
    aprobada = conformes == len(valores)
    observaciones = str(datos.get("observaciones") or "").strip()[:2000]
    abiertos = p["hallazgos_abiertos"]
    cerrar = bool(datos.get("cerrar_hallazgos"))
    if aprobada and abiertos and not cerrar:
        raise ErrorNegocio(
            f"La unidad tiene {abiertos} hallazgo(s) abierto(s). Confirma que quedaron resueltos para liberarla.", 409)
    ahora, uid, anterior = datetime.now(), usuario["id"], p["estado"]
    funcional_ok = all(valores[c] == CONFORME for c in ("Encendido", "Audio", "Carga", "Bluetooth"))

    with db.transaction():
        id_insp = db.insert("InspeccionCalidad", "id", {
            "idPieza": p["idPieza"], "idUsuario": uid, "fechaInspeccion": ahora,
            "apariencia": valores["Apariencia"], "etiqueta": valores["Etiqueta"], "accesorios": valores["Accesorios"],
            "observaciones": observaciones, "resultado": "Aprobada" if aprobada else "Fallida",
        })
        db.insert("PruebaFuncional", "idPrueba", {      # reverificación funcional hecha por Calidad
            "idPieza": p["idPieza"], "idUsuario": uid,
            "encendido": 1 if valores["Encendido"] == CONFORME else 0, "audio": 1 if valores["Audio"] == CONFORME else 0,
            "carga": 1 if valores["Carga"] == CONFORME else 0, "bluetooth": 1 if valores["Bluetooth"] == CONFORME else 0,
            "resultado": "Aprobada" if funcional_ok else "Fallida", "FechaPrueba": ahora,
        })
        codigo = codigo_inspeccion(ahora, id_insp)
        auditar("Pieza", p["idPieza"], "Registrar inspección", uid, f"{codigo}: {conformes}/7 conformes",
                anterior=anterior, nuevo=anterior, categoria="Calidad")
        if aprobada:
            if abiertos:
                db.execute(
                    "UPDATE HallazgoCalidad SET estatus = ? WHERE estatus <> ? AND idInspeccion IN "
                    "(SELECT id FROM InspeccionCalidad WHERE idPieza = ?)", ("Cerrado", "Cerrado", p["idPieza"]))
                auditar("Pieza", p["idPieza"], "Cerrar hallazgo", uid, f"Reinspección conforme {codigo}",
                        anterior="Abierto", nuevo="Cerrado", categoria="Calidad")
            mover_pieza(p, config.EST_APROBADA, uid, f"Liberación de Calidad ({codigo})")
            auditar("Pieza", p["idPieza"], "Liberar unidad", uid, f"{codigo}: 7/7 conformes",
                    anterior=anterior, nuevo=config.EST_APROBADA, categoria="Calidad")
    return {"idInspeccion": id_insp, "codigo": codigo, "serie": p["numSerie"], "conformes": conformes,
            "resultado": "Aprobada" if aprobada else "Fallida", "liberada": aprobada}


def registrar_disposicion(datos, usuario):
    """Guarda uno o más hallazgos de una inspección y la disposición final de la unidad."""
    p = unidad_para_inspeccion(datos.get("serie"))
    disposicion = datos.get("disposicion")
    if disposicion not in config.DISPOSICIONES:
        raise ErrorNegocio("Elige una disposición válida: " + ", ".join(config.DISPOSICIONES) + ".")
    motivo = str(datos.get("motivo") or "").strip()
    if not motivo:
        raise ErrorNegocio("Escribe el motivo de la disposición.")
    # Retención y Scrap exigen validación de un supervisor (un Gerente se autoriza solo; los demás dan su clave).
    autorizo = None
    if disposicion in config.DISPOSICIONES_AUTORIZADAS:
        autorizo = autorizar(usuario, datos.get("clave"), f"La disposición '{disposicion}'")
    hallazgos = datos.get("hallazgos")
    if not isinstance(hallazgos, list) or not hallazgos:
        raise ErrorNegocio("Documenta al menos un hallazgo.")
    limpios = []
    for i, h in enumerate(hallazgos, start=1):
        h = h if isinstance(h, dict) else {}
        tipo, causa = h.get("tipo"), h.get("causa")
        grav, est = h.get("gravedad"), h.get("estatus")
        desc = str(h.get("descripcion") or "").strip()
        if tipo not in _TIPOS:
            raise ErrorNegocio(f"Hallazgo {i}: tipo de defecto no válido.")
        if causa not in _CAUSAS:
            raise ErrorNegocio(f"Hallazgo {i}: causa no válida.")
        if grav not in config.GRAVEDADES or est not in config.ESTADOS_HALLAZGO:
            raise ErrorNegocio(f"Hallazgo {i}: gravedad o estado no válido.")
        if not desc:
            raise ErrorNegocio(f"Hallazgo {i}: escribe la descripción.")
        limpios.append((tipo, f"{causa} · {_CAUSAS[causa]}", grav, est, desc))

    id_insp = datos.get("inspeccion")
    insp = db.query_one(
        "SELECT id FROM InspeccionCalidad WHERE idPieza = ? AND id = ?", (p["idPieza"], int(id_insp))
    ) if str(id_insp or "").isdigit() else db.query_one(
        "SELECT id FROM InspeccionCalidad WHERE idPieza = ? AND resultado = ? ORDER BY id DESC", (p["idPieza"], "Fallida"))
    if not insp:
        raise ErrorNegocio("Registra primero una inspección no conforme de esta unidad.", 409)

    uid, anterior = usuario["id"], p["estado"]
    with db.transaction():
        for tipo, causa, grav, est, desc in limpios:
            id_h = db.insert("HallazgoCalidad", "id", {
                "idInspeccion": insp["id"], "causa": causa[:255], "tipo": tipo, "descripcion": desc,
                "gravedad": grav, "estatus": est})
            auditar("Pieza", p["idPieza"], "Registrar hallazgo", uid, f"HAL-{id_h}: {tipo} ({grav})",
                    anterior="", nuevo=est, categoria="Calidad")
        mover_pieza(p, disposicion, uid, motivo + (f" · Autorizó: {autorizo['nombre']}" if autorizo else ""))
        auditar("Pieza", p["idPieza"], "Registrar disposición", uid,
                motivo + (f" · Autorizó: {autorizo['nombre']}" if autorizo else ""),
                anterior=anterior, nuevo=disposicion, categoria="Calidad")
        if autorizo:
            auditar("Pieza", p["idPieza"], "Autorizar disposición", autorizo["id"],
                    f"{disposicion} solicitado por {usuario['nombre']}", anterior=anterior, nuevo=disposicion, categoria="Calidad")
    return {"serie": p["numSerie"], "estado": disposicion, "hallazgos": len(limpios), "idInspeccion": insp["id"],
            "autorizo": autorizo["nombre"] if autorizo else None}


# =========================================================================== historial
def _sql_historial(f):
    sql = """
        SELECT p.idPieza, p.numSerie, e.Estado AS estado, m.Nombre AS modelo, d.Color AS color, o.lote,
               c.NombreCliente AS cliente, em.idEnvio AS idEnvio,
               COALESCE(mov.ult, p.FechaCreacion) AS actualizacion
        FROM Pieza p
        JOIN EstadoPieza e ON e.idEstado = p.idEstado
        JOIN OrdenProduccion o ON o.idOrden = p.idOrden
        JOIN DetallePedido d ON d.idDetalle = p.idDetalle
        JOIN Modelo m ON m.id = d.idModelo
        JOIN Pedido pe ON pe.idPedido = d.idPedido
        JOIN Cliente c ON c.idCliente = pe.ClienteID
        LEFT JOIN (SELECT idPieza, MAX(fechaMovimiento) AS ult FROM DisposicionPieza GROUP BY idPieza) mov
               ON mov.idPieza = p.idPieza
        LEFT JOIN Embarque em ON em.idCaja = p.idCajaAlmacen
        WHERE 1 = 1
    """
    params = []
    if f.get("serie"):
        sql += " AND p.numSerie LIKE ?"
        params.append(f"%{f['serie'].strip().upper()}%")
    if f.get("estado"):
        sql += " AND e.Estado = ?"
        params.append(f["estado"])
    if str(f.get("modelo", "")).isdigit():
        sql += " AND d.idModelo = ?"
        params.append(int(f["modelo"]))
    if f.get("lote"):
        sql += " AND o.lote LIKE ?"
        params.append(f"%{f['lote'].strip()}%")
    if str(f.get("linea", "")).isdigit():
        sql += " AND o.idLinea = ?"
        params.append(int(f["linea"]))
    desde, hasta = parse_fecha(f.get("desde"), "fecha inicial"), parse_fecha(f.get("hasta"), "fecha final")
    if desde:
        sql += " AND COALESCE(mov.ult, p.FechaCreacion) >= ?"
        params.append(datetime.combine(desde, datetime.min.time()))
    if hasta:
        sql += " AND COALESCE(mov.ult, p.FechaCreacion) < ?"
        params.append(datetime.combine(hasta, datetime.min.time()) + _UN_DIA)
    return sql, params


def historial(filtros, page):
    sql, params = _sql_historial(filtros)
    filas, info = paginar(sql, params, pagina_valida(page), "COALESCE(mov.ult, p.FechaCreacion) DESC, p.idPieza DESC",
                          por_pagina=config.POR_PAGINA_TABLAS)
    for fila in filas:
        fila["envio"] = codigo_envio(fila["idEnvio"]) if fila["idEnvio"] else None
    resumen = {r["estado"]: r["n"] for r in db.query(f"SELECT estado, COUNT(*) AS n FROM ({sql}) AS t GROUP BY estado", params)}
    total = info["total"]
    aprob = sum(resumen.get(e, 0) for e in _APROBADAS)
    resumen = {"total": total, "aprobadas": aprob, "retrabajo": resumen.get(config.EST_RETRABAJO, 0),
               "retencion": resumen.get(config.EST_RETENCION, 0), "scrap": resumen.get(config.EST_SCRAP, 0)}
    resumen["pct_rechazo"] = porcentaje(resumen["retrabajo"] + resumen["retencion"] + resumen["scrap"], total)
    return filas, info, resumen


def lotes():
    return db.query("SELECT DISTINCT lote FROM OrdenProduccion ORDER BY lote")


# =========================================================================== trazabilidad
def trazabilidad(serie):
    p = pieza_o_error(serie)
    ev = []
    for r in db.query(
            "SELECT en.FechaEnsamble AS fecha, l.NombreLinea AS linea, COALESCE(u.Nombre, u.Usuario) AS usuario "
            "FROM Ensamble en JOIN Produccion pr ON pr.idProduccion = en.idProduccion JOIN Linea l ON l.idLinea = pr.idLinea "
            "JOIN Usuario u ON u.id = pr.idUsuarioOperador WHERE en.idPieza = ?", (p["idPieza"],)):
        ev.append({"fecha": r["fecha"], "ok": True, "titulo": "Ensamble completado", "usuario": r["usuario"],
                   "detalle": f"{r['linea']} · {p['orden']} · {p['modelo']} / {p['color']}"})
    ultima_prueba = None
    for r in db.query(
            "SELECT pf.FechaPrueba AS fecha, pf.resultado, pf.encendido, pf.audio, pf.carga, pf.bluetooth, "
            "COALESCE(u.Nombre, u.Usuario) AS usuario FROM PruebaFuncional pf JOIN Usuario u ON u.id = pf.idUsuario "
            "WHERE pf.idPieza = ?", (p["idPieza"],)):
        n = sum(1 for k in ("encendido", "audio", "carga", "bluetooth") if r[k])
        ok = r["resultado"] == "Aprobada"
        ultima_prueba = n
        ev.append({"fecha": r["fecha"], "ok": ok, "usuario": r["usuario"],
                   "titulo": "Prueba funcional conforme" if ok else "Prueba funcional no conforme",
                   "detalle": "Encendido, audio, carga y Bluetooth: conformes" if ok else f"{n} de 4 controles conformes"})
    ultima_insp = None
    for r in db.query(
            "SELECT i.id, i.fechaInspeccion AS fecha, i.resultado, i.apariencia, i.etiqueta, i.accesorios, i.observaciones, "
            "COALESCE(u.Nombre, u.Usuario) AS usuario FROM InspeccionCalidad i JOIN Usuario u ON u.id = i.idUsuario "
            "WHERE i.idPieza = ?", (p["idPieza"],)):
        ok = r["resultado"] == "Aprobada"
        ultima_insp = r
        ev.append({"fecha": r["fecha"], "ok": ok, "usuario": r["usuario"],
                   "titulo": "Inspección de Calidad" if ok else "Inspección de Calidad no conforme",
                   "detalle": f"{codigo_inspeccion(r['fecha'], r['id'])} · Apariencia {r['apariencia'].lower()}, "
                              f"etiqueta {r['etiqueta'].lower()}, accesorios {r['accesorios'].lower()}"})
    for r in db.query(
            "SELECT dp.fechaMovimiento AS fecha, dp.origen, dp.destino, dp.comentario, COALESCE(u.Nombre, u.Usuario) AS usuario "
            "FROM DisposicionPieza dp JOIN Usuario u ON u.id = dp.idUsuario WHERE dp.idPieza = ?", (p["idPieza"],)):
        d = r["destino"]
        if d == config.EST_PRUEBAS:
            continue                                   # ya aparece como "Prueba funcional conforme"
        titulo = {config.EST_APROBADA: "Liberación de Calidad", config.EST_EMPACADA: "Asignación a caja",
                  config.EST_EMBARCADA: "Embarque registrado"}.get(d, f"Disposición: {d}")
        ev.append({"fecha": r["fecha"], "ok": d in (config.EST_APROBADA, config.EST_EMPACADA, config.EST_EMBARCADA),
                   "titulo": titulo, "usuario": r["usuario"],
                   "detalle": f"{r['origen']} → {d}" + (f" · {r['comentario']}" if r["comentario"] else "")})
    ev.sort(key=lambda e: e["fecha"])
    caja = None
    if p["idCajaAlmacen"]:
        c = db.query_one("SELECT id, fechaInicio FROM cajasAlmacen WHERE id = ?", (p["idCajaAlmacen"],))
        caja = codigo_caja(c) if c else None
    envio = db.query_one("SELECT idEnvio FROM Embarque WHERE idCaja = ?", (p["idCajaAlmacen"],)) if p["idCajaAlmacen"] else None
    return {
        "pieza": p, "eventos": ev, "caja": caja, "envio": codigo_envio(envio["idEnvio"]) if envio else None,
        "funcional": ultima_prueba, "inspeccion": ultima_insp,
        "hallazgos": hallazgos_unidad(p["idPieza"]),
        "cerrado": p["estado"] in _APROBADAS or p["estado"] == config.EST_SCRAP,
    }
