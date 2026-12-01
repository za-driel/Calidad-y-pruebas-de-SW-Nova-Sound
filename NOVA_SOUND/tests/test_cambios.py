"""Cambios de la revisión de requerimientos (nov-2026): Cierre de turno, destino de pruebas fallidas (Retrabajo/Scrap),
autorización de supervisor, Embarque guiado, pedido que se finaliza, avance del turno, solo PDF y menús por rol."""
import os
import sys
from datetime import date, datetime, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

import config  # noqa: E402
from services import ErrorNegocio, calidad, cierre, comun, embarque, empaque, ensamble, produccion, pruebas  # noqa: E402
from sqlite_bd import bd_en_memoria  # noqa: E402
from test_modulos import CONF, TODO_OK, _estado, _piezas, _usuarios  # noqa: E402
from test_vistas import _cli, _json  # noqa: E402
from app import app  # noqa: E402

MANANA = datetime.combine(date.today() + timedelta(days=1), datetime.min.time())
FALLA = {**TODO_OK, "audio": False}
HALLAZGO = {"tipo": "Rayón", "causa": "CAU-033", "gravedad": "Menor", "estatus": "Abierto", "descripcion": "Rayón en carcasa"}


def _pedido(b, u, items, cliente="Walmart"):
    """Pedido real (con crear_pedido) y los códigos de sus órdenes."""
    futura = (date.today() + timedelta(days=10)).isoformat()
    return produccion.crear_pedido({"cliente": cliente, "fecha_compromiso": futura, "linea": "L-01",
                                    "items": [{"modelo": m, "color": c, "cantidad": n} for m, c, n in items]}, u["Gerente"])


def _ensamblar(u, codigo, cantidad, turno=1, linea=1):
    return ensamble.registrar({"orden": codigo, "cantidad": cantidad, "idTurno": turno, "idLinea": linea}, u["Operador"])


# ============================================================ #5 pedido finalizado + #14 avance
def test_pedido_se_finaliza_al_completar_todas_sus_ordenes():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        ped = _pedido(b, u, [("NS-PRO", "Azul", 4), ("NS-MINI", "Negro", 2)])
        o1, o2 = ped["ordenes"]
        _ensamblar(u, o1, 4)
        estado = lambda: b.query("SELECT Estado FROM Pedido WHERE idPedido = ?", (ped["idPedido"],))[0]["Estado"]
        assert estado() == "En proceso"                          # falta la segunda orden
        r = _ensamblar(u, o2, 1)
        assert not r["pedidoFinalizado"] and estado() == "En proceso"
        r = _ensamblar(u, o2, 1)
        assert r["ordenFinalizada"] and r["pedidoFinalizado"] and estado() == "Finalizado"
        aud = b.query("SELECT Accion, ValorNuevo FROM Auditoria WHERE TablaAfectada = 'Pedido' AND Accion = 'Pedido finalizado'")
        assert len(aud) == 1 and aud[0]["ValorNuevo"] == "Finalizado"


def test_avance_del_turno_contra_objetivo():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        ped = _pedido(b, u, [("NS-PRO", "Azul", 30)])
        assert ensamble.avance_turno(1, 1)["real"] == 0
        _ensamblar(u, ped["ordenes"][0], 12)
        _ensamblar(u, ped["ordenes"][0], 6)
        a = ensamble.avance_turno(1, 1)
        assert a["real"] == 18 and a["objetivo"] == config.OBJETIVO_TURNO_LINEA and a["faltan"] == config.OBJETIVO_TURNO_LINEA - 18
        assert a["pct"] == round(100 * 18 / config.OBJETIVO_TURNO_LINEA) and a["ordenes"][0]["real"] == 18
        assert ensamble.avance_turno(2, 1)["real"] == 0 and ensamble.avance_turno(1, 2)["real"] == 0   # otro turno / línea
        c = _cli(u["Operador"])
        j = c.get("/api/ensamble/avance?turno=1&linea=1").get_json()
        assert j["real"] == 18
        assert c.get("/api/ensamble/avance?turno=x&linea=1").status_code == 400
        assert "Avance del turno" in c.get("/ensamble/registro").get_data(as_text=True)
        assert _cli(u["Inspector"]).get("/api/ensamble/avance?turno=1&linea=1").status_code == 403


