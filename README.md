# NOVA SOUND – Guía de instalación (paso a paso)

Sistema de producción, calidad y trazabilidad de bocinas Bluetooth (Flask + SQL Server).
**Lee esta guía en orden y no te saltes pasos.** Cada paso dice qué hacer y cómo saber que salió bien.

---

## 1. Qué programas necesitas instalar (y qué versión)

Instálalos en este orden. **Los 4 son obligatorios.**

| # | Programa | Versión | Para qué sirve |
|---|---|---|---|
| 1 | **SQL Server Express** | **2025** (el "SQL Express 25") | Es la base de datos donde se guarda todo. **Sin SQL Express NO funciona.** |
| 2 | **SQL Server Management Studio (SSMS)** | **22** | Programa para ver la base de datos y cargar los scripts. |
| 3 | **ODBC Driver for SQL Server** | **18** (cualquier 18.x) | Es el "traductor" que deja a Python hablar con SQL Server. **Sin el Driver 18 NO funciona.** |
| 4 | **Python** | **3.13** (funciona 3.10 o más nuevo) | El lenguaje en que está hecho el sistema. Al instalarlo marca la casilla **"Add python.exe to PATH"**. |

Las librerías de Python (Flask, pyodbc, openpyxl, reportlab) se instalan solas en el paso 4 con un comando.
Versiones mínimas: Flask 3.0, pyodbc 5.0, openpyxl 3.1, reportlab 4.0.

> Todo es gratis. Descárgalo de las páginas oficiales de Microsoft (SQL Server Express, SSMS y "ODBC Driver 18 for SQL Server") y de python.org.
> Al instalar SQL Server Express, deja la **instancia con el nombre por defecto `SQLEXPRESS`** (así se llama si das "Siguiente" en todo, o elige "Básica").

**Cómo comprobar que quedó bien instalado**
- SQL Express: abre el menú Inicio, escribe **Servicios** y busca **"SQL Server (SQLEXPRESS)"**. Debe decir **En ejecución**.
- Driver 18: Inicio → escribe **"Orígenes de datos ODBC (64 bits)"** → pestaña **Controladores**. Debe aparecer **ODBC Driver 18 for SQL Server**.
- Python: abre **PowerShell** y escribe `python --version`. Debe salir algo como `Python 3.13.x`.

---

## 2. Cargar la base de datos (con SSMS)

**Primero entiende esto (es lo más importante):**

> El **servidor** al que se conecta el sistema es **EL MISMO que ves en SQL Server Management Studio** cuando abres la conexión.
> Si en SSMS dice `localhost\SQLEXPRESS`, ese es tu servidor. **Anótalo**, lo vas a usar en el paso 3.

### 2.1 Conectarte en SSMS
1. Abre **SQL Server Management Studio**.
2. Sale la ventana **"Conectar con el servidor"**. Mira el campo **"Nombre del servidor"**: ahí aparece algo como `localhost\SQLEXPRESS` o `NOMBRE-DE-TU-PC\SQLEXPRESS`. **Cópialo o anótalo exacto.**
3. En **Autenticación** deja **"Autenticación de Windows"**.
4. Si te pide, marca **"Confiar en el certificado del servidor"** (Trust server certificate).
5. Clic en **Conectar**. Si ves a la izquierda tu servidor con carpetas, ya estás dentro.

### 2.2 Crear la base de datos y sus tablas
Los scripts están en la carpeta del proyecto. **Se ejecutan en este orden exacto, uno por uno:**

| Orden | Archivo | Qué hace |
|---|---|---|
| 1° | `nova_sound.sql` | Crea la base **nova_sound** y todas las tablas |
| 2° | `sql/01_migracion.sql` | Agrega columnas e índices que faltan |
| 3° | `sql/02_seed.sql` | Carga los catálogos: roles, modelos, líneas, turnos y estados |

**Para ejecutar cada uno:**
1. En SSMS: menú **Archivo → Abrir → Archivo…** y elige el script.
2. Presiona el botón **▶ Ejecutar** (o la tecla **F5**).
3. Abajo, en **Mensajes**, no debe haber letras rojas. Si salió rojo, mira la sección 6.
4. Repite con el siguiente archivo. **No te saltes ninguno ni cambies el orden.**

**Comprobar:** en el panel izquierdo, clic derecho en **Bases de datos → Actualizar**. Debe aparecer **nova_sound**; dentro, **Tablas** con `Usuario`, `Pieza`, `Pedido`, etc.

