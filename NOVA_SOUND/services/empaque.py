"""Empaque: escaneo de unidades a la caja activa, etiqueta, histórico y reapertura.

Reglas
  * Solo se empacan unidades 'Aprobada' (liberadas por Calidad) que no estén ya en una caja.
  * Una caja contiene un solo modelo y un solo cliente; capacidad = config.CAPACIDAD_CAJA.
  * Cada usuario trabaja con su caja 'Activa' (se abre sola al escanear la primera unidad).
  * Liberar = cerrar la caja (estatus 'Cerrada', fechaCierre) y moverla de Empaque a Almacén.
  * Reabrir una caja cerrada exige motivo y la clave de un Gerente; queda en Auditoria.
"""
from datetime import datetime, timedelta

import config
import db
from services import ErrorNegocio
from services.comun import (
    auditar, codigo_caja, codigo_orden, mover_pieza, normaliza_serie, paginar, pagina_valida, parse_codigo_caja,
    parse_fecha, pieza_o_error, supervisor_por_clave, turnos,
)

_UN_DIA = timedelta(days=1)
_SQL_CAJA = """
    SELECT cx.id, cx.estatus, cx.fechaInicio, cx.fechaCierre, cx.idUsuario, COALESCE(u.Nombre, u.Usuario) AS empacador
    FROM cajasAlmacen cx JOIN Usuario u ON u.id = cx.idUsuario
"""


def caja_activa(id_usuario):
    c = db.query_one(_SQL_CAJA + " WHERE cx.estatus = 'Activa' AND cx.idUsuario = ? ORDER BY cx.id DESC", (id_usuario,))
    return _con_codigo(c)


def _con_codigo(c):
    if c:
        c["codigo"] = codigo_caja(c)
    return c


def caja_por_id(id_caja):
    c = _con_codigo(db.query_one(_SQL_CAJA + " WHERE cx.id = ?", (id_caja,)))
    if not c:
        raise ErrorNegocio("No existe esa caja.", 404)
    return c


def caja_por_codigo(texto):
    n = parse_codigo_caja(texto)
    if n is None:
        raise ErrorNegocio("Escribe el ID de la caja con el formato CJ-AAAA-NNN.")
    return caja_por_id(n)


def piezas_de_caja(id_caja):
    filas = db.query(
        """
        SELECT p.idPieza, p.numSerie, e.Estado AS estado, m.Nombre AS modelo, d.Color AS color, o.idOrden,
               pe.FechaPedido, c.idCliente, c.NombreCliente AS cliente, o.idTurno AS idTurno, l.NombreLinea AS linea,
               mov.hora AS hora, ic.resultado AS inspeccion
        FROM Pieza p
        JOIN EstadoPieza e ON e.idEstado = p.idEstado
        JOIN OrdenProduccion o ON o.idOrden = p.idOrden
        JOIN DetallePedido d ON d.idDetalle = p.idDetalle
        JOIN Modelo m ON m.id = d.idModelo
        JOIN Pedido pe ON pe.idPedido = d.idPedido
        JOIN Cliente c ON c.idCliente = pe.ClienteID
        JOIN Linea l ON l.idLinea = o.idLinea
        LEFT JOIN (SELECT idPieza, MAX(fechaMovimiento) AS hora FROM DisposicionPieza WHERE destino = 'Empacada'
                   GROUP BY idPieza) mov ON mov.idPieza = p.idPieza
        LEFT JOIN InspeccionCalidad ic
               ON ic.id = (SELECT MAX(i2.id) FROM InspeccionCalidad i2 WHERE i2.idPieza = p.idPieza)
        WHERE p.idCajaAlmacen = ?
        ORDER BY mov.hora, p.idPieza
        """, (id_caja,))
    for f in filas:
        f["orden"] = codigo_orden(f["FechaPedido"], f["idOrden"])
    return filas