# ============================================================ #2 prueba fallida -> Retrabajo o Scrap
def test_prueba_fallida_va_a_retrabajo_por_defecto_o_a_scrap_con_autorizacion():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        s1, s2, s3, s4 = _piezas(b, u, 4)
        r = pruebas.registrar({"serie": s1, **FALLA, "observaciones": "Sin sonido en el canal derecho"}, u["Operador"])
        assert r["estado"] == "En retrabajo" and r["autorizo"] is None
        d = b.query("SELECT descripcion, destino, retrabajo FROM DetalleDefecto")[0]
        assert d["descripcion"] == "Sin sonido en el canal derecho" and d["destino"] == "En retrabajo" and d["retrabajo"] == 1
        with pytest.raises(ErrorNegocio, match="destino"):
            pruebas.registrar({"serie": s2, **FALLA, "destino": "Aprobada"}, u["Operador"])
        # Scrap: exige observaciones y un supervisor
        with pytest.raises(ErrorNegocio, match="observaciones"):
            pruebas.registrar({"serie": s2, **FALLA, "destino": "Scrap"}, u["Gerente"])
        with pytest.raises(ErrorNegocio, match="supervisor") as e:
            pruebas.registrar({"serie": s2, **FALLA, "destino": "Scrap", "observaciones": "Placa rota"}, u["Operador"])
        assert e.value.status == 403
        with pytest.raises(ErrorNegocio, match="no es válida"):
            pruebas.registrar({"serie": s2, **FALLA, "destino": "Scrap", "observaciones": "Placa rota", "clave": "mala"}, u["Operador"])
        assert _estado(b, s2) == "Ensamblada"                    # nada cambió con los intentos rechazados
        r = pruebas.registrar({"serie": s2, **FALLA, "destino": "Scrap", "observaciones": "Placa rota", "clave": "clave-Gabriela"}, u["Operador"])
        assert r["estado"] == "Scrap" and r["autorizo"] == "Gabriela" and _estado(b, s2) == "Scrap"
        # un Gerente se autoriza solo
        r = pruebas.registrar({"serie": s3, **FALLA, "destino": "Scrap", "observaciones": "Golpe fuerte"}, u["Gerente"])
        assert r["autorizo"] == "Gabriela"
        d = b.query("SELECT destino, retrabajo FROM DetalleDefecto d JOIN PruebaFuncional t ON t.idPrueba = d.idPrueba "
                    "JOIN Pieza p ON p.idPieza = t.idPieza WHERE p.numSerie = ?", (s2,))[0]
        assert d["destino"] == "Scrap" and d["retrabajo"] == 0
        aud = b.query("SELECT a.Accion, a.idUsuario FROM Auditoria a WHERE a.Accion = 'Autorizar Scrap'")
        assert len(aud) == 2 and {a["idUsuario"] for a in aud} == {u["Gerente"]["id"]}
        # la unidad en Scrap sale del flujo: ni se prueba, ni se inspecciona, ni se empaca
        with pytest.raises(ErrorNegocio):
            pruebas.registrar({"serie": s2, **TODO_OK}, u["Inspector"])
        with pytest.raises(ErrorNegocio):
            calidad.registrar_inspeccion({"serie": s2, "controles": CONF}, u["Inspector"])
        with pytest.raises(ErrorNegocio):
            empaque.agregar_unidad(s2, u["Operador"])
        # una prueba conforme ignora destino/clave
        assert pruebas.registrar({"serie": s4, **TODO_OK, "destino": "Scrap"}, u["Operador"])["estado"] == "Pruebas Funcionales"


def test_vista_de_prueba_fallida_con_scrap():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        s1, s2 = _piezas(b, u, 2)
        op = _cli(u["Operador"])
        h = op.get("/pruebas/registro").get_data(as_text=True)
        assert "panelFalla" in h and "Scrap (se descarta; requiere supervisor)" in h and "Clave de supervisor" in h
        st, j = _json(op, "/api/pruebas/registro", {"serie": s1, **FALLA, "destino": "Scrap", "observaciones": "x"})
        assert st == 403 and "supervisor" in j["error"]
        st, j = _json(op, "/api/pruebas/registro", {"serie": s1, **FALLA, "destino": "Scrap", "observaciones": "x", "clave": "clave-Gabriela"})
        assert st == 201 and j["estado"] == "Scrap" and j["redirect"] is None


# ============================================================ #3 / #4 Calidad: Retención y Scrap con autorización
def _con_falla(b, u, serie):
    pruebas.registrar({"serie": serie, **TODO_OK}, u["Inspector"])
    calidad.registrar_inspeccion({"serie": serie, "controles": {**CONF, "Apariencia": "No conforme"}}, u["Inspector"])


