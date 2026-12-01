"""Inicio: registros abiertos por área, pendientes del turno, historial y bitácora globales."""
from flask import url_for

import config
import db
from services import cierre as svc_cierre
from services.comun import codigo_envio, codigo_orden, pagina_valida, paginar

AREAS = ("Producción", "Ensamble", "Pruebas", "Calidad", "Empaque", "Embarque", "Cierre de turno", "Configuración")
_MODULO_DE_AREA = {"Producción": "produccion", "Ensamble": "ensamble", "Pruebas": "pruebas", "Calidad": "calidad",
                   "Empaque": "empaque", "Embarque": "embarque", "Cierre de turno": "cierre", "Configuración": "configuracion"}
_LIMITE = 4          # elementos que se listan por área en "Retomar un registro abierto"


def _n(sql, params=()):
    return int(db.scalar(sql, params) or 0)


def _piezas_en(*estados):
    marcas = ",".join("?" for _ in estados)
    return _n(f"SELECT COUNT(*) FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado WHERE e.Estado IN ({marcas})", estados)


# --------------------------------------------------------------------------- retomar registro abierto
def registros_abiertos(usuario, puede):
    """Trabajo incompleto agrupado por área. Devuelve [{clave, titulo, total, items:[{texto, detalle, url}], url}]."""
    areas = []

    if puede("ensamble"):
        ords = db.query(
            "SELECT o.idOrden, o.lote, o.CantidadObjetivo AS objetivo, p.FechaPedido, m.Nombre AS modelo, d.Color AS color, "
            "COALESCE((SELECT SUM(CantidadProducida) FROM Produccion WHERE idOrden = o.idOrden), 0) AS producido "
            "FROM OrdenProduccion o JOIN DetallePedido d ON d.idDetalle = o.idDetalle JOIN Pedido p ON p.idPedido = d.idPedido "
            "JOIN Modelo m ON m.id = d.idModelo WHERE o.Estado = 'En proceso' ORDER BY o.idOrden")
        items = []
        for o in ords[:_LIMITE]:
            cod = codigo_orden(o["FechaPedido"], o["idOrden"])
            items.append({"texto": f"{cod} · {o['modelo']} {o['color']}",
                          "detalle": f"Faltan {o['objetivo'] - int(o['producido'])} de {o['objetivo']} piezas · {o['lote']}",
                          "url": url_for("ensamble_registro", orden=cod)})
        areas.append({"clave": "ensamble", "titulo": "Ensamble", "total": len(ords), "items": items,
                      "leyenda": "órdenes por terminar", "url": url_for("ensamble_registro")})

    if puede("pruebas"):
        lotes = db.query(
            "SELECT o.lote, m.Nombre AS modelo, COUNT(*) AS n, SUM(CASE WHEN e.Estado = ? THEN 1 ELSE 0 END) AS retrabajo "
            "FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado JOIN OrdenProduccion o ON o.idOrden = p.idOrden "
            "JOIN DetallePedido d ON d.idDetalle = p.idDetalle JOIN Modelo m ON m.id = d.idModelo "
            "WHERE e.Estado IN (?, ?) GROUP BY o.lote, m.Nombre ORDER BY o.lote",
            (config.EST_RETRABAJO, config.EST_ENSAMBLADA, config.EST_RETRABAJO))
        total = sum(int(x["n"]) for x in lotes)
        items = [{"texto": f"Lote {x['lote']} · {x['modelo']}",
                  "detalle": f"{x['n']} por probar" + (f" ({int(x['retrabajo'])} en retrabajo)" if x["retrabajo"] else ""),
                  "url": url_for("pruebas_registro", lote=x["lote"])} for x in lotes[:_LIMITE]]
        areas.append({"clave": "pruebas", "titulo": "Pruebas Funcionales", "total": total, "items": items,
                      "leyenda": "unidades por probar", "url": url_for("pruebas_registro")})

    if puede("calidad"):
        ret = db.query(
            "SELECT p.numSerie, m.Nombre AS modelo FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado "
            "JOIN DetallePedido d ON d.idDetalle = p.idDetalle JOIN Modelo m ON m.id = d.idModelo "
            "WHERE e.Estado = ? ORDER BY p.idPieza DESC", (config.EST_RETENCION,))
        por_insp = db.query(
            "SELECT o.lote, COUNT(*) AS n FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado "
            "JOIN OrdenProduccion o ON o.idOrden = p.idOrden WHERE e.Estado = ? GROUP BY o.lote ORDER BY o.lote",
            (config.EST_PRUEBAS,))
        items = [{"texto": f"{x['numSerie']} · {x['modelo']}", "detalle": "En retención: continúa la captura",
                  "url": url_for("calidad_identificacion", serie=x["numSerie"])} for x in ret[:2]]
        items += [{"texto": f"Lote {x['lote']}", "detalle": f"{x['n']} por inspeccionar",
                   "url": url_for("calidad_identificacion", lote=x["lote"])} for x in por_insp[:_LIMITE - len(items)]]
        areas.append({"clave": "calidad", "titulo": "Calidad Final", "total": len(ret) + sum(int(x["n"]) for x in por_insp),
                      "items": items, "leyenda": "unidades por inspeccionar", "url": url_for("calidad_identificacion")})

    if puede("empaque"):
        cajas = db.query(
            "SELECT cx.id, cx.fechaInicio, (SELECT COUNT(*) FROM Pieza p WHERE p.idCajaAlmacen = cx.id) AS n "
            "FROM cajasAlmacen cx WHERE cx.estatus = 'Activa' ORDER BY cx.id")
        sin_caja = _piezas_en(config.EST_APROBADA)
        items = [{"texto": f"CJ-{c['fechaInicio']:%Y}-{c['id']:03d}", "detalle": f"Caja en armado · {c['n']} de {config.CAPACIDAD_CAJA} unidades",
                  "url": url_for("empaque_escaneo")} for c in cajas[:_LIMITE - 1]]
        if sin_caja:
            items.append({"texto": f"{sin_caja} unidades aprobadas", "detalle": "Listas para entrar a una caja",
                          "url": url_for("empaque_escaneo")})
        areas.append({"clave": "empaque", "titulo": "Empaque", "total": len(cajas) + (1 if sin_caja else 0), "items": items,
                      "leyenda": "pendientes de empaque", "url": url_for("empaque_escaneo")})

    if puede("embarque"):
        listas = _n("SELECT COUNT(*) FROM cajasAlmacen cx WHERE cx.estatus = 'Cerrada' "
                    "AND NOT EXISTS (SELECT 1 FROM Embarque em WHERE em.idCaja = cx.id)")
        envios = db.query("SELECT id FROM Envio WHERE estado = ? ORDER BY id DESC", (config.ENVIO_PENDIENTE,))
        items = []
        if listas:
            items.append({"texto": f"{listas} caja{'s' if listas != 1 else ''} cerrada{'s' if listas != 1 else ''}",
                          "detalle": "Listas para crear un embarque", "url": url_for("embarque")})
        items += [{"texto": codigo_envio(e["id"]), "detalle": "Envío pendiente de salida",
                   "url": url_for("embarque", estado="Pendiente")} for e in envios[:_LIMITE - len(items)]]
        areas.append({"clave": "embarque", "titulo": "Embarque", "total": (1 if listas else 0) + len(envios), "items": items,
                      "leyenda": "pendientes de embarque", "url": url_for("embarque")})

    return areas


