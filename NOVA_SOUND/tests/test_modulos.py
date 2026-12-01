"""Flujo completo de los módulos nuevos sobre una BD SQLite con el esquema real:
Ensamble -> Pruebas funcionales -> Calidad Final -> Empaque -> Embarque (+ reapertura y trazabilidad)."""
import os
import sys
from datetime import date, datetime

import pytest
from werkzeug.security import generate_password_hash

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

import config  # noqa: E402
from services import ErrorNegocio, calidad, embarque, empaque, pruebas  # noqa: E402
from sqlite_bd import bd_en_memoria  # noqa: E402


def _usuarios(b):
    ids = {}
    for nombre, rol in (("Gabriela", "Gerente"), ("Ivan", "Inspector"), ("Omar", "Operador")):
        uid = b.insert("Usuario", "id", {"Usuario": f"{nombre.lower()}@nova.mx", "Contrasena": generate_password_hash("clave-" + nombre),
                                         "Nombre": nombre})
        b.insert("UsuarioRol", "id", {"idRol": b.query("SELECT id FROM Rol WHERE Rol = ?", (rol,))[0]["id"], "idUsuario": uid})
        ids[rol] = {"id": uid, "nombre": nombre, "rol": rol}
    return ids


def _piezas(b, u, n=3, modelo="NS-PRO", cliente="Walmart"):
    """Pedido + orden + n piezas 'Ensamblada' (como las deja el módulo de Ensamble)."""
    mid = b.query("SELECT id FROM Modelo WHERE Nombre = ?", (modelo,))[0]["id"]
    cli = b.query("SELECT idCliente FROM Cliente WHERE NombreCliente = ?", (cliente,))
    cid = cli[0]["idCliente"] if cli else b.insert("Cliente", "idCliente", {"NombreCliente": cliente, "TipoCliente": "Mayorista"})
    ahora = datetime.now()
    ped = b.insert("Pedido", "idPedido", {"ClienteID": cid, "FechaPedido": ahora, "Estado": "En proceso", "FechaCompromiso": date.today()})
    det = b.insert("DetallePedido", "idDetalle", {"idPedido": ped, "idModelo": mid, "Color": "Azul", "CantidadSolicitada": n})
    orden = b.insert("OrdenProduccion", "idOrden", {"idDetalle": det, "idTurno": 1, "CantidadObjetivo": n, "FechaCompromiso": date.today(),
                                                    "Estado": "En proceso", "idUsuarioCreador": u["Gerente"]["id"], "idLinea": 1, "lote": "LT-1"})
    prod = b.insert("Produccion", "idProduccion", {"idOrden": orden, "CantidadProducida": n, "idUsuarioOperador": u["Operador"]["id"],
                                                   "idTurno": 1, "idLinea": 1, "idValidador": u["Operador"]["id"]})
    est = b.query("SELECT idEstado FROM EstadoPieza WHERE Estado = 'Ensamblada'")[0]["idEstado"]
    series = []
    for i in range(n):
        serie = f"NSP-261118-{orden:02d}{i:03d}"
        pid = b.insert("Pieza", "idPieza", {"idOrden": orden, "idDetalle": det, "idEstado": est, "FechaCreacion": ahora, "numSerie": serie})
        b.insert("Ensamble", "idEnsamble", {"idProduccion": prod, "idPieza": pid, "FechaEnsamble": ahora, "Ensamblado": 1})
        series.append(serie)
    return series


TODO_OK = {"encendido": True, "audio": True, "carga": True, "bluetooth": True}
CONF = {c: "Conforme" for c, _e, _d in config.CONTROLES_CALIDAD}


def _estado(b, serie):
    return b.query("SELECT e.Estado AS e FROM Pieza p JOIN EstadoPieza e ON e.idEstado = p.idEstado WHERE p.numSerie = ?", (serie,))[0]["e"]


