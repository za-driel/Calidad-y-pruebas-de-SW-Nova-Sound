"""Datos iniciales y de demostración de NOVA SOUND.

    python seed_demo.py                 -> crea el usuario Administrador y datos demo con ≥50 registros por tabla de movimiento
    python seed_demo.py --ligero        -> solo 8 pedidos / ~100 piezas (carga rápida)
    python seed_demo.py --solo-admin    -> solo el usuario Administrador
    python seed_demo.py --forzar        -> repite la carga demo aunque ya exista / restablece la clave del Administrador

Requisitos: la BD ya creada (sql/00..02) y el archivo .env con la conexión.

Los datos demo NO se insertan "a mano" en las tablas: se generan llamando a los mismos servicios que usa la
aplicación (pedidos, ensamble, pruebas, calidad, empaque, embarque), con fechas de los últimos 10 días. Así
las auditorías, movimientos de piezas, turnos y cajas quedan coherentes con las reglas del sistema.
Es determinista (misma semilla = mismos datos).
"""
import random
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta

from werkzeug.security import generate_password_hash

import config
import db
from services import calidad, cierre, embarque, empaque, ensamble, pruebas, produccion
from services import comun

ADMIN_USUARIO = "administrador"
ADMIN_NOMBRE = "Administrador"
ADMIN_CLAVE = "Admin1"
CLAVE_DEMO = "Demo1234"

USUARIOS_DEMO = [   # (nombre, correo, rol)
    ("Marta Núñez", "marta.nunez@novasound.mx", config.ROL_GERENTE),
    ("Luis Ramírez", "luis.ramirez@novasound.mx", config.ROL_OPERADOR),
    ("Ana Torres", "ana.torres@novasound.mx", config.ROL_OPERADOR),
    ("Carlos Mendoza", "carlos.mendoza@novasound.mx", config.ROL_OPERADOR),
    ("Jorge Salazar", "jorge.salazar@novasound.mx", config.ROL_OPERADOR),
    ("Sofía Herrera", "sofia.herrera@novasound.mx", config.ROL_INSPECTOR),
    ("Diego Castillo", "diego.castillo@novasound.mx", config.ROL_INSPECTOR),
]

# Un pedido por fila. `etapa` = hasta dónde llegan las piezas sanas; `prueba_falla` = piezas cuya primera
# prueba funcional falla y se reprueban bien; `calidad` = piezas con hallazgos de Calidad Final.
PEDIDOS = [
    dict(cliente="Walmart de México", dias=9, linea="L-01", etapa="entregada", prueba_falla=3,
         items=[("NS-PRO", "Azul", 14), ("NS-MINI", "Negro", 10)],
         calidad={"reliberada": 2, "scrap": 1}),
    dict(cliente="Costco Wholesale", dias=8, linea="L-02", etapa="enviada", prueba_falla=2, prueba_scrap=1,
         items=[("NS-SPORT", "Rojo", 12), ("NS-MAX", "Negro", 8)],
         calidad={"reliberada": 1, "retrabajo": 1}),
    dict(cliente="Best Buy", dias=6, linea="L-01", etapa="empacada", prueba_falla=1,
         items=[("NS-PRO", "Negro", 16)], calidad={"retencion": 1}),
    dict(cliente="Liverpool", dias=4, linea="L-03", etapa="empacada_abierta", prueba_falla=0,
         items=[("NS-MINI", "Blanco", 12), ("NS-SPORT", "Azul", 6)],
         calidad={"retencion": 1, "reliberada": 1}),
    dict(cliente="Coppel", dias=3, linea="L-02", etapa="aprobada", prueba_falla=1, inspeccionar=7,
         items=[("NS-MAX", "Gris", 10)], calidad={"retencion": 2, "retrabajo": 1}),
    dict(cliente="Amazon México", dias=1, linea="L-01", etapa="pruebas", probar=5, falla_final=1,
         items=[("NS-PRO", "Azul", 8)], calidad={}),
    dict(cliente="Walmart de México", dias=0, linea="L-03", etapa="ensamblada", producir=4,
         items=[("NS-MINI", "Verde", 12)], calidad={}),
    dict(cliente="Elektra", dias=0, linea="L-02", etapa="sin_produccion", producir=0,
         items=[("NS-SPORT", "Negro", 10)], calidad={}),
]


