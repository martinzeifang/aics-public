"""#2208 — Die Release-Erklärung erbt die CE-Kennzeichnung vom Produkt.

**Der Befund aus dem Betrieb (8.8.0):** Die EU-Konformitätserklärung zeigte das
CE-Zeichen in keinem Erzeugungsweg, obwohl es am Produkt angebracht war.
``doc_export.waehle_record`` wählt für die Erklärung die jüngste ausgestellte
**Release-Zeile**; die trägt die CE-Felder nicht und erbt sie auch nicht
(``GEERBTE_FELDER`` kennt sie nicht). ``ce_mark.darf_zeichen`` liest aber
``ce_angebracht_am``/``ce_status`` aus dem Record — die zweite Bedingung
(„angebracht") war damit nie erfüllt. Dieselbe Vererbungslücke wie #1805.

Der Fix (``doc_export._erbe_ce_vom_produkt``) erbt die CE-Felder feldweise und
nur in ein leeres Feld; ein am Release eigens gesetzter Stand übersteuert.
"""
from __future__ import annotations

import uuid
from pathlib import Path

DB = Path("data/db/cra.sqlite")

_CE = {
    "ce_status": "ce_angebracht",
    "ce_angebracht_am": "2026-12-09",
    "ce_ort": "Produktseite https://example.test/konformitaet",
    "ce_nachweis": "Ohne physische Verpackung; auf der Erklärung angebracht.",
}


def _projekt() -> str:
    from cra.db import ensure_db, save_projekt

    ensure_db(DB)
    projekt = f"pytest-2208-{uuid.uuid4().hex[:8]}"
    save_projekt(DB, projekt, unternehmen="Test GmbH", produkt="P",
                 produktklasse="default")
    return projekt


def test_release_record_erbt_ce_felder_vom_produkt(pg):
    """Der Kern: ``doc_daten`` für ein Release trägt die CE-Felder des Produkts."""
    from cra import doc_export, konformitaet_db as kdb

    projekt = _projekt()
    kdb.save_konformitaet(DB, projekt, dict(_CE))                 # Produkt
    kdb.save_konformitaet(DB, projekt, {"release_version": "1.0"})  # Release ohne CE

    rec = doc_export.doc_daten(DB, projekt, "1.0")["record"]
    assert rec.get("ce_angebracht_am") == "2026-12-09"
    assert rec.get("ce_ort", "").startswith("Produktseite")
    assert rec.get("ce_nachweis")
    assert rec.get("ce_status") == "ce_angebracht"


def test_doc_ce_teilbaum_traegt_geerbte_fundstelle(pg):
    """Die Vorlage sieht die geerbten CE-Werte (vor dem Fix leer)."""
    from cra.template_context import build_cra_context

    projekt = _projekt()
    from cra import konformitaet_db as kdb
    kdb.save_konformitaet(DB, projekt, dict(_CE))
    kdb.save_konformitaet(DB, projekt, {"release_version": "1.0"})

    doc = build_cra_context(DB, projekt, bericht_typ="konformitaetserklaerung",
                            version="1.0")["doc"]
    assert doc["ce"]["angebracht_am"] == "2026-12-09"
    assert doc["ce"]["ort"].startswith("Produktseite")
    assert "Verpackung" in doc["ce"]["nachweis"]


def test_eigener_ce_stand_am_release_uebersteuert(pg):
    """Ein am Release eigens gesetztes ``ce_angebracht_am`` wird nicht überschrieben."""
    from cra import doc_export, konformitaet_db as kdb

    projekt = _projekt()
    kdb.save_konformitaet(DB, projekt, dict(_CE))  # Produkt: 2026-12-09
    kdb.save_konformitaet(DB, projekt, {
        "release_version": "2.0",
        "ce_angebracht_am": "2027-03-01",  # eigener Stand nach wesentl. Änderung
        "ce_status": "ce_angebracht",
    })

    rec = doc_export.doc_daten(DB, projekt, "2.0")["record"]
    assert rec.get("ce_angebracht_am") == "2027-03-01"


def test_darf_folgt_darf_zeichen_am_geerbten_record(pg):
    """Eine Wahrheit: ``doc.ce.darf`` spiegelt ``darf_zeichen`` am gewählten Record."""
    from cra import ce_mark, doc_export, konformitaet_db as kdb
    from cra.template_context import build_cra_context

    projekt = _projekt()
    kdb.save_konformitaet(DB, projekt, dict(_CE))
    kdb.save_konformitaet(DB, projekt, {"release_version": "1.0"})

    d = doc_export.doc_daten(DB, projekt, "1.0")
    doc = build_cra_context(DB, projekt, bericht_typ="konformitaetserklaerung",
                            version="1.0")["doc"]
    erwartet, _ = ce_mark.darf_zeichen(d["record"], not d["ist_entwurf"])
    assert doc["ce"]["darf"] == erwartet
    # Der geerbte Record trägt die CE-Angabe — die „angebracht"-Bedingung ist
    # erfüllt; ob gedruckt wird, hängt nur noch an der Ausstellung dieser Zeile.
    assert ce_mark.darf_zeichen(d["record"], True)[0] is True


def test_produkt_datensatz_bleibt_unveraendert(pg):
    """Der Produkt-Datensatz (leere Version) erbt nicht von sich selbst."""
    from cra import doc_export, konformitaet_db as kdb

    projekt = _projekt()
    kdb.save_konformitaet(DB, projekt, dict(_CE))
    rec = doc_export.doc_daten(DB, projekt, "")["record"]
    assert rec.get("ce_angebracht_am") == "2026-12-09"
