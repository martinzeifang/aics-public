"""#2170 — CRA Full-Repo-Scan nutzt IMMER das Projekt-Repo (vcs_publish),
GitLab inbegriffen, und die Branches lassen sich auslesen + auswählen.

Die reinen ``list_branches``-Tests laufen netzfrei (interne Fetcher gemockt).
Die HTTP-Tests prüfen, dass die Quelle wirklich aus der Projekt-Konfig kommt
und eine frei mitgeschickte URL NICHT mehr greift.
"""
from __future__ import annotations

import pytest

from vcs import repo_reader


# ── list_branches: Provider-Dispatch (netzfrei) ─────────────────────────────

def test_list_branches_expliziter_provider_gitlab(monkeypatch):
    gesehen: dict = {}
    monkeypatch.setattr(repo_reader, "_gitlab_branches",
                        lambda owner_repo, base_url, *, token=None, max_branches=300:
                        gesehen.update(gl=(owner_repo, base_url, token))
                        or {"branches": ["main", "dev"], "default": "main"})
    monkeypatch.setattr(repo_reader, "_github_branches",
                        lambda *a, **k: gesehen.update(gh=True) or {})
    out = repo_reader.list_branches("grp/sub/proj", provider="gitlab",
                                    base_url="https://gitlab.firma.de", token="tok")
    assert "gh" not in gesehen                       # nicht fälschlich GitHub
    assert gesehen["gl"] == ("grp/sub/proj", "https://gitlab.firma.de", "tok")
    assert out == {"branches": ["main", "dev"], "default": "main"}


def test_list_branches_ohne_provider_bleibt_heuristik(monkeypatch):
    gesehen: dict = {}
    monkeypatch.setattr(repo_reader, "_github_branches",
                        lambda owner_repo, *, token=None, max_branches=300:
                        gesehen.update(gh=owner_repo)
                        or {"branches": ["main"], "default": "main"})
    out = repo_reader.list_branches("owner/repo")     # owner/repo → GitHub
    assert gesehen["gh"] == "owner/repo"
    assert out["default"] == "main"


# ── list_branches: Form + Paginierung (API gemockt) ─────────────────────────

def test_github_branches_paginiert_und_default(monkeypatch):
    seiten = {
        "repos/o/r": {"default_branch": "develop"},
        "repos/o/r/branches?per_page=100&page=1": [{"name": f"b{i}"} for i in range(100)],
        "repos/o/r/branches?per_page=100&page=2": [{"name": "letzter"}],
    }
    monkeypatch.setattr(repo_reader, "_github_api",
                        lambda path, token=None: seiten[path])
    out = repo_reader._github_branches("o/r")
    assert out["default"] == "develop"
    assert len(out["branches"]) == 101
    assert out["branches"][-1] == "letzter"


def test_gitlab_branches_host_aus_base_url(monkeypatch):
    aufrufe: list[str] = []

    def _get(url, token=None):
        aufrufe.append(url)
        if url.endswith("/projects/grp%2Fproj"):
            return {"default_branch": "trunk"}
        return [{"name": "trunk"}, {"name": "feature/x"}]
    monkeypatch.setattr(repo_reader, "_gitlab_get", _get)
    out = repo_reader._gitlab_branches("grp/proj", "https://gl.intern.de/grp/proj")
    assert out["default"] == "trunk"
    assert "feature/x" in out["branches"]
    assert all(u.startswith("https://gl.intern.de/api/v4/projects/grp%2Fproj") for u in aufrufe)


# ── HTTP: Quelle ist das Projekt-Repo, nicht der Request ────────────────────

PROJ = "pytest-cra-2170"


@pytest.fixture(autouse=True)
def _full_license():
    from server import license_state
    cur = license_state._current
    prev = (cur.state, list(cur.modules))
    cur.state, cur.modules = "ok", ["*"]
    yield
    cur.state, cur.modules = prev[0], prev[1]


@pytest.fixture
def projekt():
    from server.api.cra import DB_PATH
    from cra.db import save_projekt, update_projekt_meta, delete_projekt
    delete_projekt(DB_PATH, PROJ)
    save_projekt(DB_PATH, PROJ, unternehmen="ACME", produkt="App", beschreibung="")
    update_projekt_meta(DB_PATH, PROJ, {"vcs_publish": {
        "provider": "gitlab", "repo": "grp/app",
        "base_url": "https://gitlab.firma.de", "token_env": "GITLAB_TOKEN"}})
    yield PROJ
    delete_projekt(DB_PATH, PROJ)


def _url(suffix=""):
    return f"/api/cra/projekte/{PROJ}{suffix}"


