"""Zentrale GitLab-Konfiguration — Pendant zu :mod:`shared.github_config` (#2153).

Bis v8.7.7 gab es in den Einstellungen etwas für GitHub, aber **nichts** für
GitLab: Der GitLab-Zugang war nur pro Projekt (`vcs_publish`) hinterlegbar, und
``vcs/gitlab_issues`` las den Token ausschließlich aus einer Umgebungsvariablen.
GitHub dagegen zieht Token + Default-Repo aus der globalen Suite-Config
(``integrations.github``). Dieses Modul schließt die Lücke symmetrisch.

Reihenfolge (analog #416):
  1. ``ai_compliance_suite.config.json`` → ``integrations.gitlab`` (UI gewinnt)
  2. ENV ``GITLAB_TOKEN`` / ``GITLAB_URL`` (Bootstrap-Default für Docker)
  3. Leer → Aufrufer zeigt Fehler

Zusätzlich zu GitHub trägt GitLab zwei TLS-Felder, weil self-hosted GitLab oft
hinter einem eigenen Zertifikat läuft:
  - ``tls_verify`` (Default ``True``) — Zertifikatsprüfung,
  - ``ca_cert`` (PEM, optional) — interne CA, der vertraut werden soll.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass

DEFAULT_BASE_URL = "https://gitlab.com"


@dataclass(frozen=True)
class GitLabConfig:
    token: str
    base_url: str
    default_project: str
    tls_verify: bool
    ca_cert: str          # PEM-Text der internen CA (oder leer)
    source: str           # 'config' / 'env' / 'unset'


def get_gitlab_config() -> GitLabConfig:
    """Config gewinnt — ENV ist nur Fallback."""
    try:
        from ai_compliance_suite.config import load_config

        cfg = load_config()
        gl = (cfg.get("integrations") or {}).get("gitlab") or {}
        token = str(gl.get("token") or "").strip()
        base_url = str(gl.get("base_url") or "").strip() or DEFAULT_BASE_URL
        if token or gl.get("base_url") or gl.get("default_project"):
            if token:
                try:
                    from shared.crypto_at_rest import decrypt_field
                    token = decrypt_field(token).strip()
                except Exception:
                    pass
            return GitLabConfig(
                token=token,
                base_url=base_url,
                default_project=str(gl.get("default_project") or "").strip(),
                tls_verify=bool(gl.get("tls_verify", True)),
                ca_cert=str(gl.get("ca_cert") or ""),
                source="config",
            )
    except Exception:
        pass

    env_token = (os.environ.get("GITLAB_TOKEN") or "").strip()
    if env_token:
        return GitLabConfig(
            token=env_token,
            base_url=(os.environ.get("GITLAB_URL") or "").strip() or DEFAULT_BASE_URL,
            default_project=os.environ.get("GITLAB_DEFAULT_PROJECT", "").strip(),
            tls_verify=True,
            ca_cert="",
            source="env",
        )

    return GitLabConfig(token="", base_url=DEFAULT_BASE_URL, default_project="",
                        tls_verify=True, ca_cert="", source="unset")


def get_gitlab_token() -> str:
    return get_gitlab_config().token


_ca_file_cache: dict[str, str] = {}


def resolve_verify(cfg: GitLabConfig | None = None):
    """Den ``verify``-Wert für ``requests`` bestimmen.

    - ``tls_verify=False`` → ``False`` (Prüfung aus; nur mit Warnung nutzen).
    - ``ca_cert`` gesetzt → Pfad zu einer PEM-Datei mit dieser CA (der saubere
      Weg für private CAs).
    - sonst ``True`` (Standard-Trust-Store; für öffentliche CAs wie Let's Encrypt
      genau richtig).
    """
    cfg = cfg or get_gitlab_config()
    if not cfg.tls_verify:
        return False
    ca = (cfg.ca_cert or "").strip()
    if ca:
        # stabile Datei je CA-Inhalt, damit nicht bei jedem Aufruf neu geschrieben wird
        key = str(hash(ca))
        path = _ca_file_cache.get(key)
        if path and os.path.exists(path):
            return path
        fd, path = tempfile.mkstemp(prefix="aics_gitlab_ca_", suffix=".pem")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(ca if ca.endswith("\n") else ca + "\n")
        _ca_file_cache[key] = path
        return path
    return True


def gitlab_headers() -> dict[str, str]:
    """Standard-Header für die GitLab-REST-API. Wirft, wenn kein Token."""
    token = get_gitlab_token()
    if not token:
        raise RuntimeError(
            "Kein GitLab-Token konfiguriert. Bitte in den Einstellungen unter "
            "'GitLab' einen Access Token hinterlegen — oder ENV GITLAB_TOKEN setzen.")
    return {"PRIVATE-TOKEN": token, "User-Agent": "aics-compliance-suite"}