def test_flujo_completo():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        s1, s2, s3 = _piezas(b, u, 3)

        # --- Pruebas funcionales
        filas, info = pruebas.pendientes({}, 1)
        assert info["total"] == 3 and filas[0]["estado"] == "Ensamblada"
        assert pruebas.contadores()["pendientes"] == 3
        r = pruebas.registrar({"serie": s1, **TODO_OK}, u["Inspector"])
        assert r["resultado"] == "Aprobada" and _estado(b, s1) == "Pruebas Funcionales"
        r = pruebas.registrar({"serie": s2, **{**TODO_OK, "carga": False}}, u["Inspector"])
        assert r["resultado"] == "Fallida" and _estado(b, s2) == "En retrabajo"
        assert b.query("SELECT fallo FROM DetalleDefecto")[0]["fallo"] == "Carga"
        with pytest.raises(ErrorNegocio):                       # ya no está pendiente
            pruebas.registrar({"serie": s1, **TODO_OK}, u["Inspector"])
        assert pruebas.contadores()["aprobadas"] == 1 and pruebas.contadores()["rechazadas"] == 1
        assert pruebas.datos_etiqueta(s1)["resultado"] == "Aprobada"
        # reingreso: la unidad en retrabajo vuelve a la cola
        assert [f["reingreso"] for f in pruebas.pendientes({"serie": s2}, 1)[0]] == [True]

        # --- Calidad: s1 conforme -> liberada
        with pytest.raises(ErrorNegocio):                       # s3 sigue 'Ensamblada': no inspeccionable
            calidad.unidad_para_inspeccion(s3)
        r = calidad.registrar_inspeccion({"serie": s1, "controles": CONF}, u["Inspector"])
        assert r["liberada"] and _estado(b, s1) == "Aprobada"
        # s3: pasa pruebas, falla calidad, disposición En retención
        pruebas.registrar({"serie": s3, **TODO_OK}, u["Inspector"])
        r = calidad.registrar_inspeccion({"serie": s3, "controles": {**CONF, "Apariencia": "No conforme"}}, u["Inspector"])
        assert r["resultado"] == "Fallida" and _estado(b, s3) == "Pruebas Funcionales"
        with pytest.raises(ErrorNegocio):                       # sin hallazgos no hay disposición
            calidad.registrar_disposicion({"serie": s3, "disposicion": "En retención", "motivo": "x", "hallazgos": []}, u["Inspector"])
        h = {"tipo": "Rayón", "causa": "CAU-033", "gravedad": "Menor", "estatus": "Abierto", "descripcion": "Rayón en carcasa"}
        calidad.registrar_disposicion({"serie": s3, "disposicion": "En retención", "motivo": "Revisar", "hallazgos": [h],
                                         "clave": "clave-Gabriela"}, u["Inspector"])
        assert _estado(b, s3) == "En retención" and calidad.hallazgos_abiertos(b.query("SELECT idPieza FROM Pieza WHERE numSerie=?", (s3,))[0]["idPieza"]) == 1
        # reinspección conforme exige confirmar el cierre del hallazgo
        with pytest.raises(ErrorNegocio):
            calidad.registrar_inspeccion({"serie": s3, "controles": CONF}, u["Inspector"])
        r = calidad.registrar_inspeccion({"serie": s3, "controles": CONF, "cerrar_hallazgos": True}, u["Inspector"])
        assert r["liberada"] and _estado(b, s3) == "Aprobada"
        assert b.query("SELECT estatus FROM HallazgoCalidad")[0]["estatus"] == "Cerrado"

        ind = calidad.indicadores(None, None)
        assert ind["inspeccionadas"] == 2 and ind["aprobadas"] == 2 and ind["total_hallazgos"] == 1
        filas, _ = calidad.bitacora({}, 1)
        assert {f["Accion"] for f in filas} >= {"Liberar unidad", "Registrar disposición", "Registrar inspección"}
        filas, info, res = calidad.historial({"estado": "Aprobada"}, 1)
        assert info["total"] == 2 and res["aprobadas"] == 2
        t = calidad.trazabilidad(s3)
        assert t["pieza"]["estado"] == "Aprobada" and len(t["eventos"]) >= 6

        # --- Empaque
        assert empaque.caja_activa(u["Operador"]["id"]) is None
        with pytest.raises(ErrorNegocio):                       # s2 sigue en retrabajo
            empaque.agregar_unidad(s2, u["Operador"])
        r1 = empaque.agregar_unidad(s1, u["Operador"])
        empaque.agregar_unidad(s3.lower(), u["Operador"])       # acepta minúsculas
        with pytest.raises(ErrorNegocio):                       # ya empacada
            empaque.agregar_unidad(s1, u["Operador"])
        caja = empaque.caja_activa(u["Operador"]["id"])
        res = empaque.resumen_caja(caja)
        assert res["cantidad"] == 2 and res["modelo"] == "NS-PRO" and caja["codigo"].startswith("CJ-")
        empaque.quitar_unidad(s3, u["Operador"])
        assert _estado(b, s3) == "Aprobada" and empaque.resumen_caja(caja)["cantidad"] == 1
        empaque.agregar_unidad(s3, u["Operador"])
        assert empaque.liberar_caja(r1["idCaja"], u["Operador"])["unidades"] == 2
        assert empaque.caja_por_id(r1["idCaja"])["estatus"] == "Cerrada"
        filas, _ = empaque.historico({}, 1)
        assert filas[0]["cantidad"] == 2 and filas[0]["ubicacion"] == "Almacén"
        assert len(empaque.movimientos(empaque.caja_por_id(r1["idCaja"]), res)) >= 2
        # reapertura: clave inválida / válida
        with pytest.raises(ErrorNegocio):
            empaque.reabrir_caja({"caja": caja["codigo"], "motivo": "Pieza dañada", "clave": "mala"}, u["Operador"])
        r = empaque.reabrir_caja({"caja": caja["codigo"], "motivo": "Pieza dañada", "clave": "clave-Gabriela"}, u["Operador"])
        assert r["autorizo"] == "Gabriela" and empaque.bitacora_reaperturas()[0]["motivo"] == "Pieza dañada"
        empaque.liberar_caja(r1["idCaja"], u["Operador"])

        # --- Embarque
        disp = embarque.cajas_disponibles()
        assert len(disp) == 1 and disp[0]["piezas"] == 2
        cli = disp[0]["idCliente"]
        e = embarque.crear_envio({"cliente": cli, "cajas": [disp[0]["id"]]}, u["Gerente"])
        with pytest.raises(ErrorNegocio):                       # la caja ya tiene embarque
            embarque.crear_envio({"cliente": cli, "cajas": [disp[0]["id"]]}, u["Gerente"])
        filas, info, c = embarque.consulta({"estado": "Pendiente"}, 1)
        assert c["pendientes"] == 1 and filas[0]["piezas"] == 2 and filas[0]["pedidos"].startswith("PED-")
        with pytest.raises(ErrorNegocio):                       # falta la guía
            embarque.cambiar_estado(e["idEnvio"], {"estado": "Enviado"}, u["Gerente"])
        embarque.cambiar_estado(e["idEnvio"], {"estado": "Enviado", "guia": "EST-1"}, u["Gerente"])
        assert _estado(b, s1) == "Embarcada" and empaque.caja_por_id(r1["idCaja"])["estatus"] == "Enviada"
        embarque.cambiar_estado(e["idEnvio"], {"estado": "Entregado"}, u["Gerente"])
        filas, _, c = embarque.consulta({"estado": "Realizado"}, 1)
        assert c["realizados"] == 1 and filas[0]["realizado"] and embarque.detalle(e["idEnvio"])["cajas"][0]["series"]
        # historial de calidad ya muestra el ID de envío
        assert calidad.historial({"serie": s1}, 1)[0][0]["envio"] == e["folio"]


