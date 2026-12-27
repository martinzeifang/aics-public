"""#2207 — Der EU-KE-Vorlagenkontext trägt einen ``doc.ce``-Teilbaum.

Der eingebaute Renderer bettet das CE-Zeichen über ``cra.ce_mark`` ein; der
Vorlagen-Pfad lief daran vorbei und hatte im ``doc``-Kontext keine CE-Angabe —
eine Word-EU-KE konnte das Zeichen also gar nicht zeigen, egal wie vollständig
der Datensatz war. Jetzt liefert ``build_cra_context`` ``doc.ce`` mit derselben
Entscheidung wie der Renderer (``ce_mark.darf_zeichen``).
"""
from __future__ import annotations

import uuid
from pathlib import Path

DB = Path("data/db/cra.sqlite")


def _projekt() -> str:
    from cra.db import ensure_db, save_projekt

    ensure_db(DB)
    projekt = f"pytest-2207-{uuid.uuid4().hex[:8]}"
    save_projekt(DB, projekt, unternehmen="Test GmbH", produkt="P",
                 produktklasse="default")
    return projekt


def test_doc_ce_vorhanden_none_frei_und_fundstelle_durchgereicht(pg):
    from cra import ce_mark
    from cra import konformitaet_db as kdb
    from cra.template_context import build_cra_context

    projekt = _projekt()
    # CE-Fundstelle am Datensatz pflegen (Teil-Update, #1805).
    kdb.save_konformitaet(DB, projekt, {
        "ce_ort": "Produktseite https://example.test/konformitaet",
        "ce_angebracht_am": "2026-12-09",
        "ce_nachweis": "Ohne physische Verpackung; auf der Erklärung angebracht.",
    })

    doc = build_cra_context(DB, projekt, bericht_typ="konformitaetserklaerung")["doc"]

    # Teilbaum da, alle Keys vorhanden, keine None (Jinja druckt None wörtlich).
    assert "ce" in doc
    for k in ("darf", "grund", "angebracht_am", "ort", "nachweis"):
        assert k in doc["ce"], f"doc.ce.{k} fehlt"
        assert doc["ce"][k] is not None

    # Fundstelle wird durchgereicht.
    assert doc["ce"]["ort"].startswith("Produktseite https://example.test")
    assert doc["ce"]["angebracht_am"] == "2026-12-09"
    assert "Verpackung" in doc["ce"]["nachweis"]

    # Nicht ausgestellt → Zeichen gesperrt, mit Grund.
    assert doc["ce"]["darf"] is False
    assert doc["ce"]["grund"] != ""

    # Eine Wahrheit: doc.ce.darf spiegelt ce_mark.darf_zeichen am selben Record.
    rec = kdb.get_konformitaet(DB, projekt, "") or {}
    erwartet, _ = ce_mark.darf_zeichen(rec, not doc["ist_entwurf"])
    assert doc["ce"]["darf"] == erwartet


def test_nachweis_ce_kennzeichnung_bleibt_unberuehrt(pg):
    """Die alte CE-Textvariable liegt im *Nachweis*-Teilbaum und bleibt."""
    from cra.template_context import build_cra_context

    ctx = build_cra_context(DB, _projekt(), bericht_typ="konformitaetserklaerung")
    assert "ce_kennzeichnung" in ctx["nachweis"]


def test_doc_ce_variablen_sind_deklariert():
    """Das Admin-UI zeigt die Tokens aus CRA_VARIABLES — doc.ce.* muss drinstehen."""
    from cra.template_context import CRA_VARIABLES

    keys = {v["key"] for v in CRA_VARIABLES}
    for k in ("doc.ce.darf", "doc.ce.angebracht_am", "doc.ce.ort",
              "doc.ce.nachweis", "doc.ce.grund"):
        assert k in keys, f"{k} nicht deklariert"
