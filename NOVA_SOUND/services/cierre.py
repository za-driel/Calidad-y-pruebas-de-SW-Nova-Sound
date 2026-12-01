"""Cierre de turno: resumen automático, bloqueo de edición y correcciones con autorización.

Reglas
  * Hay UN cierre por turno y día (ReporteTurno.fechaTurno + idTurno). Solo se puede cerrar un turno que ya terminó.
  * El resumen se calcula solo: producción real (ProduccionTurno) contra el objetivo (config.OBJETIVO_TURNO_LINEA por
    línea con producción) y el estado actual de las piezas ensambladas en ese turno.
  * Un cierre guardado NO se edita. Para cambiarlo, un líder (Inspector/Gerente) crea una solicitud de corrección
    (campo, valor nuevo y motivo) y un supervisor DISTINTO la autoriza o la rechaza. Todo queda en
    SolicitudCorreccion, auditoriaCierre y Auditoria (quién, cuándo, qué y por qué).
  * El reporte se consulta en pantalla y se exporta a PDF.
"""
from datetime import date, datetime, timedelta

import config
import db
from services import ErrorNegocio
from services.comun import auditar, paginar, pagina_valida, parse_fecha, pdf_bytes, porcentaje, turnos

# Campos que una corrección puede cambiar: clave -> (columna, etiqueta, numérico)
CAMPOS = {
    "produccion": ("ProduccionTotal", "Producción real", True),
    "aprobadas": ("aprobadas", "Aprobadas", True),
    "retenidas": ("retenidas", "En retención", True),
    "retrabajo": ("retrabajo", "En retrabajo", True),
    "scrap": ("scrap", "Scrap", True),
    "empacadas": ("empacadas", "Empacadas", True),
    "observaciones": ("observaciones", "Observaciones", False),
}
_APROBADAS = (config.EST_APROBADA, config.EST_EMPACADA, config.EST_EMBARCADA)
_COLS_REPORTE = ("ProduccionTotal", "produccionObjetivo", "variacion", "aprobadas", "retenidas", "scrap", "retrabajo", "empacadas")


def codigo_cierre(fecha, corto):
    return f"CT-{fecha:%y%m%d}-{corto}"


def _turno(id_turno):
    t = next((x for x in turnos() if str(x["idTurno"]) == str(id_turno)), None)
    if not t:
        raise ErrorNegocio("Selecciona un turno válido.")
    return t


def _fecha(texto):
    f = parse_fecha(texto, "fecha")
    if not f:
        raise ErrorNegocio("Indica la fecha del turno.")
    return f


def _termino(fecha, turno, ahora):
    return datetime.combine(fecha, turno["HorarioFin"]) <= ahora


# =========================================================================== resumen automático
def resumen(fecha, id_turno):
    """Cifras del turno calculadas desde ProduccionTurno y las piezas ensambladas en él."""
    t = _turno(id_turno)
    pt = db.query_one(
        "SELECT COALESCE(SUM(produccionReal), 0) AS real_total, COUNT(DISTINCT idLinea) AS lineas, MIN(id) AS primero "
        "FROM ProduccionTurno WHERE fecha = ? AND idTurno = ?", (fecha, t["idTurno"]))
    real, lineas = int(pt["real_total"]), int(pt["lineas"])
    ini = datetime.combine(fecha, datetime.min.time())
    por_estado = {r["estado"]: int(r["n"]) for r in db.query(
        "SELECT e.Estado AS estado, COUNT(*) AS n FROM Ensamble en JOIN Produccion pr ON pr.idProduccion = en.idProduccion "
        "JOIN Pieza p ON p.idPieza = en.idPieza JOIN EstadoPieza e ON e.idEstado = p.idEstado "
        "WHERE pr.idTurno = ? AND en.FechaEnsamble >= ? AND en.FechaEnsamble < ? GROUP BY e.Estado",
        (t["idTurno"], ini, ini + timedelta(days=1)))}
    objetivo = lineas * config.OBJETIVO_TURNO_LINEA
    r = {
        "fecha": fecha, "turno": t, "codigo": codigo_cierre(fecha, t["corto"]), "lineas": lineas, "primerPT": pt["primero"],
        "ProduccionTotal": real, "produccionObjetivo": objetivo, "variacion": real - objetivo,
        "aprobadas": sum(por_estado.get(e, 0) for e in _APROBADAS),
        "retenidas": por_estado.get(config.EST_RETENCION, 0), "retrabajo": por_estado.get(config.EST_RETRABAJO, 0),
        "scrap": por_estado.get(config.EST_SCRAP, 0),
        "empacadas": por_estado.get(config.EST_EMPACADA, 0) + por_estado.get(config.EST_EMBARCADA, 0),
        "en_proceso": por_estado.get(config.EST_ENSAMBLADA, 0) + por_estado.get(config.EST_PRUEBAS, 0),
    }
    r["cumplimiento"] = porcentaje(real, objetivo)
    return r