# --- Volumen: ≥50 registros en las tablas de movimiento (RF-D09) -----------------------------------
_NOMBRES = ["Alejandro", "Beatriz", "Cristian", "Daniela", "Eduardo", "Fernanda", "Gabriel", "Hilda", "Iván", "Julia",
            "Kevin", "Laura", "Mario", "Nadia", "Óscar", "Patricia", "Raúl", "Silvia", "Tomás", "Valeria",
            "Walter", "Ximena", "Yahir", "Zoe", "Andrés"]
_APELLIDOS = ["García", "López", "Martínez", "Hernández", "González", "Pérez", "Sánchez", "Ramírez", "Flores", "Gómez",
              "Díaz", "Reyes", "Cruz", "Morales", "Ortiz", "Gutiérrez", "Chávez", "Ruiz", "Vargas", "Aguilar"]
_CLIENTES = ["Soriana", "Chedraui", "Sam's Club", "Home Depot México", "Office Depot", "Sears", "Palacio de Hierro",
             "Sanborns", "Suburbia", "Elektra Plus", "Mercado Libre", "Linio", "Claro Shop", "Telcel", "AT&T México",
             "Movistar", "Steren", "Cyberpuerta", "Intercam Tech", "Digitalife", "PC Online", "Ddtech", "Compumundo",
             "La Comer", "Fresko", "Bodega Aurrerá", "Casa Ley", "Grupo Modelo", "Grupo Bimbo", "FEMSA Comercio",
             "Oxxo Gas", "Grupo Lala", "Cemex", "Grupo Alfa", "Nemak", "Ternium", "Gruma", "Banorte Tech", "BBVA México",
             "Grupo Salinas", "Sky México", "Izzi", "Totalplay", "Megacable", "Vix", "Blim TV", "Cinépolis", "Cinemex",
             "Six Flags México", "Liverpool Pro", "Walmart Express", "Costco Business", "Best Buy Pro", "Radio Shack MX",
             "Tienda Nova", "Audio Centro", "Sonido Saltillo", "Distribuidora Norte", "Comercial del Bajío",
             "Grupo Pacífico", "Importadora Regia", "Electrónica Monterrey", "Mayorista Coahuila", "Tecno Plaza"]
_COLORES = ["Azul", "Negro", "Rojo", "Blanco", "Gris", "Verde"]
_MODELOS = ["NS-PRO", "NS-MINI", "NS-SPORT", "NS-MAX"]
# (etapa, cuántos pedidos): suficientes envíos y cajas para pasar de 50 en cada tabla
_ETAPAS_VOLUMEN = [("entregada", 26), ("enviada", 14), ("empacada", 12), ("empacada_abierta", 4),
                   ("aprobada", 6), ("pruebas", 5), ("ensamblada", 3), ("sin_produccion", 2)]
_CALIDAD_VOLUMEN = [{}, {"reliberada": 1}, {"retencion": 1}, {"retrabajo": 1}, {"reliberada": 1, "retencion": 1}, {"scrap": 1}]


def _usuarios_volumen():
    out, k = [], 0
    for i in range(45):                 # 45 usuarios extra → ≥50 en total
        nombre = f"{_NOMBRES[i % len(_NOMBRES)]} {_APELLIDOS[(i * 3) % len(_APELLIDOS)]}"
        correo = f"{_NOMBRES[i % len(_NOMBRES)]}.{_APELLIDOS[(i * 3) % len(_APELLIDOS)]}{i}@novasound.mx".lower()
        for a, b in (("á", "a"), ("é", "e"), ("í", "i"), ("ó", "o"), ("ú", "u"), ("ñ", "n")):
            correo = correo.replace(a, b)
        rol = config.ROL_INSPECTOR if i % 5 == 0 else config.ROL_GERENTE if i % 19 == 0 else config.ROL_OPERADOR
        out.append((nombre, correo, rol))
        k += 1
    return out


