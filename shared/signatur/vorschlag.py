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

#: Vorgeschlagene Feldhöhe in pt (Unterschrift + Beschriftungszeile).
FELD_HOEHE_PT = 48.0
FELD_BREITE_PT = 200.0
MAX_VORSCHLAEGE = 3


def _feld(seite: int, x0: float, oben: float, breite_pt: float,
          w: float, h: float) -> dict[str, Any]:
    """Feld mit Unterkante bei ``oben`` (pt von oben), links bei ``x0``."""
    breite = min(max(breite_pt, 120.0), w - x0) / w
    hoehe = FELD_HOEHE_PT / h
    y = max(0.0, (oben - FELD_HOEHE_PT - 2) / h)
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
                for wort in page.extract_words(keep_blank_chars=False) or []:
                    text = str(wort.get("text") or "")
                    x0 = float(wort["x0"])
                    if LINIE.search(text):
                        # Feld steht AUF der Linie: Die Unterstriche sitzen an der
                        # Unterkante ihres Wortkastens.
                        breite = float(wort["x1"]) - x0
                        treffer.append({**_feld(i, x0, float(wort["bottom"]),
                                                breite, w, h), "anker": "linie"})
                    elif STICHWORT.match(text):
                        # Stichwort steht UNTER der Zeile → Feld darüber.
                        treffer.append({**_feld(i, x0, float(wort["top"]),
                                                FELD_BREITE_PT, w, h),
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
