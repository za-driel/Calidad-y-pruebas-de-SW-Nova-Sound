"""Configuración central de NOVA SOUND.

Todo lo que dependa del entorno se lee de variables de entorno (ver .env.example).
Lo que es "regla del negocio" (nombres de estados, permisos por rol) vive aquí
para que el equipo lo pueda ajustar en un solo lugar.
"""
import os
from pathlib import Path


def _cargar_env(ruta=None):
    """Lee el archivo .env (junto a este archivo) y rellena os.environ sin pisar variables ya definidas."""
    ruta = Path(ruta) if ruta else Path(__file__).resolve().parent / ".env"
    if not ruta.is_file():
        return
    for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        valor = valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
            valor = valor[1:-1]
        os.environ.setdefault(clave.strip(), valor)


_cargar_env()

# --- Flask -----------------------------------------------------------------
SECRET_KEY = os.getenv("SECRET_KEY", "cambia-esta-clave-en-produccion")
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"

# --- SQL Server --------------------------------------------------------------
DB_DRIVER = os.getenv("DB_DRIVER", "ODBC Driver 18 for SQL Server")
DB_SERVER = os.getenv("DB_SERVER", "localhost")
DB_NAME = os.getenv("DB_NAME", "nova_sound")
DB_USER = os.getenv("DB_USER", "")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_TRUSTED = os.getenv("DB_TRUSTED", "0") == "1"   # 1 = autenticación de Windows

# --- Roles (tabla Rol) -------------------------------------------------------
ROL_OPERADOR = "Operador"
ROL_INSPECTOR = "Inspector"
ROL_GERENTE = "Gerente"

# Nivel que muestra la pantalla de Configuración -> nombre del rol en la BD
NIVELES = {1: ROL_OPERADOR, 2: ROL_INSPECTOR, 3: ROL_GERENTE}

# Qué roles pueden entrar a cada módulo. None = cualquier usuario con sesión.
PERMISOS = {
    "dashboard": None,
    "produccion": (ROL_GERENTE,),
    "ensamble": (ROL_OPERADOR, ROL_GERENTE),
    "pruebas": (ROL_OPERADOR, ROL_INSPECTOR, ROL_GERENTE),
    "calidad": (ROL_INSPECTOR, ROL_GERENTE),
    "empaque": (ROL_OPERADOR, ROL_GERENTE),
    "embarque": (ROL_GERENTE,),
    "cierre": (ROL_OPERADOR, ROL_INSPECTOR, ROL_GERENTE),   # el Operador solo consulta
    "configuracion": (ROL_GERENTE,),
}

# --- Estados de pieza (tabla EstadoPieza) ----------------------------------
# Los demás módulos (Prueba Funcional, Calidad Final, Empaque, Embarque)
# deben mover las piezas entre estos estados. Se crean en sql/02_seed.sql.
ESTADOS_PIEZA = [
    "Ensamblada",
    "Pruebas Funcionales",
    "Aprobada",
    "En retención",
    "En retrabajo",
    "Scrap",
    "Empacada",
    "Embarcada",
]
EST_ENSAMBLADA = "Ensamblada"
EST_PRUEBAS = "Pruebas Funcionales"   # superó la prueba funcional; espera a Calidad Final
EST_APROBADA = "Aprobada"             # liberada por Calidad Final; lista para empacar
EST_SCRAP = "Scrap"
EST_EMPACADA = "Empacada"
EST_EMBARCADA = "Embarcada"
EST_RETENCION = "En retención"
EST_RETRABAJO = "En retrabajo"
EST_EMPACADAS = ("Empacada", "Embarcada")   # cuentan como "pedido avanzado" en el gráfico

# Prefijo de número de serie por modelo (NSP-261016-00942 = NS-PRO)
PREFIJO_SERIE = {"NS-MINI": "NSM", "NS-SPORT": "NSS", "NS-PRO": "NSP", "NS-MAX": "NSX"}