def test_repo_scan_nimmt_projekt_repo_nicht_den_request(client, auth_headers, monkeypatch, projekt):
    captured: dict = {}

    def _fake_scan(*, provider, repo, branch="", **k):
        captured.update(provider=provider, repo=repo, branch=branch)
        return []
    monkeypatch.setattr("cra.repo_autoanswer.full_repo_scan", _fake_scan)
    # #2181: der Egress-Riegel greift jetzt auch im Repo-Scan; hier netzfrei durchlassen.
    monkeypatch.setattr("shared.net_validation.validate_outbound_url", lambda u, **k: u)
    monkeypatch.setenv("GITLAB_TOKEN", "glpat-xyz")
    # Eine frei mitgeschickte URL muss ignoriert werden (#2170).
    r = client.post(_url("/repo-scan"),
                    json={"repo_url": "https://github.com/evil/other", "branch": "release"},
                    headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    assert captured["repo"] == "grp/app"           # aus vcs_publish, NICHT der Request
    assert captured["provider"] == "gitlab"
    assert captured["branch"] == "release"


def test_repo_scan_blockt_internes_ssrf_ziel(client, auth_headers, monkeypatch):
    """#2181: Ein auf ein internes/Metadaten-Ziel gesetzter GitLab-Host darf den
    Full-Repo-Scan nicht zu einem ausgehenden Request veranlassen (SSRF). Der
    Egress-Riegel (``validate_outbound_url``) lehnt vor dem Abruf mit 400 ab."""
    from server.api.cra import DB_PATH
    from cra.db import save_projekt, update_projekt_meta, delete_projekt
    name = "pytest-cra-2181-ssrf"
    delete_projekt(DB_PATH, name)
    save_projekt(DB_PATH, name, unternehmen="ACME", produkt="App", beschreibung="")
    # base_url auf die Cloud-Metadaten-Adresse (Link-Local) — ein Literal-IP,
    # also netzfrei deterministisch vom SSRF-Riegel verboten.
    update_projekt_meta(DB_PATH, name, {"vcs_publish": {
        "provider": "gitlab", "repo": "grp/app",
        "base_url": "http://169.254.169.254", "token_env": "GITLAB_TOKEN"}})
    erreicht = {"scan": False}

    def _should_not_run(*a, **k):
        erreicht["scan"] = True
        return []
    monkeypatch.setattr("cra.repo_autoanswer.full_repo_scan", _should_not_run)
    monkeypatch.setenv("GITLAB_TOKEN", "glpat-xyz")
    try:
        r = client.post(f"/api/cra/projekte/{name}/repo-scan",
                        json={"branch": "main"}, headers=auth_headers)
        assert r.status_code == 400, r.get_json()
        assert r.get_json()["error"] == "ziel-nicht-erlaubt"
        assert erreicht["scan"] is False           # kein ausgehender Abruf
    finally:
        delete_projekt(DB_PATH, name)


def test_repo_scan_ohne_projekt_repo_400(client, auth_headers):
    from server.api.cra import DB_PATH
    from cra.db import save_projekt, delete_projekt
    save_projekt(DB_PATH, "pytest-cra-norepo", unternehmen="X", produkt="Y", beschreibung="")
    try:
        r = client.post("/api/cra/projekte/pytest-cra-norepo/repo-scan",
                        json={"repo_url": "x/y"}, headers=auth_headers)
        assert r.status_code == 400
        assert r.get_json()["error"] == "kein-repo"
    finally:
        delete_projekt(DB_PATH, "pytest-cra-norepo")


def test_repo_branches_loest_aus_der_projekt_konfig(client, auth_headers, monkeypatch, projekt):
    captured: dict = {}

    def _fake(raw, *, token=None, provider=None, base_url=None, max_branches=300):
        captured.update(raw=raw, provider=provider, base_url=base_url, token=token)
        return {"branches": ["main", "dev"], "default": "main"}
    monkeypatch.setattr("vcs.repo_reader.list_branches", _fake)
    monkeypatch.setattr("shared.net_validation.validate_outbound_url", lambda u, **k: u)
    monkeypatch.setenv("GITLAB_TOKEN", "glpat-xyz")
    r = client.get(_url("/repo-branches"), headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert body["branches"] == ["main", "dev"]
    assert body["default"] == "main"
    assert body["repo"] == "grp/app" and body["provider"] == "gitlab"
    assert captured["raw"] == "grp/app"
    assert captured["provider"] == "gitlab"
    assert captured["base_url"] == "https://gitlab.firma.de"
    assert captured["token"] == "glpat-xyz"


def test_repo_branches_ohne_repo_400(client, auth_headers):
    from server.api.cra import DB_PATH
    from cra.db import save_projekt, delete_projekt
    save_projekt(DB_PATH, "pytest-cra-norepo2", unternehmen="X", produkt="Y", beschreibung="")
    try:
        r = client.get("/api/cra/projekte/pytest-cra-norepo2/repo-branches", headers=auth_headers)
        assert r.status_code == 400
        assert r.get_json()["error"] == "kein-repo"
    finally:
        delete_projekt(DB_PATH, "pytest-cra-norepo2")
