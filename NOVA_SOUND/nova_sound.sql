-- ============================================================
-- NOVA SOUND · Esquema de la base de datos (SQL Server / T-SQL)
-- Ejecutar en SQL Server Management Studio o con sqlcmd -f 65001.
-- NO es compatible con MySQL (usa IDENTITY, NVARCHAR(MAX), GO...).
--
-- 1. Crea la BD si no existe. NUNCA borra nada: si las tablas ya existen,
--    los CREATE TABLE fallarán con el error 2714 y no se modificará lo existente.
--    (Para empezar de cero usa sql/00_reset_bd.sql, que es destructivo a propósito.)
-- ============================================================
USE master;
GO

IF DB_ID('nova_sound') IS NULL
    CREATE DATABASE nova_sound;
GO

USE nova_sound;
GO

-- ============================================================
-- 2. CREACIÓN DE TABLAS 
-- ============================================================

CREATE TABLE Cliente (
    idCliente INT IDENTITY(1,1) PRIMARY KEY,
    NombreCliente VARCHAR(255) NOT NULL,
    TipoCliente VARCHAR(255) NOT NULL
);

CREATE TABLE Modelo (
    id INT IDENTITY(1,1) PRIMARY KEY,
    Nombre VARCHAR(255) NOT NULL
);

CREATE TABLE Linea (
    idLinea INT IDENTITY(1,1) PRIMARY KEY,
    NombreLinea VARCHAR(20) NOT NULL
);

CREATE TABLE Turno (
    idTurno INT IDENTITY(1,1) PRIMARY KEY,
    HorarioInicio TIME NOT NULL,
    HorarioFin TIME NOT NULL
);

CREATE TABLE Usuario (
    id INT IDENTITY(1,1) PRIMARY KEY,
    Usuario VARCHAR(255) NOT NULL,
    Contrasena VARCHAR(255) NOT NULL
);

CREATE TABLE Rol (
    id INT IDENTITY(1,1) PRIMARY KEY,
    Rol VARCHAR(50) NOT NULL
);

CREATE TABLE EstadoPieza (
    idEstado INT IDENTITY(1,1) PRIMARY KEY,
    Estado VARCHAR(255) NOT NULL
);

CREATE TABLE Pedido (
    idPedido INT IDENTITY(1,1) PRIMARY KEY,
    ClienteID INT NOT NULL,
    FechaPedido DATETIME NOT NULL,
    Estado VARCHAR(20) NOT NULL,
    FechaCompromiso DATE NOT NULL,
    CONSTRAINT CHK_Pedido_Estado CHECK (Estado IN ('Finalizado', 'En proceso', 'Cancelado'))
);

CREATE TABLE DetallePedido (
    idDetalle INT IDENTITY(1,1) PRIMARY KEY,
    idPedido INT NOT NULL,
    idModelo INT NOT NULL,
    Color VARCHAR(50) NOT NULL,
    CantidadSolicitada INT NOT NULL
);

CREATE TABLE OrdenProduccion (
    idOrden INT IDENTITY(1,1) PRIMARY KEY,
    idDetalle INT NOT NULL,
    idTurno INT NOT NULL,
    CantidadObjetivo INT NOT NULL,
    FechaCompromiso DATE NOT NULL,
    Estado VARCHAR(20) NOT NULL,
    idUsuarioCreador INT NOT NULL,
    idLinea INT NOT NULL,
    lote VARCHAR(255) NOT NULL,
    CONSTRAINT CHK_Orden_Estado CHECK (Estado IN ('Finalizado', 'En proceso', 'Cancelado'))
);

CREATE TABLE Produccion (
    idProduccion INT IDENTITY(1,1) PRIMARY KEY,
    idOrden INT NOT NULL,
    CantidadProducida INT NOT NULL,
    idUsuarioOperador INT NOT NULL,
    idTurno INT NOT NULL,
    idLinea INT NOT NULL,
    idValidador INT NOT NULL
);

CREATE TABLE UsuarioRol (
    id INT IDENTITY(1,1) PRIMARY KEY,
    idRol INT NOT NULL,
    idUsuario INT NOT NULL
);

CREATE TABLE Auditoria (
    idAuditoria INT IDENTITY(1,1) PRIMARY KEY,
    TablaAfectada VARCHAR(255) NOT NULL,
    registroId INT NOT NULL,
    Accion VARCHAR(255) NOT NULL,
    idUsuario INT NOT NULL,
    FechaAccion DATETIME NOT NULL,
    Motivo VARCHAR(255) NOT NULL,
    ValorAnterior VARCHAR(255) NOT NULL,
    ValorNuevo VARCHAR(255) NOT NULL,
    Categoria VARCHAR(255)
);