def _cierre_de(fecha, id_turno):
    return db.query_one("SELECT id FROM ReporteTurno WHERE fechaTurno = ? AND idTurno = ?", (fecha, int(id_turno)))


def pendientes_de_cierre(ahora=None):
    """Turnos con producción y sin cierre. `terminado` indica si ya se puede cerrar."""
    ahora = ahora or datetime.now()
    filas = db.query(
        "SELECT DISTINCT pt.fecha AS fecha, pt.idTurno AS idTurno FROM ProduccionTurno pt WHERE NOT EXISTS "
        "(SELECT 1 FROM ReporteTurno r WHERE r.fechaTurno = pt.fecha AND r.idTurno = pt.idTurno) "
        "ORDER BY pt.fecha DESC, pt.idTurno DESC")
    por_id = {t["idTurno"]: t for t in turnos()}
    out = []
    for f in filas:
        t = por_id[f["idTurno"]]
        fecha = f["fecha"] if isinstance(f["fecha"], date) else date.fromisoformat(str(f["fecha"])[:10])
        r = resumen(fecha, t["idTurno"])
        out.append({"fecha": fecha, "idTurno": t["idTurno"], "turno": t["corto"], "codigo": r["codigo"],
                    "real": r["ProduccionTotal"], "objetivo": r["produccionObjetivo"], "terminado": _termino(fecha, t, ahora)})
    return out


# =========================================================================== cierre
def cerrar(datos, usuario, ahora=None):
    """Guarda el cierre del turno (resumen automático + observaciones del líder)."""
    if usuario["rol"] not in config.ROLES_LIDER:
        raise ErrorNegocio("Solo un líder (Inspector) o un Gerente puede cerrar el turno.", 403)
    ahora = ahora or datetime.now()
    fecha, t = _fecha(datos.get("fecha")), _turno(datos.get("idTurno"))
    if not _termino(fecha, t, ahora):
        raise ErrorNegocio(f"El turno {t['corto']} termina a las {t['HorarioFin']:%H:%M}; podrás cerrarlo al finalizar.", 409)
    if _cierre_de(fecha, t["idTurno"]):
        raise ErrorNegocio("Ese turno ya está cerrado.", 409)
    r = resumen(fecha, t["idTurno"])
    if not r["ProduccionTotal"]:
        raise ErrorNegocio("No hay producción registrada en ese turno: no hay nada que cerrar.", 409)
    obs = str(datos.get("observaciones") or "").strip()[:500]
    with db.transaction():
        id_rep = db.insert("ReporteTurno", "id", {
            "idProduccionTurno": r["primerPT"], "ProduccionTotal": r["ProduccionTotal"],
            "produccionObjetivo": r["produccionObjetivo"], "variacion": r["variacion"], "aprobadas": r["aprobadas"],
            "retenidas": r["retenidas"], "scrap": r["scrap"], "retrabajo": r["retrabajo"], "empacadas": r["empacadas"],
            "observaciones": obs, "archivoGenerado": f"{r['codigo']}.pdf", "fechaGeneracion": ahora,
            "idUsuario": usuario["id"], "idTurno": t["idTurno"], "fechaTurno": fecha})
        auditar("ReporteTurno", id_rep, "Cierre de turno", usuario["id"],
                f"{r['codigo']}: real {r['ProduccionTotal']} / objetivo {r['produccionObjetivo']}",
                anterior="Abierto", nuevo="Cerrado", categoria="Cierre")
    return {"idReporte": id_rep, "codigo": r["codigo"]}


# =========================================================================== consulta
_SQL_REPORTE = """
    SELECT r.id, r.idTurno, r.fechaTurno, r.ProduccionTotal, r.produccionObjetivo, r.variacion, r.aprobadas, r.retenidas,
           r.scrap, r.retrabajo, r.empacadas, r.observaciones, r.archivoGenerado, r.fechaGeneracion,
           COALESCE(u.Nombre, u.Usuario) AS cerro,
           (SELECT COUNT(*) FROM SolicitudCorreccion s WHERE s.idReporte = r.id AND s.estado = 'Pendiente') AS pendientes
    FROM ReporteTurno r JOIN Usuario u ON u.id = r.idUsuario
"""


