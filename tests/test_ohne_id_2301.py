"""#2301: INSERT in Tabellen ohne id-Spalte schreibt nur einmal je Prozess
einen Fehlversuch (`RETURNING id`) — danach kein ERROR mehr im Postgres-Log.
"""
from __future__ import annotations

from pathlib import Path

from shared import db as sdb


class _ZaehlCursor:
    """Zählt die Anweisungen, die beim echten Cursor ankommen."""

    def __init__(self, cur):
        self._cur = cur
        self.sql: list[str] = []

    def execute(self, q, p=None):
        self.sql.append(q)
        return self._cur.execute(q, p) if p is not None else self._cur.execute(q)

    def __getattr__(self, name):
        return getattr(self._cur, name)


def _db(tmp_path: Path) -> Path:
    return tmp_path / "pytest_ohne_id_2301.sqlite"


def _anlegen(pfad: Path) -> None:
    with sdb.connect(pfad) as con:
        con.execute("CREATE TABLE IF NOT EXISTS t2301_ohne (k TEXT PRIMARY KEY, v TEXT)")
        con.execute("CREATE TABLE IF NOT EXISTS t2301_mit "
                    "(id SERIAL PRIMARY KEY, v TEXT)")
        con.commit()


class _ZaehlConn:
    """Reicht jeden Cursor als `_ZaehlCursor` heraus."""

    def __init__(self, conn):
        self._conn = conn
        self.cursors: list[_ZaehlCursor] = []

    def cursor(self, *a, **kw):
        c = _ZaehlCursor(self._conn.cursor(*a, **kw))
        self.cursors.append(c)
        return c

    def __getattr__(self, name):
        return getattr(self._conn, name)


def _returning_versuche(pfad: Path, sql: str, params) -> tuple[int, object]:
    with sdb.connect(pfad) as con:
        zaehl = _ZaehlConn(con._conn)
        con._conn = zaehl
        cur = con.execute(sql, params)
        con.commit()
        con._conn = zaehl._conn
        sqls = [s for c in zaehl.cursors for s in c.sql]
        return sum("RETURNING id" in s for s in sqls), cur.lastrowid


def test_tabelle_ohne_id_wird_nur_einmal_probiert(tmp_path):
    pfad = _db(tmp_path)
    _anlegen(pfad)
    getattr(sdb, "_OHNE_ID", set()).clear()
    erst, _ = _returning_versuche(
        pfad, "INSERT INTO t2301_ohne (k, v) VALUES (?, ?)", ("a", "1"))
    dann, _ = _returning_versuche(
        pfad, "INSERT INTO t2301_ohne (k, v) VALUES (?, ?)", ("b", "2"))
    assert erst == 1
    assert dann == 0
    with sdb.connect(pfad) as con:
        n = con.execute("SELECT count(*) AS n FROM t2301_ohne").fetchone()
    assert (n["n"] if hasattr(n, "keys") else n[0]) == 2


def test_tabelle_mit_id_liefert_weiter_lastrowid(tmp_path):
    pfad = _db(tmp_path)
    _anlegen(pfad)
    getattr(sdb, "_OHNE_ID", set()).clear()
    for _ in range(2):
        versuche, rid = _returning_versuche(
            pfad, "INSERT INTO t2301_mit (v) VALUES (?)", ("x",))
        assert versuche == 1
        assert rid is not None


def test_vertippte_spalte_schaltet_lastrowid_nicht_ab(tmp_path):
    """42703 wegen einer falschen Spalte darf die Tabelle nicht als „ohne id“ merken."""
    pfad = _db(tmp_path)
    _anlegen(pfad)
    getattr(sdb, "_OHNE_ID", set()).clear()
    try:
        with sdb.connect(pfad) as con:
            con.execute("INSERT INTO t2301_mit (gibtsnicht) VALUES (?)", ("x",))
    except Exception:
        pass
    assert not any(k.endswith(".t2301_mit") for k in getattr(sdb, "_OHNE_ID", set()))
    _, rid = _returning_versuche(pfad, "INSERT INTO t2301_mit (v) VALUES (?)", ("y",))
    assert rid is not None
