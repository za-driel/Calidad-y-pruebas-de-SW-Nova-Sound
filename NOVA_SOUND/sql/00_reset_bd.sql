-- ============================================================
-- ¡DESTRUCTIVO! Borra la base nova_sound completa (datos incluidos).
-- Úsalo solo en desarrollo, cuando quieras empezar de cero. Después ejecuta:
--   nova_sound.sql -> sql/01_migracion.sql -> sql/02_seed.sql
-- ============================================================
USE master;
GO
IF DB_ID('nova_sound') IS NOT NULL
BEGIN
    ALTER DATABASE nova_sound SET SINGLE_USER WITH ROLLBACK IMMEDIATE;
    DROP DATABASE nova_sound;
END;
GO