def _decorar(r):
    t = _turno(r["idTurno"])
    fecha = r["fechaTurno"] if isinstance(r["fechaTurno"], date) else date.fromisoformat(str(r["fechaTurno"])[:10])
    r["fecha"], r["turno"] = fecha, t
    r["codigo"] = codigo_cierre(fecha, t["corto"])
    r["cumplimiento"] = porcentaje(r["ProduccionTotal"], r["produccionObjetivo"])
    r["pendientes"] = int(r["pendientes"] or 0)
    return r


def listar(filtros, page):
    sql = _SQL_REPORTE + " WHERE r.fechaTurno IS NOT NULL"
    params = []
    desde, hasta = parse_fecha(filtros.get("desde"), "fecha inicial"), parse_fecha(filtros.get("hasta"), "fecha final")
    if desde:
        sql += " AND r.fechaTurno >= ?"
        params.append(desde)
    if hasta:
        sql += " AND r.fechaTurno <= ?"
        params.append(hasta)
    if str(filtros.get("turno", "")).isdigit():
        sql += " AND r.idTurno = ?"
        params.append(int(filtros["turno"]))
    filas, info = paginar(sql, params, pagina_valida(page), "r.fechaTurno DESC, r.idTurno DESC", por_pagina=config.POR_PAGINA_TABLAS)
    return [_decorar(f) for f in filas], info


def reporte(id_reporte):
    r = db.query_one(_SQL_REPORTE + " WHERE r.id = ?", (id_reporte,))
    if not r or r["fechaTurno"] is None:
        raise ErrorNegocio("No existe ese cierre de turno.", 404)
    r = _decorar(r)
    r["solicitudes"] = solicitudes(id_reporte)
    r["correcciones"] = [s for s in r["solicitudes"] if s["estado"] == "Aprobada"]
    return r


def solicitudes(id_reporte):
    filas = db.query(
        "SELECT s.id, s.campo, s.valorAnterior, s.valorNuevo, s.motivo, s.estado, s.fechaSolicitud, s.fechaResolucion, "
        "s.comentarioResolucion, s.idSolicitante, COALESCE(u.Nombre, u.Usuario) AS solicito, "
        "COALESCE(v.Nombre, v.Usuario) AS resolvio FROM SolicitudCorreccion s JOIN Usuario u ON u.id = s.idSolicitante "
        "LEFT JOIN Usuario v ON v.id = s.idResuelve WHERE s.idReporte = ? ORDER BY s.id DESC", (id_reporte,))
    for f in filas:
        f["etiqueta"] = next((e for k, (c, e, _n) in CAMPOS.items() if k == f["campo"]), f["campo"])
    return filas


def solicitudes_pendientes():
    return int(db.scalar("SELECT COUNT(*) FROM SolicitudCorreccion WHERE estado = 'Pendiente'") or 0)


# =========================================================================== correcciones
def solicitar_correccion(id_reporte, datos, usuario, ahora=None):
    if usuario["rol"] not in config.ROLES_LIDER:
        raise ErrorNegocio("Solo un líder (Inspector) o un Gerente puede solicitar correcciones.", 403)
    r = reporte(id_reporte)
    campo = datos.get("campo")
    if campo not in CAMPOS:
        raise ErrorNegocio("Elige el dato que quieres corregir.")
    col, etiqueta, numerico = CAMPOS[campo]
    motivo = str(datos.get("motivo") or "").strip()
    if not motivo:
        raise ErrorNegocio("Escribe el motivo de la corrección.")
    valor = str(datos.get("valor") if datos.get("valor") is not None else "").strip()
    if numerico:
        if not valor.isdigit() or int(valor) > 1_000_000:
            raise ErrorNegocio(f"'{etiqueta}' debe ser un número entero de 0 en adelante.")
        valor = str(int(valor))
    else:
        valor = valor[:500]
    anterior = str(r[col] if r[col] is not None else "")
    if valor == anterior:
        raise ErrorNegocio("El valor nuevo es igual al actual.")
    if db.scalar("SELECT COUNT(*) FROM SolicitudCorreccion WHERE idReporte = ? AND campo = ? AND estado = 'Pendiente'",
                 (id_reporte, campo)):
        raise ErrorNegocio(f"Ya hay una solicitud pendiente para '{etiqueta}'.", 409)
    with db.transaction():
        id_sol = db.insert("SolicitudCorreccion", "id", {
            "idReporte": id_reporte, "idSolicitante": usuario["id"], "campo": campo, "valorAnterior": anterior[:255],
            "valorNuevo": valor[:255], "motivo": motivo[:1000], "estado": "Pendiente",
            "fechaSolicitud": ahora or datetime.now()})
        auditar("ReporteTurno", id_reporte, "Solicitar corrección", usuario["id"], f"{etiqueta}: {motivo}",
                anterior=anterior, nuevo=valor, categoria="Cierre")
    return {"idSolicitud": id_sol, "codigo": r["codigo"]}