def test_retencion_y_scrap_piden_autorizacion_de_supervisor():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        s1, s2, s3, s4 = _piezas(b, u, 4)
        for s in (s1, s2, s3, s4):
            _con_falla(b, u, s)
        base = {"motivo": "Defecto visible", "hallazgos": [HALLAZGO]}
        for disp, serie in (("En retención", s1), ("Scrap", s2)):
            with pytest.raises(ErrorNegocio, match="supervisor") as e:                 # Inspector sin clave
                calidad.registrar_disposicion({**base, "serie": serie, "disposicion": disp}, u["Inspector"])
            assert e.value.status == 403
            with pytest.raises(ErrorNegocio, match="no es válida"):                    # clave incorrecta
                calidad.registrar_disposicion({**base, "serie": serie, "disposicion": disp, "clave": "nope"}, u["Inspector"])
            assert _estado(b, serie) == "Pruebas Funcionales"
        # con clave de supervisor
        r = calidad.registrar_disposicion({**base, "serie": s1, "disposicion": "En retención", "clave": "clave-Gabriela"}, u["Inspector"])
        assert r["autorizo"] == "Gabriela" and _estado(b, s1) == "En retención"
        r = calidad.registrar_disposicion({**base, "serie": s2, "disposicion": "Scrap", "clave": "clave-Gabriela"}, u["Inspector"])
        assert r["estado"] == "Scrap" and _estado(b, s2) == "Scrap"
        # Retrabajo no necesita autorización
        r = calidad.registrar_disposicion({**base, "serie": s3, "disposicion": "En retrabajo"}, u["Inspector"])
        assert r["autorizo"] is None and _estado(b, s3) == "En retrabajo"
        # un Gerente se autoriza solo
        assert calidad.registrar_disposicion({**base, "serie": s4, "disposicion": "Scrap"}, u["Gerente"])["autorizo"] == "Gabriela"
        # queda en la bitácora de Calidad quién autorizó
        filas, _ = calidad.bitacora({"accion": "Autorizar disposición"}, 1)
        assert len(filas) == 3 and all(f["usuario"] == "Gabriela" for f in filas)
        mov = b.query("SELECT comentario FROM DisposicionPieza WHERE destino = 'Scrap' AND comentario LIKE '%Autorizó: Gabriela%'")
        assert len(mov) == 2


def test_scrap_completo_en_indicadores_historial_y_bloqueos():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        s1, s2 = _piezas(b, u, 2)
        _con_falla(b, u, s1)
        pruebas.registrar({"serie": s2, **TODO_OK}, u["Inspector"])
        calidad.registrar_disposicion({"serie": s1, "disposicion": "Scrap", "motivo": "Irreparable", "hallazgos": [HALLAZGO]}, u["Gerente"])
        assert _estado(b, s1) == "Scrap"
        ind = calidad.indicadores(date.today().isoformat(), None)
        assert ind["scrap"] == 1 and ("Scrap", 1, "#dc2626") in ind["estados"]
        filas, _, res = calidad.historial({"estado": "Scrap"}, 1)
        assert [f["numSerie"] for f in filas] == [s1] and res["scrap"] == 1
        t = calidad.trazabilidad(s1)
        assert t["cerrado"] and any("Disposición: Scrap" in e["titulo"] for e in t["eventos"])
        with pytest.raises(ErrorNegocio, match="Scrap"):                       # ya no es inspeccionable
            calidad.registrar_inspeccion({"serie": s1, "controles": CONF}, u["Inspector"])
        with pytest.raises(ErrorNegocio):                                       # ni empacable
            empaque.agregar_unidad(s1, u["Operador"])
        ins, ger = _cli(u["Inspector"]), _cli(u["Gerente"])
        assert "Scrap" in ins.get("/calidad/indicadores").get_data(as_text=True)
        assert s1 in ins.get("/calidad/historial?estado=Scrap").get_data(as_text=True)
        # vía API: el Inspector sin clave recibe 403 con el motivo; el Gerente pasa
        calidad.registrar_inspeccion({"serie": s2, "controles": {**CONF, "Carga": "No conforme"}}, u["Inspector"])
        h = ins.get(f"/calidad/inspeccion/defectos?serie={s2}").get_data(as_text=True)
        assert "Autorización del supervisor" in h
        st, j = _json(ins, "/api/calidad/disposicion", {"serie": s2, "disposicion": "Scrap", "motivo": "x", "hallazgos": [HALLAZGO]})
        assert st == 403 and "supervisor" in j["error"]
        st, j = _json(ger, "/api/calidad/disposicion", {"serie": s2, "disposicion": "Scrap", "motivo": "x", "hallazgos": [HALLAZGO]})
        assert st == 201 and j["estado"] == "Scrap"


