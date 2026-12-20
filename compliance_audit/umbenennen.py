"""Compliance-Audit-Projekt umbenennen (#2307).

Der Projektname ist im Compliance-Audit der Schlüssel — es gibt keine
Projekt-ID, auf die die übrigen Tabellen zeigen. Ein Umbenennen nur der
Projektzeile ließe Fragen, Wasserstand, Berichtsläufe und KI-Herkunft verwaist
zurück: Sie wären noch da, gehörten aber zu keinem Projekt mehr, und das sähe
aus wie ein leeres Audit.

Deshalb ist dies die **eine** Stelle, die alle Verweise kennt, und sie ändert
sie in **einer** Transaktion — entweder heißt das Projekt danach überall neu
oder nirgends. Die Liste ist bewusst kurz und vollständig gegen Produktiv
geprüft (Volltextsuche über alle Textspalten, 20.12.2026).

**Bewusst nicht umbenannt** wird Historie: das Audit-Protokoll, Freitexte
(z. B. Verfahrensereignisse eines Gutachtens) und die Dateinamen bereits
erzeugter Berichte. Was damals geschah, geschah unter dem damaligen Namen.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

from shared import db as _sdb

# (db_path, Tabelle, Namensspalte, Modul-Filter) — Modul-Filter nur bei den
# geteilten Registern, in denen mehrere Module ihre Projekte führen.
_AUDIT_DB = Path('data/db/gutachten.sqlite')


def _ziele(audit_db: Path) -> List[Tuple[Path, str, str, str]]:
    from shared import ki_herkunft, prompt_hinweise
    return [
        (audit_db, 'gutachten_projects', 'name', ''),
        (audit_db, 'gutachten_questions', 'project_name', ''),
        (audit_db, 'gutachten_assessments', 'project_name', ''),
        (audit_db, 'gutachten_drafts', 'project_name', ''),
        (audit_db, 'audit_wasserstand', 'project_name', ''),
        (audit_db, 'gutachten_bericht_runs', 'projekt', ''),
        # Brücke ins Gutachten-Modul: Norm-Zitate hängen am Audit-Namen
        # (gutachten/cross_view.py). Das Konvertierungs-Protokoll
        # ``gutachten_audit_to_pg_log`` ist Historie und bleibt.
        (audit_db, 'audit_norm_zitate', 'audit_projekt_name', ''),
        (ki_herkunft.DB_PATH, 'ki_herkunft', 'projekt_name', 'compliance_audit'),
        (prompt_hinweise.DB_PATH, 'prompt_hinweise', 'projekt_name', 'compliance_audit'),
    ]


class UmbenennenFehler(ValueError):
    """Fachlicher Fehler mit HTTP-Code (400/404/409)."""

    def __init__(self, code: int, meldung: str):
        super().__init__(meldung)
        self.code = code


def pruefe_name(name: str) -> str:
    """Gleiche Regel wie beim Anlegen (#2305): nicht leer, kein Schrägstrich."""
    name = (name or '').strip()
    if not name:
        raise UmbenennenFehler(400, 'Der Name darf nicht leer sein.')
    if '/' in name or '\\' in name:
        raise UmbenennenFehler(400, 'Der Name darf keine Schrägstriche (/ oder \\) enthalten.')
    return name


def umbenennen(alt: str, neu: str, *, audit_db: Path = _AUDIT_DB) -> Dict[str, Any]:
    """Benennt ein Projekt samt aller Verweise um. Liefert die Zeilen je Tabelle."""
    neu = pruefe_name(neu)
    if neu == alt:
        raise UmbenennenFehler(400, 'Der neue Name ist derselbe wie der bisherige.')
    con = _sdb.connect(audit_db)
    zeilen: Dict[str, int] = {}
    try:
        vorhanden = con.execute(
            'SELECT count(*) AS n FROM gutachten_projects WHERE name=?', (alt,)).fetchone()
        if not vorhanden or not vorhanden['n']:
            raise UmbenennenFehler(404, 'Projekt nicht gefunden.')
        belegt = con.execute(
            'SELECT count(*) AS n FROM gutachten_projects WHERE name=?', (neu,)).fetchone()
        if belegt and belegt['n']:
            raise UmbenennenFehler(409, f'Ein Projekt „{neu}“ gibt es bereits.')
        for pfad, tabelle, spalte, modul in _ziele(audit_db):
            schema = _sdb.schema_for(pfad)
            qual = f'"{schema}"."{tabelle}"'
            da = con.execute('SELECT to_regclass(?) AS r', (f'{schema}.{tabelle}',)).fetchone()
            if not da or not da['r']:
                continue  # Register noch nie benutzt → nichts umzubenennen
            sql = f'UPDATE {qual} SET "{spalte}"=? WHERE "{spalte}"=?'  # nosec B608 — Bezeichner aus fester Liste oben
            werte: tuple = (neu, alt)
            if modul:
                sql += ' AND modul=?'
                werte += (modul,)
            zeilen[tabelle] = con.execute(sql, werte).rowcount
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    return zeilen