# --------------------------------------------------------------------------- pendientes del turno
def pendientes_turno(puede):
    """Lista de pendientes clicables: cada uno lleva a la pestaña donde se atiende."""
    candidatos = [
        ("calidad", _piezas_en(config.EST_RETENCION), "En retención", "Empaque y embarque bloqueados",
         url_for("calidad_historial", estado=config.EST_RETENCION)),
        ("pruebas", _piezas_en(config.EST_RETRABAJO), "En retrabajo", "Requieren reprueba funcional prioritaria",
         url_for("pruebas_registro", estado="Retrabajo")),
        ("pruebas", _piezas_en(config.EST_ENSAMBLADA), "Ensambladas por probar", "Esperan prueba funcional",
         url_for("pruebas_registro", estado="Pendiente")),
        ("calidad", _piezas_en(config.EST_PRUEBAS), "Por inspección final", "Pasaron pruebas; esperan Calidad Final",
         url_for("calidad_identificacion")),
        ("empaque", _piezas_en(config.EST_APROBADA), "Aprobadas por empacar", "Liberadas y sin caja",
         url_for("empaque_escaneo")),
        ("embarque", _n("SELECT COUNT(*) FROM cajasAlmacen cx WHERE cx.estatus = 'Cerrada' "
                        "AND NOT EXISTS (SELECT 1 FROM Embarque em WHERE em.idCaja = cx.id)"),
         "Cajas listas para embarque", "Cerradas y sin envío", url_for("embarque")),
        ("cierre", sum(1 for p in svc_cierre.pendientes_de_cierre() if p["terminado"]), "Turnos por cerrar",
         "Con producción y sin reporte de cierre", url_for("cierre_lista")),
    ]
    return [{"n": n, "titulo": t, "detalle": d, "url": u} for modulo, n, t, d, u in candidatos if n and puede(modulo)]


