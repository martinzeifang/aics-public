"""#2316 — Verlauf der Logikprüfung: damit sie zur Ruhe kommt.

Ohne Gedächtnis sah jeder Lauf den Text zum ersten Mal, und ein Sprachmodell
findet an Prosa immer etwas. Nach vier Durchläufen kamen weiter neue
Vorschläge — ein Prüfwerkzeug, das nie „schlüssig“ sagt, prüft nichts.

Drei Dinge machen die Prüfung endlich:

- **Gewicht:** ``wesentlich`` hält die Prüfung offen, ``redaktionell`` nicht
  (``beurteilung_ki.parse_logik``).
- **Entscheidungen bleiben:** Jeder KI-Hinweis wird hier abgelegt. Was der
  Sachverständige übernommen oder bewusst so belassen hat, steht im nächsten
  Prompt — und :func:`filtern` wirft Wiederholungen **serverseitig** heraus,
  statt sich darauf zu verlassen, dass das Modell der Anweisung folgt.
- **Unveränderter Stand:** :func:`stand` ist eine Prüfsumme über die geprüften
  Daten. Ist sie gleich, liegt das Ergebnis schon vor (:func:`letzter_lauf`).

Gespeichert wird nur der Prüfverlauf, nie Text des Gutachtens.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Any

from shared import db as _sdb

from . import gerichts_db as _gdb

ZIEL_ARTEN = ("beurteilung", "beweisfrage")
ENTSCHEIDUNGEN = ("offen", "uebernommen", "verworfen", "abgeloest")
GEWICHTE = ("wesentlich", "redaktionell")
AEHNLICH_AB = 0.6        # ab hier gilt ein Hinweis als derselbe Punkt
AEHNLICH_STELLE = 0.35   # … an derselben Stelle und von derselben Art schon ab hier
MAX_IM_PROMPT = 30
MAX_BEGRUENDUNG = 1000

_WORT = re.compile(r"[a-zäöüß0-9]{4,}")


def stand(grundlage: str) -> str:
    """Prüfsumme der geprüften Daten (Prompt **ohne** Entscheidungsblock)."""
    return hashlib.sha256(grundlage.encode("utf-8")).hexdigest()[:32]


def _woerter(s: str) -> set[str]:
    return set(_WORT.findall(s.lower()))


def aehnlichkeit(a: dict[str, Any], b: dict[str, Any]) -> float:
    """Derselbe Punkt, anders formuliert? Wortmenge und Zeichenfolge, das Höhere zählt."""
    ta = f"{a.get('stelle', '')} {a.get('beschreibung', '')}".lower()
    tb = f"{b.get('stelle', '')} {b.get('beschreibung', '')}".lower()
    wa, wb = _woerter(ta), _woerter(tb)
    jaccard = len(wa & wb) / len(wa | wb) if wa and wb else 0.0
    # Überdeckung: Ein Hinweis, der den anderen fast vollständig enthält, ist derselbe.
    deckung = len(wa & wb) / min(len(wa), len(wb)) if wa and wb else 0.0
    folge = difflib.SequenceMatcher(None, ta, tb).ratio()
    return max(jaccard, folge, deckung * 0.85)


def _stelle(h: dict[str, Any]) -> str:
    return re.sub(r"[^a-z0-9äöüß]", "", str(h.get("stelle") or "").lower())


def derselbe_punkt(neu: dict[str, Any], alt: dict[str, Any]) -> bool:
    """Wortgleich genug — oder dieselbe Stelle mit derselben Art und ähnlichem Inhalt.

    Ein Modell formuliert einen Punkt bei jedem Lauf anders; an derselben Stelle
    und von derselben Art reicht deshalb eine geringere Ähnlichkeit. Eine Stilfrage
    an einer Stelle, zu der schon entschieden ist, ist kein neuer Punkt.
    """
    w = aehnlichkeit(neu, alt)
    if w >= AEHNLICH_AB:
        return True
    gleiche_stelle = bool(_stelle(neu)) and _stelle(neu) == _stelle(alt)
    if gleiche_stelle and neu.get("art") == alt.get("art") and w >= AEHNLICH_STELLE:
        return True
    return gleiche_stelle and neu.get("gewicht") == "redaktionell" and alt.get("gewicht") == "redaktionell"


def _verbinden(db_path: Path) -> Any:
    _gdb.ensure_db(db_path)
    return _sdb.connect(db_path)


def entschiedene(db_path: Path, projekt: str, ziel_art: str, ziel_id: int) -> list[dict[str, Any]]:
    """Übernommene und bewusst belassene Hinweise zu diesem Ziel, jüngste zuerst."""
    con = _verbinden(db_path)
    try:
        rows = con.execute(
            "SELECT id, art, gewicht, stelle, beschreibung, entscheidung, begruendung "
            "FROM gerichtsgutachten_logik_hinweise WHERE projekt_name=? AND ziel_art=? AND ziel_id=? "
            "AND entscheidung IN ('uebernommen','verworfen') ORDER BY id DESC",
            (projekt, ziel_art, int(ziel_id))).fetchall()
    finally:
        con.close()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        if not any(aehnlichkeit(d, o) >= AEHNLICH_AB for o in out):
            out.append(d)
    return out[:MAX_IM_PROMPT]


def prompt_block(liste: list[dict[str, Any]]) -> str:
    """Die Entscheidungen des Sachverständigen als Datenblock (leer = nichts entschieden)."""
    zeilen = []
    for h in liste:
        was = "bewusst so belassen" if h["entscheidung"] == "verworfen" else "Korrektur übernommen"
        grund = f" — Begründung: {h['begruendung']}" if h.get("begruendung") else ""
        zeilen.append(f"- [{was}] {h.get('stelle') or '—'}: {h.get('beschreibung')}{grund}")
    return "\n".join(zeilen)


def filtern(hinweise: list[dict[str, Any]], liste: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Wiederholungen entschiedener Punkte heraus — unabhängig davon, ob das Modell sie meldet.

    Bewusst belassen → kommt nicht wieder. Übernommen → nur, wenn der Punkt
    **wesentlich** ist (dann trug die Korrektur nicht). Doppelte innerhalb des
    Laufs fallen ebenfalls weg.
    """
    behalten: list[dict[str, Any]] = []
    weg: list[dict[str, Any]] = []
    for h in hinweise:
        gleiche = [e for e in liste if derselbe_punkt(h, e)]
        # Bewusst Belassenes wiegt schwerer als Übernommenes.
        treffer = next((e for e in gleiche if e["entscheidung"] == "verworfen"), gleiche[0] if gleiche else None)
        if treffer and (treffer["entscheidung"] == "verworfen" or h.get("gewicht") != "wesentlich"):
            weg.append(h | {"grund": "bewusst belassen" if treffer["entscheidung"] == "verworfen"
                            else "bereits korrigiert"})
        elif any(derselbe_punkt(h, b) and h.get("art") == b.get("art") for b in behalten):
            weg.append(h | {"grund": "doppelt"})
        else:
            behalten.append(h)
    return behalten, weg


