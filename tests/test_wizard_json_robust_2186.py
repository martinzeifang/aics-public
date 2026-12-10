"""#2186 — Dokument-Assistenten: der Direktlauf parst auch beschädigtes KI-JSON.

Meldung aus dem Betrieb: „Direkt mit KI ausfüllen" funktioniert bei der
EU-Konformitätserklärung und beim SBOM-Begleitdokument nicht — nur die
Prompt-Variante. Ursache: Die modul-lokalen ``_extract_json`` (sieben Kopien,
Spiegel-Liste #1731/#1735) machten ein stilles ``json.loads``→``{}``. Die
Dokument-Assistenten erzeugen lange deutsche Prosa, in der Begriffe in geraden
Anführungszeichen stehen (``"Interne Fertigungskontrolle"``); **ein** unescaptes
``"`` ließ die ganze Antwort verfallen. Jetzt routet jede ``_extract_json`` über
``shared.json_io`` (Reparatur unescapter Anführungszeichen + Abschneiden, mit
Bericht, #2006).

Gegenprobe-Prinzip (#1999): Der Testwert trägt genau den Defekt, der die
Unterscheidung auslöst — ein unescaptes ``"`` mitten in der Zeichenkette.
"""
import importlib

import pytest

# Ein unescaptes " in der Zeichenkette — genau der reale Modell-Fehler.
BROKEN = ('```json\n{"titel":"X","doc_text":"Verfahren nach Modul A '
          '("Interne Fertigungskontrolle") gemäß Anhang VIII.",'
          '"felder":{"produkt_typ":"Webanwendung","zusatzangaben":"",'
          '"gegenstand":"AICS 8.8.0"}}\n```')

MODULE = [
    "cra.ai_wizards", "ai_act.ai_wizards", "nis2.ai_wizards", "dsgvo.ai_wizards",
    "ai_act.model_card_importer", "server.api.dsgvo_zweckaenderung",
]


@pytest.mark.parametrize("modul", MODULE)
def test_extract_json_rettet_beschaedigtes_json(modul):
    m = importlib.import_module(modul)
    r = m._extract_json(BROKEN)
    assert isinstance(r, dict)
    assert (r.get("felder") or {}).get("produkt_typ") == "Webanwendung"


@pytest.mark.parametrize("modul", MODULE)
def test_leeres_und_muell_bleibt_leer(modul):
    # Robustheit heißt nicht raten: echt unbrauchbarer Input bleibt {}.
    m = importlib.import_module(modul)
    assert m._extract_json("") == {}
    assert m._extract_json("Keine Antwort, nur Prosa ohne Klammern.") == {}


def test_cra_dokument_parser_melden_reparatur():
    from cra.ai_wizards import (parse_konformitaetserklaerung_response,
                                parse_sbom_begleitdoc_response)
    r = parse_konformitaetserklaerung_response(BROKEN, {})
    assert r["felder"].get("produkt_typ") == "Webanwendung"
    assert r["doc_text"].startswith("Verfahren nach Modul A")
    assert any("repariert" in h for h in r["plausibilitaet_hinweise"])
    s = parse_sbom_begleitdoc_response(BROKEN)
    assert s["doc_text"].startswith("Verfahren nach Modul A")
    assert any("repariert" in h for h in s["plausibilitaet_hinweise"])


def test_aiact_eu_doc_parser_meldet_reparatur():
    from ai_act.ai_wizards import parse_eu_doc_response
    r = parse_eu_doc_response(BROKEN)
    assert r["doc_text"].startswith("Verfahren nach Modul A")
    assert any("repariert" in h for h in r["plausibilitaet_hinweise"])


def test_sauberes_json_bleibt_unberuehrt_ohne_hinweis():
    # Eine gültige Antwort wird nie angefasst und erzeugt keinen Reparatur-Hinweis.
    from cra.ai_wizards import parse_konformitaetserklaerung_response
    clean = ('{"titel":"X","doc_text":"Sauberer Text ohne Defekt.",'
             '"felder":{"produkt_typ":"Webanwendung","gegenstand":"AICS"}}')
    r = parse_konformitaetserklaerung_response(clean, {})
    assert r["felder"].get("produkt_typ") == "Webanwendung"
    assert not any("repariert" in h for h in r["plausibilitaet_hinweise"])