# --------------------------------------------------------------------------- historial por área
def historial_areas(puede):
    """Resumen del historial de cada área: total, últimos registros y enlace a su pantalla de historial."""
    out = []
    if puede("produccion"):
        filas = db.query(
            "SELECT TOP 5 o.idOrden, o.lote, o.Estado AS estado, p.FechaPedido, c.NombreCliente AS cliente "
            "FROM OrdenProduccion o JOIN DetallePedido d ON d.idDetalle = o.idDetalle JOIN Pedido p ON p.idPedido = d.idPedido "
            "JOIN Cliente c ON c.idCliente = p.ClienteID ORDER BY o.idOrden DESC")
        out.append({"titulo": "Producción · órdenes", "total": _n("SELECT COUNT(*) FROM OrdenProduccion"),
                    "url": url_for("ordenes_produccion"), "enlace": "Ver órdenes de producción",
                    "items": [{"texto": f"{codigo_orden(f['FechaPedido'], f['idOrden'])} · {f['cliente']}",
                               "detalle": f"{f['lote']} · {f['estado']}", "fecha": f["FechaPedido"],
                               "url": url_for("ordenes_produccion", lote=f["lote"])} for f in filas]})
    if puede("ensamble"):
        filas = db.query(
            "SELECT TOP 5 pr.idProduccion, pr.CantidadProducida AS n, "
            "(SELECT MIN(e.FechaEnsamble) FROM Ensamble e WHERE e.idProduccion = pr.idProduccion) AS fecha, "
            "COALESCE(u.Nombre, u.Usuario) AS operador FROM Produccion pr JOIN Usuario u ON u.id = pr.idUsuarioOperador "
            "ORDER BY pr.idProduccion DESC")
        out.append({"titulo": "Ensamble · registros", "total": _n("SELECT COUNT(*) FROM Produccion"),
                    "url": url_for("ensamble_historico"), "enlace": "Ver histórico de ensamble",
                    "items": [{"texto": f"ENS-{f['idProduccion']} · {f['n']} piezas", "detalle": f["operador"], "fecha": f["fecha"],
                               "url": url_for("ensamble_historico")} for f in filas]})
    if puede("pruebas"):
        filas = db.query(
            "SELECT TOP 5 t.idPrueba, t.resultado, t.FechaPrueba AS fecha, p.numSerie FROM PruebaFuncional t "
            "JOIN Pieza p ON p.idPieza = t.idPieza ORDER BY t.idPrueba DESC")
        out.append({"titulo": "Pruebas funcionales", "total": _n("SELECT COUNT(*) FROM PruebaFuncional"),
                    "url": url_for("pruebas_registro", estado="Revisado"), "enlace": "Ver unidades revisadas",
                    "items": [{"texto": f["numSerie"], "detalle": f"Prueba {f['resultado'].lower()}", "fecha": f["fecha"],
                               "url": url_for("pruebas_registro", estado="Revisado", serie=f["numSerie"])} for f in filas]})
    if puede("calidad"):
        filas = db.query(
            "SELECT TOP 5 i.id, i.resultado, i.fechaInspeccion AS fecha, p.numSerie FROM InspeccionCalidad i "
            "JOIN Pieza p ON p.idPieza = i.idPieza ORDER BY i.id DESC")
        out.append({"titulo": "Calidad Final · inspecciones", "total": _n("SELECT COUNT(*) FROM InspeccionCalidad"),
                    "url": url_for("calidad_historial"), "enlace": "Ver historial de unidades",
                    "items": [{"texto": f["numSerie"], "detalle": f"Inspección {f['resultado'].lower()}", "fecha": f["fecha"],
                               "url": url_for("calidad_trazabilidad", serie=f["numSerie"])} for f in filas]})
    if puede("empaque"):
        filas = db.query(
            "SELECT TOP 5 cx.id, cx.estatus, cx.fechaInicio, COALESCE(cx.fechaCierre, cx.fechaInicio) AS fecha FROM cajasAlmacen cx "
            "ORDER BY cx.id DESC")
        out.append({"titulo": "Empaque · cajas", "total": _n("SELECT COUNT(*) FROM cajasAlmacen"),
                    "url": url_for("empaque_historico"), "enlace": "Ver histórico de cajas",
                    "items": [{"texto": f"CJ-{f['fechaInicio']:%Y}-{f['id']:03d}", "detalle": f["estatus"], "fecha": f["fecha"],
                               "url": url_for("empaque_historico")} for f in filas]})
    if puede("embarque"):
        filas = db.query("SELECT TOP 5 id, estado, fechaEnvio AS fecha, guia FROM Envio ORDER BY id DESC")
        out.append({"titulo": "Embarque · envíos", "total": _n("SELECT COUNT(*) FROM Envio"),
                    "url": url_for("embarque"), "enlace": "Ver consulta de embarques",
                    "items": [{"texto": codigo_envio(f["id"]), "detalle": f["estado"] + (f" · {f['guia']}" if f["guia"] else ""),
                               "fecha": f["fecha"], "url": url_for("embarque")} for f in filas]})
    return out


