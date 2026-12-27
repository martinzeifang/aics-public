"""API-Tokens (#2324–#2329): Bereich, Ablauf, Widerruf, Protokoll, fail-closed."""
from __future__ import annotations

import json
import re
import time

import pytest

from server.auth import api_tokens as tk

KENNWORT = 'Sehr-Langes-Kennwort-2324!'


@pytest.fixture(autouse=True)
def _ohne_limit(app, pg):
    vorher = getattr(app, 'limiter', None) and app.limiter.enabled
    if getattr(app, 'limiter', None):
        app.limiter.enabled = False
    yield
    if getattr(app, 'limiter', None):
        app.limiter.enabled = vorher


@pytest.fixture
def welt(client, auth_headers):
    """Zwei Mandanten mit CRA- und NIS2-Projekten, über die normale API."""
    def lege(pfad, **d):
        r = client.post(pfad, json=d, headers=auth_headers)
        assert r.status_code in (200, 201), (pfad, r.get_json())
    for f in ('Alpha Werk', 'Beta Werk'):
        lege('/api/firmen', name=f, unternehmen=f)
        k = f.split()[0]
        for modul, name in (('cra', f'{k} Produkt'), ('cra', f'{k} Zweit'), ('nis2', f'{k} Netz')):
            lege(f'/api/{modul}/projekte', name=name, unternehmen=f)
    return {f['name']: f['firmen_id'] for f in client.get('/api/firmen', headers=auth_headers).get_json()}


@pytest.fixture
def konto():
    from server.auth.users_db import create_user, get_user_by_email
    create_user(email='assistent@test.example', password=KENNWORT, roles=['editor'])
    return get_user_by_email('assistent@test.example')


def _jwt(client, klartext, status=200):
    r = client.post('/api/auth/token', headers={'Authorization': f'Bearer {klartext}'})
    assert r.status_code == status, r.get_json()
    return {'Authorization': f"Bearer {r.get_json().get('access_token')}"}


def _token(konto, **kw):
    d = {'name': 'Testtoken', 'module': ['cra', 'firmen'], 'tage': 7, **kw}
    if 'firmen' not in d:
        d['alle_firmen'] = True
    return tk.anlegen(d, user_id=konto['id'], erstellt_von='user-001')


# ── Bereich ──────────────────────────────────────────────────────────────────

def test_nur_die_freigegebene_firma(client, welt, konto):
    _t, klar = _token(konto, firmen=[welt['Alpha Werk']])
    h = _jwt(client, klar)
    namen = {p['name'] for p in client.get('/api/cra/projekte', headers=h).get_json()}
    assert namen == {'Alpha Werk', 'Alpha Produkt', 'Alpha Zweit'}  # Firma legt eins an (#430)
    assert client.get('/api/cra/projekte/Alpha Produkt', headers=h).status_code == 200
    r = client.get('/api/cra/projekte/Beta Produkt', headers=h)
    assert (r.status_code, r.get_json()['code']) == (403, 'firma-nicht-freigegeben')
    assert client.get('/api/firmen/Beta Werk', headers=h).status_code == 403
    assert [f['name'] for f in client.get('/api/firmen', headers=h).get_json()] == ['Alpha Werk']


def test_unbekanntes_projekt_ist_gesperrt_nicht_durchgelassen(client, welt, konto):
    _t, klar = _token(konto, firmen=[welt['Alpha Werk']])
    r = client.get('/api/cra/projekte/Gibt es nicht', headers=_jwt(client, klar))
    assert (r.status_code, r.get_json()['code']) == (403, 'firma-nicht-bestimmbar')