def resumen_caja(caja):
    """Piezas + datos agregados (modelo, cliente, colores, órdenes...) de una caja."""
    piezas = piezas_de_caja(caja["id"])
    corto = {t["idTurno"]: t["corto"] for t in turnos()}
    r = {
        "piezas": piezas, "cantidad": len(piezas), "capacidad": config.CAPACIDAD_CAJA,
        "modelo": piezas[0]["modelo"] if piezas else None,
        "cliente": piezas[0]["cliente"] if piezas else None,
        "colores": sorted({p["color"] for p in piezas}),
        "ordenes": sorted({p["orden"] for p in piezas}),
        "lineas": sorted({p["linea"] for p in piezas}),
        "turnos": sorted({corto.get(p["idTurno"], "") for p in piezas} - {""}),
    }
    r["porcentaje"] = round(100.0 * r["cantidad"] / config.CAPACIDAD_CAJA, 1)
    return r


# --------------------------------------------------------------------------- escaneo
def agregar_unidad(serie, usuario):
    p = pieza_o_error(serie)
    if p["estado"] != config.EST_APROBADA:
        raise ErrorNegocio(
            f"La unidad {p['numSerie']} está en '{p['estado']}'. Solo se empacan unidades liberadas por Calidad ('Aprobada').", 409)
    if p["idCajaAlmacen"]:
        raise ErrorNegocio(f"La unidad {p['numSerie']} ya está asignada a una caja.", 409)

    with db.transaction():
        caja = caja_activa(usuario["id"])
        if caja:
            actuales = piezas_de_caja(caja["id"])
            if len(actuales) >= config.CAPACIDAD_CAJA:
                raise ErrorNegocio(f"La caja {caja['codigo']} ya alcanzó su capacidad ({config.CAPACIDAD_CAJA}/{config.CAPACIDAD_CAJA}). Libérala.", 409)
            if actuales and (actuales[0]["modelo"] != p["modelo"] or actuales[0]["idCliente"] != p["idCliente"]):
                raise ErrorNegocio(
                    f"La caja es de {actuales[0]['modelo']} para {actuales[0]['cliente']}; "
                    f"la unidad es {p['modelo']} para {p['cliente']}.", 409)
        else:
            id_caja = db.insert("cajasAlmacen", "id", {
                "estatus": "Activa", "fechaInicio": datetime.now(), "fechaCierre": None, "idUsuario": usuario["id"]})
            caja = _con_codigo(db.query_one(_SQL_CAJA + " WHERE cx.id = ?", (id_caja,)))
        if not db.scalar("SELECT COUNT(*) FROM cajaDetalle WHERE idCaja = ? AND idDetalle = ?", (caja["id"], p["idDetalle"])):
            db.insert("cajaDetalle", "id", {"idCaja": caja["id"], "idDetalle": p["idDetalle"]})
        db.execute("UPDATE Pieza SET idCajaAlmacen = ? WHERE idPieza = ?", (caja["id"], p["idPieza"]))
        mover_pieza(p, config.EST_EMPACADA, usuario["id"], f"Caja {caja['codigo']}")
    return {"caja": caja["codigo"], "idCaja": caja["id"], "serie": p["numSerie"]}


def quitar_unidad(serie, usuario):
    """Saca una unidad de la caja activa (vuelve a 'Aprobada')."""
    p = pieza_o_error(serie)
    caja = db.query_one(_SQL_CAJA + " WHERE cx.id = ?", (p["idCajaAlmacen"],)) if p["idCajaAlmacen"] else None
    if not caja or caja["estatus"] != "Activa":
        raise ErrorNegocio("Solo se pueden quitar unidades de una caja activa.", 409)
    if caja["idUsuario"] != usuario["id"] and usuario["rol"] != config.ROL_GERENTE:
        raise ErrorNegocio("Esa caja la está armando otro empacador.", 403)
    with db.transaction():
        db.execute("UPDATE Pieza SET idCajaAlmacen = NULL WHERE idPieza = ?", (p["idPieza"],))
        mover_pieza(p, config.EST_APROBADA, usuario["id"], f"Retirada de la caja {codigo_caja(caja)}")
    return {"serie": p["numSerie"]}


