"""Embarque: consulta de envíos, alta de un envío con cajas cerradas y cambio de estado.

Flujo del documento: elegir cliente -> ver sus pedidos pendientes -> leer el código de cada caja -> cada lectura se
valida (caja cerrada, sin embarque previo, del cliente correcto y ninguna unidad bloqueada por Calidad) -> cerrar el
embarque. Una caja bloqueada por Calidad deja una alerta para el supervisor en la bitácora (área Embarque).
El servidor repite las validaciones al crear el envío, así que `Embarque.autorizado` solo vale 1 si pasaron todas.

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
from services.comun import (
    auditar, codigo_caja, codigo_envio, mover_pieza, paginar, pagina_valida, parse_codigo_caja, parse_fecha,
)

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


# --------------------------------------------------------------------------- flujo guiado
def cajas_cliente(id_cliente):
    """Cajas cerradas sin embarque que contienen piezas de pedidos del cliente."""
    return [c for c in cajas_disponibles() if c["idCliente"] == id_cliente]


def clientes_con_cajas():
    """Todos los clientes con cuántas cajas listas tienen (para el selector del paso 1)."""
    listas = {}
    for c in cajas_disponibles():
        listas[c["idCliente"]] = listas.get(c["idCliente"], 0) + 1
    return [{**c, "listas": listas.get(c["idCliente"], 0)} for c in clientes()]


def pedidos_pendientes(id_cliente):
    """Pedidos del cliente que aún no se embarcan completos, con lo que ya está listo para salir."""
    ped = db.query(
        "SELECT pe.idPedido AS idPedido, pe.Estado AS estado, pe.FechaCompromiso AS compromiso, "
        "(SELECT COALESCE(SUM(d.CantidadSolicitada), 0) FROM DetallePedido d WHERE d.idPedido = pe.idPedido) AS solicitado "
        "FROM Pedido pe WHERE pe.ClienteID = ? AND pe.Estado <> 'Cancelado' ORDER BY pe.idPedido", (id_cliente,))
    if not ped:
        return []
    ids = tuple(p["idPedido"] for p in ped)
    marcas = ",".join("?" for _ in ids)
    embarcadas = {r["idPedido"]: int(r["n"]) for r in db.query(
        f"SELECT d.idPedido AS idPedido, COUNT(*) AS n FROM Pieza p JOIN DetallePedido d ON d.idDetalle = p.idDetalle "
        f"JOIN EstadoPieza e ON e.idEstado = p.idEstado WHERE e.Estado = ? AND d.idPedido IN ({marcas}) GROUP BY d.idPedido",
        (config.EST_EMBARCADA, *ids))}
    listas = {r["idPedido"]: r for r in db.query(
        f"SELECT d.idPedido AS idPedido, COUNT(DISTINCT cx.id) AS cajas, COUNT(*) AS piezas FROM cajasAlmacen cx "
        f"JOIN Pieza p ON p.idCajaAlmacen = cx.id JOIN DetallePedido d ON d.idDetalle = p.idDetalle "
        f"WHERE cx.estatus = 'Cerrada' AND NOT EXISTS (SELECT 1 FROM Embarque em WHERE em.idCaja = cx.id) "
        f"AND d.idPedido IN ({marcas}) GROUP BY d.idPedido", ids)}
    out = []
    for p in ped:
        emb = embarcadas.get(p["idPedido"], 0)
        if emb >= int(p["solicitado"]) and p["solicitado"]:
            continue                                      # ya salió completo
        lis = listas.get(p["idPedido"])
        out.append({"idPedido": p["idPedido"], "folio": f"PED-{p['idPedido']:04d}", "estado": p["estado"],
                    "solicitado": int(p["solicitado"]), "embarcadas": emb,
                    "cajas_listas": int(lis["cajas"]) if lis else 0, "piezas_listas": int(lis["piezas"]) if lis else 0,
                    "compromiso": p["compromiso"].strftime("%d/%m/%Y") if hasattr(p["compromiso"], "strftime") else str(p["compromiso"])})
    return out


def _caja_por_codigo(codigo):
    id_caja = parse_codigo_caja(codigo)
    if id_caja is None:
        raise ErrorNegocio("El código de caja no es válido. Usa el formato CJ-AAAA-NNN.")
    caja = db.query_one("SELECT id, fechaInicio, estatus FROM cajasAlmacen WHERE id = ?", (id_caja,))
    if not caja:
        raise ErrorNegocio(f"No existe la caja '{str(codigo).strip().upper()}'.", 404)
    return caja


def validar_caja(id_cliente, caja, usuario):
    """Aplica las reglas de embarque a una caja. Devuelve sus datos o lanza ErrorNegocio (409)."""
    codigo = codigo_caja(caja)
    if caja["estatus"] != "Cerrada":
        raise ErrorNegocio(f"La caja {codigo} está '{caja['estatus']}': solo se embarcan cajas cerradas.", 409)
    if db.scalar("SELECT COUNT(*) FROM Embarque WHERE idCaja = ?", (caja["id"],)):
        raise ErrorNegocio(f"La caja {codigo} ya tiene un embarque.", 409)
    piezas = db.query(
        "SELECT p.numSerie AS serie, e.Estado AS estado, c.idCliente AS idCliente, c.NombreCliente AS cliente, "
        "pe.idPedido AS idPedido, m.Nombre AS modelo, "
        "(SELECT COUNT(*) FROM HallazgoCalidad h JOIN InspeccionCalidad i ON i.id = h.idInspeccion "
        " WHERE i.idPieza = p.idPieza AND h.estatus <> 'Cerrado') AS abiertos "
        "FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado JOIN DetallePedido d ON d.idDetalle = p.idDetalle "
        "JOIN Pedido pe ON pe.idPedido = d.idPedido JOIN Cliente c ON c.idCliente = pe.ClienteID "
        "JOIN Modelo m ON m.id = d.idModelo WHERE p.idCajaAlmacen = ? ORDER BY p.idPieza", (caja["id"],))
    if not piezas:
        raise ErrorNegocio(f"La caja {codigo} no tiene unidades.", 409)
    ajenas = {p["cliente"] for p in piezas if p["idCliente"] != id_cliente}
    if ajenas:
        raise ErrorNegocio(f"La caja {codigo} pertenece a otro cliente ({', '.join(sorted(ajenas))}).", 409)
    bloqueadas = [p["serie"] for p in piezas if p["estado"] != config.EST_EMPACADA or p["abiertos"]]
    if bloqueadas:
        detalle = ", ".join(bloqueadas[:5]) + ("…" if len(bloqueadas) > 5 else "")
        auditar("cajasAlmacen", caja["id"], "Alerta de embarque bloqueado", usuario["id"],
                f"Unidades bloqueadas por Calidad: {detalle}", anterior="Cerrada", nuevo="Bloqueada", categoria="Embarque")
        raise ErrorNegocio(
            f"BLOQUEADA: la caja {codigo} tiene unidades bloqueadas por Calidad ({detalle}). "
            "Se alertó al supervisor en la bitácora de Embarque.", 409)
    return {"id": caja["id"], "codigo": codigo, "piezas": len(piezas), "modelo": piezas[0]["modelo"],
            "pedidos": [f"PED-{i:04d}" for i in sorted({p["idPedido"] for p in piezas})]}


def validar_lectura(datos, usuario):
    """Lectura de una caja en la pantalla de embarque (la validación del paso 3)."""
    id_cliente = _a_id(datos.get("cliente"), "cliente")
    if not db.scalar("SELECT COUNT(*) FROM Cliente WHERE idCliente = ?", (id_cliente,)):
        raise ErrorNegocio("El cliente no existe.", 404)
    return validar_caja(id_cliente, _caja_por_codigo(datos.get("codigo")), usuario)


def _a_id(v, nombre):
    if isinstance(v, bool) or not str(v).isdigit():
        raise ErrorNegocio(f"Selecciona un {nombre}.")
    return int(v)


def crear_envio(datos, usuario):
    ids = datos.get("cajas")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise ErrorNegocio("Lee al menos una caja.")
    id_cliente = _a_id(datos.get("cliente"), "cliente")
    ids = sorted(set(ids))
    for i in ids:                                         # se repiten las validaciones: no se confía en la pantalla
        caja = db.query_one("SELECT id, fechaInicio, estatus FROM cajasAlmacen WHERE id = ?", (i,))
        if not caja:
            raise ErrorNegocio(f"No existe la caja con ID {i}.", 404)
        validar_caja(id_cliente, caja, usuario)
    ahora = datetime.now()
    with db.transaction():
        id_envio = db.insert("Envio", "id", {
            "idCliente": id_cliente, "estado": config.ENVIO_PENDIENTE, "fechaEnvio": ahora,
            "fechaEntrega": None, "guia": ""})
        for i in ids:
            db.insert("Embarque", "id", {"idEnvio": id_envio, "idCaja": i, "autorizado": 1})
            db.insert("DisposicionCaja", "id", {
                "idCaja": i, "origen": "Almacén", "destino": "Embarque", "fechaMovimiento": ahora, "idUsuario": usuario["id"]})
        auditar("Envio", id_envio, "Registrar embarque", usuario["id"], f"{len(ids)} caja(s) validadas",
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
