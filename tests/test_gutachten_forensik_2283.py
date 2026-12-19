"""#2283–#2287 — Forensik: Spuren aus Untersuchungsberichten, Zeitleiste, Hypothesen.

Tragende Zusagen:
- JSON und CSV werden ohne KI gelesen; Feldnamen verschiedener Werkzeuge kommen an.
- Eine Zeit ohne Zone wird **nicht** als UTC ausgegeben (sie verschöbe die Zeitleiste).
- Vorbehalte eines Berichts gehen weder beim Lesen noch im Befund-Entwurf verloren.
- Import legt Dokument und Asservat an, Spuren sind bis zur Übernahme nur Vorschau.
- Eine Spur, auf der ein Befund steht, wird nicht gelöscht.
- Hypothesen je Beweisfrage tragen Spuren dafür/dagegen; Teil-Update leert nichts.

Alle Beispieldaten sind synthetisch.
"""
import io
import json
from pathlib import Path

import pytest

from gutachten import gerichts_db as gdb
from gutachten import ideen
from gutachten import spuren as sp

FIA_JSON = {
    "case_id": "c0ffee",
    "tool": "FIA", "tool_version": "0.9",
    "status": "preliminary",
    "timeline": [
        {"utc": "2026-03-02T08:15:00Z", "action": "login", "identity": "alice",
         "reference": "auth.log:112"},
        {"utc": "2026-03-02 09:40:00+01:00", "action": "logout", "identity": "alice"},
    ],
    "findings": [
        {"finding": "3 login events in ready evidence", "evidence_references": ["auth.log"],
         "confidence": "medium", "caveat": "Insufficient evidence for a conclusion"},
    ],
    "evidence_gaps": [{"name": "Source IP", "description": "Login origin cannot be assessed."}],
    "evidence_inventory": [{"document": "auth.log", "sha256": "ab" * 32}],
}


def test_json_liest_bericht_mit_mehreren_listen_und_berichtsweitem_werkzeug():
    spuren, _w = sp.parse_json(json.dumps(FIA_JSON))
    arten = [s["art"] for s in spuren]
    assert arten.count("ereignis") == 2 and "feststellung" in arten
    assert "luecke" in arten and "artefakt" in arten
    login = next(s for s in spuren if s["titel"] == "login")
    assert login["vorbehalt"] == "Bericht: preliminary"           # Berichtsvorbehalt vererbt
    assert login["akteur"] == "alice" and login["werkzeug_name"] == "FIA"
    assert login["werkzeug_version"] == "0.9" and login["zeitpunkt"] == "2026-03-02T08:15:00Z"
    logout = next(s for s in spuren if s["titel"] == "logout")
    assert logout["zeitpunkt"] == "2026-03-02T08:40:00Z"              # +01:00 → UTC
    fest = next(s for s in spuren if s["art"] == "feststellung")
    assert "Insufficient evidence" in fest["vorbehalt"] and "Bericht: preliminary" in fest["vorbehalt"]
    assert fest["konfidenz"] == "medium"
    art = next(s for s in spuren if s["art"] == "artefakt")
    assert art["hash_wert"] == "ab" * 32


def test_zeit_ohne_zone_bleibt_lokal_und_wird_gemeldet():
    assert sp.zeitpunkt_normieren("2026-03-02 08:15:00") == ("2026-03-02T08:15:00", False)
    assert sp.zeitpunkt_normieren("02.03.2026 08:15") == ("2026-03-02T08:15:00", False)
    assert sp.zeitpunkt_normieren("1772439300")[1] is True              # Unix-Zeit ist UTC
    assert sp.zeitpunkt_normieren("gestern abend") == ("", False)
    spuren, w = sp.parse_json('[{"title": "x", "timestamp": "2026-03-02 08:15:00"},'
                              ' {"title": "y", "timestamp": "irgendwann"}]')
    assert any("ohne Zeitzone" in x for x in w) and any("nicht lesbar" in x for x in w)
    assert spuren[1]["zeitpunkt_roh"] == "irgendwann"                    # Original bleibt


def test_csv_mit_deutscher_kopfzeile_und_semikolon():
    text = ("\ufeffZeitpunkt;Titel;Beschreibung;Quelle;Benutzer;Unbekannt\n"
            "2026-03-02T08:15:00Z;Anmeldung;Interaktive Anmeldung;Security.evtx;bob;x\n"
            ";;;;;\n")
    spuren, w = sp.parse_csv(text)
    assert len(spuren) == 1 and spuren[0]["akteur"] == "bob" and spuren[0]["art"] == "ereignis"
    assert any("unbekannt" in x for x in w)
    with pytest.raises(ValueError):
        sp.parse_csv("a;b\n1;2\n")


