"""Gemeinsame Helfer für die pro-Projekt-Repository-Konfiguration (#862).

Jedes Modul (CRA, NIS2, AI-Act, DSGVO, Risikobewertung) speichert sein
GitHub-/GitLab-Repository pro Projekt im Projekt-``meta`` unter ``vcs_publish``.
Das vermeidet eine globale Einstellung und hält Repo + (optionalen) Token
projektgebunden.

Sicherheit:
- Ein eingegebener Token wird at-rest verschlüsselt (``crypto_at_rest``) als
  ``token_enc`` abgelegt und NIE an die API ausgeliefert (nur ein ``has_token``-
  Flag). Fehlt ein Token, wird auf ``token_env`` (Umgebungsvariable) zurück-
  gegriffen — typischerweise ``GH_TOKEN`` / ``GITLAB_TOKEN``.

Diese Funktionen sind bewusst frei von Flask/DB-Abhängigkeiten, damit sie
modulübergreifend und in Tests einfach nutzbar sind. Sie spiegeln das in
``server/api/risikobewertung.py`` etablierte Muster wider.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from shared.crypto_at_rest import decrypt_field, encrypt_field

_log = logging.getLogger(__name__)

# Erlaubte (unverschlüsselte) Felder der vcs_publish-Struktur.
VCS_FIELDS = ('provider', 'repo', 'base_url', 'branch', 'token_env', 'path')


def token_enc_unlesbar(vcs: dict[str, Any] | None) -> bool:
    """True, wenn ein ``token_enc`` gespeichert ist, aber nicht entschlüsselt
    werden kann (At-Rest-Schlüssel geändert/fehlt, #2153).

    Das ist etwas **anderes** als „kein Token konfiguriert": Hier *gibt* es
    einen gespeicherten Token, er ist nur unlesbar. Der Sende-Pfad
    (``token_umgebung``) macht daraus einen sichtbaren Fehler, statt still auf
    einen fremden Env-Token zurückzufallen.
    """
    vcs = vcs or {}
    enc = vcs.get('token_enc')
    if not enc:
        return False
    try:
        decrypt_field(str(enc))
        return False
    except Exception:
        return True


def vcs_token(vcs: dict[str, Any] | None) -> str | None:
    """Token auflösen: erst entschlüsselter ``token_enc``, sonst ``token_env``→ENV.

    Rückgabe-Contract **unverändert**: ``None``, wenn nichts auflösbar ist. So
    degradieren die Repo-Kontext-Aufrufer (#1064/#1065) weiter still auf
    „anonym". Ein *unlesbarer* ``token_enc`` wird jetzt zusätzlich **protokolliert**
    (vorher lautlos) — die harte Konsequierung steht im Sende-Pfad
    (``token_umgebung`` → :class:`vcs.errors.TokenUnlesbar`, #2153).
    """
    vcs = vcs or {}
    enc = vcs.get('token_enc')
    if enc:
        try:
            return decrypt_field(str(enc))
        except Exception:
            _log.warning(
                "Gespeicherter VCS-Token (token_enc) ist nicht entschlüsselbar — "
                "At-Rest-Schlüssel geändert/fehlt? Token im Projekt neu eingeben. (#2153)")
            return None
    env_name = str(vcs.get('token_env') or '').strip()
    if env_name:
        return os.environ.get(env_name)
    return None


def repo_context_laden(vcs: dict[str, Any] | None, repo: str,
                       *, request_override: bool = False):
    """Repo-Kontext laden — Provider/Host aus der gespeicherten ``vcs_publish``-
    Konfig, NICHT aus dem Repo-String geraten (#2158).

    Der alte Weg (``fetch_repo_context(repo)`` → ``detect_provider`` rät) ließ ein
    bloßes ``gruppe/projekt`` gegen GitHub laufen und erkannte self-hosted GitLab
    ohne „gitlab" im Hostnamen nicht — daher ging der globale Verbindungstest
    (nutzt ``base_url``) grün, der per-Projekt-Test rot. Das ist hier an **einer**
    Stelle behoben; CRA/DSGVO/RB rufen sie, statt es je dreimal zu wiederholen
    (die Spiegel-Liste aus #1731/#1735).

    SSRF (#741/#2160/#2181): Der Host wird gegen den SSRF-Riegel **und** die
    admin-konfigurierte Egress-Allowlist geprüft — ein internes on-prem-GitLab ist
    erlaubt, sobald sein Host/CIDR unter „Erlaubte Ziele (Egress)" steht, alles
    andere (privat/reserviert/Metadaten) wird abgelehnt. Diese Prüfung gilt für
    getippte **und** gespeicherte ``base_url`` gleichermaßen; die lesenden/
    scannenden Endpunkte (repo-branches, ci-ingest, sbom-aus-gitlab-release,
    full_repo_scan #2181) ziehen denselben Riegel vor dem Abruf.

    Raises ValueError (schlechtes Repo-Format) oder
    ``shared.net_validation.SSRFError``.
    """
    from vcs.repo_reader import detect_provider, fetch_repo_context
    vcs = vcs or {}
    provider = str(vcs.get('provider') or '').strip().lower()
    base_url = str(vcs.get('base_url') or '').strip()
    if provider not in ('github', 'gitlab'):
        provider, _owner_repo, canon = detect_provider(repo)  # ValueError bei Müll
        if provider == 'gitlab' and not base_url:
            base_url = canon
    if provider == 'gitlab' and base_url:
        # #2160: Zielhost gegen SSRF-Riegel + admin-konfigurierte Egress-Allowlist
        # prüfen. Ein internes on-prem-GitLab wird erlaubt, sobald sein Host/CIDR
        # unter „Erlaubte Ziele (Egress)" steht — statt eines pauschalen Bypasses.
        # (``request_override`` wird nicht mehr unterschieden: die Allowlist gilt
        # für getippte und gespeicherte base_url gleichermaßen.)
        from shared.net_validation import validate_outbound_url
        validate_outbound_url(base_url)
    token = vcs_token(vcs)
    return fetch_repo_context(repo, token=token, provider=provider, base_url=base_url)


def public_vcs(vcs: dict[str, Any] | None) -> dict[str, Any]:
    """vcs_publish ohne Geheimnis: ``token_enc`` raus, ``has_token``-Flag rein."""
    if not isinstance(vcs, dict):
        return {}
    out = {k: v for k, v in vcs.items() if k != 'token_enc'}
    out['has_token'] = bool(vcs.get('token_enc'))
    return out


def sanitize_vcs(raw: Any, existing_vcs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Nur erlaubte vcs_publish-Felder übernehmen; eingehenden Klartext-Token
    verschlüsseln. Bei Partial-Update (kein neuer Token) wird ein bestehender
    ``token_enc`` bewahrt.
    """
    out: dict[str, Any] = {}
    if isinstance(raw, dict):
        for k in VCS_FIELDS:
            if raw.get(k) is not None:
                out[k] = str(raw[k]).strip()
        tok = str(raw.get('token') or '').strip()
        if tok:
            out['token_enc'] = encrypt_field(tok)
        elif existing_vcs and existing_vcs.get('token_enc'):
            out['token_enc'] = existing_vcs['token_enc']
    return out


def resolve_repo(vcs: dict[str, Any] | None, override: str | None = None) -> str:
    """Repo bestimmen: expliziter Override (z.B. aus dem Request) gewinnt,
    sonst das pro Projekt gespeicherte ``vcs_publish.repo``. Leerer String,
    wenn nichts konfiguriert ist."""
    ov = (override or '').strip()
    if ov:
        return ov
    return str((vcs or {}).get('repo') or '').strip()


def vcs_fuer_projekt(module_db: Any, projekt_name: str) -> dict[str, Any]:
    """Die ``vcs_publish``-Konfiguration eines Modulprojekts über seinen Namen.

    #1871: Der projektgebundene Token (#862) wirkte nur beim **Anlegen** von
    Issues — ``token_umgebung`` hatte im ganzen Baum genau einen Aufrufer.
    Jeder lesende Weg (Übernahme, Abgleich, Neubewertung mit Issue-Feedback)
    fiel auf ``GH_TOKEN`` aus dem Prozess-Umfeld zurück. Ein globaler Token ist
    genau **ein** Zugang; eine Installation mit Mandanten in verschiedenen
    GitHub-Organisationen kann ihn nicht setzen.

    Den Token an die acht lesenden Aufrufstellen durchzureichen wäre die
    Spiegel-Liste aus #1731/#1735 — bei der neunten fehlt er wieder. Darum löst
    die Abholung ihn selbst auf: Modul und Projektname liegen dort ohnehin vor.

    Die Zuordnung Modul → Projekt-Tabelle wird **nicht** ein zweites Mal
    geführt, sondern aus ``shared.firmen_link.MODULE_PROJECT_TABLES`` geholt —
    dieselbe Begründung, die dort schon steht.

    Fail-open wie ``projekt_firmen_id``: Ist nichts bestimmbar (Projekt
    unbekannt, Tabelle ohne ``meta_json``, Modul nicht in der Zuordnung),
    kommt ``{}`` zurück und der Aufrufer bleibt beim bisherigen Verhalten.
    """
    import json
    from pathlib import Path

    from shared import db as _sdb
    from shared.firmen_link import MODULE_PROJECT_TABLES

    table, _name_col = MODULE_PROJECT_TABLES.get(Path(module_db).name, (None, None))
    if not table or not str(projekt_name or '').strip():
        return {}
    try:
        con = _sdb.connect(module_db)
        try:
            row = con.execute(
                f"SELECT meta_json FROM {table} WHERE name=? LIMIT 1",  # nosec B608
                (str(projekt_name),)).fetchone()
        finally:
            con.close()
    except Exception:  # noqa: BLE001 — Tabelle ohne meta_json, Modul unbekannt
        return {}
    if not row or not row[0]:
        return {}
    try:
        meta = json.loads(row[0]) if isinstance(row[0], str) else (row[0] or {})
    except Exception:  # noqa: BLE001
        return {}
    vcs = (meta or {}).get('vcs_publish') if isinstance(meta, dict) else None
    return dict(vcs) if isinstance(vcs, dict) else {}