> ⚠️ `sql/00_reset_bd.sql` **BORRA TODA LA BASE**. Úsalo solo si quieres empezar desde cero y luego repite los 3 pasos de arriba. Si ya tienes la base funcionando, **NO lo ejecutes**.

---

## 3. Configurar el archivo `.env` (la conexión)

El archivo **`.env`** le dice al sistema a qué servidor conectarse. Está en la carpeta del proyecto, junto a `app.py`.

> En Windows los archivos que empiezan con punto pueden estar ocultos. En el Explorador: **Vista → Mostrar → Elementos ocultos** y también **Extensiones de nombre de archivo**.
> Si no existe, copia `.env.example` y renombra la copia a **`.env`** (**exactamente así**, sin `.txt` al final).

Ábrelo con el **Bloc de notas** y déjalo así (cambia **solo** la línea `DB_SERVER`):

```
SECRET_KEY=cambia-esta-clave
DB_DRIVER=ODBC Driver 18 for SQL Server
DB_SERVER=localhost\SQLEXPRESS
DB_NAME=nova_sound
DB_TRUSTED=1
DB_USER=
DB_PASSWORD=
```

**Reglas para que no falle:**
- `DB_SERVER` = **el mismo nombre que ves en SSMS** (paso 2.1). Si en SSMS dice `DESKTOP-AB12CD\SQLEXPRESS`, escribe `DB_SERVER=DESKTOP-AB12CD\SQLEXPRESS`.
- Lleva **una sola diagonal invertida `\`** y **sin comillas ni espacios**.
- `DB_NAME=nova_sound` (así se llama la base del paso 2).
- `DB_TRUSTED=1` si entras a SSMS con **Autenticación de Windows** (lo normal). Deja `DB_USER` y `DB_PASSWORD` **vacíos**.
- Si tu SSMS usa **usuario y contraseña de SQL** (por ejemplo `sa`): pon `DB_TRUSTED=0` y llena `DB_USER=sa` y `DB_PASSWORD=tu_contraseña`.
- `DB_DRIVER=ODBC Driver 18 for SQL Server` se deja igual. **Si no tienes instalado el Driver 18, el sistema no arranca.**
- Guarda el archivo (**Ctrl + S**). Si lo guardas desde "Guardar como", elige **Tipo: Todos los archivos** para que no quede como `.env.txt`.

---

## 4. Preparar y arrancar el programa

Abre **PowerShell** y escribe, **uno por uno** (Enter después de cada línea):

```
cd C:\ruta\donde\descomprimiste\NOVA_SOUND
```
*(Tip: abre la carpeta en el Explorador, clic en la barra de arriba, escribe `powershell` y Enter; ya queda en la carpeta correcta.)*

**Solo la primera vez:**
```
python -m venv venv
venv\Scripts\activate
python -m pip install -r requirements.txt
```
Cuando el venv está activo verás **(venv)** al inicio de la línea. Si PowerShell dice que los scripts están bloqueados, escribe una vez: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` y acepta.

**Cargar el usuario Administrador y los datos simulados (solo una vez):**
```
python seed_demo.py
```
Debe terminar con **"✔ Listo: 8 pedidos y 100 piezas…"**. Esto crea:
- El usuario **Administrador** (rol Gerente).
- **7 usuarios de ejemplo** con roles de Operador, Inspector y Gerente.
- **8 pedidos y 100 piezas** con su historia completa: ensamble, pruebas, calidad, cajas y envíos.

Si solo quieres el Administrador, sin datos de ejemplo: `python seed_demo.py --solo-admin`.
Si lo corres dos veces, **no duplica** los datos (te avisa que ya están cargados).

**Arrancar el sistema:**
```
python app.py
```
Abre el navegador en **http://localhost:5000**.

**Cada vez que quieras usarlo de nuevo:** abre PowerShell en la carpeta, escribe `venv\Scripts\activate`, luego `python app.py`. *(No hay que repetir el seed ni los scripts SQL.)*
Para apagarlo: en PowerShell presiona **Ctrl + C**.

---

## 5. Usuarios para entrar

| Usuario | Contraseña | Rol | Qué puede ver |
|---|---|---|---|
| `Administrador` | `Admin1` | Gerente | Todo |
| `marta.nunez@novasound.mx` | `Demo1234` | Gerente | Todo |
| `luis.ramirez@novasound.mx` | `Demo1234` | Operador | Ensamble, Pruebas, Empaque |
| `sofia.herrera@novasound.mx` | `Demo1234` | Inspector | Pruebas, Calidad |