def test_ki_antwort_geht_durch_denselben_leser():
    antwort = 'Hier:\n```json\n{"spuren": [{"art": "luecke", "titel": "DNS-Logs fehlen"}]}\n```'
    spuren, _w = sp.parse_ki(antwort)
    assert spuren[0]["art"] == "luecke"
    assert "preliminary" in sp.prompt_pdf("x.pdf", "text")              # Vorbehalte verlangt
    assert "BEGIN_UNTRUSTED_DATA" in sp.prompt_pdf("x.pdf", "text") or "UNTRUSTED" in sp.prompt_pdf("x.pdf", "text")


def test_befund_entwurf_nennt_quelle_fundstelle_und_vorbehalt():
    e = sp.befund_entwurf([
        {"id": 2, "titel": "logout", "zeitpunkt": "2026-03-02T09:00:00Z", "zeitpunkt_roh": "x",
         "akteur": "alice", "quelle": "", "beschreibung": "", "fundstelle": "S. 3",
         "vorbehalt": "preliminary", "konfidenz": "", "hash_wert": "", "asset_id": 7,
         "werkzeug_name": "FIA", "werkzeug_version": "0.9", "beweisfrage_id": 4},
        {"id": 1, "titel": "<b>login</b>", "zeitpunkt": "2026-03-02T08:00:00Z", "zeitpunkt_roh": "",
         "akteur": "", "quelle": "", "beschreibung": "", "fundstelle": "", "vorbehalt": "",
         "konfidenz": "low", "hash_wert": "", "asset_id": None, "werkzeug_name": "",
         "beweisfrage_id": None},
    ], quelle_titel="FIA.pdf")
    h = e["beschreibung_text"]
    assert "Laut Untersuchungsbericht „FIA.pdf“" in h and "<b>login" not in h   # escaped
    assert "Vorbehalt: preliminary" in h and "Konfidenz low" in h
    assert h.index("login") < h.index("logout")                                   # zeitlich
    assert e["asset_ids"] == [7] and e["erhebung_datum"] == "2026-03-02"
    assert e["werkzeug_name"] == "FIA" and e["beweisfrage_id"] == 4


# ── Datenbank ───────────────────────────────────────────────────────────────

@pytest.fixture
def db():
    p = Path(__file__).resolve().parent.parent / 'data' / 'db' / 'pytest_forensik_2283.sqlite'
    p.parent.mkdir(parents=True, exist_ok=True)
    gdb.ensure_db(p)
    sp.ensure(p)
    yield p


def test_spuren_teilupdate_und_zeitleiste_mit_macb(db):
    from gutachten import forensik
    gdb.save_gerichts_projekt(db, name='FO1', sv_name='SV')
    ids = sp.speichern_viele(db, 'FO1', sp.parse_json(json.dumps(FIA_JSON))[0],
                             dokument_id=None, asset_id=None, herkunft='json', erstellt_von='u1')
    s = sp.hole(db, ids[0])
    sp.aendern(db, ids[0], {"titel": "Anmeldung alice"})
    t = sp.hole(db, ids[0])
    assert t["titel"] == "Anmeldung alice" and t["akteur"] == s["akteur"]          # nichts geleert
    forensik.save_macb(db, projekt_name='FO1', datei_pfad='/x', modified_at='2026-03-01T10:00:00Z',
                       accessed_at='2026-03-01T10:00:00Z', changed_at='2026-03-01T10:00:00Z')
    z = sp.zeitleiste(db, 'FO1')
    assert z["eintraege"][0]["herkunft"] == "macb"                                  # sortiert
    assert "Timestomping" in z["eintraege"][0]["vorbehalt"]
    sp.aendern(db, ids[0], {"status": "verworfen", "status_grund": "Testkonto"})
    assert all(e.get("spur_id") != ids[0] for e in sp.zeitleiste(db, 'FO1')["eintraege"])


def test_hypothesen_je_beweisfrage_mit_spuren(db):
    gdb.save_gerichts_projekt(db, name='FO2', sv_name='SV')
    from gutachten import spuren as sp
    ids = sp.speichern_viele(db, 'FO2', [{"titel": "a"}, {"titel": "b"}], dokument_id=None,
                             asset_id=None, herkunft='manuell', erstellt_von='t')
    # #2296: nur Spuren dieses Gutachtens — eine erfundene Nummer (999999) fällt weg
    hid = ideen.save_hypothese(db, None, "Datenverlust durch Update", projekt_name='FO2',
                               beweisfrage_id=3, spuren_dafuer=[ids[0], str(ids[1]), 999999], spuren_dagegen=[])
    ideen.aendere_hypothese(db, hid, {"status": "verworfen"})
    h = ideen.list_hypothesen(db, projekt_name='FO2')[0]
    assert h["spuren_dafuer"] == sorted(ids) and h["status"] == "verworfen"
    assert h["hypothese_text"] == "Datenverlust durch Update" and h["beweisfrage_id"] == 3


def test_uebernahme_waehlt_hypothesen_ueber_ihre_projektspalte():
    from shared.backup import uebernehmen as u
    tab = ("gutachten", "gerichtsgutachten_hypothesen")
    assert u._filter(*tab, ["id", "beurteilung_id", "projekt_name"]) == ("spalte", ("projekt_name", "projekt"))
    assert u._filter(*tab, ["id", "beurteilung_id"])[0] == "eltern"                 # Altarchiv


