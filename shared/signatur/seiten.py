"""PDF-Seiten für die Vorschau rendern (U1, #2227).

Wer eine Unterschrift platziert, muss das Dokument **sehen**. Gerendert wird
serverseitig über pypdfium2 (liegt mit pdfplumber im Image): kein pdf.js im
Browser, kein ``unsafe-eval``, keine zweite PDF-Engine im Frontend. Der Browser
bekommt PNGs und rechnet nur in relativen Koordinaten (0..1).

**pdfium ist nicht thread-sicher.** gunicorn läuft mit Threads (#1701); jeder
Zugriff geht deshalb durch :data:`PDFIUM_LOCK` — auch der aus
:mod:`shared.signatur.stempel`, der die Seitenmaße liest.
"""
from __future__ import annotations

import io
import threading
from typing import Any

#: Eine Sperre für alle pdfium-Zugriffe im Prozess.
PDFIUM_LOCK = threading.Lock()

MIN_BREITE = 200
MAX_BREITE = 1600
#: Höchstpixelzahl einer gerenderten Seite (#2256). Ohne sie folgte die Höhe
#: dem Seitenverhältnis: eine Seite 300×14400 pt ergab 1600×76800 px und
#: belegte über 1 GB (Pentest 8.9.0, F-03). A4 bei 1600 px sind 3,6 MP.
MAX_PIXEL_SEITE = 6_000_000
STANDARD_BREITE = 900
#: Mehr Seiten zeigt die Vorschau nicht — ein solches Dokument unterschreibt
#: niemand im Browser, und jede Seite kostet ein Rendering.
MAX_SEITEN = 500


def pruefe_pdf(daten: bytes) -> None:
    """Ist das ein lesbares PDF? Wirft ``ValueError`` mit Grund.

    Vorher nahm ``POST /vorgaenge`` jede Datei an; eine Word-Datei wurde
    „versiegelt" und erst beim Anzeigen fiel auf, dass es kein PDF war.
    """
    if not daten or not daten[:1024].lstrip().startswith(b"%PDF-"):
        raise ValueError("Die Datei ist kein PDF")
    try:
        info(daten)
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 — jede pdfium-Ausnahme heißt „nicht lesbar"
        raise ValueError(f"Das PDF ist nicht lesbar: {exc}") from None


def _oeffne(daten: bytes) -> Any:
    import pypdfium2 as pdfium

    return pdfium.PdfDocument(daten)


def info(daten: bytes) -> list[dict[str, Any]]:
    """Je Seite: Nummer (1-basiert), angezeigte Breite/Höhe in pt, Drehung.

    Breite/Höhe sind die der **angezeigten** Seite (Crop-Box, Drehung
    berücksichtigt) — genau das Rechteck, auf das sich die relativen
    Feldkoordinaten beziehen.
    """
    with PDFIUM_LOCK:
        doc = _oeffne(daten)
        try:
            n = len(doc)
            if n < 1:
                raise ValueError("Das PDF hat keine Seiten")
            seiten = []
            for i in range(min(n, MAX_SEITEN)):
                page = doc[i]
                try:
                    b, h = page.get_size()
                    seiten.append({"nr": i + 1, "breite_pt": float(b),
                                   "hoehe_pt": float(h),
                                   "drehung": int(page.get_rotation() or 0)})
                finally:
                    page.close()
            return seiten
        finally:
            doc.close()


def seitenzahl(daten: bytes) -> int:
    with PDFIUM_LOCK:
        doc = _oeffne(daten)
        try:
            return len(doc)
        finally:
            doc.close()


