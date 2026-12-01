from datetime import date, datetime

from flask import (
    Flask, Response, jsonify, redirect, render_template, request, session, url_for,
)

import config
import db
from auth import modulo_requerido, usuario_actual
from services import ErrorNegocio, dashboard as svc_dashboard, ensamble as svc_ensamble
from services import cierre as svc_cierre, calidad as svc_calidad, embarque as svc_embarque, empaque as svc_empaque, pruebas as svc_pruebas
from services import produccion as svc_prod, usuarios as svc_usuarios, inicio as svc_inicio
from services.codigo128 import codigo128_svg
from services.comun import lineas, modelos, ventana_paginas, turnos, turno_actual

app = Flask(__name__)
app.config.from_object(config)
app.teardown_appcontext(db.close_db)
app.jinja_env.globals["codigo128"] = codigo128_svg

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]


# --------------------------------------------------------------------------- helpers
def _puede(u, modulo):
    """True si el usuario en sesión puede ver el módulo (lo usa la sidebar)."""
    if not u:
        return False
    permitidos = config.PERMISOS.get(modulo)
    return permitidos is None or u["rol"] in permitidos


def _turno_pie():
    """Texto del pie de página: turno en curso con su horario (p. ej. «T1 · 05:00–14:00»)."""
    try:
        t = turno_actual()
        return f"{t['corto']} · {t['HorarioInicio'].strftime('%H:%M')}–{t['HorarioFin'].strftime('%H:%M')}"
    except Exception:
        return "Turno"


@app.context_processor
def contexto():
    u = usuario_actual()
    hoy = date.today()
    return {
        "usuario": u,
        "user_badge": f"{u['rol']}: {u['nombre']}" if u else "",
        "linea_activa": session.get("linea", "L-01"),
        "hoy_iso": hoy.isoformat(),
        "ahora": datetime.now(),
        "fecha_larga": f"{hoy.day} {MESES[hoy.month - 1]} {hoy.year}",
        "url_pagina": lambda n: url_for(request.endpoint, **{**request.args.to_dict(), "page": n}),
        "ventana_paginas": ventana_paginas,
        "filtros": request.args,
        "puede": lambda modulo: _puede(u, modulo),
        "turno_pie": _turno_pie,
        "reloj_turnos": lambda: [{"corto": t["corto"], "ini": t["HorarioInicio"].strftime("%H:%M"),
                                  "fin": t["HorarioFin"].strftime("%H:%M")} for t in turnos()],
    }


@app.errorhandler(ErrorNegocio)
def _error_negocio(e):
    if request.path.startswith("/api/"):
        return jsonify(error=e.mensaje), e.status
    return render_template("error.html", titulo="No se pudo completar", mensaje=e.mensaje), e.status


@app.errorhandler(403)
def _403(_e):
    return render_template("error.html", titulo="Sin permiso", mensaje="Tu rol no tiene acceso a esta sección."), 403


@app.errorhandler(404)
def _404(_e):
    if request.path.startswith("/api/"):
        return jsonify(error="No encontrado"), 404
    return render_template("error.html", titulo="No encontrado", mensaje="La página no existe."), 404


def _json():
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        raise ErrorNegocio("La petición debe enviarse como JSON.")
    return datos


def _pdf(contenido, nombre):
    return Response(contenido, mimetype="application/pdf", headers={"Content-Disposition": f'attachment; filename="{nombre}"'})


def _filtros(*campos):
    return {c: request.args.get(c, "").strip() for c in campos}


# --------------------------------------------------------------------------- acceso
@app.route("/")
def index():
    if usuario_actual():
        return redirect(url_for("dashboard"))
    return render_template("index.html", sin_usuarios=not svc_usuarios.hay_usuarios())


def _abrir_sesion(u):
    session.clear()
    session["usuario"] = {"id": u["id"], "nombre": u["nombre"], "email": u["email"], "rol": u["rol"]}


@app.route("/login", methods=["POST"])
def login():
    u = svc_usuarios.autenticar(request.form.get("email"), request.form.get("password"))
    if not u:
        return render_template("index.html", error="Correo o contraseña incorrectos.", modo="login",
                               sin_usuarios=not svc_usuarios.hay_usuarios()), 401
    _abrir_sesion(u)
    return redirect(url_for("dashboard"))