# --------------------------------------------------------------------------- bitácora global
_SQL_BITACORA = """
    SELECT a.idAuditoria, a.FechaAccion, a.Accion, a.Motivo, a.ValorAnterior, a.ValorNuevo, a.TablaAfectada, a.registroId,
           COALESCE(u.Nombre, u.Usuario) AS usuario, p.numSerie AS serie,
           CASE WHEN a.TablaAfectada = 'Pedido' THEN 'Producción'
                WHEN a.TablaAfectada = 'Produccion' THEN 'Ensamble'
                WHEN a.TablaAfectada = 'Pieza' AND a.Categoria = 'Pruebas' THEN 'Pruebas'
                WHEN a.TablaAfectada = 'Pieza' THEN 'Calidad'
                WHEN a.TablaAfectada = 'cajasAlmacen' AND a.Categoria = 'Embarque' THEN 'Embarque'
                WHEN a.TablaAfectada = 'cajasAlmacen' THEN 'Empaque'
                WHEN a.TablaAfectada = 'Envio' THEN 'Embarque'
                WHEN a.TablaAfectada = 'ReporteTurno' THEN 'Cierre de turno'
                ELSE 'Configuración' END AS area
    FROM Auditoria a
    JOIN Usuario u ON u.id = a.idUsuario
    LEFT JOIN Pieza p ON a.TablaAfectada = 'Pieza' AND p.idPieza = a.registroId
"""


def _referencia(f):
    t, i = f["TablaAfectada"], f["registroId"]
    if t == "Pieza":
        return f["serie"] or f"Pieza {i}", url_for("calidad_trazabilidad", serie=f["serie"]) if f["serie"] else None
    if t == "Pedido":
        return f"PED-{i:04d}", url_for("detalles_pedido")
    if t == "Produccion":
        return f"ENS-{i}", url_for("ensamble_historico")
    if t == "cajasAlmacen":
        return f"Caja {i}", url_for("empaque_historico")
    if t == "Envio":
        return codigo_envio(i), url_for("embarque")
    if t == "ReporteTurno":
        return f"Cierre #{i}", url_for("cierre_detalle", id_reporte=i)
    return f"{t} {i}", None


def bitacora(area, page, puede):
    """Cambios, modificaciones y autorizaciones de todas las áreas (filtrable por área)."""
    visibles = [a for a in AREAS if puede(_MODULO_DE_AREA[a])]
    sql = f"SELECT * FROM ({_SQL_BITACORA}) b"
    params = []
    if area in visibles:
        sql += " WHERE b.area = ?"
        params.append(area)
    else:
        marcas = ",".join("?" for _ in visibles) or "''"
        sql += f" WHERE b.area IN ({marcas})"
        params += visibles
        area = ""
    filas, info = paginar(sql, params, pagina_valida(page), "b.FechaAccion DESC, b.idAuditoria DESC",
                          por_pagina=config.POR_PAGINA_TABLAS)
    for f in filas:
        f["ref"], f["url"] = _referencia(f)
    cuentas = {r["area"]: r["n"] for r in db.query(f"SELECT area, COUNT(*) AS n FROM ({_SQL_BITACORA}) b GROUP BY area")}
    return filas, info, visibles, area, cuentas
