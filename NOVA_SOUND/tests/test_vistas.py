"""Cada pantalla nueva se renderiza (HTTP 200) con datos reales de la BD de pruebas, y las acciones
de la API funcionan de punta a punta con sesión y permisos por rol."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from app import app  # noqa: E402
from sqlite_bd import bd_en_memoria  # noqa: E402
from test_modulos import CONF, TODO_OK, _piezas, _usuarios  # noqa: E402


def _cli(usuario):
    app.config["TESTING"] = True
    c = app.test_client()
    with c.session_transaction() as s:
        s["usuario"] = {"id": usuario["id"], "email": "x@y.z", "nombre": usuario["nombre"], "rol": usuario["rol"]}
    return c


def _json(c, url, datos):
    r = c.post(url, json=datos)
    return r.status_code, r.get_json()


def test_vistas_pruebas():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        s1, s2 = _piezas(b, u, 2)
        c = _cli(u["Inspector"])
        r = c.get("/pruebas/registro")
        assert r.status_code == 200, r.data[:300]
        h = r.get_data(as_text=True)
        assert s1 in h and "Guardar resultado de la prueba" in h and "Pendientes: 2" in h
        assert c.get(f"/pruebas/registro?unidad={s2}&serie=NSP").status_code == 200
        st, j = _json(c, "/api/pruebas/registro", {"serie": s1, **TODO_OK})
        assert st == 201 and j["redirect"].endswith(s1)
        assert s1 in c.get(j["redirect"]).get_data(as_text=True)
        st, j = _json(c, "/api/pruebas/registro", {"serie": s2, **{**TODO_OK, "audio": False}})
        assert st == 201 and j["resultado"] == "Fallida" and j["redirect"] is None
        st, j = _json(c, "/api/pruebas/registro", {"serie": "NO-EXISTE", **TODO_OK})
        assert st == 404
        assert "Reingreso" in c.get("/pruebas/registro").get_data(as_text=True)


def _aprobar(b, series):
    for s in series:
        b.execute("UPDATE Pieza SET idEstado = (SELECT idEstado FROM EstadoPieza WHERE Estado='Aprobada') WHERE numSerie = ?", (s,))


def test_vistas_empaque():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        s1, s2, s3 = _piezas(b, u, 3)
        _aprobar(b, [s1, s2])
        c = _cli(u["Operador"])
        h = c.get("/empaque/escaneo").get_data(as_text=True)
        assert "La caja está vacía" in h and "0 DE 8" in h
        st, j = _json(c, "/api/empaque/unidades", {"serie": s1})
        assert st == 201 and j["caja"].startswith("CJ-")
        st, j = _json(c, "/api/empaque/unidades", {"serie": s3})
        assert st == 409                                         # s3 no está liberada
        st, j = _json(c, "/api/empaque/unidades", {"serie": s2})
        h = c.get("/empaque/escaneo").get_data(as_text=True)
        assert s1 in h and s2 in h and "2 DE 8" in h and "Liberar Caja" in h
        caja_id = j["idCaja"]
        r = c.get(f"/empaque/etiqueta/{caja_id}")
        assert r.status_code == 200 and "2/8 UNIDADES REGISTRADAS" in r.get_data(as_text=True)
        assert _json(c, f"/api/empaque/cajas/{caja_id}/liberar", {})[0] == 200
        h = c.get("/empaque/historico").get_data(as_text=True)
        assert "Detalles" in h and "2/8" in h and "Almacén" in h
        assert c.get("/empaque/historico?desde=2000-01-01&cliente=1&modelo=3").status_code == 200
        assert c.get("/empaque/historico?desde=basura").status_code == 400
        h = c.get(f"/empaque/cajas/{caja_id}").get_data(as_text=True)
        assert s1 in h and "EN ALMACÉN" in h and "Solicitar Reapertura" in h
        codigo = h.split("DETALLE COMPLETO DE CAJA: ")[1].split("<")[0]
        h = c.get(f"/empaque/reapertura?caja={codigo}").get_data(as_text=True)
        assert codigo in h and "Autorizar" in h
        assert "no es válida" in _json(c, "/api/empaque/reapertura", {"caja": codigo, "motivo": "x", "clave": "mala"})[1]["error"]
        st, j = _json(c, "/api/empaque/reapertura", {"caja": codigo, "motivo": "Pieza dañada", "clave": "clave-Gabriela"})
        assert st == 200 and j["autorizo"] == "Gabriela"
        assert "Pieza dañada" in c.get("/empaque/reapertura").get_data(as_text=True)
        assert "no existe" in c.get("/empaque/reapertura?caja=CJ-2026-999").get_data(as_text=True).lower()
        # permisos: un Inspector no entra a Empaque
        assert _cli(u["Inspector"]).get("/empaque/escaneo").status_code == 403
        assert _cli(u["Inspector"]).post("/api/empaque/unidades", json={"serie": s1}).status_code == 403


def test_vistas_calidad():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        s1, s2, s3 = _piezas(b, u, 3)
        ins = _cli(u["Inspector"])
        for s in (s1, s2):
            _json(ins, "/api/pruebas/registro", {"serie": s, **TODO_OK})
        # identificación: sin serie, con serie válida y con una unidad todavía no inspeccionable
        assert ins.get("/calidad/inspeccion/identificacion").status_code == 200
        h = ins.get(f"/calidad/inspeccion/identificacion?serie={s1}").get_data(as_text=True)
        assert "NS-PRO" in h and "Continuar a verificaciones" in h and "verificaciones?serie=" in h
        h = ins.get(f"/calidad/inspeccion/identificacion?serie={s3}").get_data(as_text=True)
        assert "No se puede inspeccionar" in h
        assert ins.get("/calidad/inspeccion/verificaciones?serie=NOEXISTE").status_code == 404
        h = ins.get(f"/calidad/inspeccion/verificaciones?serie={s1}").get_data(as_text=True)
        assert "Liberar unidad" in h and "Conexión Bluetooth" in h
        # s1: 7/7 -> liberada y redirige a trazabilidad
        st, j = _json(ins, "/api/calidad/inspecciones", {"serie": s1, "controles": CONF})
        assert st == 201 and j["liberada"] and j["redirect"].endswith(s1)
        h = ins.get(j["redirect"]).get_data(as_text=True)
        assert "Liberación de Calidad" in h and "Prueba funcional conforme" in h and "Ensamble completado" in h
        # s2: falla -> defectos -> disposición
        st, j = _json(ins, "/api/calidad/inspecciones", {"serie": s2, "controles": {**CONF, "Carga": "No conforme"}})
        assert st == 201 and not j["liberada"] and "defectos" in j["redirect"]
        h = ins.get(j["redirect"]).get_data(as_text=True)
        assert "Catálogo de causas" in h and "CAU-014" in h and "Guardar hallazgo y disposición" in h
        st, j2 = _json(ins, "/api/calidad/disposicion", {"serie": s2, "inspeccion": str(j["idInspeccion"]), "disposicion": "Scrap", "motivo": "Daño irreparable", "clave": "clave-Gabriela",
                                                           "hallazgos": [{"tipo": "No carga", "causa": "CAU-021", "gravedad": "Mayor", "estatus": "Abierto", "descripcion": "Sin carga"}]})
        assert st == 201 and j2["estado"] == "Scrap"
        assert _json(ins, "/api/calidad/disposicion", {"serie": s2, "disposicion": "Scrap", "motivo": "x", "clave": "clave-Gabriela", "hallazgos": []})[0] in (400, 409)
        # consultas
        h = ins.get("/calidad/indicadores").get_data(as_text=True)
        assert "Inspeccionadas" in h and "No carga" in h and "Scrap" in h
        assert ins.get("/calidad/indicadores?fecha=2026-01-01&turno=2").status_code == 200
        h = ins.get("/calidad/bitacora").get_data(as_text=True)
        assert "Liberar unidad" in h and "Registrar disposición" in h
        assert ins.get(f"/calidad/bitacora?serie={s2}&accion=Registrar+disposición&desde=2000-01-01").status_code == 200
        h = ins.get("/calidad/historial").get_data(as_text=True)
        assert s1 in h and s2 in h and "unidades ·" in h
        h = ins.get("/calidad/historial?estado=Scrap&modelo=3&linea=1&lote=LT").get_data(as_text=True)
        assert s2 in h and s1 not in h
        # permisos
        assert _cli(u["Operador"]).get("/calidad/indicadores").status_code == 403
        assert _cli(u["Operador"]).post("/api/calidad/inspecciones", json={}).status_code == 403
        assert _cli(u["Gerente"]).get("/calidad/historial").status_code == 200


def test_vistas_embarque():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        s1, s2 = _piezas(b, u, 2)
        _aprobar(b, [s1, s2])
        op = _cli(u["Operador"])
        for s in (s1, s2):
            _json(op, "/api/empaque/unidades", {"serie": s})
        caja = b.query("SELECT id FROM cajasAlmacen")[0]["id"]
        _json(op, f"/api/empaque/cajas/{caja}/liberar", {})
        g = _cli(u["Gerente"])
        h = g.get("/embarque").get_data(as_text=True)
        assert "1 caja lista" in h and "Cerrar embarque" in h and "No hay embarques" in h
        cli = b.query("SELECT idCliente FROM Cliente")[0]["idCliente"]
        st, j = _json(g, "/api/embarque/envios", {"cliente": cli, "cajas": [caja]})
        assert st == 201 and j["folio"].startswith("EMB-")
        h = g.get("/embarque").get_data(as_text=True)
        assert j["folio"] in h and "Registrar salida" in h and "PED-" in h and "Pendientes · 1" in h
        st, d = _json(g, f"/api/embarque/envios/{j['idEnvio']}/estado", {"estado": "Enviado"})
        assert st == 400                                         # falta la guía
        assert _json(g, f"/api/embarque/envios/{j['idEnvio']}/estado", {"estado": "Enviado", "guia": "EST-77"})[0] == 200
        h = g.get("/embarque?estado=Realizado").get_data(as_text=True)
        assert "EST-77" in h and "Marcar entregado" in h
        assert g.get("/embarque?estado=Pendiente&cliente=1&q=EMB&desde=2000-01-01").status_code == 200
        det = g.get(f"/api/embarque/envios/{j['idEnvio']}").get_json()
        assert det["cajas"][0]["series"] and det["guia"] == "EST-77"
        assert _json(g, f"/api/embarque/envios/{j['idEnvio']}/estado", {"estado": "Entregado"})[0] == 200
        assert "Entregado" in g.get("/embarque").get_data(as_text=True)
        # solo Gerente
        assert _cli(u["Operador"]).get("/embarque").status_code == 403
        assert _cli(u["Inspector"]).post("/api/embarque/envios", json={"cajas": [1]}).status_code == 403
