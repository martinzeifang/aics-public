"""KI-Hypothesenvorschläge aus Spuren (#2289) und fehlende Beweise (#2290)."""
from __future__ import annotations

import json

import pytest

from gutachten import hypothesen_ki as hki

GG = "HKI-Test"


# ── Fachlogik ohne Datenbank ────────────────────────────────────────────────

SPUREN = [
    {"id": 3, "art": "ereignis", "zeitpunkt": "2026-12-01T08:14:00Z", "titel": "Anmeldung admin", "status": "offen"},
    {"id": 5, "art": "artefakt", "titel": "Skript backup.ps1", "hash_wert": "abc", "status": "offen",
     "beweisfrage_id": 2},
    {"id": 7, "art": "luecke", "titel": "Firewall-Logs fehlen", "vorbehalt": "nur 7 Tage", "status": "offen",
     "beweisfrage_id": 9},
    {"id": 8, "art": "feststellung", "titel": "verworfen", "status": "verworfen"},
]


def test_prompt_traegt_regeln_und_spuren_als_daten():
    p = hki.prompt(SPUREN[:3], beweisfrage={"frage_text": "Wurde eingedrungen?"})
    assert "[S3]" in p and "[S7]" in p and "Wurde eingedrungen?" in p
    assert "BEGIN_UNTRUSTED_DATA" in p or "UNTRUSTED" in p
    assert "KONKURRIERENDE" in p and "fehlende_beweise" in p and "Rechtsfragen" in p
    with pytest.raises(ValueError):
        hki.prompt([])


def test_auswahl_je_beweisfrage_nimmt_unzugeordnete_mit():
    sp, _ = hki.spuren_auswahl(SPUREN, beweisfrage_id=2)
    assert [s["id"] for s in sp] == [3, 5]          # 7 gehört zu Frage 9, 8 ist verworfen
    sp, _ = hki.spuren_auswahl(SPUREN, ids=[7, 8])
    assert [s["id"] for s in sp] == [7]


ANTWORT = json.dumps({"hypothesen": [
    {"hypothese": "Externer Angreifer über VPN", "typ": "hauptannahme",
     "pfad": [{"schritt": "Anmeldung mit gestohlenem Passwort", "spuren": ["S3"]},
              {"schritt": "Seitwärtsbewegung", "spuren": []}],
     "spuren_dafuer": [3, 5, 42], "spuren_dagegen": ["S7"], "begruendung": "b",
     "fehlende_beweise": [{"beweis": "VPN-Log 01.12.", "warum": "Quelle der Anmeldung",
                           "wo": "Firewall", "prioritaet": "HOCH", "wirkung": "widerlegen"}],
     "pruefschritte": ["VPN-Log anfordern"]},
    {"hypothese": "Geplanter Wartungsjob", "typ": "unverfänglich", "spuren_dafuer": [5],
     "fehlende_beweise": ["Änderungsticket"]},
]})


def test_parse_verwirft_erfundene_spuren_und_normiert():
    vs, warn = hki.parse(ANTWORT, {3, 5, 7})
    assert len(vs) == 2
    h = vs[0]
    assert h["spuren_dafuer"] == [3, 5] and h["spuren_dagegen"] == [7]
    assert h["pfad"][0]["spuren"] == [3] and h["pfad"][0]["annahme"] is False
    assert h["pfad"][1]["annahme"] is True            # Schritt ohne Spur = Annahme
    assert h["fehlende_beweise"][0]["prioritaet"] == "hoch"
    assert h["fehlende_beweise"][0]["wirkung"] == "widerlegen"
    assert vs[1]["typ"] == "unverfaenglich" and vs[1]["fehlende_beweise"][0]["beweis"] == "Änderungsticket"
    assert any("42" in w for w in warn)


def test_parse_meldet_spur_auf_beiden_seiten():
    _, warn = hki.parse('{"hypothesen":[{"hypothese":"A","spuren_dafuer":[3],"spuren_dagegen":[3]},'
                        '{"hypothese":"B","typ":"alternative"}]}', {3})
    assert any("S3" in w and "dafür und dagegen" in w for w in warn)


def test_parse_warnt_ohne_alternative():
    vs, warn = hki.parse('{"hypothesen":[{"hypothese":"nur eine"}]}', set())
    assert len(vs) == 1 and any("konkurrierende" in w for w in warn)
    with pytest.raises(ValueError):
        hki.parse("kein json", set())