def test_modul_und_projektbereich(client, welt, konto):
    _t, klar = _token(konto, firmen=[welt['Alpha Werk']], projekte=['cra:Alpha Produkt'])
    h = _jwt(client, klar)
    assert client.get('/api/nis2/projekte', headers=h).get_json()['code'] == 'modul-nicht-freigegeben'
    assert [p['name'] for p in client.get('/api/cra/projekte', headers=h).get_json()] == ['Alpha Produkt']
    assert client.get('/api/cra/projekte/Alpha Produkt', headers=h).status_code == 200
    assert client.get('/api/cra/projekte/Alpha Zweit', headers=h).get_json()['code'] == 'projekt-nicht-freigegeben'
    assert client.get('/api/firmen/Alpha Werk', headers=h).status_code == 403


def test_cockpit_loest_im_genannten_modul_auf(client, welt, konto, auth_headers):
    """Gleicher Name in zwei Modulen: maßgeblich ist das Modul im Pfad."""
    r = client.post('/api/risikobewertung/projekte', headers=auth_headers,
                    json={'name': 'Beta Produkt', 'unternehmen': 'Alpha Werk', 'framework': 'STRIDE'})
    assert r.status_code in (200, 201), r.get_json()
    _t, klar = _token(konto, module=['risikobewertung', 'cra'], firmen=[welt['Alpha Werk']])
    r = client.get('/api/risk-cockpit/by-projekt/cra/Beta Produkt', headers=_jwt(client, klar))
    assert (r.status_code, r.get_json()['code']) == (403, 'firma-nicht-freigegeben')


def test_export_nur_mit_recht(client, welt, konto):
    pfad = '/api/cra/projekte/Alpha Produkt/berichte/gesamt?format=docx'
    _t, ohne = _token(konto)
    assert client.get(pfad, headers=_jwt(client, ohne)).get_json()['code'] == 'export-nicht-freigegeben'
    _t, mit = _token(konto, aktionen=['read', 'export'])
    assert (client.get(pfad, headers=_jwt(client, mit)).get_json(silent=True) or {}).get('code') \
        != 'export-nicht-freigegeben'


def test_gesamte_routentabelle_nur_lesend_und_nur_fachmodule(app, client, welt, konto):
    """Kein Weg an der Regel vorbei — geprüft an **jeder** Route der Anwendung."""
    from server.middleware.authz import _module_for_path
    _t, klar = _token(konto, module=[m for m in tk.MODULE if m != 'gutachten'],
                      firmen=[welt['Alpha Werk']], aktionen=['read', 'export'])
    h = _jwt(client, klar)
    offen = []
    for regel in app.url_map.iter_rules():
        pfad = re.sub(r'<int:[^>]+>', '1', regel.rule)
        pfad = re.sub(r'<[^>]+>', 'unbekannt', pfad)
        if not pfad.startswith('/api/') or pfad == '/api/auth/token':
            continue
        for methode in regel.methods - {'OPTIONS', 'HEAD', 'GET'}:
            if client.open(pfad, method=methode, headers=h, json={}).status_code != 403:
                offen.append((methode, pfad))
        if 'GET' in regel.methods and not _module_for_path(pfad):
            if client.get(pfad, headers=h).status_code != 403:
                offen.append(('GET', pfad))
    assert not offen, offen


def test_ausnahmen_nennen_keine_fremde_firma(app, client, welt, konto):
    """Listen und Kataloge ohne Firma im Pfad verraten keinen anderen Mandanten."""
    from server.middleware.api_token import KATALOGE, LISTEN
    _t, klar = _token(konto, module=[m for m in tk.MODULE if m != 'gutachten'],
                      firmen=[welt['Alpha Werk']])
    h = _jwt(client, klar)
    gesehen = set()
    for regel in app.url_map.iter_rules():
        if regel.endpoint in LISTEN | KATALOGE and 'GET' in regel.methods:
            gesehen.add(regel.endpoint)
            r = client.get(re.sub(r'<[^>]+>', 'STRIDE', regel.rule), headers=h)
            assert r.status_code in (200, 404), (regel.rule, r.get_json())
            assert 'Beta' not in r.get_data(as_text=True), regel.rule
    assert gesehen == LISTEN | KATALOGE


