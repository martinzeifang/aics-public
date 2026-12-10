"""Unterschrift, Name und Datum sichtbar ins PDF stempeln (U4, #2230).

Die Felder stehen relativ zur **angezeigten** Seite (0..1, Ursprung oben
links, wie die Vorschau sie zeigt). Hier werden sie in PDF-Nutzerkoordinaten
umgerechnet (Ursprung unten links, Crop-Box-Versatz) und über pyHanko als
inkrementelle Aktualisierung eingesetzt — das Original bleibt Byte für Byte im
Ergebnis erhalten, die Stempel kommen als Nachtrag dazu.

Gestempelt wird **vor** der Versiegelung: Die SES-Prüfsumme und die
AES-PAdES-Signatur decken danach das Dokument **mit** sichtbarer Unterschrift
ab. Andersherum würde der Stempel eine vorhandene Signatur brechen.

**Gedrehte Seiten** (``/Rotate``) werden abgewiesen: Ein Stempel, der im
Seitenraum aufrecht steht, erschiene dort quer — ein schiefes Ergebnis, das
wie eine fertige Unterschrift aussieht. Die Suite erzeugt keine gedrehten
Seiten; für Fremd-PDFs nennt die Meldung den Grund.
"""
from __future__ import annotations

import io
from typing import Any, Callable

from shared.signatur import seiten


def nutzerbox(feld: dict[str, Any], box: dict[str, float]) -> tuple[float, float, float, float]:
    """Relative Feldbox → (x, y, breite, hoehe) in PDF-Nutzerkoordinaten."""
    if box.get("drehung", 0) % 360:
        raise ValueError(
            f"Seite {feld.get('seite')} ist gedreht — dort kann nicht unterschrieben werden")
    w = box["r"] - box["l"]
    h = box["t"] - box["b"]
    bx = box["l"] + float(feld["x"]) * w
    bb = float(feld["breite"]) * w
    bh = float(feld["hoehe"]) * h
    by = box["t"] - (float(feld["y"]) * h) - bh
    return bx, by, bb, bh


def stemple(pdf: bytes, felder: list[dict[str, Any]],
            bild_fuer: Callable[[dict[str, Any], float, float], bytes]) -> bytes:
    """Alle Felder stempeln. ``bild_fuer(feld, breite_pt, hoehe_pt)`` → PNG.

    Gibt das gestempelte PDF zurück. Ohne Felder unverändert.
    """
    if not felder:
        return pdf
    from PIL import Image
    from pyhanko import stamp
    from pyhanko.pdf_utils import layout
    from pyhanko.pdf_utils.images import PdfImage
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter

    boxen: dict[int, dict[str, float]] = {}
    for f in felder:
        nr = int(f["seite"])
        if nr not in boxen:
            boxen[nr] = seiten.seitenbox(pdf, nr)

    writer = IncrementalPdfFileWriter(io.BytesIO(pdf))
    for f in felder:
        x, y, b, h = nutzerbox(f, boxen[int(f["seite"])])
        png = bild_fuer(f, b, h)
        bild = Image.open(io.BytesIO(png)).convert("RGBA")
        stil = stamp.StaticStampStyle(background=PdfImage(bild, writer=writer),
                                      border_width=0, background_opacity=1.0)
        stamp.StaticContentStamp(
            writer, style=stil,
            box=layout.BoxConstraints(width=b, height=h),
        ).apply(int(f["seite"]) - 1, x, y)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