def rendere(daten: bytes, nr: int, *, breite: int = STANDARD_BREITE) -> bytes:
    """Seite ``nr`` (1-basiert) als PNG in der gewünschten Pixelbreite."""
    breite = max(MIN_BREITE, min(MAX_BREITE, int(breite or STANDARD_BREITE)))
    with PDFIUM_LOCK:
        doc = _oeffne(daten)
        try:
            if nr < 1 or nr > min(len(doc), MAX_SEITEN):
                raise ValueError(f"Seite {nr} gibt es nicht")
            page = doc[nr - 1]
            try:
                b_pt, h_pt = page.get_size()
                b_pt, h_pt = max(float(b_pt or 1), 1.0), max(float(h_pt or 1), 1.0)
                scale = breite / b_pt
                # #2256: Gesamtpixel begrenzen — eine extrem hohe Seite wird
                # schmaler gerendert statt den Speicher zu sprengen.
                if (b_pt * scale) * (h_pt * scale) > MAX_PIXEL_SEITE:
                    scale = (MAX_PIXEL_SEITE / (b_pt * h_pt)) ** 0.5
                bild = page.render(scale=scale).to_pil()
            finally:
                page.close()
        finally:
            doc.close()
    puffer = io.BytesIO()
    bild.convert("RGB").save(puffer, format="PNG", optimize=True)
    return puffer.getvalue()


def seitenbox(daten: bytes, nr: int) -> dict[str, float]:
    """Crop-Box (l, b, r, t) in Nutzerkoordinaten und Drehung einer Seite."""
    with PDFIUM_LOCK:
        doc = _oeffne(daten)
        try:
            if nr < 1 or nr > len(doc):
                raise ValueError(f"Seite {nr} gibt es nicht")
            page = doc[nr - 1]
            try:
                l, b, r, t = page.get_cropbox()
                return {"l": float(l), "b": float(b), "r": float(r), "t": float(t),
                        "drehung": int(page.get_rotation() or 0)}
            finally:
                page.close()
        finally:
            doc.close()


# ── Entwurfsvermerk (#2235) ─────────────────────────────────────────────────

class EntwurfNichtSignierbar(ValueError):
    """Das PDF trägt einen Entwurfsvermerk und darf nicht unterzeichnet werden."""


def _entwurf_marker() -> list[str]:
    """Die Vermerke der Erklärungs-Module, **aus deren Quelle** gelesen.

    Eine abgeschriebene Liste liefe auseinander, sobald ein Modul seinen Wortlaut
    ändert (Spiegel-Liste #1731/#1735) — und dann ließe sich ein Entwurf wieder
    unterschreiben, ohne dass etwas fehlschlägt.
    """
    marker: set[str] = set()
    for modul in ("cra.doc_export", "ai_act.doc_export"):
        try:
            import importlib

            texte = getattr(importlib.import_module(modul), "TEXTE", {}) or {}
            for sprache in texte.values():
                m = str((sprache or {}).get("entwurf_marker") or "").strip()
                if m:
                    marker.add(m)
        except Exception:  # noqa: BLE001 — ein fehlendes Modul nimmt nur seine Marker mit
            continue
    return sorted(marker)


def text(daten: bytes, *, max_seiten: int = 50) -> str:
    """Der Text des PDF (für Prüfungen, nicht zur Anzeige)."""
    with PDFIUM_LOCK:
        doc = _oeffne(daten)
        try:
            teile = []
            for i in range(min(len(doc), max_seiten)):
                page = doc[i]
                try:
                    tp = page.get_textpage()
                    try:
                        teile.append(tp.get_text_range())
                    finally:
                        tp.close()
                finally:
                    page.close()
            return "\n".join(teile)
        finally:
            doc.close()


def pruefe_kein_entwurf(daten: bytes) -> None:
    """Wirft :class:`EntwurfNichtSignierbar`, wenn das PDF als Entwurf gekennzeichnet ist.

    Die nicht ausgestellte EU-Konformitätserklärung sagt über sich selbst „darf
    nicht unterzeichnet … werden" (#1753). Eine unterschriebene Entwurfsfassung
    sähe aus wie eine gültige Erklärung — das ist schlimmer als keine (#2235).
    Geprüft wird hier, an der Signatur, damit **jeder** Weg es einhält:
    Unterschreiben-Dialog, Berichts-Center, Upload, externer Anbieter.
    """
    marker = _entwurf_marker()
    if not marker:
        return
    try:
        inhalt = " ".join(text(daten).split())
    except Exception:  # noqa: BLE001 — nicht lesbar prüft pruefe_pdf
        return
    for m in marker:
        if " ".join(m.split()) in inhalt:
            raise EntwurfNichtSignierbar(
                f"Das Dokument ist als Entwurf gekennzeichnet („{m}“) und darf nicht "
                "unterzeichnet werden. Erst die Erklärung ausstellen, dann unterschreiben.")
