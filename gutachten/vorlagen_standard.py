"""Mitgelieferte Word-Vorlagen für Teilgutachten und Kurzfassung (#2308).

Die Vorlagen entstehen **im Code**, nicht als eingecheckte Binärdatei: So ist
nachlesbar, was darin steht, und ein Platzhalter, den es nicht mehr gibt, fällt
im Test auf statt erst im fertigen Dokument.

Sie benutzen ausschließlich **kanonische Platzhalter** (``[projekt.sv_name]``,
``[bericht.hinweis]``, ``[gutachten_volltext]`` …). Damit läuft jede über den
vorhandenen Bracket-Renderer, ohne Mapping-Assistent, und wer sie im eigenen
Briefpapier haben möchte, lädt sie herunter, passt sie in Word an und lädt sie
wieder hoch. ``[gutachten_volltext]`` liefert je Berichtsart den passenden
Inhalt (Teilgutachten: Kap. II–VIII der gewählten Fragen; Kurzfassung: Fragen
und Antworten), siehe ``template_render._build_blocks``.

Der Hinweis steht doppelt: im Kasten auf der ersten Seite und in der Kopfzeile.
Fehlt er nach einer Anpassung, setzt ``auszuege.stelle_hinweis_sicher`` ihn
beim Export wieder ein.
"""
from __future__ import annotations

from io import BytesIO

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROT = RGBColor(0xC6, 0x28, 0x28)

#: art → (Name in der Vorlagenliste, Dateiname)
STANDARD: dict[str, tuple[str, str]] = {
    "teilgutachten": ("Standard – Teilgutachten", "standard_teilgutachten.docx"),
    "kurzfassung": ("Standard – Kurzfassung", "standard_kurzfassung.docx"),
}


def _absatz(doc_or_cell, text: str, *, bold: bool = False, size: int | None = None,
            farbe: RGBColor | None = None, mitte: bool = False):
    p = doc_or_cell.add_paragraph()
    if mitte:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(text)
    r.bold = bold
    if size:
        r.font.size = Pt(size)
    if farbe is not None:
        r.font.color.rgb = farbe
    return p


def _kasten(doc, text: str) -> None:
    tbl = doc.add_table(rows=1, cols=1)
    cell = tbl.rows[0].cells[0]
    tcPr = cell._element.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), "FDECEA")
    tcPr.append(shd)
    borders = OxmlElement("w:tcBorders")
    for side in ("top", "left", "bottom", "right"):
        b = OxmlElement(f"w:{side}")
        b.set(qn("w:val"), "single")
        b.set(qn("w:sz"), "12")
        b.set(qn("w:color"), "C62828")
        borders.append(b)
    tcPr.append(borders)
    r = cell.paragraphs[0].add_run(text)
    r.bold = True


def erzeuge(art: str) -> bytes:
    """Word-Datei der Standardvorlage für ``art`` (``teilgutachten``|``kurzfassung``)."""
    if art not in STANDARD:
        raise ValueError(f"Keine Standardvorlage für '{art}'")
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(11)
    sec = doc.sections[0]
    for attr in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
        setattr(sec, attr, Cm(2.5))

    kopf = sec.header.paragraphs[0]
    kopf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = kopf.add_run("[bericht.kopfzeile]")
    r.bold = True
    r.font.size = Pt(8)
    r.font.color.rgb = ROT
    fuss = sec.footer.paragraphs[0]
    fuss.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = fuss.add_run("[bericht.label] · [projekt.name] · [datum]")
    r.font.size = Pt(8)
    r.font.color.rgb = RGBColor(0x88, 0x88, 0x88)

    _absatz(doc, "[projekt.vertraulichkeit]", bold=True, size=13, farbe=ROT, mitte=True)
    _absatz(doc, "[bericht.titel]", bold=True, size=22, mitte=True)
    _absatz(doc, "")
    _kasten(doc, "[bericht.hinweis]")
    _absatz(doc, "")
    _absatz(doc, "[bericht.auftrag]", bold=True)
    if art == "kurzfassung":
        # Im Teilgutachten druckt [gutachten_volltext] den Gegenstand selbst.
        _absatz(doc, "Gegenstand: [projekt.thema]")
    _absatz(doc, "Sachverständiger: [projekt.sv_name]")
    _absatz(doc, "[projekt.sv_zertifizierung]")
    _absatz(doc, "Datum: [datum]")
    _absatz(doc, "")
    _absatz(doc, "[gutachten_volltext]")

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