def resolver(id_solicitud, datos, usuario, ahora=None):
    """Un supervisor autoriza o rechaza una solicitud. No puede resolver la que él mismo pidió."""
    if usuario["rol"] not in config.ROLES_SUPERVISOR:
        raise ErrorNegocio("Solo un supervisor (Gerente) puede autorizar o rechazar correcciones.", 403)
    s = db.query_one("SELECT * FROM SolicitudCorreccion WHERE id = ?", (id_solicitud,))
    if not s:
        raise ErrorNegocio("No existe esa solicitud.", 404)
    if s["estado"] != "Pendiente":
        raise ErrorNegocio(f"La solicitud ya fue {s['estado'].lower()}.", 409)
    if s["idSolicitante"] == usuario["id"]:
        raise ErrorNegocio("No puedes autorizar tu propia solicitud: debe hacerlo otro supervisor.", 403)
    aprobar = datos.get("aprobar") is True
    comentario = str(datos.get("comentario") or "").strip()[:500]
    if not aprobar and not comentario:
        raise ErrorNegocio("Escribe por qué se rechaza la solicitud.")
    ahora = ahora or datetime.now()
    col, etiqueta, numerico = CAMPOS[s["campo"]]
    with db.transaction():
        db.execute("UPDATE SolicitudCorreccion SET estado = ?, idResuelve = ?, fechaResolucion = ?, comentarioResolucion = ? "
                   "WHERE id = ?", ("Aprobada" if aprobar else "Rechazada", usuario["id"], ahora, comentario, id_solicitud))
        if aprobar:
            nuevo = int(s["valorNuevo"]) if numerico else s["valorNuevo"]
            db.execute(f"UPDATE ReporteTurno SET [{col}] = ? WHERE id = ?", (nuevo, s["idReporte"]))
            if s["campo"] == "produccion":
                db.execute("UPDATE ReporteTurno SET variacion = ProduccionTotal - produccionObjetivo WHERE id = ?", (s["idReporte"],))
            db.insert("auditoriaCierre", "id", {
                "idReporte": s["idReporte"], "idUsuario": usuario["id"], "accion": "Corrección",
                "descripcion": f"{etiqueta}: {s['valorAnterior']} → {s['valorNuevo']} (solicitó {_nombre(s['idSolicitante'])})",
                "motivo": s["motivo"], "fechaAuditoria": ahora})
        auditar("ReporteTurno", s["idReporte"], "Corrección autorizada" if aprobar else "Corrección rechazada", usuario["id"],
                f"{etiqueta}: {s['motivo']}"[:255], anterior=s["valorAnterior"], nuevo=s["valorNuevo"] if aprobar else s["valorAnterior"],
                categoria="Cierre")
    return {"idSolicitud": id_solicitud, "estado": "Aprobada" if aprobar else "Rechazada"}


def _nombre(id_usuario):
    return db.scalar("SELECT COALESCE(Nombre, Usuario) FROM Usuario WHERE id = ?", (id_usuario,)) or "—"


# =========================================================================== PDF
def documento(id_reporte):
    r = reporte(id_reporte)
    filas = [
        ("Turno", f"{r['turno']['etiqueta']} · {r['fecha']:%d/%m/%Y}"),
        ("Producción real", r["ProduccionTotal"]),
        ("Objetivo", r["produccionObjetivo"]),
        ("Variación (real - objetivo)", f"{r['variacion']:+d}"),
        ("Cumplimiento", f"{r['cumplimiento']:.1f}%"),
        ("Aprobadas", r["aprobadas"]), ("En retrabajo", r["retrabajo"]), ("En retención", r["retenidas"]),
        ("Scrap", r["scrap"]), ("Empacadas", r["empacadas"]),
        ("Observaciones", r["observaciones"] or "—"),
        ("Cerrado por", f"{r['cerro']} · {r['fechaGeneracion']:%d/%m/%Y %H:%M}"),
    ]
    for s in reversed(r["solicitudes"]):
        res = f"{s['estado']}" + (f" por {s['resolvio']} el {s['fechaResolucion']:%d/%m/%Y %H:%M}" if s["resolvio"] else "")
        filas.append((f"Corrección · {s['etiqueta']}",
                      f"{s['valorAnterior']} -> {s['valorNuevo']} · Solicitó {s['solicito']} ({s['fechaSolicitud']:%d/%m/%Y %H:%M}) · "
                      f"Motivo: {s['motivo']} · {res}"))
    return pdf_bytes(f"Cierre de turno {r['codigo']}", ["Concepto", "Valor"], filas,
                     "Reporte de cierre. Los datos solo cambian mediante correcciones autorizadas por un supervisor.")