# ── API ─────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _full_license():
    from server import license_state
    cur = license_state._current
    prev = (cur.state, list(cur.modules))
    cur.state, cur.modules = 'ok', ['gutachten']
    yield
    cur.state, cur.modules = prev[0], prev[1]


@pytest.fixture
def api_db(db, monkeypatch, tmp_path):
    from server.api import gutachten as api
    monkeypatch.setattr(api, 'DB_PATH', db)
    monkeypatch.setattr(api, '_DOK_DIR', tmp_path / 'dok')
    return db


def test_api_import_json_vorschau_uebernahme_befund(client, auth_headers, api_db):
    gdb.save_gerichts_projekt(api_db, name='FO3', sv_name='SV')
    base = '/api/gutachten/gerichts/FO3'
    r = client.post(f'{base}/spuren/import', headers=auth_headers, content_type='multipart/form-data',
                    data={'file': (io.BytesIO(json.dumps(FIA_JSON).encode()), 'fia.json')})
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d['format'] == 'json' and d['asset_id'] and len(d['vorschau']) >= 5
    assert sp.liste(api_db, 'FO3') == []                                  # nur Vorschau
    assert any(a['sha256'] == d['sha256'] for a in gdb.list_assets(api_db, 'FO3'))
    r = client.post(f'{base}/spuren', headers=auth_headers,
                    json={'spuren': d['vorschau'][:2], 'dok_id': d['dok_id'],
                          'asset_id': d['asset_id'], 'herkunft': 'json'})
    assert r.status_code == 201
    ids = r.get_json()['ids']
    e = client.post(f'{base}/spuren/befund-entwurf', headers=auth_headers, json={'ids': ids}).get_json()
    assert 'fia.json' in e['beschreibung_text'] and e['asset_ids'] == [d['asset_id']]
    r = client.post(f'{base}/spuren/befund', headers=auth_headers,
                    json={'spur_ids': ids, 'befund': {**e, 'titel': 'Anmeldungen alice'}})
    assert r.status_code == 201
    bid = r.get_json()['befund_id']
    assert gdb.list_befunde(api_db, 'FO3')[0]['titel'] == 'Anmeldungen alice'
    assert all(s['befund_id'] == bid for s in sp.liste(api_db, 'FO3'))
    r = client.delete(f'{base}/spuren/{ids[0]}', headers=auth_headers)
    assert r.status_code == 409                                           # trägt einen Befund
    z = client.get(f'{base}/zeitleiste', headers=auth_headers).get_json()
    assert len(z['eintraege']) == 2


def test_api_pdf_stream_braucht_bestaetigung_und_fremdes_asservat_abgewiesen(client, auth_headers, api_db):
    gdb.save_gerichts_projekt(api_db, name='FO4', sv_name='SV')
    gdb.save_gerichts_projekt(api_db, name='FO5', sv_name='SV')
    aid = gdb.save_asset(api_db, projekt_name='FO5', bezeichnung='fremd')
    r = client.post('/api/gutachten/gerichts/FO4/spuren/ki/stream', headers=auth_headers, json={'dok_id': 1})
    assert r.status_code == 428
    r = client.post('/api/gutachten/gerichts/FO4/spuren', headers=auth_headers,
                    json={'spuren': [{'titel': 'x'}], 'asset_id': aid})
    assert r.status_code == 400


def test_returning_zeile_bleibt_fuer_den_aufrufer_lesbar(db):
    """shared.db las die RETURNING-Zeile für ``lastrowid`` und verbrauchte sie damit.

    Sechs Speicherfunktionen lasen danach ``fetchone()`` → None → 500. Geprüft
    wird das Verhalten der Funktionen, nicht der Quelltext.
    """
    from gutachten import befangenheit, forensik, qualitaet, schutzschilde, werkzeuge
    gdb.save_gerichts_projekt(db, name='FO6', sv_name='SV')
    assert forensik.save_macb(db, projekt_name='FO6', datei_pfad='/a') > 0
    assert ideen.save_hypothese(db, None, "H", projekt_name='FO6') > 0
    assert qualitaet.request_peer_review(db, 'FO6', 'Prüferin') > 0
    assert werkzeuge.save_werkzeug(db, 'X-Ways', '21.0') > 0
    assert schutzschilde.log_ki_akzeptanz(db, 'FO6', 'befund', 'Text', 'sv', True) > 0
    assert befangenheit.log_check(db, 'sv', 'Firma', 'System', '[]') > 0
    from shared import db as sdb
    con = sdb.connect(db)
    try:
        cur = con.execute("INSERT INTO gerichtsgutachten_macb (projekt_name, datei_pfad) "
                          "VALUES (?, ?) RETURNING id", ('FO6', '/b'))
        assert cur.lastrowid and cur.fetchall()[0][0] == cur.lastrowid
    finally:
        con.close()
