"""#2288 — Modul Unterschrift komplett an/aus.

Tragend: abgeschaltet heißt nicht nur ausgeblendet. Die Knöpfe anderer Module
sprechen /api/signatur an; ohne Sperre im Server legten sie weiter Vorgänge an.
Und: **eine** Einstellung (``modules.disabled``) — das Profil meldet sie jedem Konto.
"""
from __future__ import annotations

import pytest


@pytest.fixture
def cfg(monkeypatch):
    """Konfiguration im Speicher statt in der Datei der Installation."""
    import ai_compliance_suite.config as conf
    from shared.signatur import modul
    stand = {"modules": {"disabled": ["nis2"]}}
    monkeypatch.setattr(modul, "_cfg", lambda: stand)
    monkeypatch.setattr(conf, "save_config", lambda c, path=None: stand.update(c))
    monkeypatch.setattr(conf, "load_config", lambda path=None: stand)
    return stand


def test_schalter_schreibt_in_modules_disabled_und_laesst_andere_stehen(cfg):
    from shared.signatur import modul
    assert modul.aktiv()
    assert modul.setze(False) is True and not modul.aktiv()
    assert sorted(cfg["modules"]["disabled"]) == ["nis2", "signatur"]
    assert modul.setze(False) is False                       # idempotent
    assert modul.setze(True) is True and cfg["modules"]["disabled"] == ["nis2"]


def test_gesperrte_und_offene_pfade():
    from shared.signatur import modul
    assert modul.gesperrt("/vorgaenge") and modul.gesperrt("/vorgaenge/3/signieren")
    assert modul.gesperrt("/unterschrift/meine") and modul.gesperrt("/verifizieren")
    for offen in ("/modul", "/config", "/anbieter", "/zertifikate/4/aktiv", "/webhook/dtrust"):
        assert not modul.gesperrt(offen), offen
    assert modul.gesperrt("/modulx")                           # kein Präfix-Trick


def test_api_abgeschaltet_sperrt_vorgaenge_und_meldet_es_im_profil(client, auth_headers, pg, cfg):
    r = client.put("/api/signatur/modul", headers=auth_headers, json={"aktiv": False})
    assert r.status_code == 200 and r.get_json() == {"aktiv": False, "geaendert": True}
    r = client.get("/api/signatur/vorgaenge", headers=auth_headers)
    assert r.status_code == 403 and r.get_json()["code"] == "signatur-abgeschaltet"
    assert client.get("/api/signatur/anbieter", headers=auth_headers).status_code == 200
    assert client.get("/api/signatur/modul", headers=auth_headers).get_json() == {"aktiv": False}
    prof = client.get("/api/auth/profile", headers=auth_headers).get_json()
    assert "signatur" in prof["disabled_modules"]
    r = client.put("/api/signatur/modul", headers=auth_headers, json={"aktiv": True})
    assert r.get_json()["aktiv"] is True
    assert client.get("/api/signatur/vorgaenge", headers=auth_headers).status_code == 200


def test_api_ohne_wahrheitswert_400(client, auth_headers, pg, cfg):
    assert client.put("/api/signatur/modul", headers=auth_headers, json={"aktiv": "nein"}).status_code == 400
