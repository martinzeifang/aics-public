"""Regressionstest #2305: Compliance-Audit-Projekt mit Schrägstrich im Namen.

Symptom (Prod 8.9.1): Ein Projekt „… ISO/IEC 27001:2022“ stand in der Liste,
aber Öffnen, Speichern und Löschen antworteten 404 „Not Found“ — der
Default-String-Converter der Routen matcht kein '/'. Gleicher Fehler wie #944
im Gutachten-Modul.

Fix:
- Alle Projekt-Routen nehmen den Namen als ``<path:…>`` → Bestand erreichbar.
- Anlegen lehnt '/' und '\\' im Namen ab (400).
- Die statischen Routen (/projekte, /frameworks, /questions/<id> …) bleiben
  vorrangig — der Pfad-Converter darf sie nicht schlucken.
"""
from urllib.parse import quote

import pytest

API = '/api/compliance-audit'


@pytest.fixture(autouse=True)
def _lizenz():
    from server import license_state
    cur = license_state._current
    prev = (cur.state, list(cur.modules))
    cur.state, cur.modules = 'ok', ['compliance_audit', 'gutachten']
    yield
    cur.state, cur.modules = prev[0], prev[1]


def _bestand(name):
    """Ein vor dem Fix angelegtes Projekt (direkt in die DB, am API-Check vorbei)."""
    from server.api.compliance_audit import DB_PATH
    from gutachten.db import save_project
    save_project(DB_PATH, name=name, frameworks=['ISO27001'], pruefungsfokus='F',
                 meta={}, unternehmen='')


def test_anlegen_mit_schraegstrich_abgelehnt(client, auth_headers):
    for name in ('Frage 5: ISO/IEC 27001', 'A\\B'):
        r = client.post(API, headers=auth_headers, json={'name': name})
        assert r.status_code == 400, name
        assert 'Schrägstrich' in (r.get_json() or {}).get('error', '')


def test_bestand_mit_schraegstrich_ist_erreichbar_und_loeschbar(client, auth_headers):
    name = 'Frage 5: CARAT nach ISO/IEC 27001:2022 (#2305)'
    _bestand(name)
    enc = quote(name, safe='')
    h = auth_headers
    assert client.get(f'{API}/{enc}', headers=h).status_code == 200
    for sub in ('questions', 'status', 'bericht/draft', 'wasserstand'):
        assert client.get(f'{API}/{enc}/{sub}', headers=h).status_code == 200, sub
    r = client.put(f'{API}/{enc}', headers=h, json={'pruefungsfokus': 'neu'})
    assert r.status_code == 200
    assert r.get_json()['name'] == name
    assert client.post(f'{API}/{enc}/questions', headers=h,
                       json={'frage': 'Gibt es ein ISMS?'}).status_code == 201
    fragen = client.get(f'{API}/{enc}/questions', headers=h).get_json()
    assert len(fragen) == 1
    assert client.delete(f'{API}/{enc}', headers=h).status_code == 200
    assert client.get(f'{API}/{enc}', headers=h).status_code == 404


def test_statische_routen_bleiben_vorrangig(client, auth_headers):
    """Der Pfad-Converter darf /projekte, /frameworks, /questions/<id> nicht schlucken."""
    h = auth_headers
    assert isinstance(client.get(f'{API}/projekte', headers=h).get_json(), list)
    assert client.get(f'{API}/frameworks', headers=h).status_code == 200
    name = 'Routen-2305'
    client.delete(f'{API}/{name}', headers=h)
    assert client.post(API, headers=h, json={'name': name}).status_code == 201
    client.post(f'{API}/{name}/questions', headers=h, json={'frage': 'F1'})
    qid = client.get(f'{API}/{name}/questions', headers=h).get_json()[0]['id']
    # Gingen diese an die Projekt-Route, käme 404 (Projekt „questions/…“ fehlt).
    r = client.put(f'{API}/questions/{qid}/erfuellung', headers=h, json={'erfuellung': 'erfuellt'})
    assert r.status_code == 200 and r.get_json()['saved'] is True
    assert client.put(f'{API}/questions/{qid}', headers=h, json={'antwort': 'ja'}).status_code == 200
    assert client.delete(f'{API}/questions/{qid}', headers=h).get_json() == {'deleted': True, 'id': qid}
    assert client.get(f'{API}/{name}/questions', headers=h).get_json() == []
    assert client.delete(f'{API}/{name}', headers=h).status_code == 200
