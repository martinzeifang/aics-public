"""Wo gehört die Unterschrift hin? — Vorschlag aus dem PDF (U3, #2229).

Die EU-Konformitätserklärung (CRA und AI Act) druckt eine Unterschriftslinie
(``____…``) über „Name, Funktion"; viele Fremddokumente tragen „Unterschrift"
oder „Signature" unter der Linie. Gesucht wird beides mit pdfplumber, das
Ergebnis ist ein **Vorschlag**: Der Mensch sieht das Feld und verschiebt es,
wenn es nicht passt. Ohne Fund gibt es keinen Vorschlag — geraten wird nichts.
"""
from __future__ import annotations

import io
import re
from typing import Any

#: Eine Unterschriftslinie: mindestens zehn Unterstriche am Stück.
LINIE = re.compile(r"_{10,}")
#: Stichwörter unter/neben einer Unterschriftszeile.
STICHWORT = re.compile(r"^\(?(unterschrift|signature|unterzeichnet|signed)\b", re.I)

#: Vorgeschlagene Feldhöhe in pt (Unterschrift + Beschriftungszeile) — höchstens.
FELD_HOEHE_PT = 48.0
#: Mindesthöhe: darunter ist die Unterschrift nicht mehr lesbar. Ist über der
#: Linie weniger Platz, ragt das Feld lieber über als unlesbar zu werden.
MIN_HOEHE_PT = 24.0
#: Abstand zum Text darüber.
LUFT_PT = 3.0
FELD_BREITE_PT = 200.0
MAX_VORSCHLAEGE = 3


def _feld(seite: int, x0: float, oben: float, breite_pt: float,
          w: float, h: float, hoehe_pt: float = FELD_HOEHE_PT) -> dict[str, Any]:
    """Feld mit Unterkante bei ``oben`` (pt von oben), links bei ``x0``."""
    breite = min(max(breite_pt, 120.0), w - x0) / w
    hoehe = hoehe_pt / h
    y = max(0.0, (oben - hoehe_pt - 2) / h)
    x = max(0.0, min(x0 / w, 1.0 - breite))
    return {"typ": "unterschrift", "seite": seite, "x": round(x, 4),
            "y": round(y, 4), "breite": round(breite, 4), "hoehe": round(hoehe, 4)}


def vorschlaege(pdf: bytes) -> list[dict[str, Any]]:
    """Feldvorschläge, die zuletzt im Dokument stehenden zuerst."""
    try:
        import pdfplumber
    except Exception:  # noqa: BLE001
        return []
    treffer: list[dict[str, Any]] = []
    try:
        with pdfplumber.open(io.BytesIO(pdf)) as doc:
            for i, page in enumerate(doc.pages, start=1):
                w, h = float(page.width), float(page.height)
                if (getattr(page, "rotation", 0) or 0) % 360:
                    continue
                woerter = page.extract_words(keep_blank_chars=False) or []

                def freie_hoehe(unten: float, x0: float, x1: float) -> float:
                    """Platz zwischen ``unten`` und dem nächsten Text darüber (#2240).

                    Fest 48 pt überdeckten in der EU-KE die Zeile „Ort, Datum"
                    direkt über der Linie — die Unterschrift wäre darüber gestempelt.
                    """
                    darueber = [float(v["bottom"]) for v in woerter
                                if float(v["bottom"]) <= unten - 1
                                and float(v["x1"]) > x0 and float(v["x0"]) < x1]
                    if not darueber:
                        return FELD_HOEHE_PT
                    frei = unten - 2 - max(darueber) - LUFT_PT
                    return max(MIN_HOEHE_PT, min(FELD_HOEHE_PT, frei))

                for wort in woerter:
                    text = str(wort.get("text") or "")
                    x0 = float(wort["x0"])
                    if LINIE.search(text):
                        # Feld steht AUF der Linie: Die Unterstriche sitzen an der
                        # Unterkante ihres Wortkastens.
                        breite = float(wort["x1"]) - x0
                        unten = float(wort["bottom"])
                        treffer.append({**_feld(i, x0, unten, breite, w, h,
                                                freie_hoehe(unten, x0, x0 + max(breite, 120.0))),
                                        "anker": "linie"})
                    elif STICHWORT.match(text):
                        # Stichwort steht UNTER der Zeile → Feld darüber.
                        unten = float(wort["top"])
                        treffer.append({**_feld(i, x0, unten, FELD_BREITE_PT, w, h,
                                                freie_hoehe(unten, x0, x0 + FELD_BREITE_PT)),
                                        "anker": text.strip("()")})
    except Exception:  # noqa: BLE001 — ein Vorschlag ist nie ein Fehler
        return []
    # Unterschrift steht am Ende eines Dokuments: späteste Seite, tiefste Stelle.
    treffer.sort(key=lambda t: (t["seite"], t["y"]), reverse=True)
    # Linie und Stichwort derselben Zeile nicht doppelt vorschlagen.
    eindeutig: list[dict[str, Any]] = []
    for t in treffer:
        if any(e["seite"] == t["seite"] and abs(e["y"] - t["y"]) < 0.05
               for e in eindeutig):
            continue
        eindeutig.append(t)
    return eindeutig[:MAX_VORSCHLAEGE]
