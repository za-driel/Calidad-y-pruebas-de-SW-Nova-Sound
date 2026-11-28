"""Embarque: consulta de envíos, alta de un envío con cajas cerradas y cambio de estado.

Un envío agrupa cajas 'Cerradas' de un mismo cliente:
  Pendiente  --registrar salida (guía)-->  Enviado  --confirmar-->  Entregado
Fechas: Envio.fechaEnvio = fecha de registro del embarque; Envio.fechaEntrega = fecha de salida
(al pasar a Enviado) y se actualiza con la fecha real al pasar a Entregado.
En pantalla "Realizado" agrupa Enviado y Entregado.
"""
from datetime import datetime, timedelta

import config
import db
from services import ErrorNegocio
from services.comun import auditar, codigo_caja, codigo_envio, mover_pieza, paginar, pagina_valida, parse_fecha

_UN_DIA = timedelta(days=1)
REALIZADO = (config.ENVIO_ENVIADO, config.ENVIO_ENTREGADO)


def _filtros_sql(f):
    where, params = "", []
    desde, hasta = parse_fecha(f.get("desde"), "fecha inicial"), parse_fecha(f.get("hasta"), "fecha final")
    if desde:
        where += " AND ev.fechaEnvio >= ?"
        params.append(datetime.combine(desde, datetime.min.time()))
    if hasta:
        where += " AND ev.fechaEnvio < ?"
        params.append(datetime.combine(hasta, datetime.min.time()) + _UN_DIA)
    if str(f.get("cliente", "")).isdigit():
        where += " AND ev.idCliente = ?"
        params.append(int(f["cliente"]))
    q = (f.get("q") or "").strip()
    if q:
        where += " AND (ev.guia LIKE ? OR CAST(ev.id AS VARCHAR(20)) LIKE ?)"
        params += [f"%{q}%", f"%{q.upper().replace('EMB-', '').lstrip('0') or q}%"]
    return where, params


def consulta(filtros, page):
    where, params = _filtros_sql(filtros)
    estado = filtros.get("estado")
    sql = (
        "SELECT ev.id, ev.idCliente, c.NombreCliente AS cliente, ev.estado, ev.fechaEnvio, ev.fechaEntrega, ev.guia "
        "FROM Envio ev JOIN Cliente c ON c.idCliente = ev.idCliente WHERE 1 = 1" + where)
    p2 = list(params)
    if estado == "Pendiente":
        sql += " AND ev.estado = ?"
        p2.append(config.ENVIO_PENDIENTE)
    elif estado == "Realizado":
        sql += " AND ev.estado IN (?, ?)"
        p2 += list(REALIZADO)
    filas, info = paginar(sql, p2, pagina_valida(page), "ev.fechaEnvio DESC, ev.id DESC", por_pagina=config.POR_PAGINA_TABLAS)

    if filas:
        marcas = ",".join("?" * len(filas))
        det = db.query(
            f"""SELECT em.idEnvio AS idEnvio, pe.idPedido AS idPedido, m.Nombre AS modelo, o.lote AS lote, COUNT(*) AS n
                FROM Embarque em JOIN Pieza p ON p.idCajaAlmacen = em.idCaja
                JOIN OrdenProduccion o ON o.idOrden = p.idOrden JOIN DetallePedido d ON d.idDetalle = p.idDetalle
                JOIN Modelo m ON m.id = d.idModelo JOIN Pedido pe ON pe.idPedido = d.idPedido
                WHERE em.idEnvio IN ({marcas}) GROUP BY em.idEnvio, pe.idPedido, m.Nombre, o.lote""",
            tuple(f["id"] for f in filas))
        por_envio = {}
        for d in det:
            por_envio.setdefault(d["idEnvio"], []).append(d)
        for f in filas:
            ds = por_envio.get(f["id"], [])
            f["folio"] = codigo_envio(f["id"])
            f["piezas"] = sum(d["n"] for d in ds)
            f["pedidos"] = " · ".join(f"PED-{i:04d}" for i in sorted({d["idPedido"] for d in ds}))
            f["modelos"] = " / ".join(sorted({d["modelo"] for d in ds}))
            f["lotes"] = " · ".join(sorted({d["lote"] for d in ds}))
            f["realizado"] = f["estado"] in REALIZADO
    # Contadores por estado (respetando los demás filtros) y total de piezas de la consulta.
    cuentas = {r["estado"]: r["n"] for r in db.query(
        "SELECT ev.estado AS estado, COUNT(*) AS n FROM Envio ev WHERE 1 = 1" + where + " GROUP BY ev.estado", tuple(params))}
    pend = cuentas.get(config.ENVIO_PENDIENTE, 0)
    real = sum(cuentas.get(e, 0) for e in REALIZADO)
    piezas = db.scalar(
        "SELECT COUNT(*) FROM Pieza p JOIN Embarque em ON em.idCaja = p.idCajaAlmacen JOIN Envio ev ON ev.id = em.idEnvio "
        "WHERE 1 = 1" + where, tuple(params)) or 0
    return filas, info, {"todos": pend + real, "pendientes": pend, "realizados": real, "piezas": piezas}