# ============================================================ #6 Embarque con el flujo del documento
def _caja_cerrada(b, u, n=2, cliente="Walmart", modelo="NS-PRO"):
    series = _piezas(b, u, n, modelo, cliente)
    for s in series:
        b.execute("UPDATE Pieza SET idEstado = (SELECT idEstado FROM EstadoPieza WHERE Estado='Aprobada') WHERE numSerie = ?", (s,))
        r = empaque.agregar_unidad(s, u["Operador"])
    empaque.liberar_caja(r["idCaja"], u["Operador"])
    caja = empaque.caja_por_id(r["idCaja"])
    return series, caja, comun.codigo_caja(caja)


def _cliente(b, nombre):
    return b.query("SELECT idCliente FROM Cliente WHERE NombreCliente = ?", (nombre,))[0]["idCliente"]


def test_embarque_valida_cada_caja_antes_de_crear_el_envio():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        g = u["Gerente"]
        s_w, caja_w, cod_w = _caja_cerrada(b, u, 2, "Walmart")
        s_c, caja_c, cod_c = _caja_cerrada(b, u, 1, "Costco", "NS-MINI")
        walmart, costco = _cliente(b, "Walmart"), _cliente(b, "Costco")
        ok = embarque.validar_lectura({"cliente": walmart, "codigo": cod_w.lower()}, g)
        assert ok["codigo"] == cod_w and ok["piezas"] == 2 and ok["pedidos"][0].startswith("PED-")
        with pytest.raises(ErrorNegocio, match="otro cliente"):
            embarque.validar_lectura({"cliente": walmart, "codigo": cod_c}, g)
        with pytest.raises(ErrorNegocio, match="no es válido"):
            embarque.validar_lectura({"cliente": walmart, "codigo": "ABC"}, g)
        with pytest.raises(ErrorNegocio, match="No existe"):
            embarque.validar_lectura({"cliente": walmart, "codigo": "CJ-2026-999"}, g)
        with pytest.raises(ErrorNegocio, match="cliente"):
            embarque.validar_lectura({"codigo": cod_w}, g)
        with pytest.raises(ErrorNegocio):
            embarque.crear_envio({"cajas": [caja_w["id"]]}, g)
        with pytest.raises(ErrorNegocio):
            embarque.crear_envio({"cliente": walmart, "cajas": []}, g)
        # el servidor repite la validación: no deja pasar la caja de otro cliente aunque la pantalla lo intente
        with pytest.raises(ErrorNegocio, match="otro cliente"):
            embarque.crear_envio({"cliente": walmart, "cajas": [caja_w["id"], caja_c["id"]]}, g)
        assert b.query("SELECT COUNT(*) AS n FROM Envio")[0]["n"] == 0
        env = embarque.crear_envio({"cliente": walmart, "cajas": [caja_w["id"]]}, g)
        assert env["cajas"] == 1 and b.query("SELECT autorizado FROM Embarque")[0]["autorizado"] == 1
        with pytest.raises(ErrorNegocio, match="ya tiene un embarque"):
            embarque.validar_lectura({"cliente": walmart, "codigo": cod_w}, g)
        ped = embarque.pedidos_pendientes(costco)
        assert len(ped) == 1 and ped[0]["cajas_listas"] == 1 and ped[0]["piezas_listas"] == 1 and ped[0]["solicitado"] == 1
        assert embarque.pedidos_pendientes(walmart)[0]["cajas_listas"] == 0
        assert {c["NombreCliente"]: c["listas"] for c in embarque.clientes_con_cajas()}["Costco"] == 1


def test_embarque_bloquea_cajas_con_unidades_bloqueadas_por_calidad_y_alerta():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        series, caja, codigo = _caja_cerrada(b, u, 3)
        cli = _cliente(b, "Walmart")
        b.execute("UPDATE Pieza SET idEstado = (SELECT idEstado FROM EstadoPieza WHERE Estado='En retención') WHERE numSerie = ?", (series[1],))
        with pytest.raises(ErrorNegocio, match="BLOQUEADA") as e:
            embarque.validar_lectura({"cliente": cli, "codigo": codigo}, u["Gerente"])
        assert e.value.status == 409 and series[1] in e.value.mensaje
        alertas = b.query("SELECT Motivo, Categoria FROM Auditoria WHERE Accion = 'Alerta de embarque bloqueado'")
        assert len(alertas) == 1 and series[1] in alertas[0]["Motivo"] and alertas[0]["Categoria"] == "Embarque"
        with pytest.raises(ErrorNegocio, match="BLOQUEADA"):
            embarque.crear_envio({"cliente": cli, "cajas": [caja["id"]]}, u["Gerente"])
        assert "Alerta de embarque bloqueado" in _cli(u["Gerente"]).get("/bitacora?area=Embarque").get_data(as_text=True)
        s = _piezas(b, u, 1)[0]                                  # una caja abierta tampoco se embarca
        b.execute("UPDATE Pieza SET idEstado = (SELECT idEstado FROM EstadoPieza WHERE Estado='Aprobada') WHERE numSerie = ?", (s,))
        activa = empaque.agregar_unidad(s, u["Operador"])
        cod = comun.codigo_caja(empaque.caja_por_id(activa["idCaja"]))
        with pytest.raises(ErrorNegocio, match="solo se embarcan cajas cerradas"):
            embarque.validar_lectura({"cliente": cli, "codigo": cod}, u["Gerente"])


