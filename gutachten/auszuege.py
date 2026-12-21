"""Teilgutachten und Kurzfassung (#2308).

Wunsch aus dem Betrieb: einzelne Beweisfragen als **Teilgutachten** exportieren
und eine **Kurzfassung**, die nur die Fragen mit den Antworten enthält. Dabei
muss immer klar sein, dass es kein vollständiges Gutachten ist.

Diese Datei ist die eine Stelle für drei Dinge:

- **Auswahl** (``waehle``): Gefiltert wird der Datenbestand, nicht das Layout.
  Standard-Renderer und hochgeladene Word-Vorlagen bekommen dieselben,
  bereits gefilterten Listen. Zwei Filter (einer je Renderer) wären zwei
  Wahrheiten darüber, was in einem Teilgutachten steht.
- **Kennzeichnung** (``hinweis``, ``kopfzeile``, ``titel``): Die Texte stehen
  nur hier, Renderer und Vorlagen lesen sie von hier.
- **Absicherung** (``stelle_hinweis_sicher``): Eine hochgeladene Vorlage kann
  den Hinweis weglassen. Fehlt er im fertigen Dokument, wird er eingesetzt.
  Die Kennzeichnung hängt nicht davon ab, dass jemand an die Vorlage gedacht hat.

**Die Nummern bleiben die des vollständigen Gutachtens.** Befund 4.3.1 heißt im
Teilgutachten genauso. Sonst verweisen zwei Fassungen desselben Gutachtens mit
derselben Nummer auf verschiedene Befunde.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

VOLLSTAENDIG = "vollstaendig"
TEILGUTACHTEN = "teilgutachten"
KURZFASSUNG = "kurzfassung"
ARTEN: tuple[str, ...] = (VOLLSTAENDIG, TEILGUTACHTEN, KURZFASSUNG)

#: Dieses Wortpaar steht in jedem Hinweis und jeder Kopfzeile. ``stelle_hinweis_sicher``
#: erkennt daran, ob eine Vorlage die Kennzeichnung schon trägt.
MARKER = "kein vollständiges Gutachten"

LABEL = {
    VOLLSTAENDIG: "Vollständiges Gutachten",
    TEILGUTACHTEN: "Teilgutachten",
    KURZFASSUNG: "Kurzfassung",
}


def normalisiere_art(art: Any) -> str:
    """Leer → ``vollstaendig``; unbekannt → ``ValueError`` (kein stilles Zurückfallen).

    Ein vertipptes ``art=teilgutachen`` darf nicht als vollständiges Gutachten
    herauskommen: Dann läge ein vollständiges Dokument dort, wo der Anwender
    einen Auszug erwartet, und er gibt mehr heraus als beabsichtigt.
    """
    a = str(art or "").strip().lower()
    if not a:
        return VOLLSTAENDIG
    if a not in ARTEN:
        raise ValueError(f"Unbekannte Berichtsart '{art}'. Erlaubt: {', '.join(ARTEN)}")
    return a


def parse_fragen(raw: Any) -> list[int]:
    """``"3,5"`` oder ``[3, 5]`` → ``[3, 5]`` (IDs der Beweisfragen). Ungültiges → ValueError."""
    if raw is None or raw == "":
        return []
    teile: Iterable[Any] = raw if isinstance(raw, (list, tuple)) else str(raw).split(",")
    out: list[int] = []
    for t in teile:
        s = str(t).strip()
        if not s:
            continue
        if not s.isdigit():
            raise ValueError(f"Ungültige Beweisfragen-Kennung '{s}'")
        if int(s) not in out:
            out.append(int(s))
    return out


def ist_auszug(art: str) -> bool:
    return art in (TEILGUTACHTEN, KURZFASSUNG)


def _nr_liste(nrn: list[str]) -> str:
    """``["1"]`` → ``Beweisfrage 1``; ``["1","3","4"]`` → ``die Beweisfragen 1, 3 und 4``."""
    if len(nrn) == 1:
        return f"Beweisfrage {nrn[0]}"
    return f"die Beweisfragen {', '.join(nrn[:-1])} und {nrn[-1]}"


def titel(art: str, is_privat: bool) -> str:
    if art == TEILGUTACHTEN:
        return "TEILGUTACHTEN"
    if art == KURZFASSUNG:
        return "KURZFASSUNG DES GUTACHTENS"
    return "PRIVATGUTACHTEN" if is_privat else "SACHVERSTÄNDIGENGUTACHTEN"


def umfang(art: str, gewaehlt: list[dict[str, Any]], alle: list[dict[str, Any]]) -> str:
    """Welche Fragen das Dokument umfasst, als Satzteil. Leer beim vollständigen Gutachten."""
    if not ist_auszug(art):
        return ""
    if len(gewaehlt) == len(alle):
        return f"alle {len(alle)} Beweisfragen" if len(alle) != 1 else "die Beweisfrage"
    nrn = [str(f.get("nr", "?")) for f in gewaehlt]
    return f"nur {_nr_liste(nrn)} von insgesamt {len(alle)} Beweisfragen"


def hinweis(art: str, gewaehlt: list[dict[str, Any]], alle: list[dict[str, Any]]) -> str:
    """Der Hinweiskasten auf der ersten Seite. Leer beim vollständigen Gutachten."""
    if art == TEILGUTACHTEN:
        return (f"Dieses Dokument ist ein Teilgutachten und {MARKER}. Es umfasst "
                f"{umfang(art, gewaehlt, alle)} sowie die dazugehörigen Befunde und "
                "Beurteilungen. Es ersetzt das vollständige Gutachten nicht; maßgeblich "
                "ist allein das vollständige Gutachten.")
    if art == KURZFASSUNG:
        bezug = ("" if len(gewaehlt) == len(alle)
                 else f" Sie umfasst {umfang(art, gewaehlt, alle)}.")
        return (f"Dieses Dokument ist eine Kurzfassung und {MARKER}. Es gibt nur die "
                "Beweisfragen und die Antworten des Sachverständigen wieder; Befunderhebung, "
                "technische Beurteilung und Begründung sind nicht enthalten." + bezug +
                " Es ersetzt das vollständige Gutachten nicht; maßgeblich ist allein das "
                "vollständige Gutachten.")
    return ""


def kopfzeile(art: str, gewaehlt: list[dict[str, Any]], alle: list[dict[str, Any]]) -> str:
    """Kopfzeile auf jeder Seite. Leer beim vollständigen Gutachten."""
    if art == TEILGUTACHTEN:
        nrn = ", ".join(str(f.get("nr", "?")) for f in gewaehlt)
        return f"TEILGUTACHTEN – {MARKER} (Beweisfragen {nrn} von {len(alle)})"
    if art == KURZFASSUNG:
        return f"KURZFASSUNG – {MARKER}"
    return ""


def dateiname_suffix(art: str, gewaehlt: list[dict[str, Any]], alle: list[dict[str, Any]]) -> str:
    """``_Teilgutachten_F1-3`` / ``_Kurzfassung`` — auch der Dateiname sagt es."""
    if art == TEILGUTACHTEN:
        return "_Teilgutachten_F" + "-".join(str(f.get("nr", "")) for f in gewaehlt)
    if art == KURZFASSUNG:
        if len(gewaehlt) == len(alle):
            return "_Kurzfassung"
        return "_Kurzfassung_F" + "-".join(str(f.get("nr", "")) for f in gewaehlt)
    return ""


def _betrifft(e: dict[str, Any], sel: set[int]) -> bool:
    if e.get("beweisfrage_id") in sel:
        return True
    return bool(sel & {int(x) for x in (e.get("weitere_beweisfrage_ids") or [])
                       if str(x).lstrip("-").isdigit()})


def _ist_allgemein(e: dict[str, Any]) -> bool:
    return e.get("beweisfrage_id") is None


def waehle(art: str, projekt: dict[str, Any], beweisfragen: list[dict[str, Any]],
           befunde: list[dict[str, Any]], beurteilungen: list[dict[str, Any]],
           frage_ids: list[int] | None = None) -> dict[str, Any]:
    """Filtert den Datenbestand für die Berichtsart.

    Rückgabe: ``beweisfragen`` (gewählt), ``beweisfragen_alle``, ``befunde``,
    ``beurteilungen`` und ``bericht`` (art, label, titel, hinweis, kopfzeile,
    umfang, auftrag, frage_ids, warnungen, ist_auszug).

    Regeln im Teilgutachten:

    - Befunde und Beurteilungen der gewählten Fragen, als Haupt- **oder** weitere Frage.
    - **Allgemeine Feststellungen** (ohne Hauptfrage) kommen mit. Sie tragen alle
      Antworten, und ein Teilgutachten ohne sie stünde ohne Grundlage da.
    - **Befunde, auf die eine aufgenommene Beurteilung verweist**, kommen mit.
      Sonst zeigte „Bezug zu Befunden: 4.3.1“ auf einen Befund, der im Dokument
      fehlt.

    Wirft ``ValueError`` bei unbekannter Art, unbekannten Fragen oder einem
    Teilgutachten ohne Auswahl.
    """
    art = normalisiere_art(art)
    alle = list(beweisfragen)
    ids_alle = [int(f["id"]) for f in alle]
    frage_ids = list(frage_ids or [])
    unbekannt = [i for i in frage_ids if i not in ids_alle]
    if unbekannt:
        raise ValueError(f"Beweisfrage(n) nicht in diesem Gutachten: {unbekannt}")
    if art == TEILGUTACHTEN and not frage_ids:
        raise ValueError("Für ein Teilgutachten mindestens eine Beweisfrage auswählen.")
    if art == VOLLSTAENDIG and frage_ids:
        raise ValueError("Eine Fragenauswahl gibt es nur für Teilgutachten und Kurzfassung.")

    sel = set(frage_ids) if frage_ids else set(ids_alle)
    gewaehlt = [f for f in alle if int(f["id"]) in sel]
    warnungen: list[str] = []

    if art == VOLLSTAENDIG:
        bf, bu = list(befunde), list(beurteilungen)
    elif art == KURZFASSUNG:
        bf, bu = [], []
    else:
        bu = [u for u in beurteilungen if _betrifft(u, sel) or _ist_allgemein(u)]
        verwiesen = {int(x) for u in bu for x in (u.get("befund_ids") or [])
                     if str(x).isdigit()}
        bf = [b for b in befunde
              if _betrifft(b, sel) or _ist_allgemein(b) or int(b.get("id") or 0) in verwiesen]
        if (befunde or beurteilungen) and all(_ist_allgemein(e) for e in [*befunde, *beurteilungen]):
            warnungen.append(
                "Kein Befund und keine Beurteilung ist einer Beweisfrage zugeordnet. "
                "Das Teilgutachten enthält deshalb alle Befunde und Beurteilungen. "
                "Ordnen Sie sie im Editor den Beweisfragen zu, damit nur die "
                "gewählten Fragen enthalten sind.")

    is_privat = (projekt.get("gutachten_art") or "gericht") == "privat"
    if is_privat:
        auftrag = "Auftraggeber: " + (projekt.get("auftraggeber") or "—")
    else:
        auftrag = (f"{projekt.get('gericht') or '—'} · Aktenzeichen "
                   f"{projekt.get('aktenzeichen') or '—'}")
    bericht = {
        "art": art,
        "label": LABEL[art],
        "ist_auszug": ist_auszug(art),
        "titel": titel(art, is_privat),
        "hinweis": hinweis(art, gewaehlt, alle),
        "kopfzeile": kopfzeile(art, gewaehlt, alle),
        "umfang": umfang(art, gewaehlt, alle),
        "auftrag": auftrag,
        "frage_ids": [int(f["id"]) for f in gewaehlt],
        "frage_nrn": [str(f.get("nr", "")) for f in gewaehlt],
        "anzahl_fragen_gesamt": len(alle),
        "warnungen": warnungen,
        "dateiname_suffix": dateiname_suffix(art, gewaehlt, alle),
    }
    return {"beweisfragen": gewaehlt, "beweisfragen_alle": alle,
            "befunde": bf, "beurteilungen": bu, "bericht": bericht}


# ─────────────────────────────────────────────────────────
# Absicherung für Word-Vorlagen
# ─────────────────────────────────────────────────────────

def _texte(container) -> str:
    teile = [p.text or "" for p in container.paragraphs]
    for t in getattr(container, "tables", []):
        for row in t.rows:
            for cell in row.cells:
                teile.append(cell.text or "")
    return "\n".join(teile)


def _kopfzeilen(doc) -> list:
    """Alle Kopfzeilen, die tatsächlich gedruckt werden (je Abschnitt)."""
    out = []
    gerade_ungerade = bool(doc.settings.odd_and_even_pages_header_footer)
    for i, section in enumerate(doc.sections):
        kandidaten = [section.header]
        if section.different_first_page_header_footer:
            kandidaten.append(section.first_page_header)
        if gerade_ungerade:
            kandidaten.append(section.even_page_header)
        for h in kandidaten:
            # Eine verknüpfte Kopfzeile erbt die des vorigen Abschnitts — dort
            # wird sie schon behandelt. Im ersten Abschnitt gibt es kein „vorher“.
            if i > 0 and h.is_linked_to_previous:
                continue
            out.append(h)
    return out


def stelle_hinweis_sicher(docx_path: Path, bericht: dict[str, Any]) -> dict[str, bool]:
    """Setzt Hinweis und Kopfzeile ein, wo eine Vorlage sie nicht trägt.

    - **Textkörper:** Steht ``MARKER`` nirgends, kommt der Hinweis als erster
      Absatz (fett, rot) an den Anfang.
    - **Kopfzeilen:** Jede gedruckte Kopfzeile ohne ``MARKER`` bekommt die
      Kopfzeile als ersten Absatz. Vorhandener Inhalt (Briefkopf, Felder)
      bleibt unverändert.

    Beim vollständigen Gutachten passiert nichts. Rückgabe: was eingesetzt wurde.
    """
    if not bericht or not bericht.get("ist_auszug"):
        return {"textkoerper": False, "kopfzeilen": False}
    from docx import Document
    from docx.shared import Pt, RGBColor

    doc = Document(str(docx_path))
    eingesetzt = {"textkoerper": False, "kopfzeilen": False}

    if MARKER not in _texte(doc):
        text = bericht.get("hinweis") or ""
        if doc.paragraphs:
            p = doc.paragraphs[0].insert_paragraph_before("")
        else:
            p = doc.add_paragraph("")
        run = p.add_run(text)
        run.bold = True
        run.font.color.rgb = RGBColor(0xC6, 0x28, 0x28)
        eingesetzt["textkoerper"] = True

    zeile = bericht.get("kopfzeile") or ""
    for h in _kopfzeilen(doc):
        if MARKER in _texte(h):
            continue
        if h.paragraphs:
            p = h.paragraphs[0].insert_paragraph_before("")
        else:
            p = h.add_paragraph("")
        run = p.add_run(zeile)
        run.bold = True
        run.font.size = Pt(8)
        run.font.color.rgb = RGBColor(0xC6, 0x28, 0x28)
        eingesetzt["kopfzeilen"] = True

    if any(eingesetzt.values()):
        doc.save(str(docx_path))
    return eingesetzt
