"""#2307: Compliance-Audit-Projekt nachträglich umbenennen.

Der Name ist der Schlüssel. Tragend ist der **Rundlauf**: Ein Projekt mit
Fragen, Entwurf, Wasserstand, KI-Herkunft und gespeichertem Prompt-Hinweis wird
umbenannt — danach hängt alles am neuen Namen und nichts mehr am alten.
Ein Umbenennen nur der Projektzeile sähe nach Erfolg aus und hinterließe ein
leeres Audit.
"""
from pathlib import Path
from urllib.parse import quote

import pytest

API = '/api/compliance-audit'
REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _lizenz():
    from server import license_state
    cur = license_state._current
    prev = (cur.state, list(cur.modules))
    cur.state, cur.modules = 'ok', ['compliance_audit', 'gutachten']
    yield
    cur.state, cur.modules = prev[0], prev[1]


def _anlegen(client, h, name):
    client.delete(f'{API}/{quote(name, safe="")}', headers=h)
    assert client.post(API, headers=h, json={'name': name, 'frameworks': ['ISO27001']}).status_code == 201


def _zaehle(name):
    from shared import db
    from shared import ki_herkunft, prompt_hinweise
    from server.api.compliance_audit import DB_PATH
    con = db.connect(DB_PATH)
    try:
        n = {t: con.execute(f'SELECT count(*) AS n FROM {t} WHERE {c}=?', (name,)).fetchone()['n']
             for t, c in (('gutachten_projects', 'name'), ('gutachten_questions', 'project_name'),
                          ('gutachten_drafts', 'project_name'), ('audit_wasserstand', 'project_name'))}
    finally:
        con.close()
    n['ki_herkunft'] = len(ki_herkunft.fuer_projekt('compliance_audit', name)) \
        if hasattr(ki_herkunft, 'fuer_projekt') else None
    n['prompt_hinweise'] = len(prompt_hinweise.liste('compliance_audit', name))
    return n


def test_rundlauf_alle_verweise_wandern_mit(client, auth_headers):
    from shared import ki_herkunft, prompt_hinweise
    from compliance_audit import db as audit_db
    from server.api.compliance_audit import DB_PATH
    h = auth_headers
    alt, neu = 'CARAT - Entwicklungsprozess 2307', 'Frage 1: Entwicklungsprozess 2307'
    client.delete(f'{API}/{quote(neu, safe="")}', headers=h)
    _anlegen(client, h, alt)
    enc = quote(alt, safe='')
    client.post(f'{API}/{enc}/questions', headers=h, json={'frage': 'F1'})
    client.post(f'{API}/{enc}/questions', headers=h, json={'frage': 'F2'})
    assert client.put(f'{API}/{enc}/bericht/draft', headers=h,
                      json={'zusammenfassung': 'Entwurf'}).status_code == 200
    audit_db.save_wasserstand(DB_PATH, alt, status={'stufe': 'teilweise'})
    ki_herkunft.vermerken('compliance_audit', alt, 'audit_question', '1')
    prompt_hinweise.setze('compliance_audit', alt, 'Schwerpunkt Entwicklung')
    from gutachten import cross_view
    cross_view.link_norm_to_audit(DB_PATH, alt, 'ISO27001-A.8.25', '')
    # Gleichnamiges Projekt eines anderen Moduls darf nicht mitwandern.
    prompt_hinweise.setze('cra', alt, 'gehört CRA')

    vorher = _zaehle(alt)
    r = client.post(f'{API}/{enc}/umbenennen', headers=h, json={'name': f'  {neu}  '})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['name'] == neu

    assert _zaehle(neu) == vorher
    rest = _zaehle(alt)
    assert all(not v for v in rest.values()), rest
    assert prompt_hinweise.liste('cra', alt), 'fremdes Modul darf nicht umbenannt werden'
    assert cross_view.list_norm_zitate(DB_PATH, neu) and not cross_view.list_norm_zitate(DB_PATH, alt)

    enc_neu = quote(neu, safe='')
    assert len(client.get(f'{API}/{enc_neu}/questions', headers=h).get_json()) == 2
    assert client.get(f'{API}/{enc}', headers=h).status_code == 404
    client.delete(f'{API}/{enc_neu}', headers=h)
    prompt_hinweise.loesche('cra', alt)


@pytest.mark.parametrize('name,code', [
    ('', 400), ('   ', 400), ('A/B', 400), ('A\\B', 400),
])
def test_ungueltige_namen(client, auth_headers, name, code):
    _anlegen(client, auth_headers, 'Umbenennen-Quelle-2307')
    r = client.post(f'{API}/Umbenennen-Quelle-2307/umbenennen', headers=auth_headers, json={'name': name})
    assert r.status_code == code
    assert r.get_json()['error']


def test_unveraendert_unbekannt_und_belegt(client, auth_headers):
    h = auth_headers
    _anlegen(client, h, 'Quelle-2307')
    _anlegen(client, h, 'Belegt-2307')
    assert client.post(f'{API}/Quelle-2307/umbenennen', headers=h, json={'name': 'Quelle-2307'}).status_code == 400
    assert client.post(f'{API}/Gibts-nicht-2307/umbenennen', headers=h, json={'name': 'X'}).status_code == 404
    r = client.post(f'{API}/Quelle-2307/umbenennen', headers=h, json={'name': 'Belegt-2307'})
    assert r.status_code == 409
    # Nichts verändert: beide Projekte noch da, unter ihrem Namen.
    assert client.get(f'{API}/Quelle-2307', headers=h).status_code == 200
    assert client.get(f'{API}/Belegt-2307', headers=h).status_code == 200


def test_bestand_mit_schraegstrich_laesst_sich_umbenennen(client, auth_headers):
    """Der Weg aus #2305: ein Altprojekt mit '/' bekommt einen gültigen Namen."""
    from server.api.compliance_audit import DB_PATH
    from gutachten.db import save_project
    alt = 'Frage 5: ISO/IEC 27001 (2307)'
    save_project(DB_PATH, name=alt, frameworks=[], pruefungsfokus='', meta={}, unternehmen='')
    r = client.post(f'{API}/{quote(alt, safe="")}/umbenennen', headers=auth_headers,
                    json={'name': 'Frage 5: ISO-IEC 27001 (2307)'})
    assert r.status_code == 200
    client.delete(f'{API}/{quote("Frage 5: ISO-IEC 27001 (2307)", safe="")}', headers=auth_headers)


def test_oberflaeche_ist_verdrahtet():
    view = (REPO / 'frontend/src/views/compliance-audit/ComplianceAuditView.vue').read_text(encoding='utf-8')
    store = (REPO / 'frontend/src/stores/complianceAudit.ts').read_text(encoding='utf-8')
    assert 'v-model="editForm.name"' in view
    assert 'store.renameProjekt(' in view
    assert '/umbenennen`' in store and 'renameProjekt,' in store