def test_vista_embarque_guiado_y_permisos():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        _s, caja, codigo = _caja_cerrada(b, u, 2)
        cli = _cliente(b, "Walmart")
        g = _cli(u["Gerente"])
        h = g.get("/embarque").get_data(as_text=True)
        assert "1 · Cliente" in h and "Walmart · 1 caja lista" in h and "Validar caja" in h and "Cerrar embarque" in h
        d = g.get(f"/api/embarque/cliente/{cli}/pedidos").get_json()
        assert d["cajas_listas"] == 1 and d["pedidos"][0]["piezas_listas"] == 2
        st, j = _json(g, "/api/embarque/validar-caja", {"cliente": cli, "codigo": codigo})
        assert st == 200 and j["codigo"] == codigo
        st, j = _json(g, "/api/embarque/validar-caja", {"cliente": cli + 99, "codigo": codigo})
        assert st == 404
        st, j = _json(g, "/api/embarque/envios", {"cliente": cli, "cajas": [caja["id"]]})
        assert st == 201
        assert _cli(u["Operador"]).get(f"/api/embarque/cliente/{cli}/pedidos").status_code == 403
        assert _cli(u["Inspector"]).post("/api/embarque/validar-caja", json={}).status_code == 403


# ============================================================ #1 Cierre de turno
def _turno_con_produccion(b, u):
    ped = _pedido(b, u, [("NS-PRO", "Azul", 20)])
    _ensamblar(u, ped["ordenes"][0], 12)
    _ensamblar(u, ped["ordenes"][0], 8)
    return ped


def test_cierre_de_turno_resumen_bloqueo_y_permisos():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        _turno_con_produccion(b, u)
        hoy = date.today()
        r = cierre.resumen(hoy, 1)
        assert r["ProduccionTotal"] == 20 and r["lineas"] == 1 and r["produccionObjetivo"] == config.OBJETIVO_TURNO_LINEA
        assert r["variacion"] == 20 - config.OBJETIVO_TURNO_LINEA and r["en_proceso"] == 20 and r["aprobadas"] == 0
        pend = cierre.pendientes_de_cierre(MANANA)
        assert len(pend) == 1 and pend[0]["terminado"] and pend[0]["real"] == 20
        datos = {"fecha": hoy.isoformat(), "idTurno": 1, "observaciones": "Sin paros"}
        with pytest.raises(ErrorNegocio, match="Solo un líder") as e:                  # el Operador no cierra
            cierre.cerrar(datos, u["Operador"], ahora=MANANA)
        assert e.value.status == 403
        with pytest.raises(ErrorNegocio, match="termina a las"):                        # turno todavía en curso
            cierre.cerrar(datos, u["Inspector"], ahora=datetime.combine(hoy, datetime.min.time()))
        with pytest.raises(ErrorNegocio, match="No hay producción"):
            cierre.cerrar({**datos, "idTurno": 2}, u["Inspector"], ahora=MANANA)
        with pytest.raises(ErrorNegocio, match="turno válido"):
            cierre.cerrar({**datos, "idTurno": 99}, u["Inspector"], ahora=MANANA)
        out = cierre.cerrar(datos, u["Inspector"], ahora=MANANA)
        assert out["codigo"].startswith("CT-") and out["codigo"].endswith("-T1")
        with pytest.raises(ErrorNegocio, match="ya está cerrado"):
            cierre.cerrar(datos, u["Gerente"], ahora=MANANA)
        rep = cierre.reporte(out["idReporte"])
        assert rep["ProduccionTotal"] == 20 and rep["observaciones"] == "Sin paros" and rep["cerro"] == "Ivan"
        assert cierre.pendientes_de_cierre(MANANA) == []
        assert b.query("SELECT Accion FROM Auditoria WHERE TablaAfectada = 'ReporteTurno'")[0]["Accion"] == "Cierre de turno"
        assert cierre.documento(out["idReporte"])[:4] == b"%PDF"
        ins, op = _cli(u["Inspector"]), _cli(u["Operador"])
        assert out["codigo"] in ins.get("/cierre").get_data(as_text=True)
        h = op.get(f"/cierre/{out['idReporte']}").get_data(as_text=True)
        assert "no se puede modificar" in h and "Solicitar una corrección" not in h
        h = ins.get(f"/cierre/{out['idReporte']}").get_data(as_text=True)
        assert "Solicitar una corrección" in h and "Historial de correcciones" in h
        r = op.get(f"/cierre/{out['idReporte']}/pdf")
        assert r.status_code == 200 and r.mimetype == "application/pdf" and r.data[:4] == b"%PDF"
        assert op.post("/api/cierre", json=datos).status_code == 403
        assert op.get("/cierre/9999").status_code == 404


