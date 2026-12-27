"""MCP-Server (#2330): Rundlauf gegen die echte Anwendung über WSGI."""
from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

pytest.importorskip('mcp')
httpx = pytest.importorskip('httpx')

from tests.test_api_tokens_2324 import _ohne_limit, _token, konto, welt  # noqa: E402,F401


@pytest.fixture
def server(app):
    spec = importlib.util.spec_from_file_location(
        'aics_mcp', Path(__file__).parents[1] / 'tools/mcp/aics_mcp.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    def verbinde(klartext):
        m._suite = m.Suite('http://localhost', klartext, transport=httpx.WSGITransport(app=app))
        return m
    return verbinde


def _ruf(m, name, **kw):
    inhalt = asyncio.run(m.mcp.call_tool(name, kw))
    teile = inhalt[0] if isinstance(inhalt, tuple) else inhalt
    return json.loads(teile[0].text)


def test_jedes_werkzeug_antwortet(server, client, welt, konto, auth_headers):  # noqa: F811
    for modul in ('risikobewertung', 'wiba', 'aiact', 'dsgvo'):
        client.post(f'/api/{modul}/projekte', headers=auth_headers,
                    json={'name': 'Alpha Extra', 'unternehmen': 'Alpha Werk',
                          'organisation': 'Alpha Werk', 'framework': 'STRIDE'})
    _t, klar = _token(konto, firmen=[welt['Alpha Werk']],
                      module=['firmen', 'cra', 'nis2', 'aiact', 'dsgvo', 'wiba', 'risikobewertung',
                              'compliance_audit'])
    m = server(klar)
    assert [f['name'] for f in _ruf(m, 'firmen_auflisten')['daten']] == ['Alpha Werk']
    aufrufe = {
        'projekte_auflisten': {'modul': 'cra'}, 'firma_uebersicht': {'firma': 'Alpha Werk'},
        'reifegrad': {'modul': 'cra', 'projekt': 'Alpha Produkt'},
        'anforderungen': {'modul': 'cra', 'projekt': 'Alpha Produkt', 'anzahl': 3},
        'wiba_prueffragen': {'projekt': 'Alpha Extra'}, 'risiken': {'projekt': 'Alpha Extra'},
        'risiko_cockpit': {'modul': 'cra', 'projekt': 'Alpha Produkt'},
        'cra_release_check': {'projekt': 'Alpha Produkt'},
        'neubewertungen': {'modul': 'cra', 'projekt': 'Alpha Produkt'},
    }
    namen = {w.name for w in asyncio.run(m.mcp.list_tools())}
    assert namen == set(aufrufe) | {'firmen_auflisten'}
    for name, kw in aufrufe.items():
        d = _ruf(m, name, **kw)
        assert 'daten' in d or d.get('gekuerzt'), name
        assert 'Beta' not in json.dumps(d), name
    seite = _ruf(m, 'anforderungen', modul='cra', projekt='Alpha Produkt', anzahl=3)
    assert len(seite['daten']) == 3 and seite['weitere'] == seite['gesamt'] - 3


def test_fremdes_projekt_und_widerruf(server, client, welt, konto):  # noqa: F811
    from server.auth import api_tokens as tk
    t, klar = _token(konto, firmen=[welt['Alpha Werk']])
    m = server(klar)
    with pytest.raises(Exception, match='nicht erlaubt'):
        _ruf(m, 'reifegrad', modul='cra', projekt='Beta Produkt')
    tk.widerrufe(t['id'], von='user-001')
    with pytest.raises(Exception, match='nicht angenommen') as e:
        _ruf(m, 'firmen_auflisten')
    assert klar not in str(e.value)


def test_token_nur_ueber_tls(server):
    m = server('aics_x')
    with pytest.raises(m.SuiteFehler):
        m.Suite('http://suite.example.com', 'aics_x')
