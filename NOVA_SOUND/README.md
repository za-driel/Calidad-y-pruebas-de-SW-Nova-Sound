# NOVA SOUND – Backend (Flask + SQL Server)

Backend del frontend de `CalidadYPruebas/NOVA_SOUND`. Mantiene las mismas rutas y plantillas;
los datos que antes eran de ejemplo ahora vienen de la base `nova_sound`.

## Puesta en marcha
1. En SQL Server ejecuta, en orden: `nova_sound.sql` → `sql/01_migracion.sql` → `sql/02_seed.sql`.
2. `pip install -r requirements.txt` (necesitas el *ODBC Driver 18 for SQL Server* instalado).
3. Abre el archivo **`.env`** (ya viene creado; hay un ejemplo en `.env.example`) y ajusta la conexión
   (`DB_SERVER`, `DB_NAME`, `DB_TRUSTED=1` o `DB_USER`/`DB_PASSWORD`, `SECRET_KEY`). La app lo lee sola al iniciar:
   ya no hay que definir variables en la terminal. Una variable definida en la terminal tiene prioridad.
4. `python seed_demo.py` → crea el usuario **Administrador** (contraseña `Admin1`, rol Gerente) y ~100 piezas demo
   (8 pedidos, ensamble, pruebas, calidad, cajas y envíos de los últimos 10 días, más 7 usuarios demo con clave `Demo1234`).
   `--solo-admin` crea únicamente el Administrador; `--forzar` añade otra tanda demo o restablece la clave del Administrador.
5. `python app.py` → http://localhost:5000 e inicia sesión con `Administrador` / `Admin1`
   (el campo de acceso acepta correo **o** usuario). Quien se registre después queda como Operador; el Gerente cambia
   roles desde *Configuración*.
   Cambia la clave `Admin1` antes de usar el sistema fuera de pruebas (aún no hay pantalla para cambiarla).

**Navegación:** el botón ☰ abre una sidebar en acordeón con todas las áreas (Producción, Ensamble, Pruebas, Calidad,
Empaque, Embarque) y sus ventanas; solo muestra lo que el rol puede usar. Todas las ventanas comparten el mismo estilo
(`static/dashboard.css` + `static/shell.css`, parciales `templates/_shell_top.html` y `_shell_js.html`).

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
- **Gráfico global**: 4 pestañas (colores, estados, turnos, estimaciones) + filtro de fechas + Excel.
- **Gráfico por pedido**: busca por lote; % = piezas *Empacada/Embarcada* ÷ cantidad solicitada.
- **Ensamble – registro**: valida orden en proceso y que no se sobreproduzca; crea `Produccion`, **una `Pieza` por unidad con número de serie** (`NSP-AAMMDD-00001`), sus `Ensamble` y actualiza `ProduccionTurno`. Al completar el objetivo la orden pasa a *Finalizado*.
- **Ensamble – histórico**: filtro por turno/fecha y reporte Excel.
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