def speichern(db_path: Path, projekt: str, ziel_art: str, ziel_id: int, stand_: str,
              ergebnis: dict[str, Any], von: str) -> dict[str, Any]:
    """Legt den Lauf ab; jeder KI-Hinweis bekommt ``verlauf_id`` für die Entscheidung."""
    lauf = uuid.uuid4().hex
    con = _verbinden(db_path)
    try:
        # Was der Sachverständige im alten Lauf nicht entschieden hat, löst dieser ab.
        con.execute("UPDATE gerichtsgutachten_logik_hinweise SET entscheidung='abgeloest' "
                    "WHERE projekt_name=? AND ziel_art=? AND ziel_id=? AND entscheidung='offen'",
                    (projekt, ziel_art, int(ziel_id)))
        for h in ergebnis.get("hinweise") or []:
            cur = con.execute(
                "INSERT INTO gerichtsgutachten_logik_hinweise (projekt_name, ziel_art, ziel_id, lauf, stand, "
                "art, gewicht, stelle, beschreibung, vorschlag, erstellt_von) VALUES (?,?,?,?,?,?,?,?,?,?,?) "
                "RETURNING id",
                (projekt, ziel_art, int(ziel_id), lauf, stand_, h.get("art", ""), h.get("gewicht", ""),
                 h.get("stelle", ""), h.get("beschreibung", ""), h.get("vorschlag", ""), von))
            h["verlauf_id"] = int(cur.fetchone()["id"])
        con.execute(
            "INSERT INTO gerichtsgutachten_logik_laeufe (lauf, projekt_name, ziel_art, ziel_id, stand, "
            "schluessig, ergebnis_json, erstellt_von) VALUES (?,?,?,?,?,?,?,?)",
            (lauf, projekt, ziel_art, int(ziel_id), stand_, 1 if ergebnis.get("schluessig") else 0,
             json.dumps(ergebnis, ensure_ascii=False, default=str), von))
        con.commit()
    finally:
        con.close()
    return ergebnis | {"lauf": lauf}


