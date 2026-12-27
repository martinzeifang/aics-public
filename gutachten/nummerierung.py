"""#2271 — Nummer und Reihenfolge von Befunden/Beurteilungen je Beweisfrage.

**Die eine Stelle**, an der die Nummer entsteht. API, Export (Standard-Renderer
und Vorlagen-Pfad), Linter und Frontend lesen das Ergebnis; keiner rechnet nach
(Lehre #1703/S9: zwei Rechenwege sind zwei Wahrheiten).

Regeln:

- Ein Eintrag hat eine **Hauptfrage** (``beweisfrage_id``) und optional
  **weitere Fragen** (``weitere_beweisfrage_ids``). Die Nummer folgt allein der
  Hauptfrage: ``<Kapitel>.<Frage-Nr>.<lfd>`` (Befund zu Frage 3 → ``4.3.1``).
- **Gerechnet beim Lesen, nicht gespeichert** (Lehre #1820): Die Fragen lassen
  sich umsortieren (▲▼ tauscht ihre ``nr``, #2126). Eine gespeicherte Nummer
  wäre danach falsch, eine gerechnete zieht mit.
- **Ohne Hauptfrage** („allgemein") gilt eine von Hand gesetzte Nummer weiter.
  So drucken Bestandsgutachten unverändert. Fehlt sie, entsteht
  ``<Kapitel>.0.<lfd>``.
- Eine Hauptfrage, die es nicht mehr gibt, zählt als „allgemein". Eine Nummer,
  die auf eine gelöschte Frage zeigt, wäre eine Aussage ohne Gegenstand.
- Reihenfolge: allgemein vorweg, dann die Fragen in ihrer Reihenfolge
  (``nr``, ``id``), innerhalb einer Frage nach ``reihenfolge``, dann Anlage.

Reine Funktionen ohne DB, testbar.
"""
from __future__ import annotations

from typing import Any, Iterable

#: Kapitelnummer im Gutachten (Kap. IV Befunde, Kap. V Beurteilungen).
KAPITEL = {"befund": 4, "beurteilung": 5}


def _int_oder_none(v: Any) -> int | None:
    if v in (None, "", 0, "0"):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def fragen_ordnung(beweisfragen: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Beweisfragen in maßgeblicher Reihenfolge (wie ``list_beweisfragen``)."""
    return sorted(beweisfragen, key=lambda f: (int(f.get("nr") or 0), int(f.get("id") or 0)))


def _sortschluessel(e: dict[str, Any]) -> tuple[int, int]:
    return (int(e.get("reihenfolge") or 0), int(e.get("id") or 0))


def nummeriere(eintraege: list[dict[str, Any]], beweisfragen: list[dict[str, Any]],
               art: str) -> list[dict[str, Any]]:
    """Ordnet ``eintraege`` und setzt die gerechneten Felder.

    Gesetzt werden je Eintrag:

    - ``nr``: die anzuzeigende/zu druckende Nummer
    - ``nr_manuell``: der gespeicherte Wert (für das Formular)
    - ``beweisfrage_id``: die gültige Hauptfrage oder ``None``
    - ``beweisfrage_nr``: deren Nummer oder ``None``
    - ``weitere_beweisfrage_ids``: nur noch existierende, ohne die Hauptfrage
    - ``nr_auto``: ``True``, wenn die Nummer gerechnet ist

    Gibt eine **neue** Liste zurück. Die Eingabedicts werden ergänzt, nicht kopiert:
    Aufrufer bekommen sie ohnehin frisch aus der DB.
    """
    kapitel = KAPITEL[art]
    fragen = fragen_ordnung(beweisfragen)
    frage_nr = {int(f["id"]): int(f.get("nr") or 0) for f in fragen}

    allgemein: list[dict[str, Any]] = []
    je_frage: dict[int, list[dict[str, Any]]] = {fid: [] for fid in frage_nr}
    for e in eintraege:
        manuell = str(e.get("nr") or "").strip()
        e["nr_manuell"] = manuell
        haupt = _int_oder_none(e.get("beweisfrage_id"))
        if haupt not in frage_nr:
            haupt = None
        e["beweisfrage_id"] = haupt
        e["beweisfrage_nr"] = frage_nr.get(haupt) if haupt else None
        weitere = []
        for w in e.get("weitere_beweisfrage_ids") or []:
            wi = _int_oder_none(w)
            if wi in frage_nr and wi != haupt and wi not in weitere:
                weitere.append(wi)
        e["weitere_beweisfrage_ids"] = weitere
        (je_frage[haupt] if haupt else allgemein).append(e)

    ergebnis: list[dict[str, Any]] = []
    for lfd, e in enumerate(sorted(allgemein, key=_sortschluessel), start=1):
        if e["nr_manuell"]:
            e["nr"], e["nr_auto"] = e["nr_manuell"], False
        else:
            e["nr"], e["nr_auto"] = f"{kapitel}.0.{lfd}", True
        ergebnis.append(e)
    for f in fragen:
        fid = int(f["id"])
        for lfd, e in enumerate(sorted(je_frage[fid], key=_sortschluessel), start=1):
            e["nr"], e["nr_auto"] = f"{kapitel}.{frage_nr[fid]}.{lfd}", True
            ergebnis.append(e)
    return ergebnis


def zu_frage(eintraege: list[dict[str, Any]], frage_id: int | None) -> list[dict[str, Any]]:
    """Einträge, die zu ``frage_id`` gehören (Haupt- **oder** weitere Frage).

    ``None`` = allgemein (ohne Hauptfrage). Für Filter und KI-Kontext.
    """
    if frage_id is None:
        return [e for e in eintraege if e.get("beweisfrage_id") is None]
    return [e for e in eintraege
            if e.get("beweisfrage_id") == frage_id
            or frage_id in (e.get("weitere_beweisfrage_ids") or [])]


def gruppen(eintraege: list[dict[str, Any]], beweisfragen: list[dict[str, Any]]
            ) -> list[tuple[dict[str, Any] | None, list[dict[str, Any]]]]:
    """Für den Export: ``[(frage|None, [einträge nach Hauptfrage])]`` in Druckreihenfolge.

    Ein Eintrag erscheint **einmal**, unter seiner Hauptfrage. Weitere Fragen
    werden am Eintrag genannt, nicht doppelt gedruckt; ein Gutachten, das
    denselben Befund zweimal enthält, liest sich wie zwei Befunde.
    Leere Gruppen fallen weg.
    """
    out: list[tuple[dict[str, Any] | None, list[dict[str, Any]]]] = []
    allg = [e for e in eintraege if e.get("beweisfrage_id") is None]
    if allg:
        out.append((None, allg))
    for f in fragen_ordnung(beweisfragen):
        teil = [e for e in eintraege if e.get("beweisfrage_id") == int(f["id"])]
        if teil:
            out.append((f, teil))
    return out


def ist_gegliedert(eintraege: list[dict[str, Any]]) -> bool:
    """True, sobald mindestens ein Eintrag einer Frage zugeordnet ist.

    Ohne jede Zuordnung bleibt der Export wie bisher. Ein Altgutachten bekommt
    keine Zwischenzeilen, nach denen niemand gefragt hat.
    """
    return any(e.get("beweisfrage_id") is not None for e in eintraege)


def nr_map(eintraege: list[dict[str, Any]]) -> dict[int, str]:
    """``{id: nr}`` — um Bezüge (``befund_ids``) mit Nummern statt DB-IDs zu drucken."""
    return {int(e["id"]): str(e.get("nr") or e["id"]) for e in eintraege if e.get("id") is not None}