def test_correcciones_de_cierre_requieren_supervisor_distinto():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        _turno_con_produccion(b, u)
        rid = cierre.cerrar({"fecha": date.today().isoformat(), "idTurno": 1, "observaciones": "ok"}, u["Inspector"], ahora=MANANA)["idReporte"]
        sol = lambda **kw: cierre.solicitar_correccion(rid, {"campo": "aprobadas", "valor": "7", "motivo": "Conteo erróneo", **kw}, u["Inspector"])
        with pytest.raises(ErrorNegocio, match="Solo un líder"):
            cierre.solicitar_correccion(rid, {"campo": "aprobadas", "valor": "7", "motivo": "x"}, u["Operador"])
        for malo in ({"campo": "nada"}, {"motivo": ""}, {"valor": "-3"}, {"valor": "abc"}, {"valor": "0"}):   # 0 = igual al actual
            with pytest.raises(ErrorNegocio):
                sol(**malo)
        s1 = sol()["idSolicitud"]
        with pytest.raises(ErrorNegocio, match="pendiente"):                            # no se duplican solicitudes
            sol()
        assert cierre.reporte(rid)["aprobadas"] == 0                                    # el cierre no cambia por pedirlo
        for quien in ("Operador", "Inspector"):                                         # solo el supervisor resuelve
            with pytest.raises(ErrorNegocio, match="Solo un supervisor"):
                cierre.resolver(s1, {"aprobar": True}, u[quien])
        s_ger = cierre.solicitar_correccion(rid, {"campo": "scrap", "valor": "2", "motivo": "Captura"}, u["Gerente"])["idSolicitud"]
        with pytest.raises(ErrorNegocio, match="tu propia solicitud"):                  # no autoriza la suya
            cierre.resolver(s_ger, {"aprobar": True}, u["Gerente"])
        with pytest.raises(ErrorNegocio, match="rechaza"):                              # el rechazo pide comentario
            cierre.resolver(s1, {"aprobar": False}, u["Gerente"])
        cierre.resolver(s1, {"aprobar": False, "comentario": "No coincide con Calidad"}, u["Gerente"])
        assert cierre.reporte(rid)["aprobadas"] == 0
        with pytest.raises(ErrorNegocio, match="ya fue rechazada"):
            cierre.resolver(s1, {"aprobar": True}, u["Gerente"])
        s2 = sol(valor="7")["idSolicitud"]                                              # autorización: cambia el dato
        cierre.resolver(s2, {"aprobar": True}, u["Gerente"])
        s3 = cierre.solicitar_correccion(rid, {"campo": "produccion", "valor": "30", "motivo": "Faltó un registro"}, u["Inspector"])["idSolicitud"]
        cierre.resolver(s3, {"aprobar": True}, u["Gerente"])
        rep = cierre.reporte(rid)
        assert rep["aprobadas"] == 7 and rep["ProduccionTotal"] == 30 and rep["variacion"] == 30 - config.OBJETIVO_TURNO_LINEA
        aud = b.query("SELECT accion, descripcion, motivo, idUsuario FROM auditoriaCierre ORDER BY id")
        assert len(aud) == 2 and aud[0]["accion"] == "Corrección" and "0 → 7" in aud[0]["descripcion"] and "Ivan" in aud[0]["descripcion"]
        assert aud[0]["motivo"] == "Conteo erróneo" and aud[0]["idUsuario"] == u["Gerente"]["id"]
        estados = [(s["etiqueta"], s["estado"]) for s in rep["solicitudes"]]
        assert ("Aprobadas", "Rechazada") in estados and ("Aprobadas", "Aprobada") in estados and ("Scrap", "Pendiente") in estados
        s4 = cierre.solicitar_correccion(rid, {"campo": "observaciones", "valor": "Paro de 10 min", "motivo": "Se omitió"}, u["Inspector"])["idSolicitud"]
        cierre.resolver(s4, {"aprobar": True}, u["Gerente"])
        assert cierre.reporte(rid)["observaciones"] == "Paro de 10 min"
        ger, ins = _cli(u["Gerente"]), _cli(u["Inspector"])
        h = ger.get(f"/cierre/{rid}").get_data(as_text=True)
        assert "La autoriza otro supervisor" in h and "Autorizar" in h and "No coincide con Calidad" in h
        assert 'data-resolver="' not in ins.get(f"/cierre/{rid}").get_data(as_text=True)
        assert _json(ins, f"/api/cierre/{rid}/correcciones", {"campo": "retrabajo", "valor": "4", "motivo": "Revisión"})[0] == 201
        assert _json(ins, f"/api/cierre/correcciones/{s_ger}/resolver", {"aprobar": True})[0] == 403
        assert _json(ger, f"/api/cierre/correcciones/{s_ger}/resolver", {"aprobar": True})[0] == 403    # es suya
        assert "Cierre de turno" in ger.get("/bitacora?area=Cierre+de+turno").get_data(as_text=True)
        assert cierre.documento(rid)[:4] == b"%PDF"


