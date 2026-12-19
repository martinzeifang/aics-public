"""G6 — Kreative Ideen (8 Stück).

G6-1 Hypothesen-Tree für Kap. V
G6-2 Drittgutachter-Simulator (Reproduzierbarkeits-Anleitung)
G6-3 Befangenheits-Check vor Annahme (erweitert G0-9)
G6-4 Living-Norms-Watcher-UI (Frontend, nutzt G0-5)
G6-5 Sprach-Linter-Extension — bereits in G0-2/G3-1 mit Slogans + AI-Phrasen
G6-6 Cross-Ref-Linter-API für Gerichtsgutachten
G6-7 Anonymisierungs-Tool — Endpoint für anonymized DOCX
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from shared import db as _sdb

from gutachten import gerichts_db as _gdb
from gutachten.linters import cross_ref as _cross_ref
from gutachten.linters import anonymisierung as _anonym


# ─────────────────────────────────────────────────────────
# G6-1 Hypothesen-Tree
# ─────────────────────────────────────────────────────────

_SCHEMA_HYPOTHESEN = """
CREATE TABLE IF NOT EXISTS gerichtsgutachten_hypothesen (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    beurteilung_id  INTEGER NOT NULL,
    hypothese_text  TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'offen',  -- offen|verworfen|akzeptiert
    begruendung     TEXT NOT NULL DEFAULT '',
    erstellt_am     TEXT NOT NULL DEFAULT (aics_now())
);
CREATE INDEX IF NOT EXISTS idx_hyp_beurt ON gerichtsgutachten_hypothesen(beurteilung_id);
"""


def _ensure_hyp(db_path: Path) -> None:
    con = _sdb.connect(db_path)
    try:
        con.executescript(_SCHEMA_HYPOTHESEN)
        # #2287: Hypothesen je Beweisfrage, nicht nur je Beurteilung. Eine
        # konkurrierende Erklärung entsteht **vor** der Beurteilung — sie ist
        # deren Grundlage. Dazu die Spuren, die sie stützen bzw. ihr widersprechen.
        # Nur wenn nötig: ein ALTER ohne IF-EXISTS nimmt bei jedem Aufruf die
        # Tabellensperre (der DDL-Cache in shared.db greift dafür nicht).
        pflicht = con.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
            "AND table_name='gerichtsgutachten_hypothesen' AND column_name='beurteilung_id' "
            "AND is_nullable='NO'").fetchone()
        if pflicht:
            con.execute("ALTER TABLE gerichtsgutachten_hypothesen ALTER COLUMN beurteilung_id DROP NOT NULL")
        con.execute("ALTER TABLE gerichtsgutachten_hypothesen ADD COLUMN IF NOT EXISTS projekt_name TEXT NOT NULL DEFAULT ''")
        con.execute("ALTER TABLE gerichtsgutachten_hypothesen ADD COLUMN IF NOT EXISTS beweisfrage_id INTEGER")
        for _sp in ("spuren_dafuer", "spuren_dagegen"):
            con.execute(f"ALTER TABLE gerichtsgutachten_hypothesen ADD COLUMN IF NOT EXISTS {_sp} TEXT NOT NULL DEFAULT '[]'")
        # #2289/#2290: KI-Vorschläge — möglicher Ablauf (Pfad) und fehlende Beweise.
        for _sp in ("pfad", "fehlende_beweise"):
            con.execute(f"ALTER TABLE gerichtsgutachten_hypothesen ADD COLUMN IF NOT EXISTS {_sp} TEXT NOT NULL DEFAULT '[]'")
        con.execute("ALTER TABLE gerichtsgutachten_hypothesen ADD COLUMN IF NOT EXISTS typ TEXT NOT NULL DEFAULT ''")
        con.execute("ALTER TABLE gerichtsgutachten_hypothesen ADD COLUMN IF NOT EXISTS herkunft TEXT NOT NULL DEFAULT 'manuell'")
        # Bestand: Projekt über die Beurteilung nachtragen, damit die Übernahme
        # (shared/backup/uebernehmen) die Zeile über die Spalte findet.
        con.execute("""UPDATE gerichtsgutachten_hypothesen h SET projekt_name = b.projekt_name
                       FROM gerichtsgutachten_beurteilungen b
                       WHERE h.projekt_name = '' AND h.beurteilung_id = b.id""")
        con.commit()
    finally:
        con.close()


def _id_liste(v: Any, erlaubt: set[int] | None = None) -> str:
    """Spur-IDs als JSON-Liste. ``erlaubt``: nur Spuren dieses Gutachtens (#2296)."""
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            v = []
    ids = {int(x) for x in (v or []) if str(x).strip().isdigit()}
    if erlaubt is not None:
        ids &= erlaubt
    return json.dumps(sorted(ids))


def _spur_ids(db_path: Path, projekt_name: str) -> set[int]:
    """Pentest 8.9.1 F-05 (#2296): Eine Hypothese verweist nur auf Spuren ihres Gutachtens.

    Vorher wurde jede Zahl gespeichert — fremde und nicht existierende Spuren
    standen dann als „stützt“/„widerspricht“ an der Hypothese.
    """
    from gutachten import spuren as _sp
    return {int(s["id"]) for s in _sp.liste(db_path, projekt_name)} if projekt_name else set()


_TYPEN = ("hauptannahme", "alternative", "unverfaenglich")


def _pfad_json(v: Any, erlaubt: set[int]) -> str:
    """Pfad (Schritte mit Spur-Verweisen) — Spur-IDs nur aus diesem Gutachten (#2296)."""
    from gutachten.hypothesen_ki import pfad
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            v = []
    return json.dumps(pfad(v, erlaubt, set()), ensure_ascii=False)


def _fehlend_json(v: Any) -> str:
    from gutachten.hypothesen_ki import fehlende_beweise
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            v = []
    return json.dumps(fehlende_beweise(v), ensure_ascii=False)


def save_hypothese(db_path: Path, beurteilung_id: int | None, hypothese_text: str,
                   status: str = "offen", begruendung: str = "", *,
                   projekt_name: str = "", beweisfrage_id: int | None = None,
                   spuren_dafuer: Any = None, spuren_dagegen: Any = None,
                   pfad: Any = None, fehlende_beweise: Any = None, typ: str = "",
                   herkunft: str = "manuell") -> int:
    _ensure_hyp(db_path)
    if not projekt_name and beurteilung_id:
        b = next((x for x in _alle_beurteilungen(db_path) if int(x["id"]) == int(beurteilung_id)), None)
        projekt_name = (b or {}).get("projekt_name", "")
    erlaubt = _spur_ids(db_path, projekt_name)
    con = _sdb.connect(db_path)
    try:
        cur = con.execute(
            """INSERT INTO gerichtsgutachten_hypothesen
                 (beurteilung_id, hypothese_text, status, begruendung, projekt_name,
                  beweisfrage_id, spuren_dafuer, spuren_dagegen, pfad, fehlende_beweise, typ, herkunft)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
            (beurteilung_id or None, hypothese_text, status, begruendung, projekt_name,
             beweisfrage_id, _id_liste(spuren_dafuer, erlaubt), _id_liste(spuren_dagegen, erlaubt),
             _pfad_json(pfad, erlaubt), _fehlend_json(fehlende_beweise),
             typ if typ in _TYPEN else "", herkunft if herkunft in ("ki", "manuell") else "manuell"),
        )
        # #2287-Nebenbefund: shared.db nimmt die RETURNING-Zeile selbst als
        # ``lastrowid`` ab; ``fetchone()`` lieferte danach None → jedes Anlegen
        # einer Hypothese endete mit 500.
        neu_id = int(cur.lastrowid)
        con.commit()
        return neu_id
    finally:
        con.close()


def _alle_beurteilungen(db_path: Path) -> list[dict[str, Any]]:
    con = _sdb.connect(db_path)
    try:
        return [dict(r) for r in con.execute(
            "SELECT id, projekt_name FROM gerichtsgutachten_beurteilungen").fetchall()]
    finally:
        con.close()


def _hyp_zeile(r: Any) -> dict[str, Any]:
    d = dict(r)
    for k in ("spuren_dafuer", "spuren_dagegen", "pfad", "fehlende_beweise"):
        try:
            d[k] = json.loads(d.get(k) or "[]")
        except ValueError:
            d[k] = []
    return d


def aendere_hypothese(db_path: Path, hid: int, daten: dict[str, Any]) -> None:
    """Teil-Update (#1805): nur genannte Felder."""
    _ensure_hyp(db_path)
    setz: dict[str, Any] = {}
    for k in ("hypothese_text", "status", "begruendung"):
        if k in daten:
            setz[k] = str(daten.get(k) or "")
    if "status" in setz and setz["status"] not in ("offen", "verworfen", "akzeptiert"):
        setz["status"] = "offen"
    for k in ("beweisfrage_id", "beurteilung_id"):
        if k in daten:
            v = daten.get(k)
            setz[k] = int(v) if str(v or "").strip().isdigit() else None
    if "typ" in daten:
        setz["typ"] = str(daten.get("typ") or "") if daten.get("typ") in _TYPEN else ""
    if "fehlende_beweise" in daten:
        setz["fehlende_beweise"] = _fehlend_json(daten.get("fehlende_beweise"))
    if "spuren_dafuer" in daten or "spuren_dagegen" in daten or "pfad" in daten:
        con = _sdb.connect(db_path)
        try:
            r = con.execute("SELECT projekt_name FROM gerichtsgutachten_hypothesen WHERE id=?",
                            (int(hid),)).fetchone()
        finally:
            con.close()
        erlaubt = _spur_ids(db_path, (dict(r).get("projekt_name") if r else "") or "")
        for k in ("spuren_dafuer", "spuren_dagegen"):
            if k in daten:
                setz[k] = _id_liste(daten.get(k), erlaubt)
        if "pfad" in daten:
            setz["pfad"] = _pfad_json(daten.get("pfad"), erlaubt)
    if not setz:
        return
    con = _sdb.connect(db_path)
    try:
        con.execute(f"UPDATE gerichtsgutachten_hypothesen SET {', '.join(f'{k}=?' for k in setz)} "
                    "WHERE id=?", (*setz.values(), int(hid)))
        con.commit()
    finally:
        con.close()


def list_hypothesen(db_path: Path, beurteilung_id: int | None = None,
                    projekt_name: str | None = None) -> list[dict[str, Any]]:
    _ensure_hyp(db_path)
    con = _sdb.connect(db_path)
    try:
        if beurteilung_id:
            rows = con.execute(
                "SELECT * FROM gerichtsgutachten_hypothesen WHERE beurteilung_id=? ORDER BY id",
                (beurteilung_id,),
            ).fetchall()
        elif projekt_name:
            # Hole alle Hypothesen aller Beurteilungen des Projekts
            ids = [u["id"] for u in _gdb.list_beurteilungen(db_path, projekt_name)] or [-1]
            placeholders = ",".join("?" * len(ids))
            rows = con.execute(
                "SELECT * FROM gerichtsgutachten_hypothesen WHERE projekt_name=? "
                f"OR beurteilung_id IN ({placeholders}) ORDER BY id",
                (projekt_name, *ids),
            ).fetchall()
        else:
            rows = con.execute("SELECT * FROM gerichtsgutachten_hypothesen ORDER BY id").fetchall()
        return [_hyp_zeile(r) for r in rows]
    finally:
        con.close()


def update_hypothese_status(db_path: Path, hid: int, status: str, begruendung: str = "") -> None:
    _ensure_hyp(db_path)
    con = _sdb.connect(db_path)
    try:
        con.execute(
            "UPDATE gerichtsgutachten_hypothesen SET status=?, begruendung=? WHERE id=?",
            (status, begruendung, hid),
        )
        con.commit()
    finally:
        con.close()


def delete_hypothese(db_path: Path, hid: int) -> None:
    _ensure_hyp(db_path)
    con = _sdb.connect(db_path)
    try:
        con.execute("DELETE FROM gerichtsgutachten_hypothesen WHERE id=?", (hid,))
        con.commit()
    finally:
        con.close()


# ─────────────────────────────────────────────────────────
# G6-2 Drittgutachter-Simulator
# ─────────────────────────────────────────────────────────

def build_drittgutachter_prompt(befund: dict[str, Any]) -> str:
    return f"""Du simulierst einen unabhängigen Drittgutachter (DIN EN 16775).
Generiere aus folgendem Befund eine schrittweise Reproduktionsanleitung,
die ein anderer SV nutzen könnte, um zum gleichen Ergebnis zu kommen.

# Befund
- Nr: {befund.get('nr', '')}
- Titel: {befund.get('titel', '')}
- Methode: {befund.get('methode', '')}
- Werkzeug: {befund.get('werkzeug_name', '')} {befund.get('werkzeug_version', '')}
- Beschreibung: {befund.get('beschreibung_text', '')}

Antworte **ausschließlich** als JSON:
```json
{{
  "schritte": ["Schritt 1: ...", "Schritt 2: ..."],
  "voraussetzungen": ["Werkzeug X.Y", "Zugriff auf Asservat-Hash"],
  "erwartetes_ergebnis": "...",
  "potenzielle_abweichungen": ["...", "..."],
  "reproduzierbarkeits_bewertung": "hoch|mittel|niedrig"
}}
```
"""


def selbst_audit(reproduktionsanleitung: dict[str, Any]) -> dict[str, Any]:
    """Bewertet die Reproduktionsanleitung gegen DIN EN 16775-Kriterien."""
    checks = {
        "schritte_vorhanden": bool(reproduktionsanleitung.get("schritte")),
        "werkzeuge_genannt": bool(reproduktionsanleitung.get("voraussetzungen")),
        "ergebnis_definiert": bool(reproduktionsanleitung.get("erwartetes_ergebnis")),
        "reproduzierbarkeit_bewertet": bool(reproduktionsanleitung.get("reproduzierbarkeits_bewertung")),
    }
    score = sum(1 for v in checks.values() if v)
    return {
        "checks": checks,
        "score": score,
        "max_score": len(checks),
        "drittgutachter_tauglich": score == len(checks),
    }


# ─────────────────────────────────────────────────────────
# G6-6 Cross-Ref-Linter-API für Gerichtsgutachten
# ─────────────────────────────────────────────────────────

def cross_ref_check_gerichts(db_path: Path, projekt_name: str) -> dict[str, Any]:
    """Wendet den cross_ref-Linter aus G0-2 auf ein konkretes Gerichtsgutachten an."""
    beweisfragen = _gdb.list_beweisfragen(db_path, projekt_name)
    befunde = _gdb.list_befunde(db_path, projekt_name)
    beurteilungen = _gdb.list_beurteilungen(db_path, projekt_name)
    hints = _cross_ref.lint_struktur(beweisfragen, befunde, beurteilungen)
    return {
        "hints": hints,
        "errors": [h for h in hints if h["level"] == "error"],
        "warnings": [h for h in hints if h["level"] == "warn"],
        "ok": all(h["level"] != "error" for h in hints),
    }


# ─────────────────────────────────────────────────────────
# G6-7 Anonymisierungs-Tool für DOCX-Export
# ─────────────────────────────────────────────────────────

def anonymize_gerichts_data(db_path: Path, projekt_name: str) -> dict[str, Any]:
    """Anonymisiert alle Text-Felder eines Projekts (für Peer-Review / Lehre)."""
    projekt = _gdb.load_gerichts_projekt(db_path, projekt_name) or {}
    if not projekt:
        return {}
    befunde = _gdb.list_befunde(db_path, projekt_name)
    beurteilungen = _gdb.list_beurteilungen(db_path, projekt_name)
    beweisfragen = _gdb.list_beweisfragen(db_path, projekt_name)

    def anon(d: dict[str, Any], fields: list[str]) -> dict[str, Any]:
        out = dict(d)
        for f in fields:
            if f in out and isinstance(out[f], str):
                out[f] = _anonym.anonymize(out[f])
        return out

    return {
        "projekt": anon(projekt, ["gericht", "kammer", "aktenzeichen", "klaeger_name",
                                  "klaeger_anwalt", "beklagter_name", "beklagter_anwalt",
                                  "thema", "sv_anschrift", "sv_kontakt"]),
        "beweisfragen": [anon(f, ["frage_text", "antwort_text"]) for f in beweisfragen],
        "befunde": [anon(b, ["titel", "beschreibung_text", "zeugen_text"]) for b in befunde],
        "beurteilungen": [anon(u, ["titel", "soll_text", "ist_text",
                                    "kausalitaet_text", "bewertung_text"]) for u in beurteilungen],
        "anonymisiert_am": __import__("datetime").datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