CREATE TABLE cajasAlmacen (
    id INT IDENTITY(1,1) PRIMARY KEY,
    estatus VARCHAR(20) NOT NULL,
    fechaInicio DATETIME NOT NULL,
    fechaCierre DATETIME NULL,          -- NULL mientras la caja está Activa
    idUsuario INT NOT NULL,
    CONSTRAINT CHK_Caja_Estatus CHECK (estatus IN ('Activa', 'Cerrada', 'Enviada'))
);

CREATE TABLE Pieza (
    idPieza INT IDENTITY(1,1) PRIMARY KEY,
    idOrden INT NOT NULL,
    idDetalle INT NOT NULL,
    idEstado INT NOT NULL,
    FechaCreacion DATETIME NOT NULL,
    numSerie VARCHAR(255) NOT NULL UNIQUE,
    idCajaAlmacen INT
);

CREATE TABLE Ensamble (
    idEnsamble INT IDENTITY(1,1) PRIMARY KEY,
    idProduccion INT NOT NULL,
    idPieza INT NOT NULL,
    FechaEnsamble DATETIME NOT NULL,
    Ensamblado BIT NOT NULL
);

CREATE TABLE PruebaFuncional (
    idPrueba INT IDENTITY(1,1) PRIMARY KEY,
    idPieza INT NOT NULL,
    idUsuario INT NOT NULL,
    encendido BIT NOT NULL,
    audio BIT NOT NULL,
    carga BIT NOT NULL,
    bluetooth BIT NOT NULL,
    resultado VARCHAR(20) NOT NULL,
    FechaPrueba DATETIME NOT NULL,
    CONSTRAINT CHK_Prueba_Resultado CHECK (resultado IN ('Aprobada', 'Fallida'))
);

CREATE TABLE DetalleDefecto (
    id INT IDENTITY(1,1) PRIMARY KEY,
    idPrueba INT NOT NULL,
    fallo VARCHAR(255) NOT NULL,
    descripcion VARCHAR(255) NOT NULL,
    retrabajo BIT NOT NULL,
    destino VARCHAR(255) NOT NULL,
    fechaRegistro DATETIME NOT NULL
);

CREATE TABLE InspeccionCalidad (
    id INT IDENTITY(1,1) PRIMARY KEY,
    idPieza INT NOT NULL,
    idUsuario INT NOT NULL,
    fechaInspeccion DATETIME NOT NULL,
    apariencia VARCHAR(255) NOT NULL,
    etiqueta VARCHAR(255) NOT NULL,
    accesorios VARCHAR(255) NOT NULL,
    observaciones NVARCHAR(MAX) NOT NULL,
    resultado VARCHAR(20) NOT NULL,
    CONSTRAINT CHK_Inspeccion_Resultado CHECK (resultado IN ('Aprobada', 'Fallida'))
);

CREATE TABLE HallazgoCalidad (
    id INT IDENTITY(1,1) PRIMARY KEY,
    idInspeccion INT NOT NULL,
    causa VARCHAR(255) NOT NULL,
    tipo VARCHAR(255) NOT NULL,
    descripcion NVARCHAR(MAX) NOT NULL,
    gravedad VARCHAR(255) NOT NULL,
    estatus VARCHAR(255) NOT NULL
);

CREATE TABLE DisposicionPieza (
    id INT IDENTITY(1,1) PRIMARY KEY,
    idPieza INT NOT NULL,
    origen VARCHAR(255) NOT NULL,
    destino VARCHAR(255) NOT NULL,
    comentario NVARCHAR(MAX),
    fechaMovimiento DATETIME NOT NULL,
    idUsuario INT NOT NULL
);

CREATE TABLE cajaDetalle (
    id INT IDENTITY(1,1) PRIMARY KEY,
    idCaja INT NOT NULL,
    idDetalle INT
);

CREATE TABLE DisposicionCaja (
    id INT IDENTITY(1,1) PRIMARY KEY,
    idCaja INT NOT NULL,
    origen VARCHAR(255) NOT NULL,
    destino VARCHAR(255) NOT NULL,
    fechaMovimiento DATETIME NOT NULL,
    idUsuario INT NOT NULL
);

CREATE TABLE Envio (
    id INT IDENTITY(1,1) PRIMARY KEY,
    idCliente INT NOT NULL,
    estado VARCHAR(20) NOT NULL,
    fechaEnvio DATETIME NOT NULL,
    fechaEntrega DATETIME NULL,        -- NULL mientras el envío está Pendiente
    guia VARCHAR(255) NOT NULL,
    CONSTRAINT CHK_Envio_Estado CHECK (estado IN ('Pendiente', 'Enviado', 'Entregado'))
);

CREATE TABLE Embarque (
    id INT IDENTITY(1,1) PRIMARY KEY,
    idEnvio INT,
    idCaja INT,
    autorizado BIT
);

