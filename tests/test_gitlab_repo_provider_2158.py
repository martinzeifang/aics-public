"""#2158 — Provider/Host aus der Konfig statt aus dem Repo-String raten;
GitLab-Repo-Scan; allow_private für admin-konfigurierte Ziele.

Netzfrei: die Provider-Fetcher und der Tree-Abruf werden gemockt.
"""
from __future__ import annotations

import pytest

from vcs import repo_reader
from vcs.repo_reader import RepoContext


def _ctx(provider: str) -> RepoContext:
    return RepoContext(provider=provider, repo="x", url="u", description="",
                       readme="", file_tree=[])


# ── #2158/1: expliziter Provider gewinnt vor der Heuristik ──────────────────

def test_expliziter_provider_gitlab_geht_nicht_nach_github(monkeypatch):
    gesehen: dict = {}
    monkeypatch.setattr(repo_reader, "_fetch_gitlab",
                        lambda owner_repo, base_url, *, token=None:
                        gesehen.update(gl=(owner_repo, base_url)) or _ctx("gitlab"))
    monkeypatch.setattr(repo_reader, "_fetch_github",
                        lambda owner_repo, *, token=None:
                        gesehen.update(gh=owner_repo) or _ctx("github"))
    # Bloßes gruppe/projekt + provider=gitlab: früher → GitHub (der Bug).
    ctx = repo_reader.fetch_repo_context("mze/martintest", provider="gitlab",
                                         base_url="https://gitlab.firma.de")
    assert ctx.provider == "gitlab"
    assert "gh" not in gesehen
    assert gesehen["gl"] == ("mze/martintest", "https://gitlab.firma.de")


def test_expliziter_provider_aus_voller_url_zieht_den_pfad(monkeypatch):
    gesehen: dict = {}
    monkeypatch.setattr(repo_reader, "_fetch_gitlab",
                        lambda owner_repo, base_url, *, token=None:
                        gesehen.update(p=owner_repo) or _ctx("gitlab"))
    repo_reader.fetch_repo_context("https://gitlab.firma.de/grp/sub/proj.git",
                                   provider="gitlab", base_url="https://gitlab.firma.de")
    assert gesehen["p"] == "grp/sub/proj"


def test_ohne_provider_bleibt_heuristik(monkeypatch):
    gesehen: dict = {}
    monkeypatch.setattr(repo_reader, "_fetch_github",
                        lambda owner_repo, *, token=None:
                        gesehen.update(gh=owner_repo) or _ctx("github"))
    # Ohne expliziten Provider: bloßes owner/repo → weiterhin GitHub (rückwärtskompatibel).
    ctx = repo_reader.fetch_repo_context("owner/repo")
    assert ctx.provider == "github" and gesehen["gh"] == "owner/repo"


def test_owner_repo_aus():
    f = repo_reader._owner_repo_aus
    assert f("mze/martintest") == "mze/martintest"
    assert f("https://gitlab.firma.de/grp/proj.git") == "grp/proj"
    assert f("https://gitlab.firma.de/grp/sub/proj/") == "grp/sub/proj"


# ── #2158/2: SSRF — konfigurierte (admin) base_url vs. frei übergebene ──────

def test_validate_allow_private_ueberspringt_den_riegel():
    from shared.net_validation import SSRFError, validate_outbound_url
    with pytest.raises(SSRFError):
        validate_outbound_url("http://10.0.0.1/api")            # privat → verboten
    # allow_private: nur Schema/Host, kein Privat-Riegel (on-prem GitLab)
    assert validate_outbound_url("http://10.0.0.1/api", allow_private=True)
    with pytest.raises(SSRFError):
        validate_outbound_url("ftp://10.0.0.1/", allow_private=True)  # Schema bleibt streng


def test_repo_context_laden_reicht_provider_und_base_url_durch(monkeypatch):
    import shared.vcs_repo_config as vrc
    gesehen: dict = {}

    def fake_fetch(raw, *, token=None, provider=None, base_url=None):
        gesehen.update(raw=raw, provider=provider, base_url=base_url, token=token)
        return _ctx(provider or "?")

    monkeypatch.setattr("vcs.repo_reader.fetch_repo_context", fake_fetch)
    # SSRF/Allowlist ist anderswo getestet — hier nur die Durchreiche prüfen.
    monkeypatch.setattr("shared.net_validation.validate_outbound_url", lambda u, **k: u)
    vcs = {"provider": "gitlab", "base_url": "https://gitlab.firma.de",
           "repo": "mze/martintest", "token_env": "GITLAB_TOKEN"}
    vrc.repo_context_laden(vcs, "mze/martintest")
    assert gesehen["provider"] == "gitlab"
    assert gesehen["base_url"] == "https://gitlab.firma.de"


def test_repo_context_laden_internes_ziel_nur_mit_allowlist(monkeypatch):
    # #2160: Ein internes Ziel wird NICHT mehr pauschal erlaubt, sondern nur,
    # wenn es auf der admin-konfigurierten Egress-Allowlist steht.
    import ipaddress
    import shared.vcs_repo_config as vrc
    from shared.net_validation import SSRFError
    monkeypatch.setattr("vcs.repo_reader.fetch_repo_context",
                        lambda *a, **k: _ctx("gitlab"))
    vcs = {"provider": "gitlab", "base_url": "http://10.233.230.12"}

    monkeypatch.setattr("shared.net_validation._load_egress_allowlist",
                        lambda: (set(), []))
    with pytest.raises(SSRFError):
        vrc.repo_context_laden(vcs, "a/b")

    monkeypatch.setattr("shared.net_validation._load_egress_allowlist",
                        lambda: (set(), [ipaddress.ip_network("10.233.230.0/24")]))
    vrc.repo_context_laden(vcs, "a/b")  # jetzt erlaubt


# ── #2158/1: GitLab-Repo-Scan über den Datei-Baum ──────────────────────────

def test_scan_gitlab_findet_signale(monkeypatch):
    from cra import repo_autoanswer as ra
    monkeypatch.setattr(ra, "_gitlab_tree_paths",
                        lambda repo, base, token, **k:
                        ["SECURITY.md", "config.yaml", "src/crypto_util.py",
                         "src/validation.py"])
    sugg = ra._scan_gitlab(repo="mze/martintest", base_url="http://gitlab-test",
                           token_env="GITLAB_TOKEN")
    fields = {s.field_id for s in sugg}
    assert sugg, "Scan sollte Vorschläge liefern"
    assert any(f.startswith("OWASP-PC-") for f in fields)
    # Citations zeigen auf die gefundene Datei
    assert all(getattr(s, "citations", None) for s in sugg)


def test_full_repo_scan_dispatch_gitlab(monkeypatch):
    from cra import repo_autoanswer as ra
    sentinel = [object()]
    monkeypatch.setattr(ra, "_scan_gitlab", lambda **k: sentinel)
    out = ra.full_repo_scan(provider="gitlab", repo="a/b", base_url="http://x")
    assert out is sentinel


def test_full_repo_scan_unbekannter_provider():
    from cra import repo_autoanswer as ra
    with pytest.raises(NotImplementedError):
        ra.full_repo_scan(provider="bitbucket", repo="a/b")
