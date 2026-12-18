"""#2266 — Projekt- und Firmennamen mit „/“ werden nicht mehr angelegt.

Ein Name ist Pfadsegment (``/api/<modul>/projekte/<name>/…``). Mit ``/`` war
das Projekt angelegt (201) und danach unerreichbar (404 auf jeder Ansicht).
"""
from __future__ import annotations

import re

import pytest

from server.middleware.namen import ANLAGE_PFAD, unzulaessiges_feld

ANLAGEN = [
    ("/api/cra/projekte", {"name": "T2266/x", "unternehmen": "ACME", "produkt": "W"}),
    ("/api/nis2/projekte", {"name": "T2266/x"}),
    ("/api/dsgvo/projekte", {"name": "T2266/x"}),
    ("/api/aiact/projekte", {"name": "T2266/x"}),
    ("/api/wiba/projekte", {"name": "T2266/x"}),
    ("/api/risikobewertung/projekte", {"name": "T2266/x", "framework": "STRIDE"}),
    ("/api/firmen", {"name": "T2266/x Firma"}),
    # Über die Auto-Anlage (#430) wird aus `unternehmen` ein Firmenname.
    ("/api/cra/projekte", {"name": "T2266 ok", "unternehmen": "A/B", "produkt": "W"}),
    ("/api/nis2/projekte", {"name": "T2266 ok", "unternehmen": "A\\B"}),
]


@pytest.fixture(autouse=True)
def _full_license():
    from server import license_state
    cur = license_state._current
    prev = (cur.state, list(cur.modules))
    cur.state, cur.modules = 'ok', ['*']
    yield
    cur.state, cur.modules = prev[0], prev[1]


@pytest.mark.parametrize("pfad,body", ANLAGEN)
def test_anlage_mit_schraegstrich_wird_abgewiesen(client, auth_headers, pfad, body):
    r = client.post(pfad, json=body, headers=auth_headers)
    assert r.status_code == 400, (pfad, r.status_code, r.get_json())
    j = r.get_json()
    assert j["code"] == "name-schraegstrich"
    assert "Schrägstrich" in j["error"] or "slash" in j["error"]


def test_normaler_name_bleibt_moeglich(client, auth_headers):
    r = client.post("/api/nis2/projekte", json={"name": "T2266 normal – A&B (v1.0)"},
                    headers=auth_headers)
    assert r.status_code == 201, r.get_json()


def test_nur_anlage_wird_geprueft():
    """Ein Freitext mit „/“ in anderen Routen bleibt erlaubt."""
    assert not ANLAGE_PFAD.match("/api/cra/projekte/X/vuln")
    assert not ANLAGE_PFAD.match("/api/firmen/3/evidence")
    assert unzulaessiges_feld({"beschreibung": "a/b", "name": "ok"}) is None


def test_jede_anlage_route_der_app_ist_erfasst(app):
    """Kein Modul fällt durch: jede ``POST …/projekte`` der App passt aufs Muster.

    Ohne diesen Wächter wäre das Muster die nächste Spiegel-Liste — ein neues
    Modul mit anderem Präfix legte wieder unerreichbare Projekte an.
    """
    roh = [r.rule for r in app.url_map.iter_rules()
           if "POST" in (r.methods or set())
           and re.fullmatch(r"/api/[^/<>]+/projekte/?|/api/firmen/?", r.rule)]
    assert len(roh) >= 7, roh
    fehlt = [r for r in roh if not ANLAGE_PFAD.match(r)]
    assert fehlt == [], fehlt