(Hay más usuarios demo: `ana.torres`, `carlos.mendoza`, `jorge.salazar` — Operadores — y `diego.castillo` — Inspector — todos `@novasound.mx` con clave `Demo1234`.)
El campo de acceso acepta **usuario o correo**. El registro público está **cerrado** (solo existe mientras la BD no tenga usuarios, para crear al primer Gerente). Las cuentas nuevas, los cambios de rol y de contraseña los hace un **Gerente** en **Configuración**; el rol se relee de la BD en cada petición, así que un cambio aplica de inmediato.
Cambia la clave `Admin1` antes de usar el sistema fuera de pruebas.

---

## 6. Si algo falla (errores comunes)

| Qué sale | Qué significa | Qué hacer |
|---|---|---|
| `No module named flask` | No instalaste las librerías o no activaste el venv | `venv\Scripts\activate` y luego `python -m pip install -r requirements.txt` |
| `Data source name not found` / `No default driver specified` | **Falta el ODBC Driver 18** | Instala *ODBC Driver 18 for SQL Server* (paso 1) y revisa `DB_DRIVER` en el `.env` |
| `Server does not exist` / `Named Pipes Provider: Could not open a connection` / `timeout` | El **servidor** está mal escrito o SQL Express está apagado | Copia el nombre **exacto** de SSMS en `DB_SERVER`. Revisa en *Servicios* que **SQL Server (SQLEXPRESS)** esté **En ejecución** |
| `Cannot open database "nova_sound"` | La base no existe todavía | Haz el **paso 2.2** completo |
| `Login failed for user ''` | Faltó `DB_TRUSTED=1` en el `.env`, o el `.env` no se está leyendo | Revisa que se llame `.env` (no `.env.txt`), que esté junto a `app.py` y que diga `DB_TRUSTED=1` |
| `Login failed for user 'sa'` | Usuario o contraseña de SQL incorrectos | Usa `DB_TRUSTED=0` y revisa `DB_USER` / `DB_PASSWORD` |
| `Invalid object name 'Usuario'` o `Invalid column name` | Los scripts SQL no se corrieron completos o en otro orden | Repite el orden: `nova_sound.sql` → `01_migracion.sql` → `02_seed.sql` |
| `Falta el catálogo de roles` | No se ejecutó `02_seed.sql` | Ejecútalo en SSMS y vuelve a correr `python seed_demo.py` |
| `Address already in use` / puerto 5000 ocupado | El sistema ya está abierto en otra ventana | Ciérrala con **Ctrl + C** o reinicia la computadora |
| Reportes PDF no descargan (`No module named reportlab`) | Falta una librería | `python -m pip install -r requirements.txt` |

**Truco para ver el error real:** el mensaje completo sale en la ventana de PowerShell donde corre `python app.py`. Si pides ayuda, manda **una captura de esa ventana**.

---

# Documentación técnica

## Estructura
| Archivo | Qué hace |
|---|---|
| `app.py` | Rutas de páginas y API JSON (`/api/...`) |
| `config.py` | Roles, permisos por módulo, nombres de estados de pieza, límites |
| `db.py` | Conexión pyodbc por petición, `transaction()` |
| `auth.py` | Sesión y decorador `@modulo_requerido` |
| `services/` | Consultas y reglas de negocio (usuarios, producción, ensamble, dashboard) |
| `sql/` | Migración mínima y datos base |
| `tests/` | Pruebas de humo con BD simulada (`python -m pytest tests`) |

## Qué hace cada pantalla
- **Login / registro**: contraseña con hash; el correo se guarda en `Usuario.Usuario`, el nombre en `Usuario.Nombre` (columna nueva).
- **Crear orden**: crea `Cliente` (si es nuevo) + `Pedido` + `DetallePedido` + una `OrdenProduccion` por producto. Todas las órdenes de un pedido comparten **lote** (`LT-AAMMDD-NNN`). Código de orden mostrado: `OP-AAMMDD-<idOrden>`.
- **Órdenes / Detalles**: listados paginados (5 por página) con filtros (cliente, lote, estado, fechas).
- **Gráfico global**: 4 pestañas (colores, estados, turnos, estimaciones) + filtro de fechas + PDF.
- **Gráfico por pedido**: busca por lote; % = piezas *Empacada/Embarcada* ÷ cantidad solicitada.
- **Ensamble – registro**: valida orden en proceso y que no se sobreproduzca; crea `Produccion`, **una `Pieza` por unidad con número de serie** (`NSP-AAMMDD-00001`), sus `Ensamble` y actualiza `ProduccionTurno`. Al completar el objetivo la orden pasa a *Finalizado*.
- **Ensamble – histórico**: filtro por turno/fecha y reporte PDF.
- **Configuración**: cambia el rol de un usuario (con auditoría y sin dejar el sistema sin Gerente); la línea activa vive en la sesión.
- **Inicio (Calidad Final)**: resumen del turno actual desde `InspeccionCalidad` y `Pieza`.