# ============================================================ #7 NF-01, #11 solo PDF
def test_operador_no_ve_el_acceso_a_nueva_inspeccion_y_si_el_inspector():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        op = _cli(u["Operador"]).get("/dashboard").get_data(as_text=True)
        assert "Verifica una unidad terminada" not in op and "+ Nueva inspección" not in op
        for rol in ("Inspector", "Gerente"):
            assert "Verifica una unidad terminada" in _cli(u[rol]).get("/dashboard").get_data(as_text=True)
        assert _cli(u["Operador"]).get("/calidad/inspeccion/identificacion").status_code == 403    # el servidor también lo impide
        assert "Cierre de turno" in op                                                              # y sí ve su menú de Cierre


def test_los_reportes_se_exportan_solo_en_pdf():
    from app import app
    assert not hasattr(comun, "xlsx_bytes")
    assert not any("xlsx" in r.rule or "excel" in r.rule.lower() for r in app.url_map.iter_rules())
    with bd_en_memoria() as b:
        u = _usuarios(b)
        h = _cli(u["Operador"]).get("/ensamble/historico").get_data(as_text=True)
        assert "Generar Reporte (PDF)" in h and "Excel" not in h
        r = _cli(u["Operador"]).get("/ensamble/historico/reporte")
        assert r.mimetype == "application/pdf" and r.data[:4] == b"%PDF"
    raiz = os.path.join(os.path.dirname(__file__), "..")
    for carpeta in ("templates", "static"):
        for nombre in os.listdir(os.path.join(raiz, carpeta)):
            txt = open(os.path.join(raiz, carpeta, nombre), encoding="utf-8").read()
            assert "Excel" not in txt and ".xlsx" not in txt, (carpeta, nombre)