CREATE TABLE ProduccionTurno (
    id INT IDENTITY(1,1) PRIMARY KEY,
    idTurno INT NOT NULL,
    idLinea INT NOT NULL,
    idOrden INT NOT NULL,
    produccionObjetivo INT NOT NULL,
    produccionReal INT NOT NULL,
    fecha DATE NOT NULL
);

CREATE TABLE ReporteTurno (
    id INT IDENTITY(1,1) PRIMARY KEY,
    idProduccionTurno INT NOT NULL,
    ProduccionTotal INT NOT NULL,
    produccionObjetivo INT NOT NULL,
    variacion INT NOT NULL,
    aprobadas INT NOT NULL,
    retenidas INT NOT NULL,
    scrap INT NOT NULL,
    retrabajo INT NOT NULL,
    observaciones NVARCHAR(MAX) NOT NULL,
    archivoGenerado VARCHAR(255) NOT NULL,
    fechaGeneracion DATETIME NOT NULL,
    idUsuario INT NOT NULL
);

CREATE TABLE auditoriaCierre (
    id INT IDENTITY(1,1) PRIMARY KEY,
    idReporte INT NOT NULL,
    idUsuario INT NOT NULL,
    accion VARCHAR(20) NOT NULL,
    descripcion NVARCHAR(MAX),
    motivo NVARCHAR(MAX),
    fechaAuditoria DATETIME NOT NULL,
    CONSTRAINT CHK_AudCierre_Accion CHECK (accion IN ('Corrección', 'Reapertura', 'Ajuste'))
);
GO

-- ============================================================
-- 3. CREACIÓN DE LLAVES FORÁNEAS 
-- ============================================================

ALTER TABLE Pedido ADD CONSTRAINT FK_Pedido_Cliente FOREIGN KEY (ClienteID) REFERENCES Cliente(idCliente);

ALTER TABLE DetallePedido ADD CONSTRAINT FK_Detalle_Pedido FOREIGN KEY (idPedido) REFERENCES Pedido(idPedido);
ALTER TABLE DetallePedido ADD CONSTRAINT FK_Detalle_Modelo FOREIGN KEY (idModelo) REFERENCES Modelo(id);

ALTER TABLE OrdenProduccion ADD CONSTRAINT FK_Orden_Detalle FOREIGN KEY (idDetalle) REFERENCES DetallePedido(idDetalle);
ALTER TABLE OrdenProduccion ADD CONSTRAINT FK_Orden_Turno FOREIGN KEY (idTurno) REFERENCES Turno(idTurno);
ALTER TABLE OrdenProduccion ADD CONSTRAINT FK_Orden_Usuario FOREIGN KEY (idUsuarioCreador) REFERENCES Usuario(id);
ALTER TABLE OrdenProduccion ADD CONSTRAINT FK_Orden_Linea FOREIGN KEY (idLinea) REFERENCES Linea(idLinea);

ALTER TABLE Produccion ADD CONSTRAINT FK_Produccion_Orden FOREIGN KEY (idOrden) REFERENCES OrdenProduccion(idOrden);
ALTER TABLE Produccion ADD CONSTRAINT FK_Produccion_Operador FOREIGN KEY (idUsuarioOperador) REFERENCES Usuario(id);
ALTER TABLE Produccion ADD CONSTRAINT FK_Produccion_Validador FOREIGN KEY (idValidador) REFERENCES Usuario(id);
ALTER TABLE Produccion ADD CONSTRAINT FK_Produccion_Turno FOREIGN KEY (idTurno) REFERENCES Turno(idTurno);
ALTER TABLE Produccion ADD CONSTRAINT FK_Produccion_Linea FOREIGN KEY (idLinea) REFERENCES Linea(idLinea);

ALTER TABLE UsuarioRol ADD CONSTRAINT FK_UsrRol_Rol FOREIGN KEY (idRol) REFERENCES Rol(id);
ALTER TABLE UsuarioRol ADD CONSTRAINT FK_UsrRol_Usuario FOREIGN KEY (idUsuario) REFERENCES Usuario(id);

ALTER TABLE Auditoria ADD CONSTRAINT FK_Auditoria_Usuario FOREIGN KEY (idUsuario) REFERENCES Usuario(id);

ALTER TABLE cajasAlmacen ADD CONSTRAINT FK_Caja_Usuario FOREIGN KEY (idUsuario) REFERENCES Usuario(id);