def test_gutachten_nur_ohne_firmenbereich(welt, konto):
    with pytest.raises(tk.TokenFehler):
        _token(konto, module=['gutachten'], firmen=[welt['Alpha Werk']])


# ── Konto, Ablauf, Widerruf ──────────────────────────────────────────────────

def test_jwt_traegt_keine_rollen_und_nie_mehr_als_das_konto(app, client, welt, konto):
    from flask_jwt_extended import decode_token
    from server.auth.users_db import update_user
    update_user(konto['id'], roles=['viewer'], allowed_firmen=[welt['Beta Werk']])
    _t, klar = _token(konto, aktionen=['read', 'export'])
    h = _jwt(client, klar)
    with app.app_context():
        c = decode_token(h['Authorization'][7:])
    assert c['roles'] == [] and c['allowed_firmen'] == [welt['Beta Werk']]
    assert c['exp'] - c['iat'] <= 600
    assert not [p for p in c['permissions'] if not p.endswith((':read', ':export'))]
    _t, fremd = _token(konto, firmen=[welt['Alpha Werk']])
    _jwt(client, fremd, 401)


def test_widerruf_und_kontoaenderung_wirken_sofort(client, welt, konto):
    from server.auth.users_db import bump_token_version
    t, klar = _token(konto)
    h = _jwt(client, klar)
    assert client.get('/api/cra/projekte', headers=h).status_code == 200
    bump_token_version(konto['id'])
    assert client.get('/api/cra/projekte', headers=h).status_code == 401
    h = _jwt(client, klar)
    assert tk.widerrufe(t['id'], von='user-001') == 1
    assert client.get('/api/cra/projekte', headers=h).status_code == 401
    _jwt(client, klar, 401)
    assert {'konto-geaendert', 'widerrufen'} <= {z['grund'] for z in tk.zugriffe(t['id'])}


def test_abgelaufen_ip_und_inaktives_konto(client, welt, konto):
    from server.auth.users_db import update_user
    t, klar = _token(konto)
    con = tk._con()
    con.execute('UPDATE api_tokens SET laeuft_ab=? WHERE id=?', (int(time.time()) - 1, t['id']))
    con.commit(); con.close()
    _jwt(client, klar, 401)
    _t, netz = _token(konto, netze=['10.9.0.0/16'])
    _jwt(client, netz, 401)
    _t, lokal = _token(konto, netze=['127.0.0.0/8'])
    _jwt(client, lokal)
    update_user(konto['id'], active=False)
    _jwt(client, lokal, 401)


@pytest.mark.parametrize('kw', [
    {'tage': 91}, {'tage': 0}, {'tage': True}, {'module': []}, {'module': ['signatur']},
    {'aktionen': ['write']}, {'aktionen': ['export']}, {'firmen': []}, {'firmen': ['1']},
    {'alle_firmen': 'ja'}, {'firmen': [1], 'alle_firmen': True}, {'netze': ['überall']},
    {'projekte': ['nis2:X']}, {'name': ''}])
def test_ungueltiger_bereich(kw):
    d = {'name': 'Test', 'module': ['cra'], 'tage': 7, 'alle_firmen': True}
    if 'firmen' in kw and 'alle_firmen' not in kw:
        d.pop('alle_firmen')
    with pytest.raises(tk.TokenFehler):
        tk.pruefe_eingabe({**d, **kw})


# ── Protokoll ────────────────────────────────────────────────────────────────

def test_protokoll_kennt_lesen_und_ablehnen_aber_kein_geheimnis(client, welt, konto):
    t, klar = _token(konto, firmen=[welt['Alpha Werk']])
    h = _jwt(client, klar)
    client.get('/api/cra/projekte?q=geheim', headers=h)
    client.get('/api/cra/projekte/Beta Produkt', headers=h)
    z = tk.zugriffe(t['id'])
    assert [(x['status'], x['grund']) for x in z] == [
        (403, 'firma-nicht-freigegeben'), (200, ''), (200, '')]
    assert z[0]['firmen_id'] == welt['Beta Werk'] and z[0]['projekt'] == 'Beta Produkt'
    assert z[1]['datensaetze'] == 3
    con = tk._con()
    alles = json.dumps([dict(r) for tab in ('api_tokens', 'api_token_zugriffe')
                        for r in con.execute(f'SELECT * FROM {tab}').fetchall()])
    con.close()
    assert klar not in alles and 'geheim' not in alles