def _pedidos_volumen(rnd):
    etapas = [e for e, n in _ETAPAS_VOLUMEN for _ in range(n)]
    rnd.shuffle(etapas)
    pedidos = []
    for i, etapa in enumerate(etapas):
        tardia = etapa in ("entregada", "enviada", "empacada")
        dias = (3 + (i * 11) % 29) if (tardia or i % 3) else rnd.randint(0, 3)     # reparte la producción en ~30 días
        items = [(rnd.choice(_MODELOS), rnd.choice(_COLORES), rnd.randint(8, 14))]
        plan = dict(cliente=_CLIENTES[i % len(_CLIENTES)], dias=dias, linea=f"L-0{1 + i % 3}", etapa=etapa,
                    prueba_falla=rnd.choice([0, 1, 1, 2]), items=items,
                    calidad=rnd.choice(_CALIDAD_VOLUMEN) if etapa not in ("ensamblada", "sin_produccion") else {})
        if i % 9 == 4 and etapa not in ("ensamblada", "sin_produccion", "pruebas"):
            plan["prueba_scrap"] = 1
        if etapa == "ensamblada":
            plan["producir"] = rnd.randint(2, 6)
        if etapa == "sin_produccion":
            plan["producir"] = 0
        if etapa == "pruebas":
            plan["probar"] = rnd.randint(3, 6)
        if etapa == "aprobada":
            plan["inspeccionar"] = rnd.randint(4, len(items) and items[0][2])
        pedidos.append(plan)
    return pedidos


# --------------------------------------------------------------------------- reloj simulado
class _Reloj:
    """Permite fechar los registros en el pasado: los servicios llaman datetime.now() y aquí devuelve `ahora`."""
    ahora = datetime.now()


def _crear_clase_datetime():
    class DatetimeSimulado(datetime):
        @classmethod
        def now(cls, tz=None):
            a = _Reloj.ahora
            return datetime(a.year, a.month, a.day, a.hour, a.minute, a.second)

        @classmethod
        def combine(cls, *a, **k):          # devolver datetime "puro" (los drivers no aceptan subclases)
            return datetime.combine(*a, **k)

    return DatetimeSimulado


@contextmanager
def reloj_simulado():
    falso = _crear_clase_datetime()
    modulos = (comun, produccion, ensamble, pruebas, calidad, empaque, embarque, cierre)
    originales = [(m, m.datetime) for m in modulos]
    for m in modulos:
        m.datetime = falso
    try:
        yield
    finally:
        for m, original in originales:
            m.datetime = original


def _en(dias_atras, hora, minuto=0):
    """Fija el reloj simulado (nunca en el futuro) y devuelve la fecha."""
    real = datetime.now() - timedelta(minutes=1)
    t = (datetime.now() - timedelta(days=dias_atras)).replace(hour=hora, minute=minuto, second=0, microsecond=0)
    _Reloj.ahora = min(t, real)
    return _Reloj.ahora


# --------------------------------------------------------------------------- usuarios
def asegurar_admin(forzar=False):
    """Crea (o repara) el usuario maestro. Devuelve (dict de usuario, mensaje)."""
    id_rol = db.scalar("SELECT id FROM Rol WHERE Rol = ?", (config.ROL_GERENTE,))
    if id_rol is None:
        raise SystemExit("Falta el catálogo de roles. Ejecuta primero sql/02_seed.sql.")
    fila = db.query_one("SELECT id FROM Usuario WHERE Usuario = ?", (ADMIN_USUARIO,))
    with db.transaction():
        if fila is None:
            uid = db.insert("Usuario", "id", {"Usuario": ADMIN_USUARIO, "Contrasena": generate_password_hash(ADMIN_CLAVE),
                                              "Nombre": ADMIN_NOMBRE})
            msg = "Usuario Administrador creado."
        else:
            uid = fila["id"]
            msg = "El usuario Administrador ya existía."
            if forzar:
                db.execute("UPDATE Usuario SET Contrasena = ?, Nombre = ? WHERE id = ?",
                           (generate_password_hash(ADMIN_CLAVE), ADMIN_NOMBRE, uid))
                msg += " Se restableció su contraseña."
        db.execute("DELETE FROM UsuarioRol WHERE idUsuario = ?", (uid,))
        db.insert("UsuarioRol", "id", {"idRol": id_rol, "idUsuario": uid})
    return {"id": uid, "nombre": ADMIN_NOMBRE, "rol": config.ROL_GERENTE}, msg