# --------------------------------------------------------------------------- liberar
def liberar_caja(id_caja, usuario):
    caja = caja_por_id(id_caja)
    if caja["estatus"] != "Activa":
        return {"caja": caja["codigo"], "idCaja": caja["id"], "ya_cerrada": True}
    if caja["idUsuario"] != usuario["id"] and usuario["rol"] != config.ROL_GERENTE:
        raise ErrorNegocio("Esa caja la está armando otro empacador.", 403)
    n = db.scalar("SELECT COUNT(*) FROM Pieza WHERE idCajaAlmacen = ?", (id_caja,)) or 0
    if n < 1:
        raise ErrorNegocio("La caja está vacía: escanea al menos una unidad antes de liberarla.", 409)
    ahora = datetime.now()
    with db.transaction():
        db.execute("UPDATE cajasAlmacen SET estatus = ?, fechaCierre = ? WHERE id = ?", ("Cerrada", ahora, id_caja))
        db.insert("DisposicionCaja", "id", {
            "idCaja": id_caja, "origen": "Empaque", "destino": "Almacén", "fechaMovimiento": ahora, "idUsuario": usuario["id"]})
        auditar("cajasAlmacen", id_caja, "Liberar caja", usuario["id"], f"{caja['codigo']} con {n} unidades",
                anterior="Activa", nuevo="Cerrada", categoria="Empaque")
    return {"caja": caja["codigo"], "idCaja": id_caja, "ya_cerrada": False, "unidades": n}


# --------------------------------------------------------------------------- histórico
def registrar_impresion(id_caja, usuario):
    """Deja constancia de que se imprimió la etiqueta (se muestra en el histórico)."""
    caja = caja_por_id(id_caja)
    auditar("cajasAlmacen", caja["id"], "Etiqueta impresa", usuario["id"], f"Etiqueta de {caja['codigo']}",
            caja["estatus"], caja["estatus"], "Empaque")
    return {"id": caja["id"], "codigo": caja["codigo"]}


def historico(filtros, page):
    sql = """
        SELECT cx.id, cx.estatus, cx.fechaInicio, cx.fechaCierre, COALESCE(u.Nombre, u.Usuario) AS empacador,
               (SELECT COUNT(*) FROM Pieza p WHERE p.idCajaAlmacen = cx.id) AS cantidad,
               (SELECT MIN(m.Nombre) FROM Pieza p JOIN DetallePedido d ON d.idDetalle = p.idDetalle
                  JOIN Modelo m ON m.id = d.idModelo WHERE p.idCajaAlmacen = cx.id) AS modelo,
               (SELECT MIN(c.NombreCliente) FROM Pieza p JOIN DetallePedido d ON d.idDetalle = p.idDetalle
                  JOIN Pedido pe ON pe.idPedido = d.idPedido JOIN Cliente c ON c.idCliente = pe.ClienteID
                  WHERE p.idCajaAlmacen = cx.id) AS cliente,
               (SELECT COUNT(*) FROM Auditoria a WHERE a.TablaAfectada = 'cajasAlmacen' AND a.registroId = cx.id
                  AND a.Accion = 'Etiqueta impresa') AS impresiones
        FROM cajasAlmacen cx JOIN Usuario u ON u.id = cx.idUsuario
        WHERE cx.estatus IN ('Cerrada', 'Enviada')
    """
    params = []
    desde, hasta = parse_fecha(filtros.get("desde"), "fecha inicial"), parse_fecha(filtros.get("hasta"), "fecha final")
    if desde:
        sql += " AND cx.fechaCierre >= ?"
        params.append(datetime.combine(desde, datetime.min.time()))
    if hasta:
        sql += " AND cx.fechaCierre < ?"
        params.append(datetime.combine(hasta, datetime.min.time()) + _UN_DIA)
    if str(filtros.get("cliente", "")).isdigit():
        sql += (" AND EXISTS (SELECT 1 FROM Pieza p JOIN DetallePedido d ON d.idDetalle = p.idDetalle "
                "JOIN Pedido pe ON pe.idPedido = d.idPedido WHERE p.idCajaAlmacen = cx.id AND pe.ClienteID = ?)")
        params.append(int(filtros["cliente"]))
    if str(filtros.get("modelo", "")).isdigit():
        sql += (" AND EXISTS (SELECT 1 FROM Pieza p JOIN DetallePedido d ON d.idDetalle = p.idDetalle "
                "WHERE p.idCajaAlmacen = cx.id AND d.idModelo = ?)")
        params.append(int(filtros["modelo"]))
    filas, info = paginar(sql, params, pagina_valida(page), "cx.fechaCierre DESC, cx.id DESC", por_pagina=config.POR_PAGINA_TABLAS)
    for f in filas:
        f["codigo"] = codigo_caja(f)
        f["ubicacion"] = "Almacén" if f["estatus"] == "Cerrada" else "Enviada"
    return filas, info


