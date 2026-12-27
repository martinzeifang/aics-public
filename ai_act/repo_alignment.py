"""Deterministic repository signals for AI Act module.

Currently supports GitHub via `gh api`.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any


def parse_github_repo(repo_url: str) -> tuple[str, str] | None:
    s = (repo_url or "").strip()
    if not s:
        return None

    # Accept https://github.com/owner/repo(.git) or owner/repo
    m = re.match(r"^https?://github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$", s, re.IGNORECASE)
    if m:
        return m.group(1), m.group(2)

    m = re.match(r"^([^/]+)/([^/]+)$", s)
    if m:
        return m.group(1), m.group(2)

    return None


def _gh_api_json(path: str, token: str | None = None) -> Any:
    """GitHub-API-JSON für ein API-Pfad.

    #1064: Bevorzugt die HTTP-API mit Token (containertauglich — im Web-Server/
    Container ist kein authentifiziertes `gh`-CLI verfügbar). Delegiert an
    ``vcs.repo_reader._github_api``, das ohne Token auf das `gh`-CLI zurückfällt
    (Desktop nutzt so seine gh-Auth)."""
    from vcs.repo_reader import _github_api, _resolve_github_token
    return _github_api(path, token=_resolve_github_token(token))


def github_path_exists(owner: str, repo: str, path: str, branch: str = "",
                       token: str | None = None) -> tuple[bool, dict[str, Any] | None]:
    """Check whether a path exists in a GitHub repo.

    branch is URL-encoded automatically so names like 'ai-act/ai-main' work.
    When branch is empty, the repo's default branch is used.
    """
    api = f"repos/{owner}/{repo}/contents/{path.lstrip('/')}"
    if branch:
        api += f"?ref={urllib.parse.quote(branch, safe='')}"
    try:
        data = _gh_api_json(api, token=token)
    except Exception:
        return False, None

    ref_slug = urllib.parse.quote(branch, safe="") if branch else "HEAD"
    if isinstance(data, dict) and data.get("type") in ("file", "dir"):
        url = data.get("html_url") or (
            f"https://github.com/{owner}/{repo}/blob/{ref_slug}/{path.lstrip('/')}"
        )
        return True, {"provider": "github", "owner": owner, "repo": repo, "path": path, "url": url}
    if isinstance(data, list):
        return True, {
            "provider": "github",
            "owner": owner,
            "repo": repo,
            "path": path,
            "url": f"https://github.com/{owner}/{repo}/tree/{ref_slug}/{path.lstrip('/')}" ,
        }
    return False, None


def github_fetch_text(owner: str, repo: str, path: str, branch: str = "",
                      max_bytes: int = 200_000, token: str | None = None) -> str | None:
    """Lädt den Klartext einer Repo-Datei via GitHub Contents-API (#1020/#1021).

    Gibt None zurück, wenn die Datei fehlt/kein File ist/zu groß. base64-Inhalt
    wird dekodiert. ``token`` (#1064) ermöglicht den Zugriff auf private Repos im
    Container (HTTP-API), wo kein authentifiziertes `gh`-CLI verfügbar ist.
    """
    import base64
    api = f"repos/{owner}/{repo}/contents/{path.lstrip('/')}"
    if branch:
        api += f"?ref={urllib.parse.quote(branch, safe='')}"
    try:
        data = _gh_api_json(api, token=token)
    except Exception:
        return None
    if not isinstance(data, dict) or data.get("type") != "file":
        return None
    if int(data.get("size") or 0) > max_bytes:
        return None
    content = data.get("content") or ""
    enc = data.get("encoding") or "base64"
    if enc != "base64":
        return content if isinstance(content, str) else None
    try:
        return base64.b64decode(content).decode("utf-8", "replace")
    except Exception:
        return None


# ── GitLab + provider-agnostischer Layer (#2174/#2175) ──────────────────────
# AI-Act-Repo-Scan und NIS2-Repo-Autofill lasen bisher ausschließlich GitHub
# (parse_github_repo/github_*). Damit konnte ein GitLab-Projekt weder gescannt
# noch befüllt werden. Die Provider-Logik liegt an **einer** Stelle, statt sie je
# Modul zu wiederholen (die Spiegel-Liste aus #1731/#1735).

def _gl_verify():
    try:
        from shared.gitlab_config import resolve_verify
        return resolve_verify()
    except Exception:  # noqa: BLE001
        return True


def _gl_project_path(repo: str) -> str:
    """``gruppe/projekt`` aus einer Eingabe (volle URL oder schon Pfad)."""
    from vcs.repo_reader import _owner_repo_aus
    return _owner_repo_aus(repo)


def gitlab_default_branch(repo: str, *, base_url: str, token: str | None) -> str:
    import requests
    base = (base_url or "https://gitlab.com").rstrip("/")
    pid = urllib.parse.quote_plus(_gl_project_path(repo))
    headers = {"PRIVATE-TOKEN": token} if token else {}
    try:
        r = requests.get(f"{base}/api/v4/projects/{pid}", headers=headers,
                         verify=_gl_verify(), timeout=30)
        if r.status_code == 200:
            return str((r.json() or {}).get("default_branch") or "")
    except Exception:  # noqa: BLE001
        pass
    return ""


def gitlab_path_exists(repo: str, path: str, branch: str = "", *,
                       base_url: str, token: str | None) -> tuple[bool, dict[str, Any] | None]:
    """Existenz (Datei **oder** Verzeichnis) über die GitLab-API."""
    import requests
    base = (base_url or "https://gitlab.com").rstrip("/")
    proj = _gl_project_path(repo)
    pid = urllib.parse.quote_plus(proj)
    headers = {"PRIVATE-TOKEN": token} if token else {}
    verify = _gl_verify()
    ref = branch or gitlab_default_branch(repo, base_url=base_url, token=token) or "HEAD"
    p = path.lstrip("/")
    # Datei
    try:
        enc = urllib.parse.quote(p, safe="")
        r = requests.get(f"{base}/api/v4/projects/{pid}/repository/files/{enc}",
                         headers=headers, verify=verify, timeout=30,
                         params={"ref": ref})
        if r.status_code == 200:
            return True, {"provider": "gitlab", "repo": proj, "path": p,
                          "url": f"{base}/{proj}/-/blob/{urllib.parse.quote(ref, safe='')}/{p}"}
    except Exception:  # noqa: BLE001
        pass
    # Verzeichnis
    try:
        r = requests.get(f"{base}/api/v4/projects/{pid}/repository/tree",
                         headers=headers, verify=verify, timeout=30,
                         params={"path": p, "ref": ref, "per_page": 1})
        if r.status_code == 200 and isinstance(r.json(), list) and r.json():
            return True, {"provider": "gitlab", "repo": proj, "path": p,
                          "url": f"{base}/{proj}/-/tree/{urllib.parse.quote(ref, safe='')}/{p}"}
    except Exception:  # noqa: BLE001
        pass
    return False, None


def gitlab_fetch_text(repo: str, path: str, branch: str = "", *,
                      base_url: str, token: str | None, max_bytes: int = 200_000) -> str | None:
    import requests
    base = (base_url or "https://gitlab.com").rstrip("/")
    pid = urllib.parse.quote_plus(_gl_project_path(repo))
    headers = {"PRIVATE-TOKEN": token} if token else {}
    ref = branch or gitlab_default_branch(repo, base_url=base_url, token=token) or "HEAD"
    enc = urllib.parse.quote(path.lstrip("/"), safe="")
    try:
        r = requests.get(f"{base}/api/v4/projects/{pid}/repository/files/{enc}/raw",
                         headers=headers, verify=_gl_verify(), timeout=30,
                         params={"ref": ref})
        if r.status_code != 200:
            return None
        return r.text[: max_bytes] if r.text else None
    except Exception:  # noqa: BLE001
        return None


def gitlab_topics(repo: str, *, base_url: str, token: str | None) -> list[str]:
    import requests
    base = (base_url or "https://gitlab.com").rstrip("/")
    pid = urllib.parse.quote_plus(_gl_project_path(repo))
    headers = {"PRIVATE-TOKEN": token} if token else {}
    try:
        r = requests.get(f"{base}/api/v4/projects/{pid}", headers=headers,
                         verify=_gl_verify(), timeout=30)
        if r.status_code == 200:
            d = r.json() or {}
            return [str(t) for t in (d.get("topics") or d.get("tag_list") or []) if str(t).strip()]
    except Exception:  # noqa: BLE001
        pass
    return []


# ── Provider-agnostische Fassade ────────────────────────────────────────────

def repo_path_exists(repo: str, path: str, branch: str = "", *,
                     provider: str = "github", base_url: str = "",
                     token: str | None = None) -> tuple[bool, dict[str, Any] | None]:
    if (provider or "github").strip().lower() == "gitlab":
        return gitlab_path_exists(repo, path, branch, base_url=base_url, token=token)
    parsed = parse_github_repo(repo)
    if not parsed:
        return False, None
    owner, name = parsed
    return github_path_exists(owner, name, path, branch, token=token)


def repo_fetch_text(repo: str, path: str, branch: str = "", *,
                    provider: str = "github", base_url: str = "",
                    token: str | None = None, max_bytes: int = 200_000) -> str | None:
    if (provider or "github").strip().lower() == "gitlab":
        return gitlab_fetch_text(repo, path, branch, base_url=base_url, token=token, max_bytes=max_bytes)
    parsed = parse_github_repo(repo)
    if not parsed:
        return None
    owner, name = parsed
    return github_fetch_text(owner, name, path, branch, max_bytes=max_bytes, token=token)


def repo_topics(repo: str, *, provider: str = "github", base_url: str = "",
                token: str | None = None) -> list[str]:
    if (provider or "github").strip().lower() == "gitlab":
        return gitlab_topics(repo, base_url=base_url, token=token)
    parsed = parse_github_repo(repo)
    if not parsed:
        return []
    owner, name = parsed
    try:
        data = _gh_api_json(f"repos/{owner}/{name}/topics", token=token) or {}
        return [str(t) for t in (data.get("names") or []) if str(t).strip()]
    except Exception:  # noqa: BLE001
        return []