# ============================================================ usuarios: alta, rol, contraseña (solo Gerente)
def test_gestion_de_usuarios_solo_gerente():
    with bd_en_memoria() as b:
        u = _usuarios(b)

        def sesion(rol):
            c = app.test_client()
            nombre = u[rol]["nombre"].lower()
            assert c.post("/login", data={"email": f"{nombre}@nova.mx", "password": "clave-" + u[rol]["nombre"]}).status_code == 302
            return c

        gerente, operador = sesion("Gerente"), sesion("Operador")
        alta = {"nombre": "Nuevo Op", "email": "nuevo@nova.mx", "password": "Segura123", "nivel": 1}
        # un Operador no puede dar de alta ni cambiar contraseñas
        assert operador.post("/api/configuracion/usuarios", json=alta).status_code == 403
        assert operador.post("/api/configuracion/password", json={"idUsuario": 1, "password": "Otra12345"}).status_code == 403
        # el Gerente sí
        r = gerente.post("/api/configuracion/usuarios", json=alta)
        assert r.status_code == 201 and r.get_json()["rol"] == "Operador"
        assert gerente.post("/api/configuracion/usuarios", json=alta).status_code == 409          # correo repetido
        assert gerente.post("/api/configuracion/usuarios", json={**alta, "email": "x@y.com", "password": "corta"}).status_code == 400
        assert gerente.post("/api/configuracion/usuarios", json={**alta, "email": "malo"}).status_code == 400
        # el nuevo usuario entra con su contraseña
        nuevo_id = r.get_json()["id"]
        assert app.test_client().post("/login", data={"email": "nuevo@nova.mx", "password": "Segura123"}).status_code == 302
        # cambio de contraseña: la anterior deja de servir y la auditoría no guarda la contraseña
        assert gerente.post("/api/configuracion/password", json={"idUsuario": nuevo_id, "password": "NuevaClave9"}).status_code == 200
        assert app.test_client().post("/login", data={"email": "nuevo@nova.mx", "password": "Segura123"}).status_code == 401
        assert app.test_client().post("/login", data={"email": "nuevo@nova.mx", "password": "NuevaClave9"}).status_code == 302
        aud = b.query("SELECT Accion, ValorAnterior, ValorNuevo, Motivo FROM Auditoria WHERE Categoria = 'Seguridad'")
        assert {a["Accion"] for a in aud} == {"Alta de usuario", "Cambio de contraseña"}
        assert not any("NuevaClave9" in str(v) or "Segura123" in str(v) for a in aud for v in a.values())
        assert gerente.post("/api/configuracion/password", json={"idUsuario": 9999, "password": "NuevaClave9"}).status_code == 404
        assert gerente.post("/api/configuracion/password", json={"idUsuario": nuevo_id, "password": "x"}).status_code == 400
        # la pantalla de Configuración muestra los formularios
        html = gerente.get("/configuracion").get_data(as_text=True)
        assert "btnCrearUsuario" in html and "btnCambiarPass" in html and "Sonido de Alerta" not in html


def test_rol_se_relee_de_la_bd_en_cada_peticion():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        c = app.test_client()
        c.post("/login", data={"email": "ivan@nova.mx", "password": "clave-Ivan"})            # Inspector
        assert c.get("/calidad/indicadores").status_code == 200
        id_op = b.query("SELECT id FROM Rol WHERE Rol = 'Operador'")[0]["id"]
        b.execute("DELETE FROM UsuarioRol WHERE idUsuario = ?", (u["Inspector"]["id"],))
        b.insert("UsuarioRol", "id", {"idRol": id_op, "idUsuario": u["Inspector"]["id"]})
        assert c.get("/calidad/indicadores").status_code == 403                                 # sin volver a iniciar sesión


def test_registro_publico_solo_para_el_primer_gerente():
    with bd_en_memoria() as b:
        c = app.test_client()
        assert "REGISTRARSE" in c.get("/").get_data(as_text=True)                               # BD vacía: se puede crear el primer usuario
        r = c.post("/register", data={"nombre": "Primero", "email": "primero@nova.mx", "password": "Primera123"})
        assert r.status_code == 302
        assert b.query("SELECT r.Rol FROM UsuarioRol ur JOIN Rol r ON r.id = ur.idRol")[0]["Rol"] == "Gerente"
        c2 = app.test_client()
        assert c2.post("/register", data={"nombre": "Otro", "email": "otro@nova.mx", "password": "Otra12345"}).status_code == 403
        assert "REGISTRARSE" not in c2.get("/").get_data(as_text=True)


# ============================================================ pulido
def test_codigo128_y_etiqueta_impresa():
    from services.codigo128 import _PATRONES, _simbolos, codigo128_svg
    assert len(_PATRONES) == 107 and all(sum(map(int, p)) == (13 if i == 106 else 11) for i, p in enumerate(_PATRONES))
    assert _simbolos("PJJ123C")[-2] == 55 and "<rect" in codigo128_svg("CJ-2026-010")        # suma de control Code128-B

    with bd_en_memoria() as b:
        u = _usuarios(b)
        piezas = _piezas(b, u, 3)
        for p in piezas:
            pruebas.registrar({"serie": p, **TODO_OK}, u["Operador"])
        c = app.test_client()
        c.post("/login", data={"email": "omar@nova.mx", "password": "clave-Omar"})
        assert c.get("/empaque/historico").status_code == 200
        assert c.post("/api/empaque/cajas/999/impresa").status_code == 404


def test_pie_de_pagina_muestra_el_turno_real():
    with bd_en_memoria() as b:
        _usuarios(b)
        c = app.test_client()
        c.post("/login", data={"email": "gabriela@nova.mx", "password": "clave-Gabriela"})
        for url in ("/configuracion", "/ensamble/registro", "/produccion/ordenes", "/produccion/detalles"):
            html = c.get(url).get_data(as_text=True)
            assert "L1 / L2 / L3 · T" in html and "{{" not in html, url