def letzter_lauf(db_path: Path, projekt: str, ziel_art: str, ziel_id: int, stand_: str) -> dict[str, Any] | None:
    """Jüngster Lauf zu diesem Ziel, mit den Entscheidungen von heute."""
    con = _verbinden(db_path)
    try:
        r = con.execute("SELECT * FROM gerichtsgutachten_logik_laeufe WHERE projekt_name=? AND ziel_art=? "
                        "AND ziel_id=? ORDER BY id DESC LIMIT 1", (projekt, ziel_art, int(ziel_id))).fetchone()
        if not r:
            return None
        stand_je_id = {int(x["id"]): dict(x) for x in con.execute(
            "SELECT id, entscheidung, begruendung FROM gerichtsgutachten_logik_hinweise WHERE lauf=?",
            (r["lauf"],)).fetchall()}
    finally:
        con.close()
    try:
        ergebnis = json.loads(r["ergebnis_json"] or "{}")
    except ValueError:
        return None
    for h in ergebnis.get("hinweise") or []:
        e = stand_je_id.get(int(h.get("verlauf_id") or 0)) or {}
        h["entscheidung"] = e.get("entscheidung", "offen")
        h["begruendung"] = e.get("begruendung", "")
    return {"am": r["erstellt_am"], "von": r["erstellt_von"], "unveraendert": r["stand"] == stand_,
            "ergebnis": ergebnis}


def entscheiden(db_path: Path, projekt: str, hinweis_id: int, entscheidung: str,
                begruendung: str, von: str) -> dict[str, Any]:
    """Entscheidung des Sachverständigen zu einem Hinweis **dieses** Gutachtens."""
    if entscheidung not in ("uebernommen", "verworfen", "offen"):
        raise ValueError("Unbekannte Entscheidung.")
    con = _verbinden(db_path)
    try:
        cur = con.execute(
            "UPDATE gerichtsgutachten_logik_hinweise SET entscheidung=?, begruendung=?, entschieden_von=?, "
            "entschieden_am=aics_now() WHERE id=? AND projekt_name=? RETURNING id, entscheidung",
            (entscheidung, str(begruendung or "").strip()[:MAX_BEGRUENDUNG], von, int(hinweis_id), projekt))
        r = cur.fetchone()
        con.commit()
    finally:
        con.close()
    if not r:
        raise LookupError("Hinweis nicht gefunden.")
    return dict(r)


__all__ = ["ZIEL_ARTEN", "ENTSCHEIDUNGEN", "GEWICHTE", "AEHNLICH_AB", "AEHNLICH_STELLE", "stand", "aehnlichkeit", "derselbe_punkt",
           "entschiedene", "prompt_block", "filtern", "speichern", "letzter_lauf", "entscheiden"]
