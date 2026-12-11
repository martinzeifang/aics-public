"""Versions-/Tag-Historie aus dem verknüpften Repo abrufen (#1662).

Liest die Versionen (Git-Tags bzw. GitHub-Releases / GitLab-Tags) des pro Projekt
konfigurierten Repos, damit die Release-Version aus der tatsächlichen Historie
gewählt werden kann. Best effort; Fehler → leere Liste (kein harter Abbruch).

#2179: Der Abruf liegt an **einer** Stelle — ``vcs.repo_changes.list_versions``.
Diese Funktion ist nur noch die „Namen-Sicht" darauf (``list[str]`` für die
Release-Version-Auswahl); vorher lief hier ein zweiter, eigener REST-Transport,
der mit dem in ``repo_changes`` auseinanderlaufen konnte (Spiegel-Liste
#1731/#1735).
"""
from __future__ import annotations

from typing import Any

from shared.vcs_repo_config import vcs_token


def list_versions(provider: str, repo: str, vcs: dict[str, Any] | None,
                  *, limit: int = 50, timeout_s: int = 10) -> list[str]:
    """Liste von Versions-/Tag-Namen (neueste zuerst). Leer, wenn nicht abrufbar."""
    provider = (provider or "github").strip().lower()
    repo = (repo or "").strip()
    if not repo:
        return []
    base_url = str((vcs or {}).get("base_url") or "").strip()
    token = vcs_token(vcs)
    try:
        from vcs.repo_changes import list_versions as _list_versions
        refs = _list_versions(provider, repo, base_url=base_url, token=token, limit=limit)
    except Exception:  # noqa: BLE001 — best effort, wie bisher
        return []
    # repo_changes.list_versions liefert Dicts (as_dict) mit 'name'.
    return [str(r.get("name")) for r in refs if isinstance(r, dict) and r.get("name")]