def _crear_usuarios_demo(volumen=False):
    resultado = {config.ROL_OPERADOR: [], config.ROL_INSPECTOR: [], config.ROL_GERENTE: []}
    for nombre, correo, rol in USUARIOS_DEMO + (_usuarios_volumen() if volumen else []):
        fila = db.query_one("SELECT id FROM Usuario WHERE Usuario = ?", (correo,))
        with db.transaction():
            if fila is None:
                uid = db.insert("Usuario", "id", {"Usuario": correo, "Contrasena": generate_password_hash(CLAVE_DEMO),
                                                  "Nombre": nombre})
                db.insert("UsuarioRol", "id", {"idRol": db.scalar("SELECT id FROM Rol WHERE Rol = ?", (rol,)), "idUsuario": uid})
            else:
                uid = fila["id"]
        resultado[rol].append({"id": uid, "nombre": nombre, "rol": rol})
    return resultado


# --------------------------------------------------------------------------- carga demo
_HALLAZGOS = {
    "retencion": ("Rayón", "CAU-033", "Menor", "Abierto", "Rayón visible en la carcasa superior"),
    "reliberada": ("Etiqueta equivocada", "CAU-040", "Menor", "Abierto", "Etiqueta no coincide con el modelo"),
    "retrabajo": ("Falla Bluetooth", "CAU-014", "Mayor", "En diagnóstico", "Se desvincula del dispositivo a los 2 minutos"),
    "scrap": ("No enciende", "CAU-021", "Crítica", "Abierto", "Placa dañada por soldadura deficiente"),
}
_DISPOSICION = {"retencion": config.EST_RETENCION, "reliberada": config.EST_RETENCION,
                "retrabajo": config.EST_RETRABAJO, "scrap": config.EST_SCRAP}


def _controles(**malos):
    return {c: ("No conforme" if c in malos else "Conforme") for c, _e, _d in config.CONTROLES_CALIDAD}


