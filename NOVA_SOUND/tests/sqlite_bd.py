"""BD de pruebas en memoria (SQLite) que carga el esquema REAL de nova_sound.sql.

Sirve para EJECUTAR la lógica de los servicios (consultas, uniones, transacciones, reglas de negocio).
Solo traduce lo imprescindible de T-SQL (paginación OFFSET/FETCH y hints WITH(...)); las consultas nuevas
usan SQL portable a propósito. NO sustituye una prueba en SQL Server real.
"""
import datetime as dt
import os
import re
import sqlite3
from contextlib import contextmanager

import db

RAIZ = os.path.join(os.path.dirname(__file__), "..")
sqlite3.register_adapter(dt.datetime, lambda d: d.isoformat(sep=" "))
sqlite3.register_adapter(dt.date, lambda d: d.isoformat())
sqlite3.register_adapter(dt.time, lambda t: t.isoformat())
sqlite3.register_converter("DATETIME", lambda b: dt.datetime.fromisoformat(b.decode()))
sqlite3.register_converter("DATE", lambda b: dt.date.fromisoformat(b.decode()))
sqlite3.register_converter("TIME", lambda b: dt.time.fromisoformat(b.decode()))


def _esquema():
    txt = open(os.path.join(RAIZ, "nova_sound.sql"), encoding="utf-8-sig").read()
    tablas = []
    for m in re.finditer(r"CREATE TABLE (\w+) \((.*?)\n\);", txt, re.S):
        cuerpo = re.sub(r"--[^\n]*", "", m.group(2))
        cuerpo = cuerpo.replace("INT IDENTITY(1,1) PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT")
        cuerpo = cuerpo.replace("NVARCHAR(MAX)", "TEXT")
        tablas.append(f"CREATE TABLE {m.group(1)} ({cuerpo});")
    tablas = [t.replace("idProduccionTurno INT NOT NULL", "idProduccionTurno INT") if t.startswith("CREATE TABLE ReporteTurno") else t
              for t in tablas]                                                   # sql/01_migracion.sql (5)
    tablas.append("ALTER TABLE Usuario ADD COLUMN Nombre VARCHAR(255);")   # sql/01_migracion.sql
    for col in ("idTurno INT", "fechaTurno DATE", "empacadas INT NOT NULL DEFAULT 0"):
        tablas.append(f"ALTER TABLE ReporteTurno ADD COLUMN {col};")
    mig = open(os.path.join(RAIZ, "sql", "01_migracion.sql"), encoding="utf-8-sig").read()
    for m in re.finditer(r"CREATE TABLE (\w+) \((.*?)\n\);", mig, re.S):         # tablas nuevas de la migración
        tablas.append(f"CREATE TABLE {m.group(1)} ({m.group(2).replace('INT IDENTITY(1,1) PRIMARY KEY', 'INTEGER PRIMARY KEY AUTOINCREMENT').replace('NVARCHAR(MAX)', 'TEXT')});")
    return tablas


def _tr(sql):
    swap = False
    if "OFFSET ? ROWS FETCH NEXT ? ROWS ONLY" in sql:
        sql, swap = sql.replace("OFFSET ? ROWS FETCH NEXT ? ROWS ONLY", "LIMIT ? OFFSET ?"), True
    sql = re.sub(r"\s+WITH\s*\((?:UPDLOCK|HOLDLOCK|ROWLOCK|NOLOCK)[^)]*\)", "", sql, flags=re.I)
    m = re.match(r"\s*SELECT\s+TOP\s+(\d+)\s", sql, re.I)      # SELECT TOP n ... -> ... LIMIT n
    if m:
        sql = re.sub(r"TOP\s+\d+\s", "", sql, count=1, flags=re.I).rstrip().rstrip(";") + f" LIMIT {m.group(1)}"
    return sql, swap


_RE_FECHA = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(\.\d+)?$")


def _fila(r):
    """SQLite no convierte MAX(fecha)/COALESCE(fecha) a datetime; SQL Server (pyodbc) sí."""
    d = dict(r)
    for k, v in d.items():
        if isinstance(v, str) and _RE_FECHA.match(v):
            d[k] = dt.datetime.fromisoformat(v)
    return d


class BD:
    def __init__(self):
        self.con = sqlite3.connect(":memory:", check_same_thread=False, detect_types=sqlite3.PARSE_DECLTYPES, isolation_level=None)
        self.con.row_factory = sqlite3.Row
        self.con.create_function("RIGHT", 2, lambda texto, n: None if texto is None else texto[-n:])   # T-SQL RIGHT()
        for t in _esquema():
            self.con.execute(t)
        self.sembrar()

    def sembrar(self):
        c = self.con
        c.executemany("INSERT INTO Rol (Rol) VALUES (?)", [("Operador",), ("Inspector",), ("Gerente",)])
        c.executemany("INSERT INTO Modelo (Nombre) VALUES (?)", [("NS-MINI",), ("NS-SPORT",), ("NS-PRO",), ("NS-MAX",)])
        c.executemany("INSERT INTO Linea (NombreLinea) VALUES (?)", [("L-01",), ("L-02",), ("L-03",)])
        c.execute("INSERT INTO Turno (HorarioInicio, HorarioFin) VALUES (?, ?)", (dt.time(0, 0), dt.time(14, 0)))
        c.execute("INSERT INTO Turno (HorarioInicio, HorarioFin) VALUES (?, ?)", (dt.time(14, 0), dt.time(23, 59, 59)))
        c.executemany("INSERT INTO EstadoPieza (Estado) VALUES (?)", [(e,) for e in (
            "Ensamblada", "Pruebas Funcionales", "Aprobada", "En retención", "En retrabajo", "Scrap", "Empacada", "Embarcada")])

    # --- API compatible con db.py
    def query(self, sql, params=()):
        sql, swap = _tr(sql)
        params = list(params)
        if swap:
            params[-2], params[-1] = params[-1], params[-2]
        return [_fila(r) for r in self.con.execute(sql, params).fetchall()]

    def execute(self, sql, params=()):
        sql, _ = _tr(sql)
        return self.con.execute(sql, list(params)).rowcount

    def executemany(self, sql, seq):
        sql, _ = _tr(sql)
        return self.con.executemany(sql, [list(p) for p in seq]).rowcount

    def insert(self, tabla, _id, valores):
        cols = ", ".join(valores)
        marcas = ", ".join("?" for _ in valores)
        return self.con.execute(f"INSERT INTO {tabla} ({cols}) VALUES ({marcas})", list(valores.values())).lastrowid


@contextmanager
def bd_en_memoria(monkeypatch=None):
    """Sustituye las funciones de db.py por la BD SQLite durante el bloque `with`."""
    b = BD()
    originales = {n: getattr(db, n) for n in ("query", "query_one", "scalar", "execute", "executemany", "insert", "transaction")}

    def query_one(sql, params=()):
        r = b.query(sql, params)
        return r[0] if r else None

    def scalar(sql, params=()):
        r = b.query(sql, params)
        return next(iter(r[0].values())) if r else None

    @contextmanager
    def transaction():
        b.con.execute("BEGIN")
        try:
            yield
            b.con.execute("COMMIT")
        except Exception:
            b.con.execute("ROLLBACK")
            raise

    db.query, db.query_one, db.scalar = b.query, query_one, scalar
    db.execute, db.insert, db.transaction = b.execute, b.insert, transaction
    db.executemany = b.executemany
    try:
        yield b
    finally:
        for n, f in originales.items():
            setattr(db, n, f)
