"""Utilidades compartidas por los servicios."""
import io
import re
from datetime import date, datetime, time

from werkzeug.security import check_password_hash

import config
import db
from services import ErrorNegocio


# --- Fechas / paginación -------------------------------------------------------
def parse_fecha(texto, campo="fecha"):
    """'2026-10-16' -> date. Vacío -> None."""
    if not texto:
        return None
    try:
        return datetime.strptime(texto, "%Y-%m-%d").date()
    except ValueError:
        raise ErrorNegocio(f"La {campo} no tiene un formato válido (AAAA-MM-DD).")


def pagina_valida(valor):
    try:
        return max(1, int(valor))
    except (TypeError, ValueError):
        return 1


def paginar(sql_base, params, page, order_by, por_pagina=None):
    """Ejecuta `sql_base` (un SELECT sin ORDER BY) paginado con OFFSET/FETCH.

    Devuelve (filas, info) donde info = {page, pages, total}.
    """
    por_pagina = por_pagina or config.POR_PAGINA
    total = db.scalar(f"SELECT COUNT(*) FROM ({sql_base}) AS t", params) or 0
    pages = max(1, -(-total // por_pagina))
    page = min(max(1, page), pages)
    filas = db.query(
        f"{sql_base} ORDER BY {order_by} OFFSET ? ROWS FETCH NEXT ? ROWS ONLY",
        tuple(params) + ((page - 1) * por_pagina, por_pagina),
    )
    return filas, {"page": page, "pages": pages, "total": total}


def ventana_paginas(page, pages, ancho=5):
    """Números de página a mostrar en el paginador (máx. `ancho`)."""
    ini = max(1, min(page - ancho // 2, pages - ancho + 1))
    return list(range(ini, min(pages, ini + ancho - 1) + 1))


# --- Catálogos / turno ---------------------------------------------------------
def turnos():
    filas = db.query("SELECT idTurno, HorarioInicio, HorarioFin FROM Turno ORDER BY HorarioInicio")
    for i, t in enumerate(filas, start=1):
        t["etiqueta"] = f"T{i} ({_hhmm(t['HorarioInicio'])}–{_hhmm(t['HorarioFin'])})"
        t["corto"] = f"T{i}"
    return filas


def _hhmm(t):
    return t.strftime("%H:%M") if isinstance(t, time) else str(t)[:5]


def lineas():
    return db.query("SELECT idLinea, NombreLinea FROM Linea ORDER BY NombreLinea")


def modelos():
    return db.query("SELECT id, Nombre FROM Modelo ORDER BY id")


def turno_actual(ahora=None):
    """Turno que corresponde a la hora actual (si ninguno aplica, el primero)."""
    ahora = (ahora or datetime.now()).time()
    ts = turnos()
    if not ts:
        raise ErrorNegocio("No hay turnos configurados. Ejecuta sql/02_seed.sql.", 500)
    for t in ts:
        if t["HorarioInicio"] <= ahora < t["HorarioFin"]:
            return t
    return ts[0]


def id_estado_pieza(nombre):
    idx = db.scalar("SELECT idEstado FROM EstadoPieza WHERE Estado = ?", (nombre,))
    if idx is None:
        raise ErrorNegocio(
            f"Falta el estado de pieza '{nombre}'. Ejecuta sql/02_seed.sql.", 500
        )
    return idx


# --- Códigos legibles ------------------------------------------------------------
def codigo_orden(fecha, id_orden):
    """OP-261016-03 (fecha de creación del pedido + id de la orden)."""
    return f"OP-{fecha:%y%m%d}-{id_orden:02d}"


_RE_OP = re.compile(r"^OP-\d{6}-(\d+)$", re.IGNORECASE)


def parse_codigo_orden(texto):
    """'OP-261016-03' -> 3. Un número solo también se acepta. Otro texto -> None."""
    texto = (texto or "").strip()
    m = _RE_OP.match(texto)
    if m:
        return int(m.group(1))
    return int(texto) if texto.isdigit() else None


# --- Auditoría -------------------------------------------------------------------
def auditar(tabla, registro_id, accion, id_usuario, motivo, anterior="", nuevo="", categoria=None):
    db.insert(
        "Auditoria",
        "idAuditoria",
        {
            "TablaAfectada": tabla[:255],
            "registroId": registro_id,
            "Accion": accion[:255],
            "idUsuario": id_usuario,
            "FechaAccion": datetime.now(),
            "Motivo": motivo[:255],
            "ValorAnterior": str(anterior)[:255],
            "ValorNuevo": str(nuevo)[:255],
            "Categoria": categoria,
        },
    )


# --- Documentos (solo PDF: un archivo Excel se puede editar; el PDF no) ----------------
def pdf_bytes(titulo, encabezados, filas, subtitulo=""):
    """Reporte en PDF (no editable, a diferencia de un Excel). Tabla con encabezado morado y paginación."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    def fmt(v):
        if isinstance(v, datetime):
            return v.strftime("%d/%m/%Y %H:%M")
        if isinstance(v, date):
            return v.strftime("%d/%m/%Y")
        return "" if v is None else str(v)

    ancho = landscape(A4) if len(encabezados) > 5 else A4
    est = getSampleStyleSheet()
    celda = ParagraphStyle("celda", parent=est["BodyText"], fontSize=8, leading=10)
    cab = ParagraphStyle("cab", parent=celda, textColor=colors.white, fontName="Helvetica-Bold")
    ahora = datetime.now().strftime("%d/%m/%Y %H:%M")

    def pie(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.grey)
        canvas.drawString(12 * mm, 8 * mm, f"NOVA SOUND · {titulo} · Generado {ahora}")
        canvas.drawRightString(ancho[0] - 12 * mm, 8 * mm, f"Página {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=ancho, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=14 * mm,
                            bottomMargin=16 * mm, title=titulo, author="NOVA SOUND")
    elementos = [Paragraph(f"<b>{titulo}</b>", est["Title"])]
    if subtitulo:
        elementos.append(Paragraph(subtitulo, est["Normal"]))
    elementos.append(Spacer(1, 6 * mm))
    datos = [[Paragraph(fmt(h) or "Concepto", cab) for h in encabezados]]
    datos += [[Paragraph(fmt(v).replace("&", "&amp;").replace("<", "&lt;"), celda) for v in fila] for fila in filas]
    if not filas:
        datos.append([Paragraph("Sin registros para los filtros elegidos.", celda)] + [""] * (len(encabezados) - 1))
    tabla = Table(datos, repeatRows=1)
    tabla.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#5A189A")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3E8FF")]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9B6E4")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elementos.append(tabla)
    doc.build(elementos, onFirstPage=pie, onLaterPages=pie)
    return buf.getvalue()


# --- Piezas (compartido por Pruebas, Calidad, Empaque y Embarque) ---------------------
_SQL_PIEZA = """
    SELECT p.idPieza, p.numSerie, p.idOrden, p.idDetalle, p.idCajaAlmacen, p.FechaCreacion,
           e.Estado AS estado, m.Nombre AS modelo, d.Color AS color, o.lote,
           o.idLinea, l.NombreLinea AS linea, o.idTurno AS idTurnoOrden,
           pe.idPedido, pe.FechaPedido, c.idCliente, c.NombreCliente AS cliente
    FROM Pieza p
    JOIN EstadoPieza e ON e.idEstado = p.idEstado
    JOIN OrdenProduccion o ON o.idOrden = p.idOrden
    JOIN DetallePedido d ON d.idDetalle = p.idDetalle
    JOIN Modelo m ON m.id = d.idModelo
    JOIN Pedido pe ON pe.idPedido = d.idPedido
    JOIN Cliente c ON c.idCliente = pe.ClienteID
    JOIN Linea l ON l.idLinea = o.idLinea
"""


def _decorar_pieza(p):
    if p:
        p["orden"] = codigo_orden(p["FechaPedido"], p["idOrden"])
    return p


def normaliza_serie(texto):
    """Quita espacios y pasa a mayúsculas; acepta guiones largos pegados desde la maqueta."""
    return (texto or "").strip().upper().replace("–", "-").replace("—", "-")


def pieza_por_serie(serie):
    """Fila completa de la pieza (con modelo, color, lote, orden, cliente...) o None."""
    serie = normaliza_serie(serie)
    if not serie:
        return None
    return _decorar_pieza(db.query_one(_SQL_PIEZA + " WHERE p.numSerie = ?", (serie,)))


def pieza_o_error(serie):
    p = pieza_por_serie(serie)
    if not p:
        raise ErrorNegocio(f"No existe la unidad con serie '{normaliza_serie(serie)}'.", 404)
    return p


def mover_pieza(pieza, estado_nuevo, id_usuario, comentario=None):
    """Cambia el estado de la pieza y deja el movimiento en DisposicionPieza."""
    db.execute("UPDATE Pieza SET idEstado = ? WHERE idPieza = ?", (id_estado_pieza(estado_nuevo), pieza["idPieza"]))
    db.insert(
        "DisposicionPieza",
        "id",
        {
            "idPieza": pieza["idPieza"],
            "origen": pieza["estado"][:255],
            "destino": estado_nuevo[:255],
            "comentario": comentario,
            "fechaMovimiento": datetime.now(),
            "idUsuario": id_usuario,
        },
    )
    pieza["estado"] = estado_nuevo


def ventana_turno(fecha, id_turno=None):
    """(turno, inicio, fin) de un turno en `fecha`. Sin id_turno usa el turno actual."""
    todos = turnos()
    if not todos:
        raise ErrorNegocio("No hay turnos configurados. Ejecuta sql/02_seed.sql.", 500)
    t = next((x for x in todos if str(x["idTurno"]) == str(id_turno)), None) if id_turno else turno_actual()
    t = t or turno_actual()
    return t, datetime.combine(fecha, t["HorarioInicio"]), datetime.combine(fecha, t["HorarioFin"])


def porcentaje(parte, total):
    return round(100.0 * parte / total, 1) if total else 0.0


# --- Códigos legibles de caja / envío / inspección ---------------------------------------
def codigo_caja(caja):
    """CJ-2026-004 (año de apertura + id de la caja)."""
    return f"CJ-{caja['fechaInicio']:%Y}-{caja['id']:03d}"


_RE_CAJA = re.compile(r"^CJ-\d{4}-(\d+)$", re.IGNORECASE)


def parse_codigo_caja(texto):
    """'CJ-2026-004' -> 4. Un número solo también se acepta. Otro texto -> None."""
    texto = normaliza_serie(texto)
    m = _RE_CAJA.match(texto)
    if m:
        return int(m.group(1))
    return int(texto) if texto.isdigit() else None


def codigo_envio(id_envio):
    return f"EMB-{id_envio:05d}"


def codigo_inspeccion(fecha, id_inspeccion):
    return f"INS-{fecha:%y%m%d}-{id_inspeccion:04d}"


# --- Autorización de un supervisor -----------------------------------------------------
def supervisor_por_clave(clave):
    """Gerente (supervisor) cuya contraseña coincide con la clave, o None."""
    gerentes = db.query(
        "SELECT u.id, u.Contrasena, COALESCE(u.Nombre, u.Usuario) AS nombre FROM Usuario u "
        "JOIN UsuarioRol ur ON ur.idUsuario = u.id JOIN Rol r ON r.id = ur.idRol WHERE r.Rol = ?", (config.ROL_GERENTE,))
    return next((g for g in gerentes if check_password_hash(g["Contrasena"], clave or "")), None)


def autorizar(usuario, clave, que):
    """Devuelve {id, nombre} de quien autoriza `que`. Un supervisor se autoriza a sí mismo; los demás roles
    necesitan la clave de un supervisor (403 si falta o es incorrecta)."""
    if usuario["rol"] in config.ROLES_SUPERVISOR:
        return {"id": usuario["id"], "nombre": usuario["nombre"]}
    if not clave:
        raise ErrorNegocio(f"{que} requiere la autorización de un supervisor: ingresa su clave.", 403)
    sup = supervisor_por_clave(clave)
    if not sup:
        raise ErrorNegocio("La clave de supervisor no es válida.", 403)
    return {"id": sup["id"], "nombre": sup["nombre"]}
