"""Pruebas funcionales: cola de unidades por probar, registro del resultado y etiqueta.

Flujo de estados:  Ensamblada / En retrabajo (reingreso) --prueba conforme--> Pruebas Funcionales
                                                          --prueba fallida--> En retrabajo (por defecto) o Scrap
Una prueba fallida guarda un DetalleDefecto por cada control no conforme, con el destino y las observaciones.
Mandar una unidad a Scrap exige observaciones y la autorización de un supervisor.
"""
from datetime import date, datetime

import config
import db
from services import ErrorNegocio
from services.comun import (
    auditar, autorizar, mover_pieza, paginar, pagina_valida, pieza_o_error, porcentaje, turnos, ventana_turno,
)

CONTROLES = (("encendido", "Encendido"), ("audio", "Audio"), ("carga", "Carga"), ("bluetooth", "Bluetooth"))
PENDIENTES = (config.EST_ENSAMBLADA, config.EST_RETRABAJO)
DESTINOS_FALLA = (config.EST_RETRABAJO, config.EST_SCRAP)


ESTADOS_FILTRO = ("Pendiente", "Retrabajo", "Revisado", "Todos")   # el valor vacío = por probar (pendiente + retrabajo)
_REVISADA = ("p.idPieza IN (SELECT idPieza FROM PruebaFuncional) AND e.Estado NOT IN (?, ?)", (config.EST_ENSAMBLADA, config.EST_RETRABAJO))
# Prioridad de prueba: primero las unidades en retrabajo, luego las nuevas y al final las ya revisadas.
_ORDEN_PRIORIDAD = (f"CASE WHEN e.Estado = '{config.EST_RETRABAJO}' THEN 0 WHEN e.Estado = '{config.EST_ENSAMBLADA}' THEN 1 ELSE 2 END, "
                    "p.idPieza")


def _sql_pendientes(filtros):
    sql = """
        SELECT p.idPieza, p.numSerie, e.Estado AS estado, m.Nombre AS modelo, d.Color AS color, o.lote AS lote,
               l.NombreLinea AS linea, pr.idTurno AS idTurno, pr.idLinea AS idLinea
        FROM Pieza p
        JOIN EstadoPieza e ON e.idEstado = p.idEstado
        JOIN OrdenProduccion o ON o.idOrden = p.idOrden
        JOIN DetallePedido d ON d.idDetalle = p.idDetalle
        JOIN Modelo m ON m.id = d.idModelo
        JOIN Ensamble en ON en.idPieza = p.idPieza
        JOIN Produccion pr ON pr.idProduccion = en.idProduccion
        JOIN Linea l ON l.idLinea = pr.idLinea
        WHERE 1 = 1
    """
    params = []
    estado = (filtros.get("estado") or "").strip()
    if estado == "Pendiente":
        sql += " AND e.Estado = ?"
        params.append(config.EST_ENSAMBLADA)
    elif estado == "Retrabajo":
        sql += " AND e.Estado = ?"
        params.append(config.EST_RETRABAJO)
    elif estado == "Revisado":
        sql += " AND " + _REVISADA[0]
        params += list(_REVISADA[1])
    elif estado == "Todos":
        sql += f" AND (e.Estado IN (?, ?) OR ({_REVISADA[0]}))"
        params += [config.EST_ENSAMBLADA, config.EST_RETRABAJO, *_REVISADA[1]]
    else:
        sql += " AND e.Estado IN (?, ?)"
        params += list(PENDIENTES)
    if filtros.get("serie"):
        sql += " AND p.numSerie LIKE ?"
        params.append(f"%{filtros['serie'].strip().upper()}%")
    if filtros.get("lote"):
        sql += " AND o.lote = ?"
        params.append(filtros["lote"].strip())
    if filtros.get("linea"):
        sql += " AND pr.idLinea = ?"
        params.append(int(filtros["linea"]) if str(filtros["linea"]).isdigit() else -1)
    if filtros.get("turno"):
        sql += " AND pr.idTurno = ?"
        params.append(int(filtros["turno"]) if str(filtros["turno"]).isdigit() else -1)
    return sql, params