# --- Límites -----------------------------------------------------------------
POR_PAGINA = 5
FILAS_OPCIONES = (10, 25, 50, 100)      # filas por página que el usuario puede elegir en los listados largos
FILAS_POR_DEFECTO = 25
MAX_PIEZAS_POR_REGISTRO = 1000
MAX_CANTIDAD_DETALLE = 10000

# --- Empaque / Embarque --------------------------------------------------------
CAPACIDAD_CAJA = 8                    # unidades por caja (la pantalla de Empaque muestra "n/8")
POR_PAGINA_TABLAS = 10                # histórico de cajas, historial de calidad, embarques

# Un envío pasa Pendiente -> Enviado -> Entregado. En pantalla "Realizado" = Enviado o Entregado.
ENVIO_PENDIENTE, ENVIO_ENVIADO, ENVIO_ENTREGADO = "Pendiente", "Enviado", "Entregado"

# --- Calidad Final: catálogos (se muestran en los formularios) -----------------
CONTROLES_CALIDAD = [   # (campo, etiqueta, descripción)
    ("Apariencia", "Apariencia", "Sin rayones, golpes ni aberturas; carcasa y color correctos."),
    ("Etiqueta", "Etiqueta y número de serie", "Modelo correcto, serie legible y coincidencia con el registro."),
    ("Accesorios", "Accesorios y empaque", "Cable, manual y caja corresponden al modelo."),
    ("Encendido", "Encendido", "Enciende y responde a los controles de operación."),
    ("Audio", "Audio", "Reproducción continua, sin distorsión ni cortes."),
    ("Carga", "Carga", "Indicador de carga correcto al conectar alimentación."),
    ("Bluetooth", "Conexión Bluetooth", "Vinculación y reproducción de audio estables."),
]
CATALOGO_DEFECTOS = {
    "Funcional": ["No enciende", "No carga", "Falla Bluetooth", "Distorsión de audio"],
    "Apariencia": ["Rayón", "Golpe", "Carcasa mal cerrada", "Color incorrecto"],
    "Identificación": ["Etiqueta equivocada", "Serie ilegible", "Modelo incorrecto"],
    "Empaque": ["Accesorio faltante", "Manual incorrecto", "Caja equivocada"],
}
CATALOGO_CAUSAS = [
    ("CAU-014", "Conector sin contacto"), ("CAU-021", "Soldadura deficiente"),
    ("CAU-033", "Daño de manejo"), ("CAU-040", "Error de identificación"),
]
GRAVEDADES = ["Mayor", "Crítica", "Menor"]
ESTADOS_HALLAZGO = ["Abierto", "En diagnóstico", "Cerrado"]
DISPOSICIONES = [EST_RETENCION, EST_RETRABAJO, EST_SCRAP]
# Estados desde los que Calidad Final puede inspeccionar una unidad (nueva inspección o reinspección).
ESTADOS_INSPECCIONABLES = (EST_PRUEBAS, EST_RETENCION)

# --- Autorizaciones y cierre de turno ---------------------------------------------
# Quién puede hacer qué (el documento habla de Líder y Supervisor; con los 3 roles actuales:
#   Líder de línea = Inspector, Supervisor = Gerente).
ROLES_LIDER = (ROL_INSPECTOR, ROL_GERENTE)     # cierran el turno y solicitan correcciones; mandan una prueba fallida a Scrap
ROLES_SUPERVISOR = (ROL_GERENTE,)              # autorizan Retención, Scrap y correcciones de cierres
DISPOSICIONES_AUTORIZADAS = (EST_RETENCION, EST_SCRAP)   # requieren validación de un supervisor
# Objetivo de producción de UN turno en UNA línea (piezas). Regla de negocio ajustable: define el "objetivo"
# del avance de Ensamble y del reporte de cierre.
OBJETIVO_TURNO_LINEA = 60
