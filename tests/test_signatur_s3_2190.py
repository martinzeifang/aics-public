"""#2190 (Signatur S3) — Rechte/Rollen, Egress-Bestätigung & Vier-Augen."""
from __future__ import annotations

import pytest

from shared.signatur import freigabe
from shared.signatur.anbieter.basis import (AnbieterAuftrag, AnbieterStatus,
                                            Faehigkeiten, SignaturAnbieter)
from shared.signatur.modell import Stufe
from shared.vier_augen import VierAugenVerletzt


class _Lokal(SignaturAnbieter):
    name = "lokal"

    def faehigkeiten(self):
        return Faehigkeiten(stufen=frozenset({Stufe.SES}), extern=False,
                            anzeigename="Lokal")

    def auftrag_anlegen(self, d, u, *, stufe, titel="", **o):
        return AnbieterAuftrag(anbieter=self.name, referenz="L")

    def status(self, a):
        return AnbieterStatus(status="signiert", fertig=True)

    def signiertes_dokument(self, a):
        return b""


class _Extern(_Lokal):
    name = "docusign"

    def faehigkeiten(self):
        return Faehigkeiten(stufen=frozenset({Stufe.QES}), extern=True,
                            asynchron=True, anzeigename="DocuSign")


# ── Egress ──────────────────────────────────────────────────────────────────

def test_lokaler_vorgang_braucht_keine_egress_bestaetigung():
    # Kehrt wirkungslos zurück — kein Wurf.
    freigabe.pruefe_egress(_Lokal(), confirmed=False, user_id="u1")
    assert freigabe.egress_noetig(_Lokal()) is False


def test_externer_vorgang_ohne_confirmed_wirft_428():
    assert freigabe.egress_noetig(_Extern()) is True
    with pytest.raises(freigabe.EgressNichtBestaetigt) as exc:
        freigabe.pruefe_egress(_Extern(), confirmed=False, user_id="u1")
    # Meldung nennt den Anbieter-Anzeigenamen, nicht einen Config-Schlüssel.
    assert "DocuSign" in str(exc.value)
    assert exc.value.code == "signatur-egress-bestaetigung"


def test_externer_vorgang_mit_confirmed_laeuft():
    # Kein Wurf; Audit ist best-effort.
    freigabe.pruefe_egress(_Extern(), confirmed=True, user_id="u1", dokument_id=7)


# ── Vier-Augen ───────────────────────────────────────────────────────────────

def test_vier_augen_selbe_person_wirft():
    with pytest.raises(VierAugenVerletzt):
        freigabe.pruefe_vier_augen("user-7", "user-7")


def test_vier_augen_verschiedene_personen_ok():
    freigabe.pruefe_vier_augen("user-7", "user-8")


def test_vier_augen_abschaltbar_je_vorgang():
    # Ein-Personen-Haus: aktiv=False lässt dieselbe Person zu.
    freigabe.pruefe_vier_augen("user-7", "user-7", aktiv=False)


# ── Permissions / Rollen ─────────────────────────────────────────────────────

def test_signatur_permissions_existieren():
    from server.models.permission import Permission

    werte = {p.value for p in Permission}
    for v in ("signatur:read", "signatur:prepare", "signatur:sign",
              "signatur:manage", "signatur:verify"):
        assert v in werte, f"{v} fehlt"


def test_sign_ist_sign_off_und_nicht_in_editor():
    from server.models.permission import (Permission, ROLE_PERMISSIONS,
                                          RoleEnum, SIGN_OFF_PERMISSIONS)

    assert Permission.SIGNATUR_SIGN in SIGN_OFF_PERMISSIONS
    editor = set(ROLE_PERMISSIONS[RoleEnum.EDITOR])
    assert Permission.SIGNATUR_SIGN not in editor


def test_rolle_signatur_verantwortlicher_hat_alle_fuenf():
    from server.models.permission import (MODULE_PERMISSIONS, ROLE_PERMISSIONS,
                                          RoleEnum)

    rolle = set(ROLE_PERMISSIONS[RoleEnum.SIGNATUR_VERANTWORTLICHER])
    assert rolle == set(MODULE_PERMISSIONS["signatur"])
    assert len(rolle) == 5