Cambios de datos importantes quedan en la tabla `Auditoria`.

## Permisos (editables en `config.PERMISOS`)
Producción → Gerente · Ensamble → Operador y Gerente · Configuración → Gerente · Inicio → todos.

## Contrato para los módulos que faltan
Prueba Funcional, Calidad Final, Empaque, Embarque y Fin de Turno deben mover `Pieza.idEstado` entre los estados
de `config.ESTADOS_PIEZA` (`Ensamblada → Pruebas Funcionales → Aprobada → Empacada → Embarcada`, o `En retención` /
`En retrabajo` / `Scrap`). Ya dependen de esos nombres: el gráfico por pedido (Empacada/Embarcada) y el Inicio (En retención/En retrabajo).

## Decisiones y límites a revisar con el equipo
- `Produccion` no tiene fecha ni notas: la fecha del histórico sale de `Ensamble.FechaEnsamble`; las *Observaciones* se guardan en `Auditoria.Motivo`.
- `Produccion.idValidador` es NOT NULL y sin FK; por ahora se llena con el propio operador.
- El campo *Responsable* de "Crear orden" es el usuario en sesión (no hay columna para otro responsable).
- "Línea activa" y tema/fuente no se guardan en BD (sesión y `localStorage`).
- `nova_sound.sql` ya está guardado en UTF-8 con BOM (el `CHECK` de `auditoriaCierre` con `Corrección` se ejecuta bien en SSMS). Si usas `sqlcmd`, agrega `-f 65001`.
- Pruebas: corren contra una BD **simulada** y validan la sintaxis T-SQL con `sqlglot`; falta una pasada contra SQL Server real.

## Módulos añadidos: Pruebas Funcionales, Calidad Final, Empaque y Embarque

| Módulo | Rutas | Roles | Estados de pieza que mueve |
|---|---|---|---|
| Pruebas Funcionales | `/pruebas/registro`, `/pruebas/etiqueta/<serie>` | Operador, Inspector, Gerente | Ensamblada / En retrabajo → Pruebas Funcionales (conforme) o En retrabajo (fallida) |
| Calidad Final | `/calidad/indicadores`, `/bitacora`, `/inspeccion/...`, `/historial`, `/unidad/<serie>` | Inspector, Gerente | Pruebas Funcionales / En retención → Aprobada, En retención, En retrabajo o Scrap |
| Empaque | `/empaque/escaneo`, `/etiqueta/<id>`, `/historico`, `/cajas/<id>`, `/reapertura` | Operador, Gerente | Aprobada → Empacada |
| Embarque | `/embarque` | Gerente | Empacada → Embarcada (al registrar la salida con guía) |

Reglas: solo se empacan unidades Aprobadas; una caja lleva un solo modelo y cliente (capacidad en `config.CAPACIDAD_CAJA`);
reabrir una caja exige motivo y la contraseña de un Gerente; un envío agrupa cajas cerradas de un solo cliente
(Pendiente → Enviado → Entregado). Todo movimiento queda en `Auditoria` / `DisposicionPieza` / `DisposicionCaja`.

### Pruebas
`tests/test_modulos.py` y `tests/test_vistas.py` ejecutan el flujo completo contra una BD **SQLite en memoria** que carga el esquema real
de `nova_sound.sql` (`tests/sqlite_bd.py`). Validan la lógica y las pantallas, **no** el T-SQL contra SQL Server real.