def pendientes(filtros, page=None):
    """Unidades del listado (paginadas de 6 en 6). Las de retrabajo salen primero (prioridad de testing)."""
    sql, params = _sql_pendientes(filtros)
    filas, info = paginar(sql, params, pagina_valida(page), _ORDEN_PRIORIDAD, por_pagina=6)
    corto = {t["idTurno"]: t["corto"] for t in turnos()}
    retrab = [f["idPieza"] for f in filas if f["estado"] == config.EST_RETRABAJO]
    fallos = {}
    if retrab:
        marcas = ",".join("?" for _ in retrab)
        for r in db.query(
            f"SELECT t.idPieza, t.idPrueba, d.fallo FROM DetalleDefecto d JOIN PruebaFuncional t ON t.idPrueba = d.idPrueba "
            f"WHERE t.idPieza IN ({marcas}) ORDER BY t.idPrueba", tuple(retrab)):
            fallos.setdefault(r["idPieza"], {}).setdefault(r["idPrueba"], []).append(r["fallo"])
    for f in filas:
        f["turno"] = corto.get(f["idTurno"], "")
        f["reingreso"] = f["estado"] == config.EST_RETRABAJO
        f["revisada"] = f["estado"] not in PENDIENTES
        ultima = fallos.get(f["idPieza"])
        f["fallos"] = ", ".join(ultima[max(ultima)]) if ultima else ""
        f["origen"] = ("Prueba funcional" if f["fallos"] else "Calidad Final") if f["reingreso"] else ""
    return filas, info


def lotes():
    """Lotes con unidades ensambladas, con cuántas esperan prueba (los que tienen trabajo salen primero)."""
    filas = db.query(
        "SELECT o.lote AS lote, COUNT(*) AS total, "
        "SUM(CASE WHEN e.Estado = ? THEN 1 ELSE 0 END) AS pendientes, SUM(CASE WHEN e.Estado = ? THEN 1 ELSE 0 END) AS retrabajo "
        "FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado JOIN OrdenProduccion o ON o.idOrden = p.idOrden "
        "GROUP BY o.lote", (config.EST_ENSAMBLADA, config.EST_RETRABAJO))
    for f in filas:
        f["pendientes"], f["retrabajo"] = int(f["pendientes"] or 0), int(f["retrabajo"] or 0)
    return sorted(filas, key=lambda f: (-(f["retrabajo"] + f["pendientes"] > 0), -f["retrabajo"], f["lote"]))


def ordenes_retrabajo():
    """Órdenes de retrabajo: unidades en retrabajo agrupadas por lote (prioridad de testing)."""
    return db.query(
        "SELECT o.lote AS lote, m.Nombre AS modelo, d.Color AS color, COUNT(*) AS n "
        "FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado JOIN OrdenProduccion o ON o.idOrden = p.idOrden "
        "JOIN DetallePedido d ON d.idDetalle = p.idDetalle JOIN Modelo m ON m.id = d.idModelo "
        "WHERE e.Estado = ? GROUP BY o.lote, m.Nombre, d.Color ORDER BY o.lote", (config.EST_RETRABAJO,))


def contadores():
    """Pendientes totales y resultados del turno actual."""
    pend = db.scalar(
        "SELECT COUNT(*) FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado WHERE e.Estado = ?",
        (config.EST_ENSAMBLADA,),
    ) or 0
    retrab = db.scalar(
        "SELECT COUNT(*) FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado WHERE e.Estado = ?",
        (config.EST_RETRABAJO,),
    ) or 0
    _t, ini, fin = ventana_turno(date.today())
    res = {r["resultado"]: r["n"] for r in db.query(
        "SELECT resultado, COUNT(*) AS n FROM PruebaFuncional WHERE FechaPrueba >= ? AND FechaPrueba < ? GROUP BY resultado",
        (ini, fin),
    )}
    ok, mal = res.get("Aprobada", 0), res.get("Fallida", 0)
    return {"pendientes": pend, "retrabajo": retrab, "aprobadas": ok, "rechazadas": mal,
            "pct_rechazo": round(porcentaje(mal, ok + mal))}


