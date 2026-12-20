"""#2304 — Dokumente-Register und Berichts-Center zeigen dieselbe Fassung.

Befund auf Prod (19.12.2026): Im Register standen drei **freigegebene**
EU-Konformitätserklärungen (zu 8.6.2, 8.7.4 und 8.8.0) und mehrere
SBOM-Begleitdokumente nebeneinander; jeder Bericht druckte sie alle. Die
Erklärung, die das Berichts-Center erzeugt, kommt dagegen aus der Akte
(8.9.1). Zwei Ursachen, zwei Regeln:

1. Je Dokumentart gilt **eine** Fassung — die jüngste Freigabe, beim Lesen
   berechnet. Ältere Freigaben sind abgelöst, nicht gelöscht.
2. Was der Katalog als **aus der Akte erzeugt** führt (``bericht_typ``), hat
   keine Register-Fassung: nicht anlegbar, nicht im Bericht, nicht im Gate.
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROJ = "ZZ-EineFassung-2304"


def _doc(db, modul, art, status, text):
    from shared.documents import db as ddb
    did = ddb.create_document(db, modul, projekt=PROJ, doc_type=art,
                              titel=f"{art} {text}", content_html=f"<p>{text}</p>")
    if status != "entwurf":
        ddb.set_status(db, modul, did, status)
    return did


def _altern(db, modul, did, stempel):
    """``updated_at`` gezielt setzen — die Reihenfolge ist der Prüfgegenstand."""
    from shared.documents import db as ddb
    con = ddb._connect(Path(db))
    try:
        con.execute(f"UPDATE {ddb.table_name(modul)} SET updated_at=? WHERE id=?",  # nosec B608
                    (stempel, did))
        con.commit()
    finally:
        con.close()


@pytest.fixture
def cra_db():
    return Path("data/db/cra.sqlite")


def test_jeweils_juengste_freigabe_gilt(cra_db):
    from shared.documents import db as ddb
    alt = _doc(cra_db, "cra", "sbom_begleitdoc", "freigegeben", "8.6.2")
    neu = _doc(cra_db, "cra", "sbom_begleitdoc", "freigegeben", "8.8.0")
    entwurf = _doc(cra_db, "cra", "sbom_begleitdoc", "entwurf", "8.9.1-Entwurf")
    _altern(cra_db, "cra", alt, "2026-11-06 07:00:00")
    _altern(cra_db, "cra", neu, "2026-12-08 21:00:00")
    _altern(cra_db, "cra", entwurf, "2026-12-19 10:00:00")

    docs = {d["id"]: d for d in ddb.list_documents(cra_db, "cra", PROJ)}
    assert docs[neu]["massgeblich"] and not docs[neu]["abgeloest"]
    assert docs[alt]["abgeloest"] and not docs[alt]["massgeblich"]
    assert docs[alt]["abgeloest_durch"] == str(neu)
    # Ein jüngerer Entwurf löst keine Freigabe ab — er ist nicht herausgegeben.
    assert not docs[entwurf]["massgeblich"] and not docs[entwurf]["abgeloest"]
    # Nichts wird gelöscht: Die abgelöste Fassung ist Nachweis ihrer Zeit.
    assert len(docs) == 3
    assert [d["id"] for d in ddb.massgebliche_dokumente(cra_db, "cra", PROJ)] == [neu]


def test_bericht_druckt_nur_die_geltende_fassung(cra_db):
    from cra.template_context import _dokumente
    alt = _doc(cra_db, "cra", "update_policy", "freigegeben", "alt")
    neu = _doc(cra_db, "cra", "update_policy", "freigegeben", "neu")
    _altern(cra_db, "cra", alt, "2026-10-01 00:00:00")
    _altern(cra_db, "cra", neu, "2026-11-01 00:00:00")
    _doc(cra_db, "cra", "konformitaetserklaerung", "freigegeben", "8.8.0")

    arten = [d["doc_type"] for d in _dokumente(cra_db, PROJ)]
    assert arten.count("update_policy") == 1
    # Die EU-KE erzeugt das Berichts-Center aus der Akte; eine Register-Seite
    # gehört nicht als zweite Fassung in den Bericht.
    assert "konformitaetserklaerung" not in arten


def test_katalog_kennzeichnet_aus_der_akte_und_zeigt_geltende(client, auth_headers, cra_db):
    alt = _doc(cra_db, "cra", "vuln_disclosure_policy", "freigegeben", "v1")
    neu = _doc(cra_db, "cra", "vuln_disclosure_policy", "freigegeben", "v2")
    _altern(cra_db, "cra", alt, "2026-10-19 10:00:00")
    _altern(cra_db, "cra", neu, "2026-11-06 07:00:00")
    _doc(cra_db, "cra", "konformitaetserklaerung", "freigegeben", "Altbestand")

    body = client.get(f"/api/cra-dokumente/{PROJ}/catalog", headers=auth_headers).get_json()
    kat = {e["doc_type"]: e for e in body["katalog"]}
    assert kat["vuln_disclosure_policy"]["doc_id"] == neu
    assert kat["vuln_disclosure_policy"]["abgeloest"] == 1
    ke = kat["konformitaetserklaerung"]
    assert ke["status"] == "akte" and ke["doc_id"] is None
    assert ke["bericht_typ"] == "konformitaetserklaerung"
    assert ke["abgeloest"] == 1  # der Altbestand bleibt sichtbar gezählt


def test_aus_der_akte_ist_im_register_nicht_anlegbar(client, auth_headers):
    r = client.post(f"/api/cra-dokumente/{PROJ}", headers=auth_headers,
                    json={"doc_type": "konformitaetserklaerung",
                          "content_html": "<p>x</p>"})
    assert r.status_code == 409
    assert r.get_json()["code"] == "dokument_aus_akte"


def test_ai_act_erklaerung_bleibt_register_dokument():
    """Nur die CRA-Erklärung hat einen Berichtstyp aus der Akte. Die AI-Act-
    Erklärung wird weiter im Register geführt — eine pauschale Regel nach dem
    Namen würde sie verschwinden lassen."""
    from shared.documents.catalog import get_doc_spec
    assert get_doc_spec("cra", "konformitaetserklaerung")["bericht_typ"] == "konformitaetserklaerung"
    assert get_doc_spec("ai_act", "konformitaetserklaerung")["bericht_typ"] == ""
    from shared.templates import schema
    cra_typen = {s.get("key") for s in schema.berichte_typen("cra")}
    assert "konformitaetserklaerung" in cra_typen, "bericht_typ zeigt ins Leere"


def test_assistent_speichert_keine_zweite_erklaerung():
    """Die Quelle der Parallelfassungen: Der CRA-Assistent „eu-doc" speicherte
    jede KI-Erklärung als Register-Dokument."""
    src = (ROOT / "frontend/src/views/cra/AssistentenPanel.vue").read_text(encoding="utf-8")
    assert "produces_document: { doc_type: 'konformitaetserklaerung' }" not in src


def test_gate_liest_das_register_nicht_mehr():
    """Der #1665-Weg ist entfernt: Im Gate steht kein Zugriff auf das Register mehr."""
    import inspect
    from cra import konformitaet_gate
    code = "\n".join(z for z in inspect.getsource(konformitaet_gate).splitlines()
                     if not z.strip().startswith("#"))
    assert "_list_managed" not in code
