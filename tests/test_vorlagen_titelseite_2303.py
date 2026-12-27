"""#2303: Die EU-Konformitätserklärung trägt auch auf Seite 1 keinen Vermerk.

#2215 nahm „Vertraulich" aus Kopftabelle und normaler Fußzeile. Der Rohling hat
für die Titelseite aber eine **eigene** Fußzeile („Anschrift\\tVERTRAULICH");
die blieb stehen, und die veröffentlichte Erklärung begann mit „VERTRAULICH".
Geprüft wird die fertige Datei, nicht die Funktion.
"""
from __future__ import annotations

import json

import pytest
from docx import Document
from docx.enum.text import WD_TAB_ALIGNMENT
from docx.oxml.ns import qn
from docx.shared import Twips

from tools.vorlagen.erzeuge_cyberwoks import erzeuge


def _feld(absatz, feld: str) -> None:
    lauf = absatz.add_run()
    for tag, wert in (("w:fldChar", "begin"), ("w:instrText", None), ("w:fldChar", "end")):
        el = lauf._element.makeelement(qn(tag), {})
        if tag == "w:fldChar":
            el.set(qn("w:fldCharType"), wert)
        else:
            el.text = feld
        lauf._element.append(el)


@pytest.fixture()
def rohling(tmp_path):
    doc = Document()
    s = doc.sections[0]
    s.different_first_page_header_footer = True
    s.header.paragraphs[0].add_run("CYBERWOKS")
    s.header.paragraphs[0].add_run("\tRohling-Titel")
    fuss = s.footer.paragraphs[0]
    fuss.paragraph_format.tab_stops.add_tab_stop(Twips(9638), WD_TAB_ALIGNMENT.RIGHT)
    fuss.add_run("Vertraulich · Rohling")
    fuss.add_run("\tSeite ")
    _feld(fuss, "PAGE")
    erste = s.first_page_footer.paragraphs[0]
    erste.add_run("ProofSec · Finkenweg 42 · 89150 Laichingen \tVERTRAULICH")
    pfad = tmp_path / "rohling.docx"
    doc.save(str(pfad))
    return pfad


def _kopf_fuss_texte(pfad) -> list[str]:
    doc = Document(str(pfad))
    texte = []
    for s in doc.sections:
        for teil in (s.header, s.footer, s.first_page_header, s.first_page_footer):
            texte += [p.text for p in teil.paragraphs]
    return texte


def _datei(ziel, typ: str):
    zuordnung = json.loads((ziel / "zuordnung.json").read_text(encoding="utf-8"))
    return ziel / next(e["datei"] for e in zuordnung if e["bericht_typ"] == typ)


def test_erklaerung_ohne_vermerk_auf_jeder_seite(rohling, tmp_path):
    ziel = tmp_path / "out"
    erzeuge(rohling, ziel, nur="cra")
    texte = _kopf_fuss_texte(_datei(ziel, "konformitaetserklaerung"))
    assert not [t for t in texte if "vertraulich" in t.lower()], texte
    # Anschrift auf der Titelseite bleibt, nur der Vermerk geht.
    assert any("Finkenweg 42" in t for t in texte)


def test_seitenzahl_bleibt_erhalten(rohling, tmp_path):
    ziel = tmp_path / "out"
    erzeuge(rohling, ziel, nur="cra")
    doc = Document(str(_datei(ziel, "konformitaetserklaerung")))
    xml = doc.sections[0].footer._element.xml
    assert "PAGE" in xml and "fldChar" in xml


def test_andere_berichte_bleiben_vertraulich(rohling, tmp_path):
    ziel = tmp_path / "out"
    erzeuge(rohling, ziel, nur="cra")
    texte = _kopf_fuss_texte(_datei(ziel, "gesamt"))
    assert any("VERTRAULICH" in t for t in texte)
    assert any(t.startswith("Vertraulich · ") for t in texte)
