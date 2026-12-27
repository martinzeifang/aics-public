"""#2160 — Egress-Allowlist: admin-konfigurierte interne Ziele erlauben,
ohne den SSRF-Riegel für alles andere zu öffnen."""
from __future__ import annotations

import ipaddress

import pytest

from shared import net_validation as nv
from shared.net_validation import SSRFError, validate_outbound_url


def test_host_allowlisted_exakt_und_suffix():
    hosts = {"gitlab.firma.de", "firma.de"}
    assert nv._host_allowlisted("gitlab.firma.de", hosts)
    assert nv._host_allowlisted("x.firma.de", hosts)      # Suffix
    assert nv._host_allowlisted("FIRMA.DE", hosts)        # case-insensitiv
    assert not nv._host_allowlisted("firma.de.evil.com", hosts)
    assert not nv._host_allowlisted("fremd.de", hosts)


def test_load_egress_allowlist_parst_host_und_cidr(monkeypatch):
    monkeypatch.setattr(
        "ai_compliance_suite.config.load_config",
        lambda: {"integrations": {"egress_allowlist":
                 ["gitlab.firma.de", "*.intern.de", "10.233.230.0/24", "192.168.1.5", ""]}})
    hosts, nets = nv._load_egress_allowlist()
    assert "gitlab.firma.de" in hosts
    assert "intern.de" in hosts                            # '*.' entfernt → Suffix
    assert any(str(n) == "10.233.230.0/24" for n in nets)
    assert any(ipaddress.ip_address("192.168.1.5") in n for n in nets)


def test_privat_ohne_allowlist_blockiert(monkeypatch):
    monkeypatch.setattr(nv, "_load_egress_allowlist", lambda: (set(), []))
    with pytest.raises(SSRFError):
        validate_outbound_url("http://10.233.230.12/api/v4/user")


def test_privat_mit_cidr_allowlist_erlaubt(monkeypatch):
    monkeypatch.setattr(nv, "_load_egress_allowlist",
                        lambda: (set(), [ipaddress.ip_network("10.233.230.0/24")]))
    assert validate_outbound_url("http://10.233.230.12/api/v4/user")


def test_oeffentliche_adresse_braucht_keine_allowlist(monkeypatch):
    # 8.8.8.8 ist öffentlich → unabhängig von der Allowlist erlaubt.
    monkeypatch.setattr(nv, "_load_egress_allowlist", lambda: (set(), []))
    assert validate_outbound_url("https://8.8.8.8/")


def test_schema_bleibt_streng_trotz_allowlist(monkeypatch):
    monkeypatch.setattr(nv, "_load_egress_allowlist",
                        lambda: (set(), [ipaddress.ip_network("10.0.0.0/8")]))
    with pytest.raises(SSRFError):
        validate_outbound_url("ftp://10.0.0.1/")


def test_normalize_egress_entry():
    # Admin-Endpunkt-Validierung (server/api/admin._normalize_egress_entry)
    from server.api.admin import _normalize_egress_entry as norm
    assert norm("10.233.230.0/24") == ("10.233.230.0/24", "cidr")
    assert norm("192.168.1.5") == ("192.168.1.5/32", "cidr")
    assert norm("Gitlab.Firma.DE") == ("gitlab.firma.de", "host")
    assert norm("*.firma.de") == ("firma.de", "host")
    assert norm("") is None
    # #2160-Fix: Eine eingefügte URL wird jetzt bewusst auf den Host reduziert,
    # statt als ungültig abgewiesen zu werden (Betriebsfund "kann nichts
    # speichern"). Das schwächt nichts ab — die Allowlist gleicht ohnehin nur
    # Host/IP ab, Schema/Pfad/Port sind dafür bedeutungslos.
    assert norm("http://x/y") == ("x", "host")
    assert norm("mit leer") is None


def test_normalize_egress_entry_nachsichtig():
    """#2160-Betriebsfund: eine eingefügte URL / host:port darf nicht als 400
    scheitern — sie wird auf den Host reduziert, nicht abgewiesen."""
    from server.api.admin import _normalize_egress_entry as n
    assert n("10.233.230.12") == ("10.233.230.12/32", "cidr")
    assert n("10.233.230.0/24") == ("10.233.230.0/24", "cidr")
    assert n("gitlab.firma.de") == ("gitlab.firma.de", "host")
    assert n("https://gitlab.kunde.de:8443/pfad") == ("gitlab.kunde.de", "host")
    assert n("gitlab.kunde.de:8443") == ("gitlab.kunde.de", "host")
    assert n("HTTP://Gitlab.DE/") == ("gitlab.de", "host")
    assert n("gitlab") == ("gitlab", "host")        # Einzel-Label bleibt erlaubt
    assert n("::1") == ("::1/128", "cidr")
    assert n("") is None
    assert n("   ") is None
    assert n("kein host") is None
