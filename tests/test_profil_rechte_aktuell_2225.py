"""#2225 — das Profil rechnet Rechte wie das Backend, nicht aus dem Login-Schnappschuss.

Meldung (8.9.0-beta.6): Ein **Admin** klickt auf „Unterschriften" und landet in
der Firmenübersicht. Ursache: ``/api/auth/profile`` gab die beim Login
eingefrorene Rechteliste zurück. ``signatur:manage`` kam mit beta.2 dazu; eine
Sitzung von davor (Tokens leben bis 24 h) kannte es nicht, der Router-Wächter
leitete um — während das Backend (``require_permission`` rechnet bei jeder
Anfrage aus den Rollen) die Einrichtung längst erlaubt hätte. Zwei Wahrheiten
über dieselbe Frage (#1726/#1727).
"""
from __future__ import annotations

import pytest


@pytest.fixture
def vorlage(app):
    """Eigenes, frisches Login — NICHT das sitzungsweite ``auth_token``.

    Würde dieser Test das geteilte Token als Erster anfordern, entstünde es
    früher im Lauf; ein späterer Test, der die Token-Version von user-001
    erhöht, sperrte es dann für alle folgenden (gesehen: 401 „Token has been
    revoked" in test_auth*). Ein Test soll die Reihenfolge anderer nicht ändern.
    """
    with app.test_client() as c:
        r = c.post("/api/auth/login",
                   json={"email": "admin@example.com", "password": "admin-password"})
    assert r.status_code == 200, r.json
    return r.json["access_token"]


def _token(app, vorlage, *, rollen, rechte, extra=None, module=None):
    """Ein Token wie aus einer älteren Sitzung: Identität und Token-Version aus
    einem echten Login (sonst greift die Sperrprüfung #738), Rollen und die
    eingefrorene Rechteliste nach Wahl."""
    from flask_jwt_extended import create_access_token, decode_token

    with app.app_context():
        echt = decode_token(vorlage)
        claims = {k: v for k, v in echt.items()
                  if k not in ("exp", "iat", "nbf", "jti", "sub", "type", "fresh", "csrf")}
        claims.update({"roles": rollen, "permissions": rechte,
                       "extra_permissions": extra or [], "allowed_modules": module})
        return create_access_token(identity=echt["sub"], additional_claims=claims)


def test_alte_sitzung_bekommt_neue_rechte_ihrer_rolle(client, vorlage):
    """Token „von vor beta.2": Rolle admin, Rechteliste ohne signatur:*."""
    tok = _token(client.application, vorlage, rollen=["admin"], rechte=["admin:users"])
    r = client.get("/api/auth/profile", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200, r.json
    assert "signatur:manage" in r.json["permissions"]


def test_profil_und_backend_geben_dieselbe_antwort(client, vorlage):
    """Was das Profil zeigt, muss der Server auch gewähren — und umgekehrt."""
    from server.models.permission import has_permission

    for rollen in (["admin"], ["auditor", "cra_editor", "cra_approver"],
                   ["signatur_verantwortlicher"], []):
        tok = _token(client.application, vorlage, rollen=rollen, rechte=[])
        profil = set(client.get("/api/auth/profile",
                                headers={"Authorization": f"Bearer {tok}"}).json["permissions"])
        for recht in ("signatur:manage", "signatur:read", "cra:write", "admin:users"):
            assert (recht in profil) == has_permission(rollen, recht, []), (rollen, recht)


def test_eingefrorene_rechte_erweitern_nichts():
    """Rechte kommen aus den ROLLEN — eine aufgeblähte Liste im Token zählt nicht.

    Der Server prüft genauso (``has_permission`` ignoriert die Liste); das
    Profil darf der Oberfläche nichts versprechen, was der Server verweigert.
    """
    from server.models.permission import has_permission, resolve_permissions

    assert "admin:users" not in resolve_permissions(["auditor"], [])
    assert not has_permission(["auditor"], "admin:users", [])


def test_profil_ignoriert_aufgeblaehte_rechteliste(client, vorlage):
    tok = _token(client.application, vorlage, rollen=["auditor"], rechte=["admin:users", "signatur:manage"])
    profil = client.get("/api/auth/profile",
                        headers={"Authorization": f"Bearer {tok}"}).json["permissions"]
    assert "admin:users" not in profil and "signatur:manage" not in profil


def test_whitelist_der_module_bleibt_der_claim(client, vorlage):
    """``allowed_modules`` wird NICHT neu gerechnet — sonst würde ein Konto mit
    expliziter Whitelist erweitert."""
    tok = _token(client.application, vorlage, rollen=["admin"], rechte=[], module=["cra"])
    assert client.get("/api/auth/profile", headers={"Authorization": f"Bearer {tok}"}
                      ).json["allowed_modules"] == ["cra"]