def movimientos(caja, resumen):
    """Historial de la caja: apertura, cierre y movimientos registrados."""
    ev = [{"fecha": caja["fechaInicio"], "texto": f"Caja creada ({caja['codigo']}) por {caja['empacador']}."}]
    for m in db.query(
            "SELECT dc.fechaMovimiento AS fecha, dc.origen, dc.destino, COALESCE(u.Nombre, u.Usuario) AS usuario "
            "FROM DisposicionCaja dc JOIN Usuario u ON u.id = dc.idUsuario WHERE dc.idCaja = ?", (caja["id"],)):
        ev.append({"fecha": m["fecha"], "texto": f"Disposición: {m['origen']} → {m['destino']} ({m['usuario']})."})
    for a in db.query(
            "SELECT a.FechaAccion AS fecha, a.Accion, a.Motivo FROM Auditoria a "
            "WHERE a.TablaAfectada = 'cajasAlmacen' AND a.registroId = ? AND a.Accion = 'Reapertura de caja'", (caja["id"],)):
        ev.append({"fecha": a["fecha"], "texto": f"Reapertura autorizada. Motivo: {a['Motivo']}"})
    ev.sort(key=lambda e: e["fecha"])
    return ev


# --------------------------------------------------------------------------- reapertura
def bitacora_reaperturas(limite=8):
    filas = db.query(
        "SELECT a.registroId AS idCaja, a.Motivo AS motivo, a.FechaAccion AS fecha, COALESCE(u.Nombre, u.Usuario) AS autorizo "
        "FROM Auditoria a JOIN Usuario u ON u.id = a.idUsuario "
        "WHERE a.TablaAfectada = 'cajasAlmacen' AND a.Accion = 'Reapertura de caja' ORDER BY a.FechaAccion DESC")
    filas = filas[:limite]
    for f in filas:
        c = db.query_one("SELECT id, fechaInicio FROM cajasAlmacen WHERE id = ?", (f["idCaja"],))
        f["codigo"] = codigo_caja(c) if c else str(f["idCaja"])
    return filas


def reabrir_caja(datos, usuario):
    caja = caja_por_codigo(datos.get("caja"))
    motivo = str(datos.get("motivo") or "").strip()
    clave = str(datos.get("clave") or "")
    if not motivo:
        raise ErrorNegocio("Escribe el motivo de la reapertura.")
    if not clave:
        raise ErrorNegocio("Ingresa la clave de supervisor.")
    if caja["estatus"] == "Enviada":
        raise ErrorNegocio(f"La caja {caja['codigo']} ya fue enviada y no puede reabrirse.", 409)
    if caja["estatus"] == "Activa":
        raise ErrorNegocio(f"La caja {caja['codigo']} ya está activa.", 409)
    sup = supervisor_por_clave(clave)
    if not sup:
        raise ErrorNegocio("La clave de supervisor no es válida.", 403)
    if caja_activa(usuario["id"]):
        raise ErrorNegocio("Ya tienes una caja activa: libérala antes de reabrir otra.", 409)
    ahora = datetime.now()
    with db.transaction():
        db.execute("UPDATE cajasAlmacen SET estatus = ?, fechaCierre = NULL, idUsuario = ? WHERE id = ?",
                   ("Activa", usuario["id"], caja["id"]))
        db.insert("DisposicionCaja", "id", {
            "idCaja": caja["id"], "origen": "Almacén", "destino": "Empaque", "fechaMovimiento": ahora, "idUsuario": usuario["id"]})
        auditar("cajasAlmacen", caja["id"], "Reapertura de caja", sup["id"], motivo,
                anterior="Cerrada", nuevo="Activa", categoria="Empaque")
    return {"caja": caja["codigo"], "idCaja": caja["id"], "autorizo": sup["nombre"]}
