"""#2172–#2179 — GitLab-Vollabdeckung. Netzfrei: Transport/HTTP ist gemockt,
geprüft wird die provider-agnostische Verzweigung und die Form der Ergebnisse.
"""
from __future__ import annotations

import json

import pytest


# ── #2173: CI-Ingest-Dispatcher (GitHub ↔ GitLab) ───────────────────────────

def test_ci_ingest_dispatcher_gitlab(monkeypatch):
    import cra.ci_evidence_ingest as ci
    gesehen = {}
    monkeypatch.setattr(ci, "ingest_latest_gitlab_ci_artifacts",
                        lambda **k: (gesehen.update(gl=k), ["g1"])[1])
    monkeypatch.setattr(ci, "ingest_latest_github_ci_artifacts",
                        lambda **k: (gesehen.update(gh=k), ["h1"])[1])
    out = ci.ingest_latest_ci_artifacts(provider="gitlab", repo="a/b", branch="main",
                                        evidence_db_path="x", base_url="http://gl", token_env="GITLAB_TOKEN")
    assert out == ["g1"] and "gh" not in gesehen
    assert gesehen["gl"]["project"] == "a/b" and gesehen["gl"]["base_url"] == "http://gl"


def test_ci_ingest_dispatcher_github(monkeypatch):
    import cra.ci_evidence_ingest as ci
    monkeypatch.setattr(ci, "ingest_latest_github_ci_artifacts", lambda **k: ["h1"])
    monkeypatch.setattr(ci, "ingest_latest_gitlab_ci_artifacts",
                        lambda **k: pytest.fail("GitLab-Weg fälschlich gewählt"))
    assert ci.ingest_latest_ci_artifacts(provider="github", repo="o/r", branch="main",
                                         evidence_db_path="x") == ["h1"]


# ── #2174/#2175: provider-agnostische Fassade ───────────────────────────────

def test_fassade_dispatch_gitlab(monkeypatch):
    import ai_act.repo_alignment as ra
    monkeypatch.setattr(ra, "gitlab_path_exists",
                        lambda repo, path, branch="", *, base_url, token:
                        (True, {"provider": "gitlab", "url": "u"}))
    monkeypatch.setattr(ra, "gitlab_fetch_text",
                        lambda repo, path, branch="", *, base_url, token, max_bytes=200000: "GL")
    monkeypatch.setattr(ra, "gitlab_topics", lambda repo, *, base_url, token: ["t"])
    ok, ev = ra.repo_path_exists("grp/proj", "SECURITY.md", provider="gitlab", base_url="http://gl")
    assert ok and ev["provider"] == "gitlab"
    assert ra.repo_fetch_text("grp/proj", "README.md", provider="gitlab", base_url="http://gl") == "GL"
    assert ra.repo_topics("grp/proj", provider="gitlab", base_url="http://gl") == ["t"]


def test_fassade_dispatch_github(monkeypatch):
    import ai_act.repo_alignment as ra
    monkeypatch.setattr(ra, "github_path_exists",
                        lambda owner, name, path, branch="", token=None: (True, {"provider": "github"}))
    ok, ev = ra.repo_path_exists("owner/repo", "docs", provider="github")
    assert ok and ev["provider"] == "github"


# ── #2174: AI-Act-Scan akzeptiert GitLab-Pfade (Untergruppen) ───────────────

def test_aiact_scan_gitlab_untergruppe(monkeypatch):
    import ai_act.repo_autoanswer as ra
    # jeder Pfad existiert → es fallen Vorschläge an
    monkeypatch.setattr(ra, "repo_path_exists",
                        lambda repo, path, branch="", *, provider="github", base_url="", token=None:
                        (True, {"url": f"http://gl/{path}", "path": path}))
    out = ra.suggest_from_repo_signals(repo="grp/sub/proj", provider="gitlab", base_url="http://gl")
    assert out, "GitLab-Pfad mit Treffern sollte Vorschläge liefern"
    # GitHub verlangt weiterhin owner/repo
    with pytest.raises(ValueError):
        ra.suggest_from_repo_signals(repo="nur-ein-teil", provider="github")


# ── #2176: GitLab-Release-SBOM lesen ────────────────────────────────────────

def test_lade_gitlab_release_sboms(monkeypatch):
    import cra.sbom_quellen as sq
    sbom = json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.5", "components": [
        {"type": "library", "name": "flask", "version": "3.0.0",
         "licenses": [{"license": {"id": "BSD-3-Clause"}}], "purl": "pkg:pypi/flask@3.0.0"}]})

    class _Resp:
        def __init__(self, data, text=""):
            self._data = data; self.text = text
            self.status_code = 200
            self.headers = {"content-type": "application/json"}
        def json(self): return self._data
        def iter_content(self, chunk_size=1): yield text_to_bytes(self._raw)
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_get(url, **k):
        if "/releases" in url:
            r = _Resp([{"tag_name": "v1.0.0", "released_at": "2026-01-01",
                        "assets": {"links": [{"name": "sbom.cdx.json",
                                              "direct_asset_url": "http://gl/raw"}]}}])
            return r
        # Asset-Download (stream)
        r = _Resp(None); r._raw = sbom
        return r

    monkeypatch.setattr(sq.__dict__["requests"] if "requests" in sq.__dict__ else __import__("requests"),
                        "get", fake_get, raising=False)
    # requests wird in der Funktion lokal importiert → global patchen
    import requests
    monkeypatch.setattr(requests, "get", fake_get)

    funde = sq.lade_gitlab_release_sboms("http://gl", "grp/proj", "tok")
    assert len(funde) == 1
    f = funde[0]
    assert f["release_version"] == "v1.0.0"
    assert f["sbom_format"] == "cyclonedx"
    assert f["komponenten_count"] == 1