def test_ohne_protokoll_keine_antwort(client, welt, konto, monkeypatch):
    _t, klar = _token(konto)
    h = _jwt(client, klar)

    def kaputt(**_k):
        raise RuntimeError('Datenbank weg')
    monkeypatch.setattr(tk, 'protokolliere', kaputt)
    r = client.get('/api/cra/projekte', headers=h)
    assert r.status_code == 503 and 'Alpha' not in r.get_data(as_text=True)


def test_tokenbereich_haftet_nicht_am_app_kontext(app, client, welt, konto, auth_headers):
    """#2085: ``g`` überlebt Requests, wenn der App-Kontext länger lebt."""
    _t, klar = _token(konto, firmen=[welt['Alpha Werk']])
    with app.app_context():
        h = _jwt(client, klar)
        assert len(client.get('/api/cra/projekte', headers=h).get_json()) == 3
        assert len(client.get('/api/cra/projekte', headers=auth_headers).get_json()) == 6
        assert len(client.get('/api/cra/projekte', headers=h).get_json()) == 3


# ── Verwaltung ───────────────────────────────────────────────────────────────

def test_verwaltung_verlangt_step_up_und_zeigt_klartext_einmal(client, welt, konto, auth_headers):
    d = {'name': 'Assistent', 'module': ['cra'], 'firmen': [welt['Alpha Werk']], 'tage': 30,
         'user_id': konto['id'], 'ki_ziel': 'cloud'}
    p = '/api/admin/api-tokens'
    assert client.post(p, json=d, headers=auth_headers).status_code == 403
    d['current_password'] = 'admin-password'
    assert client.post(p, json=d, headers=auth_headers).status_code == 428
    r = client.post(p, json={**d, 'cloud_bestaetigt': True}, headers=auth_headers)
    assert r.status_code == 201, r.get_json()
    klar, tid = r.get_json()['klartext'], r.get_json()['token']['id']
    text = client.get(p, headers=auth_headers).get_data(as_text=True)
    assert klar not in text and 'hash' not in text and 'Alpha Werk' in text
    opt = client.get(p + '/optionen', headers=auth_headers).get_json()
    assert 'cra:Alpha Produkt' in {x['schluessel'] for x in opt['projekte']}
    _jwt(client, klar)
    assert client.get(f'{p}/{tid}/zugriffe', headers=auth_headers).get_json()['items']
    assert client.delete(f'{p}/{tid}', headers=auth_headers).get_json() == {'widerrufen': 1}
    _jwt(client, klar, 401)


def test_verwaltung_nicht_fuer_editor(client, konto):
    r = client.post('/api/auth/login', json={'email': konto['email'], 'password': KENNWORT})
    h = {'Authorization': f"Bearer {r.get_json()['access_token']}"}
    assert client.get('/api/admin/api-tokens', headers=h).status_code == 403


def test_wiederherstellung_bringt_widerrufene_tokens_nicht_zurueck(tmp_path, client, konto, monkeypatch):
    from shared.backup import erstelle_backup, stelle_wieder_her
    t, klar = _token(konto)
    archiv = tmp_path / 'b.zip'
    erstelle_backup(archiv, mit_dateien=False)
    tk.widerrufe(t['id'], von='user-001')
    bericht = stelle_wieder_her(archiv, nur_datenbank=True, umfang='alles')
    assert any('API-Token' in w for w in bericht['warnungen']), bericht['warnungen']
    _jwt(client, klar, 401)