def poblar_demo(semilla=2026, volumen=True):
    """Genera la historia completa de piezas con los servicios reales. Devuelve un resumen {concepto: cantidad}.

    volumen=True  → ~80 pedidos, ~50 usuarios y 50+ clientes, cajas, envíos y cierres (≥50 por tabla de movimiento).
    volumen=False → solo los 8 pedidos de ejemplo (~100 piezas)."""
    rnd = random.Random(semilla)
    usuarios = _crear_usuarios_demo(volumen)
    plan_total = PEDIDOS + (_pedidos_volumen(rnd) if volumen else [])
    gerente = usuarios[config.ROL_GERENTE][0]
    operadores, inspectores = usuarios[config.ROL_OPERADOR], usuarios[config.ROL_INSPECTOR]
    lineas_id = {l["NombreLinea"]: l["idLinea"] for l in db.query("SELECT idLinea, NombreLinea FROM Linea")}
    guias = iter(f"EST{rnd.randint(100000, 999999)}MX" for _ in range(500))
    resumen = {"pedidos": 0, "piezas": 0, "cierres": 0}

    with reloj_simulado():
        # 1) Pedidos y órdenes, y 2) producción de ensamble (dos registros por orden, turnos distintos)
        piezas_por_pedido = []
        for plan in plan_total:
            _en(plan["dias"], 8, rnd.randint(0, 30))
            futura = (datetime.now() + timedelta(days=12)).strftime("%Y-%m-%d")
            ped = produccion.crear_pedido(
                {"cliente": plan["cliente"], "fecha_compromiso": futura, "linea": plan["linea"],
                 "items": [{"modelo": m, "color": c, "cantidad": n} for m, c, n in plan["items"]]}, gerente)
            resumen["pedidos"] += 1
            piezas = []
            for (modelo, _color, cantidad), codigo in zip(plan["items"], ped["ordenes"]):
                total = plan.get("producir", cantidad)
                if total <= 0:
                    continue
                partes = [total] if total < 4 or plan["dias"] == 0 else [total * 6 // 10, total - total * 6 // 10]
                for k, cant in enumerate(partes):
                    hora = 8 + 3 * k if k == 0 else 15
                    _en(plan["dias"], hora, rnd.randint(5, 50))
                    op = rnd.choice(operadores)
                    ensamble.registrar({"orden": codigo, "cantidad": cant, "idTurno": 1 if hora < 14 else 2,
                                        "idLinea": lineas_id[plan["linea"]],
                                        "observaciones": "Carga demo"}, op)
                id_orden = int(codigo.rsplit("-", 1)[1])
                for r in db.query("SELECT numSerie FROM Pieza WHERE idOrden = ? ORDER BY idPieza", (id_orden,)):
                    piezas.append({"serie": r["numSerie"], "modelo": modelo})
            resumen["piezas"] += len(piezas)
            piezas_por_pedido.append(piezas)

        # 3) Pruebas funcionales, 4) Calidad Final, 5) Empaque, 6) Embarque
        for plan, piezas in zip(plan_total, piezas_por_pedido):
            if not piezas or plan["etapa"] in ("ensamblada", "sin_produccion"):
                continue
            dias = plan["dias"]
            a_probar = piezas[: plan.get("probar", len(piezas))]
            fallan = a_probar[: plan.get("prueba_falla", 0)]
            a_scrap = a_probar[len(a_probar) - plan.get("prueba_scrap", 0):] if plan.get("prueba_scrap") else []

            for i, p in enumerate(a_probar):
                insp = rnd.choice(inspectores + operadores)
                _en(dias, 11, 10 + i)
                if p in a_scrap:         # falla la prueba y se descarta (Scrap autorizado por un supervisor)
                    pruebas.registrar({"serie": p["serie"], "encendido": False, "audio": True, "carga": True, "bluetooth": True,
                                       "destino": config.EST_SCRAP, "observaciones": "Placa sin respuesta; no se puede reparar",
                                       "clave": ADMIN_CLAVE}, insp)
                elif p in fallan:
                    pruebas.registrar({"serie": p["serie"], "encendido": True, "audio": False, "carga": True, "bluetooth": True}, insp)
                    _en(dias, 13, 10 + i)
                    pruebas.registrar({"serie": p["serie"], "encendido": True, "audio": True, "carga": True, "bluetooth": True}, insp)
                elif plan.get("falla_final") and i >= len(a_probar) - plan["falla_final"]:
                    pruebas.registrar({"serie": p["serie"], "encendido": True, "audio": True, "carga": False, "bluetooth": True}, insp)
                else:
                    pruebas.registrar({"serie": p["serie"], "encendido": True, "audio": True, "carga": True, "bluetooth": True}, insp)

            if a_scrap:
                series_scrap = {p["serie"] for p in a_scrap}
                piezas = [p for p in piezas if p["serie"] not in series_scrap]
            if plan["etapa"] == "pruebas":
                continue

            # Calidad: los primeros hallazgos reciben defecto; el resto se libera.
            defectuosas = []
            for tipo, n in plan["calidad"].items():
                defectuosas += [tipo] * n
            sanas, a_inspeccionar = [], piezas[: plan.get("inspeccionar", len(piezas))]
            for i, p in enumerate(a_inspeccionar):
                dia_cal = max(0, dias - 1)
                inspector = rnd.choice(inspectores)
                _en(dia_cal, 9 + (i % 7), rnd.randint(0, 50))
                tipo = defectuosas[i] if i < len(defectuosas) else None
                if tipo is None:
                    calidad.registrar_inspeccion({"serie": p["serie"], "controles": _controles(), "observaciones": ""}, inspector)
                    sanas.append(p)
                    continue
                calidad.registrar_inspeccion({"serie": p["serie"], "controles": _controles(Apariencia=1),
                                              "observaciones": "Hallazgo en inspección final"}, inspector)
                t, causa, grav, est, desc = _HALLAZGOS[tipo]
                calidad.registrar_disposicion({"serie": p["serie"], "disposicion": _DISPOSICION[tipo], "motivo": desc,
                                               "clave": ADMIN_CLAVE,
                                               "hallazgos": [{"tipo": t, "causa": causa, "gravedad": grav, "estatus": est,
                                                              "descripcion": desc}]}, inspector)
                if tipo == "reliberada":
                    _en(max(0, dia_cal - 1), 10, rnd.randint(0, 50))
                    calidad.registrar_inspeccion({"serie": p["serie"], "controles": _controles(), "cerrar_hallazgos": True,
                                                  "observaciones": "Reinspección conforme"}, inspector)
                    sanas.append(p)
            if plan["etapa"] == "aprobada":
                continue

            # Empaque: una caja por modelo y por cada 8 unidades; la última puede quedar abierta.
            libres = [o for o in operadores if empaque.caja_activa(o["id"]) is None]     # un empacador no puede tener dos cajas abiertas
            packer = rnd.choice(libres or operadores)
            dia_emp = max(0, dias - 2)
            cajas_cerradas, minuto = [], 0
            for modelo in dict.fromkeys(p["modelo"] for p in sanas):
                del_modelo = [p for p in sanas if p["modelo"] == modelo]
                for k in range(0, len(del_modelo), config.CAPACIDAD_CAJA):
                    lote = del_modelo[k:k + config.CAPACIDAD_CAJA]
                    id_caja = None
                    for p in lote:
                        _en(dia_emp, 9 + minuto // 60, minuto % 60)
                        minuto += 1
                        id_caja = empaque.agregar_unidad(p["serie"], packer)["idCaja"]
                    es_ultima = modelo == list(dict.fromkeys(p["modelo"] for p in sanas))[-1] and k + config.CAPACIDAD_CAJA >= len(del_modelo)
                    if plan["etapa"] == "empacada_abierta" and es_ultima:
                        continue            # la caja queda activa (en armado)
                    _en(dia_emp, 9 + minuto // 60, minuto % 60)
                    empaque.liberar_caja(id_caja, packer)
                    cajas_cerradas.append(id_caja)
            if plan["etapa"] == "empacada_abierta" or not cajas_cerradas:
                continue                      # cajas cerradas en almacén, sin embarque todavía
            if plan["etapa"] == "empacada":
                _en(max(0, dias - 3), 12, 0)
                embarque.crear_envio({"cliente": _cliente_de_caja(cajas_cerradas[0]), "cajas": cajas_cerradas}, gerente)   # envío pendiente
                continue

            # Embarque
            _en(max(0, dias - 3), 12, 0)
            envio = embarque.crear_envio({"cliente": _cliente_de_caja(cajas_cerradas[0]), "cajas": cajas_cerradas}, gerente)
            _en(max(0, dias - 3), 16, 30)
            embarque.cambiar_estado(envio["idEnvio"], {"estado": config.ENVIO_ENVIADO, "guia": next(guias)}, gerente)
            if plan["etapa"] == "entregada":
                _en(max(0, dias - 6), 11, 0)
                embarque.cambiar_estado(envio["idEnvio"], {"estado": config.ENVIO_ENTREGADO}, gerente)

        resumen["cierres"] = _cierres_demo(inspectores[0], gerente, masivo=volumen)
    return resumen


def _cierres_demo(lider, supervisor, masivo=False):
    """Cierra los turnos de hace 2 días o más (los más recientes se dejan abiertos para probar el cierre) y deja
    tres correcciones de ejemplo: una autorizada, una rechazada y una pendiente."""
    _Reloj.ahora = datetime.now() - timedelta(minutes=1)      # el reloj simulado se queda en la última fecha sembrada
    hoy = _Reloj.ahora.date()
    cerrados = []
    for p in sorted(cierre.pendientes_de_cierre(_Reloj.ahora), key=lambda x: x["fecha"]):
        dias = (hoy - p["fecha"]).days
        if dias < 2 or not p["terminado"]:
            continue
        turno = next(t for t in comun.turnos() if t["idTurno"] == p["idTurno"])
        _Reloj.ahora = datetime.combine(p["fecha"], turno["HorarioFin"]) + timedelta(minutes=5)   # al terminar el turno
        r = cierre.cerrar({"fecha": p["fecha"].isoformat(), "idTurno": p["idTurno"],
                           "observaciones": "Cierre demo: sin paros relevantes."}, lider, ahora=_Reloj.ahora)
        cerrados.append((r["idReporte"], dias))
    if cerrados:
        _en(max(0, cerrados[0][1] - 1), 9, 0)
        s1 = cierre.solicitar_correccion(cerrados[0][0], {"campo": "empacadas", "valor": "0",
                                         "motivo": "Se contaron cajas de otro turno"}, lider, ahora=_Reloj.ahora)
        _en(max(0, cerrados[0][1] - 1), 10, 0)
        cierre.resolver(s1["idSolicitud"], {"aprobar": True}, supervisor, ahora=_Reloj.ahora)
    if len(cerrados) > 1:
        _en(max(0, cerrados[1][1] - 1), 9, 30)
        s2 = cierre.solicitar_correccion(cerrados[1][0], {"campo": "scrap", "valor": "5", "motivo": "Captura equivocada"},
                                         lider, ahora=_Reloj.ahora)
        _en(max(0, cerrados[1][1] - 1), 11, 0)
        cierre.resolver(s2["idSolicitud"], {"aprobar": False, "comentario": "Scrap coincide con Calidad; sin cambio"},
                        supervisor, ahora=_Reloj.ahora)
    if len(cerrados) > 2:
        _en(0, 7, 0)
        cierre.solicitar_correccion(cerrados[-1][0], {"campo": "observaciones", "valor": "Paro de 20 min por falta de material",
                                    "motivo": "Se omitió el paro en el reporte"}, lider, ahora=_Reloj.ahora)
    if masivo:      # una corrección resuelta por cada cierre restante (SolicitudCorreccion y auditoriaCierre ≥50)
        for n, (id_reporte, dias) in enumerate(cerrados[3:-1]):
            _en(max(0, dias - 1), 9, n % 50)
            sol = cierre.solicitar_correccion(id_reporte, {"campo": "observaciones", "valor": f"Cierre revisado #{n + 1}: sin novedades.",
                                              "motivo": "Se completó la nota del turno"}, lider, ahora=_Reloj.ahora)
            _en(max(0, dias - 1), 10, n % 50)
            if n % 15 == 14:
                cierre.resolver(sol["idSolicitud"], {"aprobar": False, "comentario": "La nota original es suficiente"},
                                supervisor, ahora=_Reloj.ahora)
            else:
                cierre.resolver(sol["idSolicitud"], {"aprobar": True}, supervisor, ahora=_Reloj.ahora)
    return len(cerrados)


def _cliente_de_caja(id_caja):
    return db.scalar("SELECT pe.ClienteID FROM Pieza p JOIN DetallePedido d ON d.idDetalle = p.idDetalle "
                     "JOIN Pedido pe ON pe.idPedido = d.idPedido WHERE p.idCajaAlmacen = ?", (id_caja,))


def contar():
    tablas = ["Usuario", "Pedido", "OrdenProduccion", "Produccion", "Pieza", "PruebaFuncional", "InspeccionCalidad",
              "Cliente", "DetallePedido", "Ensamble", "DetalleDefecto", "HallazgoCalidad", "cajasAlmacen", "Embarque",
              "Envio", "DisposicionPieza", "ProduccionTurno", "ReporteTurno", "SolicitudCorreccion", "auditoriaCierre"]
    out = {t: db.scalar(f"SELECT COUNT(*) FROM {t}") for t in tablas}
    out["Auditoría"] = db.scalar("SELECT COUNT(*) FROM Auditoria") if _existe("Auditoria") else None
    return out


def _existe(tabla):
    try:
        db.scalar(f"SELECT COUNT(*) FROM {tabla}")
        return True
    except Exception:
        return False


def main(argv):
    solo_admin, forzar, ligero = "--solo-admin" in argv, "--forzar" in argv, "--ligero" in argv
    from app import app

    with app.app_context():
        try:
            _admin, msg = asegurar_admin(forzar)
            print(f"✔ {msg}")
            print(f"   Usuario: {ADMIN_NOMBRE}   Contraseña: {ADMIN_CLAVE}   (rol Gerente)")
            if solo_admin:
                return 0
            demo_ya = db.scalar("SELECT COUNT(*) FROM Usuario WHERE Usuario = ?", (USUARIOS_DEMO[1][1],))
            if demo_ya and not forzar:
                print("• Los datos demo ya estaban cargados. Usa --forzar para añadir otra tanda.")
                return 0
            print("• Generando datos demo (puede tardar unos segundos)...")
            r = poblar_demo(volumen=not ligero)
            print(f"✔ Listo: {r['pedidos']} pedidos y {r['piezas']} piezas con su historia completa.")
            print("   Usuarios demo (contraseña Demo1234):")
            for nombre, correo, rol in USUARIOS_DEMO:
                print(f"     {rol:<9} {correo}")
            for k, v in contar().items():
                print(f"   {k:<18}{v}")
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001
            print(f"✘ No se pudo completar: {e}")
            print("  Revisa que la BD exista (sql/00_reset_bd.sql, nova_sound.sql, sql/01_migracion.sql, sql/02_seed.sql) "
                  "y que el archivo .env tenga la conexión correcta.")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