# ── API ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def gg(client, auth_headers, pg):
    assert client.post('/api/gutachten/gerichts', headers=auth_headers,
                       json={'name': GG, 'gutachten_art': 'privat'}).status_code == 201
    r = client.post(f'/api/gutachten/gerichts/{GG}/spuren', headers=auth_headers, json={
        'herkunft': 'manuell', 'spuren': [
            {'art': 'ereignis', 'titel': 'Anmeldung admin', 'zeitpunkt': '2026-12-01T08:14:00Z'},
            {'art': 'artefakt', 'titel': 'Skript backup.ps1'}]})
    assert r.status_code == 201
    return [s['id'] for s in client.get(f'/api/gutachten/gerichts/{GG}/spuren',
                                        headers=auth_headers).get_json()['spuren']]


def test_prompt_und_stream_brauchen_spuren_und_zustimmung(client, auth_headers, gg):
    U = f'/api/gutachten/gerichts/{GG}/hypothesen/ki'
    r = client.post(f'{U}/prompt', headers=auth_headers, json={})
    assert r.status_code == 200 and f"[S{gg[0]}]" in r.get_json()['prompt']
    assert client.post(f'{U}/stream', headers=auth_headers, json={}).status_code == 428
    assert client.post('/api/gutachten/gerichts/Gibtsnicht/hypothesen/ki/prompt',
                       headers=auth_headers, json={}).status_code == 404
    # #1834: eigener Hinweis landet im Prompt (serverseitig eingesetzt).
    r = client.post(f'{U}/prompt', headers=auth_headers,
                    json={'prompt_zusatz': 'Schwerpunkt liegt auf dem VPN-Zugang'})
    assert 'Schwerpunkt liegt auf dem VPN-Zugang' in r.get_json()['prompt']


def test_parse_uebernehmen_luecke(client, auth_headers, gg):
    U = f'/api/gutachten/gerichts/{GG}/hypothesen'
    antwort = ANTWORT.replace('"S3"', f'"S{gg[0]}"').replace('[3, 5, 42]', f'[{gg[0]}, {gg[1]}, 42]')
    r = client.post(f'{U}/ki/parse', headers=auth_headers, json={'antwort': antwort})
    vs = r.get_json()['vorschlaege']
    assert vs[0]['spuren_dafuer'] == gg

    vs[0]['hypothese'] = 'Externer Angreifer über VPN (überarbeitet)'
    r = client.post(f'{U}/ki/uebernehmen', headers=auth_headers, json={'vorschlag': vs[0]})
    assert r.status_code == 201
    hid = r.get_json()['id']
    h = next(x for x in client.get(U, headers=auth_headers).get_json()['hypothesen'] if x['id'] == hid)
    assert h['hypothese_text'].endswith('(überarbeitet)') and h['status'] == 'offen'
    assert h['herkunft'] == 'ki' and h['typ'] == 'hauptannahme'
    assert h['pfad'][0]['spuren'] == [gg[0]] and 'Prüfschritte' in h['begruendung']
    assert h['fehlende_beweise'][0]['beweis'] == 'VPN-Log 01.12.'

    r = client.post(f'{U}/{hid}/luecke-als-spur', headers=auth_headers, json={'index': 0})
    assert r.status_code == 201
    sid = r.get_json()['spur_id']
    spur = next(s for s in client.get(f'/api/gutachten/gerichts/{GG}/spuren', headers=auth_headers)
                .get_json()['spuren'] if s['id'] == sid)
    assert spur['art'] == 'luecke' and spur['titel'] == 'VPN-Log 01.12.'
    # zweimal → keine zweite Spur
    r = client.post(f'{U}/{hid}/luecke-als-spur', headers=auth_headers, json={'index': 0})
    assert r.get_json() == {'spur_id': sid, 'vorhanden': True}

    # erledigt abhaken = Teil-Update, die übrigen Felder bleiben
    fb = [{**h['fehlende_beweise'][0], 'erledigt': True, 'spur_id': sid}]
    client.put(f'/api/gutachten/gerichts/hypothesen/{hid}', headers=auth_headers, json={'fehlende_beweise': fb})
    h2 = next(x for x in client.get(U, headers=auth_headers).get_json()['hypothesen'] if x['id'] == hid)
    assert h2['fehlende_beweise'][0]['erledigt'] is True and h2['pfad'] == h['pfad']