ALTER TABLE Pieza ADD CONSTRAINT FK_Pieza_Orden FOREIGN KEY (idOrden) REFERENCES OrdenProduccion(idOrden);
ALTER TABLE Pieza ADD CONSTRAINT FK_Pieza_Detalle FOREIGN KEY (idDetalle) REFERENCES DetallePedido(idDetalle);
ALTER TABLE Pieza ADD CONSTRAINT FK_Pieza_Estado FOREIGN KEY (idEstado) REFERENCES EstadoPieza(idEstado);
ALTER TABLE Pieza ADD CONSTRAINT FK_Pieza_Caja FOREIGN KEY (idCajaAlmacen) REFERENCES cajasAlmacen(id);

ALTER TABLE Ensamble ADD CONSTRAINT FK_Ensamble_Produccion FOREIGN KEY (idProduccion) REFERENCES Produccion(idProduccion);
ALTER TABLE Ensamble ADD CONSTRAINT FK_Ensamble_Pieza FOREIGN KEY (idPieza) REFERENCES Pieza(idPieza);

ALTER TABLE PruebaFuncional ADD CONSTRAINT FK_Prueba_Pieza FOREIGN KEY (idPieza) REFERENCES Pieza(idPieza);
ALTER TABLE PruebaFuncional ADD CONSTRAINT FK_Prueba_Usuario FOREIGN KEY (idUsuario) REFERENCES Usuario(id);

ALTER TABLE DetalleDefecto ADD CONSTRAINT FK_DetalleDefecto_Prueba FOREIGN KEY (idPrueba) REFERENCES PruebaFuncional(idPrueba);

ALTER TABLE InspeccionCalidad ADD CONSTRAINT FK_Inspeccion_Pieza FOREIGN KEY (idPieza) REFERENCES Pieza(idPieza);
ALTER TABLE InspeccionCalidad ADD CONSTRAINT FK_Inspeccion_Usuario FOREIGN KEY (idUsuario) REFERENCES Usuario(id);

ALTER TABLE HallazgoCalidad ADD CONSTRAINT FK_Hallazgo_Inspeccion FOREIGN KEY (idInspeccion) REFERENCES InspeccionCalidad(id);

ALTER TABLE DisposicionPieza ADD CONSTRAINT FK_DispPieza_Pieza FOREIGN KEY (idPieza) REFERENCES Pieza(idPieza);
ALTER TABLE DisposicionPieza ADD CONSTRAINT FK_DispPieza_Usuario FOREIGN KEY (idUsuario) REFERENCES Usuario(id);

ALTER TABLE cajaDetalle ADD CONSTRAINT FK_CajaDetalle_Caja FOREIGN KEY (idCaja) REFERENCES cajasAlmacen(id);
ALTER TABLE cajaDetalle ADD CONSTRAINT FK_CajaDetalle_Detalle FOREIGN KEY (idDetalle) REFERENCES DetallePedido(idDetalle);

ALTER TABLE DisposicionCaja ADD CONSTRAINT FK_DispCaja_Caja FOREIGN KEY (idCaja) REFERENCES cajasAlmacen(id);
ALTER TABLE DisposicionCaja ADD CONSTRAINT FK_DispCaja_Usuario FOREIGN KEY (idUsuario) REFERENCES Usuario(id);

ALTER TABLE Envio ADD CONSTRAINT FK_Envio_Cliente FOREIGN KEY (idCliente) REFERENCES Cliente(idCliente);

ALTER TABLE Embarque ADD CONSTRAINT FK_Embarque_Envio FOREIGN KEY (idEnvio) REFERENCES Envio(id);
ALTER TABLE Embarque ADD CONSTRAINT FK_Embarque_Caja FOREIGN KEY (idCaja) REFERENCES cajasAlmacen(id);

ALTER TABLE ProduccionTurno ADD CONSTRAINT FK_ProdTurno_Turno FOREIGN KEY (idTurno) REFERENCES Turno(idTurno);
ALTER TABLE ProduccionTurno ADD CONSTRAINT FK_ProdTurno_Linea FOREIGN KEY (idLinea) REFERENCES Linea(idLinea);
ALTER TABLE ProduccionTurno ADD CONSTRAINT FK_ProdTurno_Orden FOREIGN KEY (idOrden) REFERENCES OrdenProduccion(idOrden);

ALTER TABLE ReporteTurno ADD CONSTRAINT FK_Reporte_ProdTurno FOREIGN KEY (idProduccionTurno) REFERENCES ProduccionTurno(id);
ALTER TABLE ReporteTurno ADD CONSTRAINT FK_Reporte_Usuario FOREIGN KEY (idUsuario) REFERENCES Usuario(id);

ALTER TABLE auditoriaCierre ADD CONSTRAINT FK_AudCierre_Reporte FOREIGN KEY (idReporte) REFERENCES ReporteTurno(id);
ALTER TABLE auditoriaCierre ADD CONSTRAINT FK_AudCierre_Usuario FOREIGN KEY (idUsuario) REFERENCES Usuario(id);
GO