def unidad_a_probar(serie):
    """Pieza lista para registrar su prueba; None si no se pidió ninguna."""
    if not serie:
        return None
    p = pieza_o_error(serie)
    ens = db.query_one(
        "SELECT pr.idTurno AS idTurno, l.NombreLinea AS linea FROM Ensamble en "
        "JOIN Produccion pr ON pr.idProduccion = en.idProduccion JOIN Linea l ON l.idLinea = pr.idLinea "
        "WHERE en.idPieza = ?", (p["idPieza"],))
    corto = {t["idTurno"]: t["corto"] for t in turnos()}
    p["linea_turno"] = f"{ens['linea']}–{corto.get(ens['idTurno'], '')}" if ens else p["linea"]
    p["puede_probarse"] = p["estado"] in PENDIENTES
    return p


def registrar(datos, usuario):
    """Guarda la prueba funcional de una unidad y mueve su estado."""
    p = pieza_o_error(datos.get("serie"))
    if p["estado"] not in PENDIENTES:
        raise ErrorNegocio(f"La unidad {p['numSerie']} está en '{p['estado']}' y no tiene prueba funcional pendiente.", 409)
    marcas = {}
    for campo, _n in CONTROLES:
        valor = datos.get(campo)
        if not isinstance(valor, bool):
            raise ErrorNegocio(f"Falta el resultado del control '{campo}'.")
        marcas[campo] = valor
    aprobada = all(marcas.values())
    observaciones = str(datos.get("observaciones") or "").strip()[:200]
    autorizo = None
    if aprobada:
        nuevo = config.EST_PRUEBAS
    else:
        nuevo = datos.get("destino") or config.EST_RETRABAJO
        if nuevo not in DESTINOS_FALLA:
            raise ErrorNegocio("El destino de una prueba fallida debe ser " + " o ".join(DESTINOS_FALLA) + ".")
        if nuevo == config.EST_SCRAP:
            if not observaciones:
                raise ErrorNegocio("Escribe las observaciones: explican por qué la unidad se manda a Scrap.")
            autorizo = autorizar(usuario, datos.get("clave"), "Mandar una unidad a Scrap")
    ahora = datetime.now()

    with db.transaction():
        id_prueba = db.insert("PruebaFuncional", "idPrueba", {
            "idPieza": p["idPieza"], "idUsuario": usuario["id"],
            **{c: 1 if marcas[c] else 0 for c, _n in CONTROLES},
            "resultado": "Aprobada" if aprobada else "Fallida", "FechaPrueba": ahora,
        })
        for campo, nombre in CONTROLES:
            if not marcas[campo]:
                db.insert("DetalleDefecto", "id", {
                    "idPrueba": id_prueba, "fallo": nombre,
                    "descripcion": observaciones or "Control no conforme en la prueba funcional",
                    "retrabajo": 1 if nuevo == config.EST_RETRABAJO else 0, "destino": nuevo, "fechaRegistro": ahora,
                })
        anterior = p["estado"]
        coment = "Prueba funcional " + ("conforme" if aprobada else "fallida") + (f" · {observaciones}" if observaciones else "")
        mover_pieza(p, nuevo, usuario["id"], coment[:255])
        auditar("Pieza", p["idPieza"], "Prueba funcional", usuario["id"],
                f"Resultado: {'Aprobada' if aprobada else 'Fallida'} ({sum(marcas.values())}/4)"
                + (f" · {observaciones}" if observaciones else ""),
                anterior=anterior, nuevo=nuevo, categoria="Pruebas")
        if autorizo:
            auditar("Pieza", p["idPieza"], "Autorizar Scrap", autorizo["id"], f"Solicitado por {usuario['nombre']}",
                    anterior=anterior, nuevo=nuevo, categoria="Pruebas")
    return {"idPrueba": id_prueba, "serie": p["numSerie"], "resultado": "Aprobada" if aprobada else "Fallida",
            "estado": nuevo, "conformes": sum(marcas.values()), "autorizo": autorizo["nombre"] if autorizo else None}


def datos_etiqueta(serie):
    """Datos de la vista previa de etiqueta (última prueba de la unidad)."""
    p = pieza_o_error(serie)
    pr = db.query_one(
        "SELECT FechaPrueba, resultado FROM PruebaFuncional WHERE idPieza = ? "
        "ORDER BY FechaPrueba DESC, idPrueba DESC", (p["idPieza"],))
    corto = {t["idTurno"]: t["corto"] for t in turnos()}
    p["turno"] = corto.get(p["idTurnoOrden"], "")
    p["fecha_prueba"] = pr["FechaPrueba"] if pr else None
    p["resultado"] = pr["resultado"] if pr else None
    return p