def clientes():
    return db.query("SELECT idCliente, NombreCliente FROM Cliente ORDER BY NombreCliente")


def cajas_disponibles():
    """Cajas cerradas aún sin embarque, agrupadas por cliente."""
    filas = db.query(
        """SELECT cx.id, cx.fechaInicio, cx.fechaCierre, c.idCliente, c.NombreCliente AS cliente, m.Nombre AS modelo,
                  COUNT(*) AS piezas
           FROM cajasAlmacen cx JOIN Pieza p ON p.idCajaAlmacen = cx.id
           JOIN DetallePedido d ON d.idDetalle = p.idDetalle JOIN Modelo m ON m.id = d.idModelo
           JOIN Pedido pe ON pe.idPedido = d.idPedido JOIN Cliente c ON c.idCliente = pe.ClienteID
           WHERE cx.estatus = 'Cerrada' AND NOT EXISTS (SELECT 1 FROM Embarque em WHERE em.idCaja = cx.id)
           GROUP BY cx.id, cx.fechaInicio, cx.fechaCierre, c.idCliente, c.NombreCliente, m.Nombre
           ORDER BY cx.id""")
    for f in filas:
        f["codigo"] = codigo_caja(f)
    return filas


def crear_envio(datos, usuario):
    ids = datos.get("cajas")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
        raise ErrorNegocio("Selecciona al menos una caja.")
    ids = sorted(set(ids))
    disp = {c["id"]: c for c in cajas_disponibles()}
    faltan = [i for i in ids if i not in disp]
    if faltan:
        raise ErrorNegocio("Hay cajas que no están cerradas o ya tienen embarque (ID: " + ", ".join(map(str, faltan)) + ").", 409)
    clientes_ = {disp[i]["idCliente"] for i in ids}
    if len(clientes_) != 1:
        raise ErrorNegocio("Un envío solo puede llevar cajas de un mismo cliente.", 409)
    ahora = datetime.now()
    with db.transaction():
        id_envio = db.insert("Envio", "id", {
            "idCliente": clientes_.pop(), "estado": config.ENVIO_PENDIENTE, "fechaEnvio": ahora,
            "fechaEntrega": None, "guia": ""})
        for i in ids:
            db.insert("Embarque", "id", {"idEnvio": id_envio, "idCaja": i, "autorizado": 1})
            db.insert("DisposicionCaja", "id", {
                "idCaja": i, "origen": "Almacén", "destino": "Embarque", "fechaMovimiento": ahora, "idUsuario": usuario["id"]})
        auditar("Envio", id_envio, "Registrar embarque", usuario["id"], f"{len(ids)} caja(s)",
                anterior="", nuevo=config.ENVIO_PENDIENTE, categoria="Embarque")
    return {"idEnvio": id_envio, "folio": codigo_envio(id_envio), "cajas": len(ids)}