def test_caja_exige_mismo_modelo_y_cliente_y_capacidad():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        a = _piezas(b, u, 2, "NS-PRO", "Walmart")
        c = _piezas(b, u, 1, "NS-MINI", "Costco")
        for s in a + c:
            b.execute("UPDATE Pieza SET idEstado = (SELECT idEstado FROM EstadoPieza WHERE Estado='Aprobada') WHERE numSerie = ?", (s,))
        empaque.agregar_unidad(a[0], u["Operador"])
        with pytest.raises(ErrorNegocio, match="NS-MINI"):
            empaque.agregar_unidad(c[0], u["Operador"])
        for i in range(config.CAPACIDAD_CAJA - 1):               # llenar hasta la capacidad
            s = _piezas(b, u, 1, "NS-PRO", "Walmart")[0]
            b.execute("UPDATE Pieza SET idEstado = (SELECT idEstado FROM EstadoPieza WHERE Estado='Aprobada') WHERE numSerie = ?", (s,))
            empaque.agregar_unidad(s, u["Operador"])
        with pytest.raises(ErrorNegocio, match="capacidad"):
            empaque.agregar_unidad(a[1], u["Operador"])


def test_envio_no_mezcla_clientes():
    with bd_en_memoria() as b:
        u = _usuarios(b)
        ids = []
        for cli in ("Walmart", "Costco"):
            s = _piezas(b, u, 1, "NS-PRO", cli)[0]
            b.execute("UPDATE Pieza SET idEstado = (SELECT idEstado FROM EstadoPieza WHERE Estado='Aprobada') WHERE numSerie = ?", (s,))
            op = {**u["Operador"], "id": u["Operador"]["id"]}
            ids.append(empaque.agregar_unidad(s, op)["idCaja"])
            empaque.liberar_caja(ids[-1], op)
        primero = embarque.cajas_disponibles()[0]["idCliente"]
        with pytest.raises(ErrorNegocio, match="otro cliente"):
            embarque.crear_envio({"cliente": primero, "cajas": ids}, u["Gerente"])