def text_to_bytes(s):
    return s.encode("utf-8") if isinstance(s, str) else s


# ── #2179: Versionsliste delegiert an repo_changes (eine Quelle) ────────────

def test_vcs_versions_delegiert(monkeypatch):
    import shared.vcs_versions as vv
    monkeypatch.setattr("vcs.repo_changes.list_versions",
                        lambda provider, repo, *, base_url="", token=None, limit=50:
                        [{"name": "v2.0.0", "typ": "tag"}, {"name": "v1.0.0", "typ": "release"}])
    out = vv.list_versions("gitlab", "grp/proj", {"base_url": "http://gl"})
    assert out == ["v2.0.0", "v1.0.0"]


# ── #2175: NIS2-Helfer nutzen die Fassade (nicht mehr GitHub-fest) ──────────

def test_nis2_fetch_first_nutzt_fassade(monkeypatch):
    import nis2.repo_autofill as na
    monkeypatch.setattr("ai_act.repo_alignment.repo_fetch_text",
                        lambda repo, path, branch="", *, provider="github", base_url="", token=None, max_bytes=200000:
                        "services:\n  web:\n    image: x\n" if path.endswith("docker-compose.yml") else None)
    got = na._fetch_first("grp/proj", ("docker-compose.yml",), "main", "tok",
                          provider="gitlab", base_url="http://gl")
    assert got and got[0] == "docker-compose.yml"


# ── #2180: Pflicht-Doku-Autodetect provider-agnostisch ──────────────────────

def test_autodetect_sboms_gitlab_delegiert(monkeypatch):
    import cra.pflicht_doku_autodetect as ad
    monkeypatch.setattr(ad.sbom_quellen, "lade_gitlab_release_sboms",
                        lambda base_url, project, token: [{"release_version": "v1"}])
    out = ad.detect_sboms("", "", provider="gitlab", base_url="http://gl",
                          token="t", project="grp/sub/proj")
    assert out == [{"release_version": "v1"}]


def test_autodetect_psirt_github_unveraendert(monkeypatch):
    """GitHub-Pfad ruft weiterhin _fetch_file_content(owner, repo) — kein GitLab."""
    import cra.pflicht_doku_autodetect as ad
    calls = []
    monkeypatch.setattr(ad, "_fetch_file_content",
                        lambda owner, repo, path: calls.append((owner, repo, path)) or
                        ("Kontakt: security@example.com" if path == "SECURITY.md" else None))
    monkeypatch.setattr(ad, "_github_path_exists", lambda owner, repo, path: (False, None))
    found = ad.detect_psirt("owner", "repo")  # github default
    assert found.get("intake_kanal") == "security@example.com"
    assert ("owner", "repo", "SECURITY.md") in calls


def test_autodetect_psirt_gitlab_nutzt_fassade(monkeypatch):
    import ai_act.repo_alignment as ra
    import cra.pflicht_doku_autodetect as ad
    monkeypatch.setattr(ra, "gitlab_fetch_text",
                        lambda proj, path, branch="", *, base_url, token, max_bytes=200000:
                        "security@example.com" if path == "SECURITY.md" else None)
    monkeypatch.setattr(ra, "gitlab_path_exists",
                        lambda proj, path, branch="", *, base_url, token: (False, None))
    found = ad.detect_psirt("", "", provider="gitlab", base_url="http://gl",
                            token="t", project="grp/proj")
    assert found.get("intake_kanal") == "security@example.com"
    assert "gitlab.intern" not in str(found)  # URL zeigt auf base_url
    assert found.get("security_md_url", "").startswith("http://gl/grp/proj/-/blob/")


def test_autodetect_vulns_gitlab_delegiert(monkeypatch):
    import cra.pflicht_doku_autodetect as ad
    monkeypatch.setattr(ad, "detect_vulns_gitlab",
                        lambda base, pid, env, limit=20: [{"cve_id": "CVE-1", "source": "gitlab"}])
    out = ad.detect_vulns("", "", provider="gitlab", base_url="http://gl",
                          token="t", project="grp/proj")
    assert out and out[0]["source"] == "gitlab"


def test_autodetect_check_access_gitlab(monkeypatch):
    import cra.pflicht_doku_autodetect as ad

    class _R:
        status_code = 200
        def json(self): return {"visibility": "private"}
    monkeypatch.setattr("requests.get", lambda *a, **k: _R())
    acc = ad._check_repo_access("", "", provider="gitlab", base_url="http://gl",
                                token="t", project="grp/proj")
    assert acc["accessible"] is True and acc["private"] is True