@app.route("/register", methods=["POST"])
def register():
    try:
        u = svc_usuarios.registrar(request.form.get("nombre"), request.form.get("email"), request.form.get("password"))
    except ErrorNegocio as e:
        return render_template("index.html", error=e.mensaje, modo="registro",
                               sin_usuarios=not svc_usuarios.hay_usuarios()), e.status
    _abrir_sesion(u)
    return redirect(url_for("dashboard"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


# --------------------------------------------------------------------------- inicio
@app.route("/dashboard")
@modulo_requerido("dashboard")
def dashboard():
    puede = lambda m: _puede(usuario_actual(), m)
    return render_template("dashboard.html", r=svc_dashboard.resumen(), abiertos=svc_inicio.registros_abiertos(usuario_actual(), puede),
                           pendientes=svc_inicio.pendientes_turno(puede), puede=puede)


@app.route("/historial")
@modulo_requerido("dashboard")
def historial_global():
    puede = lambda m: _puede(usuario_actual(), m)
    return render_template("historial.html", areas=svc_inicio.historial_areas(puede))


@app.route("/bitacora")
@modulo_requerido("dashboard")
def bitacora_global():
    puede = lambda m: _puede(usuario_actual(), m)
    filas, info, visibles, area, cuentas = svc_inicio.bitacora(request.args.get("area", ""), request.args.get("page"), puede)
    return render_template("bitacora.html", filas=filas, info=info, areas=visibles, area=area, cuentas=cuentas)


# --------------------------------------------------------------------------- producción
def _filas_por_pagina():
    """Filas por página elegidas por el usuario (?filas=), limitadas a las opciones permitidas."""
    v = request.args.get("filas", "")
    return int(v) if v.isdigit() and int(v) in config.FILAS_OPCIONES else config.FILAS_POR_DEFECTO


@app.route("/produccion/ordenes")
@modulo_requerido("produccion")
def ordenes_produccion():
    filas, info = svc_prod.listar_ordenes(_filtros("cliente", "lote", "estado", "desde", "hasta"), request.args.get("page"),
                                           _filas_por_pagina())
    return render_template("produccion_ordenes.html", filas=filas, info=info, filas_pp=_filas_por_pagina(),
                           clientes=svc_prod.clientes())


@app.route("/produccion/detalles")
@modulo_requerido("produccion")
def detalles_pedido():
    filas, info = svc_prod.listar_detalles(_filtros("cliente", "lote", "desde", "hasta"), request.args.get("page"),
                                           _filas_por_pagina())
    return render_template("produccion_detalles.html", filas=filas, info=info, filas_pp=_filas_por_pagina(),
                           clientes=svc_prod.clientes())


@app.route("/produccion/grafico-global")
@modulo_requerido("produccion")
def grafico_global():
    return render_template("produccion_grafico_global.html")


@app.route("/produccion/grafico-pedido")
@modulo_requerido("produccion")
def grafico_pedido():
    return render_template("produccion_grafico_pedido.html", pedidos=svc_prod.lista_pedidos())


@app.route("/produccion/crear-orden")
@modulo_requerido("produccion")
def crear_orden():
    return render_template(
        "produccion_crear_orden.html",
        modelos=modelos(), lineas=lineas(), clientes=svc_prod.clientes(),
    )


@app.route("/api/produccion/pedidos", methods=["POST"])
@modulo_requerido("produccion")
def api_crear_pedido():
    return jsonify(svc_prod.crear_pedido(_json(), usuario_actual())), 201


@app.route("/api/produccion/grafico-global")
@modulo_requerido("produccion")
def api_grafico_global():
    return jsonify(svc_prod.grafico_global(request.args.get("tipo", "colores"), _filtros("desde", "hasta")))


@app.route("/api/produccion/grafico-pedido")
@modulo_requerido("produccion")
def api_grafico_pedido():
    return jsonify(svc_prod.progreso_pedido(request.args.get("lote")))


@app.route("/produccion/documento/global")
@modulo_requerido("produccion")
def documento_global():
    tipo = request.args.get("tipo", "colores")
    return _pdf(svc_prod.documento_global(tipo, _filtros("desde", "hasta")), f"grafico_{tipo}.pdf")


@app.route("/produccion/documento/pedido")
@modulo_requerido("produccion")
def documento_pedido():
    lote = request.args.get("lote", "")
    return _pdf(svc_prod.documento_pedido(lote), f"pedido_{lote}.pdf")


# --------------------------------------------------------------------------- ensamble
@app.route("/ensamble/registro")
@modulo_requerido("ensamble")
def ensamble_registro():
    todas = lineas()
    linea = next((l for l in todas if l["NombreLinea"] == session.get("linea", "L-01")), todas[0] if todas else None)
    return render_template(
        "ensamble_registro.html", avance=svc_ensamble.avance_turno(turno_actual()["idTurno"], linea["idLinea"]) if linea else None,
        turnos=turnos(), lineas=todas, turno_actual=turno_actual(),
        ultimos=svc_ensamble.ultimos_registros(), ordenes=svc_ensamble.ordenes_activas(),
        orden_sel=request.args.get("orden", "").strip().upper(),
    )


@app.route("/ensamble/historico")
@modulo_requerido("ensamble")
def ensamble_historico():
    f = _filtros("turno", "linea", "desde", "hasta")
    filas, info = svc_ensamble.historico(f, request.args.get("page"))
    return render_template("ensamble_historico.html", filas=filas, info=info, turnos=turnos(), lineas=lineas())


@app.route("/ensamble/historico/reporte")
@modulo_requerido("ensamble")
def ensamble_reporte():
    return _pdf(svc_ensamble.documento_historico(_filtros("turno", "linea", "desde", "hasta")), "historico_ensamble.pdf")


@app.route("/api/ensamble/orden")
@modulo_requerido("ensamble")
def api_orden():
    o = svc_ensamble.buscar_orden(request.args.get("codigo"))
    if not o:
        raise ErrorNegocio("No se encontró esa orden.", 404)
    return jsonify({k: o[k] for k in ("codigo", "lote", "cliente", "modelo", "color", "objetivo", "producido", "pendiente", "estado")})


@app.route("/api/ensamble/avance")
@modulo_requerido("ensamble")
def api_avance_turno():
    try:
        id_turno, id_linea = int(request.args.get("turno", "")), int(request.args.get("linea", ""))
    except ValueError:
        raise ErrorNegocio("Indica el turno y la línea.")
    return jsonify(svc_ensamble.avance_turno(id_turno, id_linea))


@app.route("/api/ensamble/registros", methods=["POST"])
@modulo_requerido("ensamble")
def api_registrar_ensamble():
    return jsonify(svc_ensamble.registrar(_json(), usuario_actual())), 201


@app.route("/api/ensamble/ultimos")
@modulo_requerido("ensamble")
def api_ultimos():
    return jsonify([
        {"linea": f["linea"], "orden": f["orden"], "cantidad": f["cantidad"], "operador": f["operador"]}
        for f in svc_ensamble.ultimos_registros()
    ])


# --------------------------------------------------------------------------- pruebas funcionales
@app.route("/pruebas/registro")
@modulo_requerido("pruebas")
def pruebas_registro():
    f = _filtros("serie", "linea", "turno", "lote", "estado")
    filas, info = svc_pruebas.pendientes(f, request.args.get("page"))
    elegida = request.args.get("unidad") or (filas[0]["numSerie"] if filas else None)
    return render_template(
        "pruebas_registro.html", filas=filas, info=info, cont=svc_pruebas.contadores(),
        unidad=svc_pruebas.unidad_a_probar(elegida), controles=svc_pruebas.CONTROLES, lineas=lineas(), turnos=turnos(),
        lotes=svc_pruebas.lotes(), retrabajo=svc_pruebas.ordenes_retrabajo(), estados=svc_pruebas.ESTADOS_FILTRO,
    )


@app.route("/pruebas/etiqueta/<serie>")
@modulo_requerido("pruebas")
def pruebas_etiqueta(serie):
    return render_template("pruebas_etiqueta.html", p=svc_pruebas.datos_etiqueta(serie), cont=svc_pruebas.contadores())


@app.route("/api/pruebas/registro", methods=["POST"])
@modulo_requerido("pruebas")
def api_registrar_prueba():
    r = svc_pruebas.registrar(_json(), usuario_actual())
    r["redirect"] = url_for("pruebas_etiqueta", serie=r["serie"]) if r["resultado"] == "Aprobada" else None
    return jsonify(r), 201


# --------------------------------------------------------------------------- calidad final
@app.route("/calidad/indicadores")
@modulo_requerido("calidad")
def calidad_indicadores():
    return render_template("calidad_indicadores.html", ind=svc_calidad.indicadores(request.args.get("fecha"), request.args.get("turno")))


@app.route("/calidad/bitacora")
@modulo_requerido("calidad")
def calidad_bitacora():
    f = _filtros("desde", "hasta", "serie", "usuario", "accion")
    filas, info = svc_calidad.bitacora(f, request.args.get("page"))
    return render_template("calidad_bitacora.html", filas=filas, info=info, usuarios=svc_calidad.usuarios_bitacora(), acciones=svc_calidad.ACCIONES)


@app.route("/calidad/inspeccion/identificacion")
@modulo_requerido("calidad")
def calidad_identificacion():
    serie, unidad, error = request.args.get("serie", "").strip(), None, None
    if serie:
        try:
            unidad = svc_calidad.unidad_para_inspeccion(serie)
        except ErrorNegocio as e:
            error = e.mensaje
    lote = request.args.get("lote", "").strip() or (unidad["lote"] if unidad else "")
    return render_template("calidad_identificacion.html", serie=serie, unidad=unidad, error=error, lote=lote,
                           lotes=svc_calidad.lotes_inspeccionables(), series=svc_calidad.series_inspeccionables(lote))


@app.route("/calidad/inspeccion/verificaciones")
@modulo_requerido("calidad")
def calidad_verificaciones():
    u = svc_calidad.unidad_para_inspeccion(request.args.get("serie"))
    return render_template("calidad_verificaciones.html", u=u, controles=config.CONTROLES_CALIDAD)


@app.route("/calidad/inspeccion/defectos")
@modulo_requerido("calidad")
def calidad_defectos():
    u = svc_calidad.unidad_para_inspeccion(request.args.get("serie"))
    return render_template(
        "calidad_defectos.html", u=u, inspeccion=request.args.get("inspeccion", ""), hallazgos=svc_calidad.hallazgos_unidad(u["idPieza"]),
        defectos=config.CATALOGO_DEFECTOS, causas=config.CATALOGO_CAUSAS, gravedades=config.GRAVEDADES,
        estados_h=config.ESTADOS_HALLAZGO, disposiciones=config.DISPOSICIONES,
    )


@app.route("/calidad/historial")
@modulo_requerido("calidad")
def calidad_historial():
    f = _filtros("serie", "estado", "modelo", "lote", "linea", "desde", "hasta")
    filas, info, resumen = svc_calidad.historial(f, request.args.get("page"))
    return render_template(
        "calidad_historial.html", filas=filas, info=info, resumen=resumen, modelos=modelos(), lineas=lineas(),
        lotes=svc_calidad.lotes(), estados=[config.EST_ENSAMBLADA, config.EST_PRUEBAS, config.EST_APROBADA, config.EST_RETENCION,
                                            config.EST_RETRABAJO, config.EST_SCRAP, config.EST_EMPACADA, config.EST_EMBARCADA],
    )


@app.route("/calidad/unidad/<serie>")
@modulo_requerido("calidad")
def calidad_trazabilidad(serie):
    return render_template("calidad_trazabilidad.html", t=svc_calidad.trazabilidad(serie))


@app.route("/api/calidad/inspecciones", methods=["POST"])
@modulo_requerido("calidad")
def api_registrar_inspeccion():
    r = svc_calidad.registrar_inspeccion(_json(), usuario_actual())
    r["redirect"] = (url_for("calidad_trazabilidad", serie=r["serie"]) if r["liberada"]
                     else url_for("calidad_defectos", serie=r["serie"], inspeccion=r["idInspeccion"]))
    return jsonify(r), 201


@app.route("/api/calidad/disposicion", methods=["POST"])
@modulo_requerido("calidad")
def api_registrar_disposicion():
    r = svc_calidad.registrar_disposicion(_json(), usuario_actual())
    r["redirect"] = url_for("calidad_trazabilidad", serie=r["serie"])
    return jsonify(r), 201


# --------------------------------------------------------------------------- empaque
@app.route("/empaque/escaneo")
@modulo_requerido("empaque")
def empaque_escaneo():
    caja = svc_empaque.caja_activa(usuario_actual()["id"])
    return render_template("empaque_escaneo.html", caja=caja, res=svc_empaque.resumen_caja(caja) if caja else None,
                           capacidad=config.CAPACIDAD_CAJA)


@app.route("/empaque/etiqueta/<int:id_caja>")
@modulo_requerido("empaque")
def empaque_etiqueta(id_caja):
    caja = svc_empaque.caja_por_id(id_caja)
    return render_template("empaque_etiqueta.html", caja=caja, res=svc_empaque.resumen_caja(caja))


@app.route("/empaque/historico")
@modulo_requerido("empaque")
def empaque_historico():
    f = _filtros("desde", "hasta", "cliente", "modelo")
    filas, info = svc_empaque.historico(f, request.args.get("page"))
    return render_template("empaque_historico.html", filas=filas, info=info, clientes=svc_embarque.clientes(), modelos=modelos(),
                           capacidad=config.CAPACIDAD_CAJA)


@app.route("/empaque/cajas/<int:id_caja>")
@modulo_requerido("empaque")
def empaque_detalle(id_caja):
    caja = svc_empaque.caja_por_id(id_caja)
    res = svc_empaque.resumen_caja(caja)
    return render_template("empaque_detalle.html", caja=caja, res=res, mov=svc_empaque.movimientos(caja, res))


@app.route("/empaque/reapertura")
@modulo_requerido("empaque")
def empaque_reapertura():
    caja, res, error = None, None, None
    if request.args.get("caja"):
        try:
            caja = svc_empaque.caja_por_codigo(request.args["caja"])
            res = svc_empaque.resumen_caja(caja)
        except ErrorNegocio as e:
            error = e.mensaje
    return render_template("empaque_reapertura.html", caja=caja, res=res, error=error, bitacora=svc_empaque.bitacora_reaperturas(),
                           buscado=request.args.get("caja", ""))


@app.route("/api/empaque/unidades", methods=["POST"])
@modulo_requerido("empaque")
def api_empaque_agregar():
    return jsonify(svc_empaque.agregar_unidad(_json().get("serie"), usuario_actual())), 201


@app.route("/api/empaque/unidades/quitar", methods=["POST"])
@modulo_requerido("empaque")
def api_empaque_quitar():
    return jsonify(svc_empaque.quitar_unidad(_json().get("serie"), usuario_actual()))


@app.route("/api/empaque/cajas/<int:id_caja>/liberar", methods=["POST"])
@modulo_requerido("empaque")
def api_empaque_liberar(id_caja):
    r = svc_empaque.liberar_caja(id_caja, usuario_actual())
    r["redirect"] = url_for("empaque_detalle", id_caja=id_caja)
    return jsonify(r)


@app.route("/api/empaque/cajas/<int:id_caja>/impresa", methods=["POST"])
@modulo_requerido("empaque")
def api_empaque_impresa(id_caja):
    return jsonify(svc_empaque.registrar_impresion(id_caja, usuario_actual()))


@app.route("/api/empaque/reapertura", methods=["POST"])
@modulo_requerido("empaque")
def api_empaque_reabrir():
    r = svc_empaque.reabrir_caja(_json(), usuario_actual())
    r["redirect"] = url_for("empaque_escaneo")
    return jsonify(r)


# --------------------------------------------------------------------------- embarque
@app.route("/embarque")
@modulo_requerido("embarque")
def embarque():
    f = _filtros("estado", "desde", "hasta", "cliente", "q")
    filas, info, cont = svc_embarque.consulta(f, request.args.get("page"))
    return render_template("embarque.html", filas=filas, info=info, cont=cont, clientes=svc_embarque.clientes(),
                           clientes_envio=svc_embarque.clientes_con_cajas())


@app.route("/api/embarque/cliente/<int:id_cliente>/pedidos")
@modulo_requerido("embarque")
def api_embarque_pedidos(id_cliente):
    return jsonify(pedidos=svc_embarque.pedidos_pendientes(id_cliente), cajas_listas=len(svc_embarque.cajas_cliente(id_cliente)))


@app.route("/api/embarque/validar-caja", methods=["POST"])
@modulo_requerido("embarque")
def api_embarque_validar():
    return jsonify(svc_embarque.validar_lectura(_json(), usuario_actual()))


@app.route("/api/embarque/envios", methods=["POST"])
@modulo_requerido("embarque")
def api_embarque_crear():
    return jsonify(svc_embarque.crear_envio(_json(), usuario_actual())), 201


@app.route("/api/embarque/envios/<int:id_envio>")
@modulo_requerido("embarque")
def api_embarque_detalle(id_envio):
    return jsonify(svc_embarque.detalle(id_envio))


@app.route("/api/embarque/envios/<int:id_envio>/estado", methods=["POST"])
@modulo_requerido("embarque")
def api_embarque_estado(id_envio):
    return jsonify(svc_embarque.cambiar_estado(id_envio, _json(), usuario_actual()))


# --------------------------------------------------------------------------- cierre de turno
def _cierre_ctx():
    u = usuario_actual()
    return {"puede_cerrar": u["rol"] in config.ROLES_LIDER, "puede_autorizar": u["rol"] in config.ROLES_SUPERVISOR}


@app.route("/cierre")
@modulo_requerido("cierre")
def cierre_lista():
    filas, info = svc_cierre.listar(_filtros("desde", "hasta", "turno"), request.args.get("page"))
    return render_template("cierre.html", filas=filas, info=info, pendientes=svc_cierre.pendientes_de_cierre(), turnos=turnos(),
                           solicitudes=svc_cierre.solicitudes_pendientes(), **_cierre_ctx())


@app.route("/cierre/nuevo")
@modulo_requerido("cierre")
def cierre_nuevo():
    fecha = svc_cierre._fecha(request.args.get("fecha"))
    r = svc_cierre.resumen(fecha, request.args.get("turno"))
    previo = svc_cierre._cierre_de(fecha, r["turno"]["idTurno"])
    if previo:
        return redirect(url_for("cierre_detalle", id_reporte=previo["id"]))
    return render_template("cierre_detalle.html", r=r, previa=True, **_cierre_ctx())


@app.route("/cierre/<int:id_reporte>")
@modulo_requerido("cierre")
def cierre_detalle(id_reporte):
    return render_template("cierre_detalle.html", r=svc_cierre.reporte(id_reporte), previa=False, campos=svc_cierre.CAMPOS,
                           **_cierre_ctx())


@app.route("/cierre/<int:id_reporte>/pdf")
@modulo_requerido("cierre")
def cierre_pdf(id_reporte):
    r = svc_cierre.reporte(id_reporte)
    return _pdf(svc_cierre.documento(id_reporte), f"{r['codigo']}.pdf")


@app.route("/api/cierre", methods=["POST"])
@modulo_requerido("cierre")
def api_cierre_crear():
    r = svc_cierre.cerrar(_json(), usuario_actual())
    r["redirect"] = url_for("cierre_detalle", id_reporte=r["idReporte"])
    return jsonify(r), 201


@app.route("/api/cierre/<int:id_reporte>/correcciones", methods=["POST"])
@modulo_requerido("cierre")
def api_cierre_solicitar(id_reporte):
    return jsonify(svc_cierre.solicitar_correccion(id_reporte, _json(), usuario_actual())), 201


@app.route("/api/cierre/correcciones/<int:id_solicitud>/resolver", methods=["POST"])
@modulo_requerido("cierre")
def api_cierre_resolver(id_solicitud):
    return jsonify(svc_cierre.resolver(id_solicitud, _json(), usuario_actual()))


# --------------------------------------------------------------------------- configuración
@app.route("/configuracion")
@modulo_requerido("configuracion")
def configuracion():
    return render_template("configuracion.html", usuarios=svc_usuarios.listar(), lineas=lineas(), niveles=config.NIVELES)


@app.route("/api/configuracion/rol", methods=["POST"])
@modulo_requerido("configuracion")
def api_cambiar_rol():
    d = _json()
    u = svc_usuarios.cambiar_rol(d.get("idUsuario"), d.get("nivel"), usuario_actual()["id"])
    return jsonify(id=u["id"], rol=u["rol"])


@app.route("/api/configuracion/usuarios", methods=["POST"])
@modulo_requerido("configuracion")
def api_crear_usuario():
    u = svc_usuarios.crear(_json(), usuario_actual()["id"])
    return jsonify(id=u["id"], nombre=u["nombre"], email=u["email"], rol=u["rol"]), 201


@app.route("/api/configuracion/password", methods=["POST"])
@modulo_requerido("configuracion")
def api_cambiar_password():
    d = _json()
    uid = d.get("idUsuario")
    try:
        uid = int(uid)
    except (TypeError, ValueError):
        raise ErrorNegocio("Usuario no válido.")
    return jsonify(svc_usuarios.cambiar_password(uid, d.get("password"), usuario_actual()["id"]))


@app.route("/api/configuracion/linea", methods=["POST"])
@modulo_requerido("dashboard")
def api_linea_activa():
    nombre = str(_json().get("linea", ""))
    if nombre not in [l["NombreLinea"] for l in lineas()]:
        raise ErrorNegocio("Línea no válida.")
    session["linea"] = nombre
    return jsonify(linea=nombre)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
