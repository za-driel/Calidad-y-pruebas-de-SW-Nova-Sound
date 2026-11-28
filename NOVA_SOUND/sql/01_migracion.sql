/* Cambios mínimos al esquema original para que el backend funcione.
   Ejecutar UNA vez sobre la BD nova_sound, después de nova_sound.sql.

   1) Usuario.Nombre: el formulario de registro pide "Nombre / ID Operador" y
      el correo; la tabla solo tenía Usuario + Contrasena. Se guarda el correo
      en Usuario.Usuario (es el que se usa para iniciar sesión) y el nombre aquí.
*/
USE [nova_sound];
GO

IF COL_LENGTH('Usuario', 'Nombre') IS NULL
    ALTER TABLE [Usuario] ADD [Nombre] VARCHAR(255) NULL;
GO

/* 2) Índices que el backend usa para buscar (opcionales pero recomendados). */
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'UX_Usuario_Usuario')
    CREATE UNIQUE INDEX UX_Usuario_Usuario ON [Usuario]([Usuario]);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_OrdenProduccion_lote')
    CREATE INDEX IX_OrdenProduccion_lote ON [OrdenProduccion]([lote]);
GO

/* 3) Fechas que quedan vacías al inicio del ciclo (si la BD se creó con la versión
      original del script, estas columnas eran NOT NULL y Empaque/Embarque no podían
      guardar una caja Activa ni un envío Pendiente). Es seguro ejecutarlo varias veces. */
IF EXISTS (SELECT 1 FROM sys.columns WHERE object_id = OBJECT_ID('cajasAlmacen') AND name = 'fechaCierre' AND is_nullable = 0)
    ALTER TABLE [cajasAlmacen] ALTER COLUMN [fechaCierre] DATETIME NULL;
IF EXISTS (SELECT 1 FROM sys.columns WHERE object_id = OBJECT_ID('Envio') AND name = 'fechaEntrega' AND is_nullable = 0)
    ALTER TABLE [Envio] ALTER COLUMN [fechaEntrega] DATETIME NULL;
GO

/* 4) Índices para las consultas de Pruebas, Calidad, Empaque y Embarque. */
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Pieza_Estado')
    CREATE INDEX IX_Pieza_Estado ON [Pieza]([idEstado]);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Pieza_Caja')
    CREATE INDEX IX_Pieza_Caja ON [Pieza]([idCajaAlmacen]);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Inspeccion_Pieza')
    CREATE INDEX IX_Inspeccion_Pieza ON [InspeccionCalidad]([idPieza], [fechaInspeccion]);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Embarque_Caja')
    CREATE INDEX IX_Embarque_Caja ON [Embarque]([idCaja]);
GO
