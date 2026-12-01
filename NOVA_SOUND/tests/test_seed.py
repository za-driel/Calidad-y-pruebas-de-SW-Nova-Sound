"""El seed demo corre de punta a punta con los servicios reales (sobre SQLite) y deja datos coherentes."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

import seed_demo  # noqa: E402
from app import app  # noqa: E402
from services import usuarios  # noqa: E402
from sqlite_bd import bd_en_memoria  # noqa: E402


def test_admin_y_login():
    with bd_en_memoria():
        with app.app_context():
            _u, msg = seed_demo.asegurar_admin()
            assert "creado" in msg
            u = usuarios.autenticar("Administrador", "Admin1")
            assert u and u["rol"] == "Gerente" and u["nombre"] == "Administrador"
            assert usuarios.autenticar("administrador", "otra") is None
            _u, msg = seed_demo.asegurar_admin()          # idempotente
            assert "ya existía" in msg
            assert len(usuarios.listar()) == 1


def test_poblar_demo_100_piezas():
    with bd_en_memoria() as b:
        with app.app_context():
            seed_demo.asegurar_admin()
            r = seed_demo.poblar_demo(volumen=False)
            assert r["piezas"] == 100 and r["pedidos"] == 8
            estados = {x["Estado"]: x["n"] for x in b.query(
                "SELECT e.Estado, COUNT(*) AS n FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado GROUP BY e.Estado")}
            assert sum(estados.values()) == 100
            for est in ("Ensamblada", "Pruebas Funcionales", "Aprobada", "En retención", "En retrabajo", "Scrap",
                        "Empacada", "Embarcada"):
                assert estados.get(est, 0) > 0, (est, estados)
            assert b.query("SELECT COUNT(*) AS n FROM Usuario")[0]["n"] == 8
            envios = {x["estado"] for x in b.query("SELECT estado FROM Envio")}
            assert envios == {"Pendiente", "Enviado", "Entregado"}
            assert b.query("SELECT COUNT(*) AS n FROM Auditoria")[0]["n"] > 100
            # fechas repartidas en varios días (no todo "hoy")
            assert len({str(x["f"])[:10] for x in b.query("SELECT FechaCreacion AS f FROM Pieza")}) >= 6
            # el panel y las pantallas principales renderizan con estos datos
            # cierres de turno de ejemplo: cerrados, con correcciones autorizada / rechazada / pendiente
            assert r["cierres"] >= 3
            assert {x["estado"] for x in b.query("SELECT estado FROM SolicitudCorreccion")} == {"Aprobada", "Rechazada", "Pendiente"}
            assert b.query("SELECT COUNT(*) AS n FROM auditoriaCierre")[0]["n"] == 1
            c = app.test_client()
            c.post("/login", data={"email": "Administrador", "password": "Admin1"})
            for url in ("/cierre", "/cierre/1", "/cierre/1/pdf", "/bitacora?area=Cierre+de+turno", "/dashboard", "/produccion/ordenes", "/ensamble/historico", "/pruebas/registro", "/calidad/indicadores",
                        "/calidad/historial", "/calidad/bitacora", "/empaque/historico", "/embarque", "/configuracion"):
                assert c.get(url).status_code == 200, url


def test_cargar_env():
    import tempfile, pathlib
    tmp_path = pathlib.Path(tempfile.mkdtemp())
    import config
    clave = "NS_PRUEBA_ENV"
    os.environ.pop(clave, None)
    os.environ["NS_PRUEBA_ENV_2"] = "ya-definida"
    f = tmp_path / ".env"
    f.write_text(f'# comentario\n{clave}="valor con espacios"\nNS_PRUEBA_ENV_2=otra\n\nlinea-sin-igual\n', encoding="utf-8")
    config._cargar_env(f)
    assert os.environ[clave] == "valor con espacios"
    assert os.environ["NS_PRUEBA_ENV_2"] == "ya-definida"       # lo ya definido en la terminal manda
    os.environ.pop(clave); os.environ.pop("NS_PRUEBA_ENV_2")


def test_auditoria_cambios_de_ux():
    """Pantallas y flujos pedidos en la auditoría (con datos demo reales)."""
    with bd_en_memoria() as b:
        with app.app_context():
            seed_demo.asegurar_admin()
            seed_demo.poblar_demo(volumen=False)
        c = app.test_client()
        c.post("/login", data={"email": "Administrador", "password": "Admin1"})

        def ok(url):
            r = c.get(url)
            assert r.status_code == 200, (url, r.status_code)
            return r

        # General: reloj con turno y footer sin "Bocinas Bluetooth"
        html = ok("/dashboard").get_data(as_text=True)
        assert 'id="navReloj"' in html and "Bocinas Bluetooth" not in html
        assert "Dashboard Inicio" in html and "Calidad Final | L1" not in html
        # Inicio: registros abiertos por área + pendientes clicables + historial/bitácora
        assert "open-area" in html and "Retomar un registro abierto" in html
        assert "/pruebas/registro?estado=Retrabajo" in html and "/calidad/historial?estado=" in html
        assert 'href="/historial"' in html and 'href="/bitacora"' in html
        h = ok("/historial").get_data(as_text=True)
        assert "Ensamble · registros" in h and "Embarque · envíos" in h
        bt = ok("/bitacora").get_data(as_text=True)
        assert "Registro de ensamble" in bt
        assert "Prueba funcional" in ok("/bitacora?area=Pruebas").get_data(as_text=True)
        assert "Alta de pedido" in ok("/bitacora?area=Producción").get_data(as_text=True)
        # Producción: filas por página, lista de pedidos, lista de clientes
        assert ok("/produccion/ordenes").get_data(as_text=True).count("<tr><td>OP-") == 11     # antes solo 5
        assert ok("/produccion/ordenes?filas=10").get_data(as_text=True).count("<tr><td>OP-") == 10
        assert 'name="filas"' in ok("/produccion/detalles").get_data(as_text=True)
        gp = ok("/produccion/grafico-pedido").get_data(as_text=True)
        assert "<select" in gp and "Walmart de México" in gp
        co = ok("/produccion/crear-orden").get_data(as_text=True)
        assert 'id="fClienteSel"' in co and "Nuevo cliente" in co and "btnDetalle" not in co
        # Ensamble: PDF, filtro por línea, lista de órdenes activas
        r = ok("/ensamble/historico/reporte?linea=1")
        assert r.mimetype == "application/pdf" and r.data.startswith(b"%PDF")
        assert r.data != ok("/ensamble/historico/reporte").data
        assert ok("/produccion/documento/pedido?lote=LT-" + b.query("SELECT lote FROM OrdenProduccion")[0]["lote"].split("LT-")[1]).data.startswith(b"%PDF")
        assert ok("/produccion/documento/global?tipo=colores").data.startswith(b"%PDF")
        assert 'name="linea"' in ok("/ensamble/historico").get_data(as_text=True)
        reg = ok("/ensamble/registro").get_data(as_text=True)
        assert '<select class="input-field select-field" id="fOrden"' in reg and "faltan" in reg
        # Pruebas: estados, lote, retrabajo con prioridad
        lote = b.query("SELECT lote FROM OrdenProduccion ORDER BY idOrden")[5]["lote"]            # pedido con unidades en retrabajo
        pr = ok("/pruebas/registro").get_data(as_text=True)
        assert "Órdenes de retrabajo" in pr and "Prioridad" in pr
        assert pr.index("Retrabajo</span>") < pr.index("Pendiente</span>")       # retrabajo antes que pendientes
        assert "Revisado" in ok("/pruebas/registro?estado=Revisado").get_data(as_text=True)
        for est in ("Pendiente", "Retrabajo", "Todos"):
            ok("/pruebas/registro?estado=" + est)
        assert lote in ok("/pruebas/registro?lote=" + lote).get_data(as_text=True)
        # Calidad: menú del área y listas de lote / serie
        for url in ("/calidad/indicadores", "/pruebas/registro", "/empaque/historico", "/embarque"):
            assert "areaMenuToggle" in ok(url).get_data(as_text=True), url
        lotes_ins = b.query("SELECT DISTINCT o.lote FROM Pieza p JOIN OrdenProduccion o ON o.idOrden = p.idOrden "
                            "JOIN EstadoPieza e ON e.idEstado = p.idEstado WHERE e.Estado = 'Pruebas Funcionales'")
        assert lotes_ins
        ident = ok("/calidad/inspeccion/identificacion?lote=" + lotes_ins[0]["lote"]).get_data(as_text=True)
        assert 'id="selLote"' in ident and "<datalist" in ident and "<option value=\"NS" in ident
        serie = b.query("SELECT p.numSerie FROM Pieza p JOIN OrdenProduccion o ON o.idOrden = p.idOrden WHERE o.lote = ? "
                        "AND p.idEstado = (SELECT idEstado FROM EstadoPieza WHERE Estado = 'Pruebas Funcionales')", (lotes_ins[0]["lote"],))[0]["numSerie"]
        assert lotes_ins[0]["lote"] in ok(f"/calidad/inspeccion/identificacion?serie={serie}").get_data(as_text=True)


def test_seed_volumen_50_por_tabla():
    """RF-D09: las tablas de movimiento quedan con al menos 50 registros."""
    with bd_en_memoria() as b:
        with app.app_context():
            seed_demo.asegurar_admin()
            seed_demo.poblar_demo()
            n = seed_demo.contar()
        for tabla in ("Usuario", "Cliente", "Pedido", "DetallePedido", "OrdenProduccion", "Produccion", "ProduccionTurno",
                      "Pieza", "Ensamble", "PruebaFuncional", "DetalleDefecto", "InspeccionCalidad", "HallazgoCalidad",
                      "DisposicionPieza", "cajasAlmacen", "Embarque", "Envio", "ReporteTurno", "SolicitudCorreccion",
                      "auditoriaCierre", "Auditoría"):
            assert n[tabla] >= 50, (tabla, n[tabla])