def cambiar_estado(id_envio, datos, usuario):
    ev = db.query_one("SELECT id, estado FROM Envio WHERE id = ?", (id_envio,))
    if not ev:
        raise ErrorNegocio("No existe ese envío.", 404)
    nuevo = datos.get("estado")
    permitido = {config.ENVIO_PENDIENTE: config.ENVIO_ENVIADO, config.ENVIO_ENVIADO: config.ENVIO_ENTREGADO}
    if permitido.get(ev["estado"]) != nuevo:
        raise ErrorNegocio(f"Un envío '{ev['estado']}' no puede pasar a '{nuevo}'.", 409)
    guia = str(datos.get("guia") or "").strip()[:255]
    if nuevo == config.ENVIO_ENVIADO and not guia:
        raise ErrorNegocio("Escribe el número de guía para registrar la salida.")
    ahora = datetime.now()
    with db.transaction():
        if nuevo == config.ENVIO_ENVIADO:
            db.execute("UPDATE Envio SET estado = ?, guia = ?, fechaEntrega = ? WHERE id = ?", (nuevo, guia, ahora, id_envio))
            for fila in db.query("SELECT idCaja FROM Embarque WHERE idEnvio = ?", (id_envio,)):
                db.execute("UPDATE cajasAlmacen SET estatus = ? WHERE id = ?", ("Enviada", fila["idCaja"]))
                db.insert("DisposicionCaja", "id", {
                    "idCaja": fila["idCaja"], "origen": "Embarque", "destino": "Cliente", "fechaMovimiento": ahora,
                    "idUsuario": usuario["id"]})
                for p in db.query(
                        "SELECT p.idPieza, p.numSerie, e.Estado AS estado FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado "
                        "WHERE p.idCajaAlmacen = ?", (fila["idCaja"],)):
                    mover_pieza(p, config.EST_EMBARCADA, usuario["id"], f"Envío {codigo_envio(id_envio)} · guía {guia}")
        else:
            db.execute("UPDATE Envio SET estado = ?, fechaEntrega = ? WHERE id = ?", (nuevo, ahora, id_envio))
        auditar("Envio", id_envio, "Cambio de estado de envío", usuario["id"], guia or nuevo,
                anterior=ev["estado"], nuevo=nuevo, categoria="Embarque")
    return {"idEnvio": id_envio, "folio": codigo_envio(id_envio), "estado": nuevo}


def detalle(id_envio):
    ev = db.query_one(
        "SELECT ev.id, ev.estado, ev.fechaEnvio, ev.fechaEntrega, ev.guia, c.NombreCliente AS cliente "
        "FROM Envio ev JOIN Cliente c ON c.idCliente = ev.idCliente WHERE ev.id = ?", (id_envio,))
    if not ev:
        raise ErrorNegocio("No existe ese envío.", 404)
    cajas = []
    for em in db.query("SELECT idCaja FROM Embarque WHERE idEnvio = ? ORDER BY idCaja", (id_envio,)):
        c = db.query_one("SELECT id, fechaInicio FROM cajasAlmacen WHERE id = ?", (em["idCaja"],))
        series = [r["numSerie"] for r in db.query(
            "SELECT numSerie FROM Pieza WHERE idCajaAlmacen = ? ORDER BY idPieza", (em["idCaja"],))]
        cajas.append({"codigo": codigo_caja(c), "series": series})
    return {"folio": codigo_envio(ev["id"]), "cliente": ev["cliente"], "estado": ev["estado"], "guia": ev["guia"] or "—",
            "fecha_envio": ev["fechaEnvio"].strftime("%d/%m/%Y %H:%M"), "cajas": cajas}