## Cambios de la auditoría (nov-2026)
| Área | Cambio |
|---|---|
| General | Barra superior con hora en vivo y turno en curso; se quitó "Bocinas Bluetooth" del footer; cada área tiene su *Menú desplegable* en la sub-barra (Calidad, Pruebas, Empaque, Embarque). |
| Inicio | Pestaña renombrada a *Dashboard Inicio*. **Retomar un registro abierto** agrupa el trabajo incompleto por área (desplegable) con enlace directo; **Pendientes del turno** y las tarjetas **Historial** (`/historial`) e **Bitácora** (`/bitacora`, filtro por área) ahora redirigen. |
| Producción | Órdenes y Detalles con selector de filas por página (10/25/50/100, por defecto 25) y lista de clientes; Gráfico por pedido con lista de pedidos; Crear orden con lista de clientes (o "Nuevo cliente…"). El botón "Agregar detalle" solo refrescaba el resumen: se eliminó y el resumen se actualiza solo. |
| Ensamble | Reportes en **PDF** (también los de Producción) en lugar de Excel; filtro por línea en el histórico; "Orden activa" es una lista de órdenes con piezas pendientes (propone la línea de la orden). |
| Pruebas | Filtro por lote/pedido y por estado (Por probar / Pendiente / Retrabajo / Revisado / Todos); las unidades en retrabajo salen primero y hay un panel de órdenes de retrabajo. |
| Calidad | Identificación con lista de lotes ya probados y lista de series del lote (al elegirla se llenan los datos). |

Nuevo requisito: `reportlab` (PDF). Instalar con `python -m pip install -r requirements.txt`.


## Cambios (30-nov-2026)
| Área | Cambio |
|---|---|
| Cierre de turno (`/cierre`) | Módulo nuevo: resumen real vs objetivo, un cierre por turno y fecha, solo cuando el turno ya terminó, inmutable una vez guardado. Las correcciones se piden con motivo y las autoriza un **supervisor distinto** de quien las solicita. Documento en **PDF**. |
| Pruebas | Una prueba fallida pide destino (**Retrabajo** o **Scrap**) y observaciones. Scrap exige la clave de un supervisor (el Gerente se autoriza solo). |
| Calidad | Retención y Scrap exigen autorización de supervisor; queda en `Auditoria` y `DisposicionPieza`. |
| Pedidos | Pasan a *Finalizado* al completarse todas sus órdenes. |
| Embarque | Flujo guiado: cliente → pedidos pendientes → lectura de cajas (valida cerrada, del cliente, sin hallazgos) → cerrar embarque. Una caja bloqueada genera alerta en bitácora. |
| Dashboard | El Operador ya no ve la tarjeta "Nueva inspección" (NF-01). |
| Ensamble | Tarjeta "Avance del turno" real vs objetivo (`OBJETIVO_TURNO_LINEA` en `config.py`, hoy 60, valor de ejemplo). |
| Reportes | Solo **PDF** (se quitó Excel y `openpyxl`). |
| Estilo | Tablas en negro con letra blanca (`static/tablas.css`; excluir una con la clase `sin-tema-negro`). |

**Roles:** Líder de línea = Inspector; Supervisor = Gerente (`config.ROLES_LIDER`, `config.ROLES_SUPERVISOR`).

**Para actualizar tu instalación:** vuelve a ejecutar `sql/01_migracion.sql` en SSMS (agrega columnas a `ReporteTurno` y la tabla `SolicitudCorreccion`), y si quieres datos demo nuevos: `python seed_demo.py --forzar`. Pruebas nuevas: `tests/test_cambios.py`.


## Cambios (30-nov-2026, 2.ª tanda)
| Área | Cambio |
|---|---|
| Configuración | Nuevas tarjetas **Alta de usuario**, **Cambiar contraseña** y lista de usuarios (solo Gerente). La contraseña no se guarda en la bitácora (Categoría *Seguridad*). Se quitó la opción "Sonido de alerta" (no hacía nada). |
| Acceso | Registro público cerrado; el rol del usuario se vuelve a leer de la BD en cada petición. |
| Pie de página | Muestra el turno real (`T1 · 05:00–14:00`) calculado desde la tabla `Turno`. |
| Etiqueta de caja | Códigos de barras **Code128** reales (`services/codigo128.py`, SVG). El botón *Imprimir* registra "Etiqueta impresa" y el histórico de Empaque muestra la columna **Etiqueta**. |
| Seed | `python seed_demo.py` ahora genera ≥50 registros en las tablas de movimiento (80 pedidos, 53 usuarios, 71 clientes, ~860 piezas, 111 cajas, 55 envíos, 60 cierres…). `--ligero` conserva la carga corta de ~100 piezas. |

**Limitaciones conocidas** (el esquema no tiene dónde guardarlos): dirección del almacén destino, peso/volumen de la caja y ubicación física en almacén. La etiqueta lo indica como "No registrada". Las solicitudes de corrección ya muestran valor anterior → nuevo en el detalle del cierre. Siguen pendientes CSRF y límite de intentos de login.
