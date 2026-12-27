"""CRA Pflicht-Doku Auto-Detection aus GitHub-Repo (#558).

Scannt ein GitHub-Repo und extrahiert Daten für die 5 Pflicht-Doku-Bereiche
direkt aus echten Artefakten (Releases, SECURITY.md, Security-Advisories,
Repo-Historie, Threat-Model-Dateien).

Pattern: Dry-Run gibt nur Funde zurück, Apply-Modus schreibt in die Pflicht-Doku-DB
(aber nur in leere Felder — bestehende Daten bleiben unangetastet).
"""
from __future__ import annotations

import base64
import json
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from cra import sbom_quellen
from cra.repo_alignment import (
    _gh_api_json,
    _github_path_exists,
    reset_permission_counter,
    get_permission_denied_count,
)
from cra.db import (
    list_sbom, save_sbom,
    load_psirt, save_psirt,
    list_vuln, save_vuln,
    load_support_period, save_support_period,
    load_threatmodel, save_threatmodel,
)

log = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────
# C1: SBOM-Erkennung aus Releases + Workflows
# ─────────────────────────────────────────────────────────────────────────

SBOM_ASSET_PATTERNS = [
    r'\.spdx\.json$',
    r'\.spdx$',
    r'.*cyclonedx.*\.json$',
    r'.*sbom.*\.json$',
    r'.*sbom.*\.xml$',
]

SBOM_WORKFLOW_PATTERNS = [
    '.github/workflows/sbom.yml',
    '.github/workflows/sbom.yaml',
    '.github/workflows/cra-sbom.yml',
    '.github/workflows/cyclonedx.yml',
    '.github/workflows/spdx.yml',
]


def neuester_release(releases: list[dict[str, Any]]) -> dict[str, Any]:
    """Der zuletzt **veröffentlichte** Release — nicht der erste der Antwort.

    #1798: Die GitHub-API listet **Entwürfe zuerst**, unabhängig vom Datum. Im
    Repository dieser Suite steht ein Draft von Juni 2026 an erster Stelle; der
    Autodetect trug damit `v6.25.0` als Release-Version in die SBOM-Zeile ein,
    obwohl v8.0.7 aktuell ist. In einer Nachweisakte steht dann eine SBOM zu
    einer Version, die nie erschienen ist — und für die echte Version findet
    der Prüfpunkt „SBOM zur Release-Version" nichts.

    Entwürfe fallen heraus (sie sind nicht in Verkehr), Vorabversionen sind
    nachrangig: Sie sind veröffentlicht, aber ein Release-Nachweis bezieht sich
    im Regelfall auf die reguläre Fassung.
    """
    kandidaten = [r for r in (releases or []) if r.get('tag_name') and not r.get('draft')]
    if not kandidaten:
        return {}
    kandidaten.sort(
        key=lambda r: (not r.get('prerelease', False),
                       str(r.get('published_at') or r.get('created_at') or '')),
        reverse=True)
    return kandidaten[0]


def detect_sboms(owner: str, repo: str, *, provider: str = "github",
                 base_url: str = "", token: str | None = None,
                 project: str = "") -> list[dict[str, Any]]:
    """Liefert Liste aufgefundener SBOM-Hinweise (Releases + Workflows).

    #2180: GitLab delegiert an ``sbom_quellen.lade_gitlab_release_sboms`` (liest
    die SBOM-Assets der GitLab-Releases samt Komponenten). Der GitHub-Weg unten
    bleibt unverändert."""
    if (provider or "github").lower() == "gitlab":
        try:
            return sbom_quellen.lade_gitlab_release_sboms(
                base_url, project or f"{owner}/{repo}", token)
        except Exception as e:  # noqa: BLE001
            log.debug("GitLab-SBOM-Autodetect fehlgeschlagen: %s", e)
            return []

    findings: list[dict[str, Any]] = []

    # Variante A: Releases mit SBOM-Assets
    try:
        releases = _gh_api_json(f"repos/{owner}/{repo}/releases?per_page=20") or []
    except Exception as e:
        log.debug("releases fetch failed: %s", e)
        releases = []

    for rel in releases:
        tag = rel.get('tag_name', '')
        published = (rel.get('published_at') or rel.get('created_at') or '')[:10]
        for asset in rel.get('assets', []) or []:
            name = asset.get('name', '')
            for pat in SBOM_ASSET_PATTERNS:
                if re.search(pat, name, re.IGNORECASE):
                    fmt = 'cyclonedx' if 'cyclonedx' in name.lower() else 'spdx'
                    fund = {
                        'release_version': tag,
                        'sbom_format': fmt,
                        'sbom_datum': published,
                        'quelle': f"auto:github:release:{tag}",
                        # #1771: mehrere Assets je Release sind der Normalfall
                        'artefakt': re.sub(
                            r'[-_.]?(sbom|cyclonedx|spdx|cdx)[-_.]?|\.json$|\.xml$',
                            '', name, flags=re.IGNORECASE).strip('-_. '),
                        'blob_path': asset.get('browser_download_url', ''),
                        'komponenten_count': 0,
                        'lizenzen': [],
                        'notizen': f"Auto-erkannt aus Release-Asset '{name}'",
                    }
                    # #1769: Die Datei auch **lesen**, nicht nur finden. Sonst
                    # bleiben Format, Anzahl, Lizenzen und die Komponentenliste
                    # Handarbeit — und der Prüfpunkt „Fremdkomponenten
                    # bewertet" (#1761) hat keine Grundlage.
                    #
                    # Geholt wird über die **Asset-ID** an api.github.com, nicht
                    # über `browser_download_url`: Der Pfad ist unserer, nur die
                    # Nummer kommt aus der Antwort des konfigurierten Repos.
                    # Der Ausschluss aus #1761 (kein Abruf einer eingetippten
                    # URL) bleibt damit unangetastet.
                    inhalt = sbom_quellen.lade_release_asset(owner, repo, asset.get('id'))
                    if inhalt:
                        gelesen = sbom_quellen.auswerten(inhalt)
                        if gelesen:
                            fund.update(gelesen)
                            fund['notizen'] = (
                                f"Auto-erkannt und gelesen aus Release-Asset '{name}' "
                                f"({gelesen['komponenten_count']} Komponenten).")
                    findings.append(fund)
                    break

    # Variante A2: SBOM-Attestation am Image (#1798). Kommt vor den
    # Hinweis-Varianten, weil sie echte Daten liefert — Format, Komponenten,
    # Lizenzen —, und nach den Release-Assets, weil eine ausdrücklich
    # beigelegte Datei die gezieltere Aussage des Herstellers ist.
    #
    # Für ein Container-Produkt ist das die einzige Stelle, an der die SBOM
    # liegt. Ohne diesen Weg meldete der Autodetect „keine SBOM gefunden",
    # während sie signiert am Image hing — auch bei dieser Suite selbst.
    if not findings:
        neuester = neuester_release(releases)
        tag = neuester.get('tag_name', '')
        if tag:
            try:
                findings.extend(sbom_quellen.finde_attestationen(
                    owner, repo, tag, lade_datei=_fetch_file_content,
                    datum=(neuester.get('published_at')
                           or neuester.get('created_at') or '')[:10]))
            except Exception as e:  # noqa: BLE001
                log.debug("Attestation-Suche fehlgeschlagen: %s", e)

    # Variante B: CI-erzeugte SBOM-Artefakte (#1399) — direkt auf das ECHTE SBOM
    # verweisen (Run, der es erzeugt hat) statt auf die Workflow-YAML; Version/Datum
    # aus dem Artefakt bzw. dem letzten Release statt 'workflow-detected'.
    if not findings:
        latest_tag = neuester_release(releases).get('tag_name', '')
        try:
            arts = (_gh_api_json(
                f"repos/{owner}/{repo}/actions/artifacts?per_page=100") or {}).get('artifacts', [])
        except Exception as e:
            log.debug("artifacts fetch failed: %s", e)
            arts = []
        for art in arts:
            if art.get('expired'):
                continue
            name = art.get('name', '')
            if not any(re.search(p, name, re.IGNORECASE) for p in (r'sbom', r'cyclonedx', r'spdx')):
                continue
            run = art.get('workflow_run') or {}
            run_id = run.get('id') or ''
            created = (art.get('created_at') or '')[:10] or datetime.utcnow().strftime('%Y-%m-%d')
            findings.append({
                'release_version': latest_tag or (str(run.get('head_sha', ''))[:7]),
                'sbom_format': 'cyclonedx' if 'cyclonedx' in name.lower() else 'spdx',
                'sbom_datum': created,
                'quelle': f"auto:github:artifact:{name}",
                'blob_path': (f"https://github.com/{owner}/{repo}/actions/runs/{run_id}"
                              if run_id else art.get('archive_download_url', '')),
                'komponenten_count': 0,
                'lizenzen': [],
                'notizen': f"Auto-erkannt aus CI-Artefakt '{name}' (enthält die erzeugte SBOM).",
            })
            break

    # Variante C (Fallback): nur SBOM-Workflow vorhanden, kein konkretes Artefakt.
    if not findings:
        for wf in SBOM_WORKFLOW_PATTERNS:
            ok, _ev = _github_path_exists(owner, repo, wf)
            if ok:
                latest_tag = neuester_release(releases).get('tag_name', '')
                findings.append({
                    'release_version': latest_tag,  # #1399: kein Fake 'workflow-detected'
                    'sbom_format': 'spdx',
                    'sbom_datum': '',
                    'quelle': f"auto:github:workflow:{wf}",
                    'blob_path': f"https://github.com/{owner}/{repo}/blob/HEAD/{wf}",
                    'komponenten_count': 0,
                    'lizenzen': [],
                    'notizen': (f"Nur SBOM-Workflow erkannt ({wf}); kein konkretes SBOM-Artefakt "
                                "gefunden. Bitte SBOM-Artefakt/Release-Asset verknüpfen."),
                })
                break

    return findings


# ─────────────────────────────────────────────────────────────────────────
# C2: PSIRT-Erkennung aus SECURITY.md
# ─────────────────────────────────────────────────────────────────────────

EMAIL_RE = re.compile(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}')
SLA_RE = re.compile(r'(\d+)\s*(stunden?|hours?|tage?|days?|h\b|d\b)', re.IGNORECASE)


def _fetch_file_content(owner: str, repo: str, path: str) -> str | None:
    try:
        data = _gh_api_json(f"repos/{owner}/{repo}/contents/{path}")
        if isinstance(data, dict) and data.get('content'):
            return base64.b64decode(data['content']).decode('utf-8', errors='replace')
    except Exception as e:
        log.debug("file fetch %s failed: %s", path, e)
    return None


def _repo_fetcher(provider: str, owner: str, repo: str, base_url: str,
                  token: str | None, project: str):
    """(fetch, exists, url) für den gewählten Provider — damit die Extraktions-
    Logik der Detektoren **eine** bleibt (#2180). Der GitHub-Zweig ruft exakt die
    bisherigen Helfer, der GitLab-Zweig die Fassade aus ``ai_act.repo_alignment``."""
    pr = (provider or "github").lower()
    proj = project or f"{owner}/{repo}"
    if pr == "gitlab":
        from ai_act.repo_alignment import gitlab_fetch_text, gitlab_path_exists
        base = (base_url or "https://gitlab.com").rstrip("/")

        def fetch(path):
            return gitlab_fetch_text(proj, path, base_url=base_url, token=token)

        def exists(path):
            return gitlab_path_exists(proj, path, base_url=base_url, token=token)

        def url(path):
            return f"{base}/{proj}/-/blob/HEAD/{path}"
    else:
        def fetch(path):
            return _fetch_file_content(owner, repo, path)

        def exists(path):
            return _github_path_exists(owner, repo, path)

        def url(path):
            return f"https://github.com/{owner}/{repo}/blob/HEAD/{path}"
    return fetch, exists, url


def detect_psirt(owner: str, repo: str, *, provider: str = "github",
                 base_url: str = "", token: str | None = None,
                 project: str = "") -> dict[str, Any]:
    """Extrahiert PSIRT-Konfiguration aus SECURITY.md / security.txt."""
    found: dict[str, Any] = {}
    fetch, exists, url = _repo_fetcher(provider, owner, repo, base_url, token, project)

    # SECURITY.md hat Vorrang
    for path in ('SECURITY.md', '.github/SECURITY.md', 'docs/SECURITY.md', '.well-known/security.txt'):
        content = fetch(path)
        if not content:
            continue

        # Intake-Kanal: erste E-Mail-Adresse
        if not found.get('intake_kanal'):
            emails = EMAIL_RE.findall(content)
            # bevorzuge security@/psirt@ Adressen
            preferred = [e for e in emails if any(k in e.lower() for k in ('security', 'psirt', 'cert', 'soc'))]
            if preferred:
                found['intake_kanal'] = preferred[0]
            elif emails:
                found['intake_kanal'] = emails[0]
            # #1796: dieselbe Adresse auch als Kontakt führen. Sie ist die
            # Meldestelle nach Anhang I Teil II Nr. 6 — sie nur in den
            # Intake-Kanal zu schreiben hieß, dass die Akte den Kontakt nicht
            # ausweist, obwohl er bekannt ist.
            if found.get('intake_kanal') and not found.get('psirt_contacts'):
                found['psirt_contacts'] = [found['intake_kanal']]

        # URLs
        if 'SECURITY.md' in path or path == 'docs/SECURITY.md':
            found['security_md_url'] = url(path)

        # SLA-Heuristik aus Text
        if not found.get('triage_sla'):
            # Suche "triage" + Nummer
            m = re.search(r'triage[^\n]{0,80}?(\d+\s*(?:stunden?|hours?|tage?|days?|h\b|d\b))', content, re.IGNORECASE | re.DOTALL)
            if m:
                found['triage_sla'] = m.group(1).strip()

        if not found.get('fix_sla_critical'):
            m = re.search(r'(critical|kritisch)[^\n]{0,80}?(\d+\s*(?:stunden?|hours?|tage?|days?|h\b|d\b))', content, re.IGNORECASE | re.DOTALL)
            if m:
                found['fix_sla_critical'] = m.group(2).strip()

        # Hinweis: gefunden via
        found.setdefault('notizen', f"Auto-erkannt aus {path}")
        break

    # Disclosure-Policy-URL aus .well-known
    ok_sectxt, _ = exists('.well-known/security.txt')
    if ok_sectxt and not found.get('disclosure_policy_url'):
        found['disclosure_policy_url'] = url('.well-known/security.txt')

    return found


# ─────────────────────────────────────────────────────────────────────────
# C3: Vuln-Tracker aus GitHub Security Advisories
# ─────────────────────────────────────────────────────────────────────────

SEVERITY_MAP = {
    'critical': 'critical',
    'high': 'high',
    'medium': 'medium',
    'moderate': 'medium',
    'low': 'low',
}


def detect_vulns(owner: str, repo: str, limit: int = 20, *, provider: str = "github",
                 base_url: str = "", token: str | None = None,
                 project: str = "") -> list[dict[str, Any]]:
    """Lädt öffentliche Security-Advisories des Repos.

    #2180: GitLab delegiert an ``detect_vulns_gitlab`` (Vulnerability-Findings).
    Der Token liegt zu diesem Zeitpunkt in der Umgebung (``_vcs_token_env`` im
    Endpunkt); fehlt er, bleibt die Liste leer statt zu brechen."""
    if (provider or "github").lower() == "gitlab":
        import os
        import urllib.parse
        pid = urllib.parse.quote_plus(project or f"{owner}/{repo}")
        alt = os.environ.get("GITLAB_TOKEN")
        if token:
            os.environ["GITLAB_TOKEN"] = token
        try:
            return detect_vulns_gitlab(base_url, pid, "GITLAB_TOKEN", limit=limit)
        finally:
            if token:
                if alt is None:
                    os.environ.pop("GITLAB_TOKEN", None)
                else:
                    os.environ["GITLAB_TOKEN"] = alt

    findings: list[dict[str, Any]] = []
    try:
        advs = _gh_api_json(f"repos/{owner}/{repo}/security-advisories?per_page={limit}") or []
    except Exception as e:
        log.debug("advisories fetch failed: %s", e)
        return findings

    for adv in advs[:limit]:
        cve = adv.get('cve_id') or adv.get('ghsa_id') or ''
        if not cve:
            continue
        sev = SEVERITY_MAP.get((adv.get('severity') or '').lower(), 'unknown')
        cvss = (adv.get('cvss') or {}).get('score') or 0
        state = (adv.get('state') or '').lower()
        status = 'fixed' if state == 'published' and adv.get('closed_at') else ('disclosed' if state == 'published' else 'triaging')

        # Affected components
        components = []
        for v in adv.get('vulnerabilities') or []:
            pkg = (v.get('package') or {}).get('name', '')
            if pkg:
                components.append(pkg)

        findings.append({
            'cve_id': cve,
            'titel': adv.get('summary', '')[:200],
            'schwere': sev,
            'cvss_score': float(cvss) if cvss else 0.0,
            'affected_component': ', '.join(components[:3]),
            'advisory_url': adv.get('html_url', ''),
            'status': status,
            'source': 'github_advisory',
            'fixed_at': (adv.get('closed_at') or '')[:10] or None,
            'disclosed_at': (adv.get('published_at') or '')[:10] or None,
        })
    return findings


# Dependabot-Alert-State → cra_vuln.status
_DEPENDABOT_STATUS_MAP = {
    'open': 'open',
    'fixed': 'fixed',
    'dismissed': 'wontfix',
    'auto_dismissed': 'wontfix',
}


def detect_dependabot_vulns(owner: str, repo: str, limit: int = 100) -> list[dict[str, Any]]:
    """Lädt Dependabot-Alerts (CVEs in Drittabhängigkeiten, CRA Anhang I Teil II, #937).

    Benötigt ein Token mit ``security_events: read`` (bzw. ``repo`` für private Repos).
    Mapping: GHSA/CVE → cve_id, Severity → schwere, package@manifest → affected_component,
    CVSS-Score → cvss_score.
    """
    findings: list[dict[str, Any]] = []
    try:
        alerts = _gh_api_json(
            f"repos/{owner}/{repo}/dependabot/alerts?state=open,auto_dismissed&per_page={min(limit, 100)}"
        ) or []
    except Exception as e:
        log.debug("dependabot alerts fetch failed: %s", e)
        return findings

    for al in alerts[:limit]:
        adv = al.get('security_advisory') or {}
        cve = adv.get('cve_id') or adv.get('ghsa_id') or ''
        if not cve:
            continue
        sev = SEVERITY_MAP.get((adv.get('severity') or '').lower(), 'unknown')
        cvss = (adv.get('cvss') or {}).get('score') or 0
        dep = al.get('dependency') or {}
        pkg = (dep.get('package') or {}).get('name', '')
        manifest = dep.get('manifest_path', '')
        component = f"{pkg}@{manifest}" if pkg and manifest else (pkg or manifest)
        state = (al.get('state') or '').lower()
        status = _DEPENDABOT_STATUS_MAP.get(state, 'triaging')
        fixed_in = ((al.get('security_vulnerability') or {}).get('first_patched_version') or {}).get('identifier', '')
        findings.append({
            'cve_id': cve,
            'titel': (adv.get('summary') or '')[:200],
            'schwere': sev,
            'cvss_score': float(cvss) if cvss else 0.0,
            'affected_component': component,
            'fixed_in_version': fixed_in,
            'advisory_url': al.get('html_url') or adv.get('html_url', ''),
            'status': status,
            'source': 'github_dependabot',
            'fixed_at': (al.get('fixed_at') or '')[:10] or None,
        })
    return findings


def _gl_api_json(base_url: str, path: str, token_env: str = 'GITLAB_TOKEN') -> Any:
    """Minimaler GitLab-REST-Aufruf (#937). Token aus ENV ``token_env``."""
    import os
    import requests
    token = os.environ.get(token_env, '').strip()
    headers = {'Accept': 'application/json'}
    if token:
        headers['PRIVATE-TOKEN'] = token
    url = f"{base_url.rstrip('/')}/api/v4/{path.lstrip('/')}"
    r = requests.get(url, headers=headers, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"GitLab API {r.status_code}: {r.text[:200]}")
    return r.json()


# GitLab-Severity → cra_vuln.schwere
_GITLAB_SEVERITY_MAP = {
    'critical': 'critical', 'high': 'high', 'medium': 'medium',
    'low': 'low', 'info': 'low', 'unknown': 'unknown',
}


def detect_vulns_gitlab(
    base_url: str, project_id: str, token_env: str = 'GITLAB_TOKEN', limit: int = 100
) -> list[dict[str, Any]]:
    """Lädt GitLab Vulnerability-Findings eines Projekts (#937).

    Endpoint: ``GET /api/v4/projects/:id/vulnerabilities`` (state detected|confirmed).
    """
    findings: list[dict[str, Any]] = []
    try:
        vulns = _gl_api_json(
            base_url,
            f"projects/{project_id}/vulnerabilities?per_page={min(limit, 100)}",
            token_env,
        ) or []
    except Exception as e:
        log.debug("gitlab vulnerabilities fetch failed: %s", e)
        return findings

    for v in vulns[:limit]:
        state = (v.get('state') or '').lower()
        if state not in ('detected', 'confirmed'):
            continue
        ident = ''
        for i in v.get('identifiers') or []:
            if (i.get('external_type') or '').lower() == 'cve':
                ident = i.get('name') or i.get('external_id') or ''
                break
        cve = ident or f"GL-{v.get('id')}"
        sev = _GITLAB_SEVERITY_MAP.get((v.get('severity') or '').lower(), 'unknown')
        loc = v.get('location') if isinstance(v.get('location'), dict) else {}
        findings.append({
            'cve_id': cve,
            'titel': (v.get('title') or v.get('name') or '')[:200],
            'schwere': sev,
            'affected_component': loc.get('file', ''),
            'advisory_url': v.get('web_url', ''),
            'status': 'triaging' if state == 'confirmed' else 'open',
            'source': 'gitlab',
        })
    return findings


# ─────────────────────────────────────────────────────────────────────────
# C4: Support-Period aus Repo-Historie
# ─────────────────────────────────────────────────────────────────────────

def detect_support_period(owner: str, repo: str, *, provider: str = "github",
                          base_url: str = "", token: str | None = None,
                          project: str = "") -> dict[str, Any]:
    """Bestimmt Markteintritts-Datum aus erstem Release / ältestem Commit."""
    markteintritt = None
    pr = (provider or "github").lower()

    if pr == "gitlab":
        import urllib.parse
        import requests
        try:
            from shared.gitlab_config import resolve_verify
            verify = resolve_verify()
        except Exception:  # noqa: BLE001
            verify = True
        base = (base_url or "https://gitlab.com").rstrip("/")
        pid = urllib.parse.quote_plus(project or f"{owner}/{repo}")
        hdr = {"PRIVATE-TOKEN": token} if token else {}
        try:
            r = requests.get(f"{base}/api/v4/projects/{pid}/releases", headers=hdr,
                             verify=verify, timeout=30, params={"per_page": 100})
            rels = r.json() if r.status_code == 200 else []
            dates = [x.get("released_at") or x.get("created_at") for x in rels
                     if x.get("released_at") or x.get("created_at")]
            if dates:
                markteintritt = min(dates)[:10]
        except Exception:  # noqa: BLE001
            pass
        if not markteintritt:
            try:
                r = requests.get(f"{base}/api/v4/projects/{pid}", headers=hdr,
                                 verify=verify, timeout=30)
                if r.status_code == 200:
                    markteintritt = (r.json().get("created_at") or "")[:10] or None
            except Exception:  # noqa: BLE001
                pass
        update_kanal = "GitLab Releases"
    else:
        # Variante A: ältester Release-Tag
        try:
            releases = _gh_api_json(f"repos/{owner}/{repo}/releases?per_page=100") or []
            if releases:
                dates = [r.get('published_at') or r.get('created_at') for r in releases if r.get('published_at') or r.get('created_at')]
                if dates:
                    markteintritt = min(dates)[:10]
        except Exception:
            pass

        # Variante B: Repo-Erstellungs-Datum als Fallback
        if not markteintritt:
            try:
                repo_data = _gh_api_json(f"repos/{owner}/{repo}")
                markteintritt = (repo_data.get('created_at') or '')[:10] or None
            except Exception:
                pass
        update_kanal = "GitHub Releases"

    if not markteintritt:
        return {}

    support_jahre = 5  # CRA-Default
    try:
        mt = datetime.fromisoformat(markteintritt)
        eol = (mt + timedelta(days=support_jahre * 365)).date().isoformat()
    except Exception:
        eol = None

    return {
        'markteintritt_datum': markteintritt,
        'support_jahre': support_jahre,
        'eol_datum': eol,
        'rationale': f"Auto-erkannt: ältester Release/Repo-Erstellung am {markteintritt}, CRA-Default 5 Jahre",
        'update_kanal': update_kanal,
    }


# ─────────────────────────────────────────────────────────────────────────
# C5: Threat-Model aus Repo-Dateien
# ─────────────────────────────────────────────────────────────────────────

THREATMODEL_PATHS = [
    'THREATMODEL.md',
    'threatmodel.md',
    'docs/threat-model.md',
    'docs/threatmodel.md',
    'docs/security/threat-model.md',
    'docs/security/threatmodel.md',
    '.security/threat-model.md',
]

FRAMEWORK_KEYWORDS = {
    'STRIDE': ['stride', 'spoofing', 'tampering', 'repudiation', 'information disclosure', 'denial of service', 'elevation of privilege'],
    'PASTA': ['pasta', 'process for attack simulation'],
    'LINDDUN': ['linddun', 'linkability', 'identifiability'],
}


def detect_threatmodel(owner: str, repo: str, *, provider: str = "github",
                       base_url: str = "", token: str | None = None,
                       project: str = "") -> dict[str, Any]:
    """Findet Threat-Model-Doku + erkennt verwendetes Framework."""
    fetch, _exists, url = _repo_fetcher(provider, owner, repo, base_url, token, project)
    for path in THREATMODEL_PATHS:
        content = fetch(path)
        if not content:
            continue
        lower = content.lower()
        # Framework erkennen
        framework = 'STRIDE'  # Default
        scores = {fw: sum(1 for kw in kws if kw in lower) for fw, kws in FRAMEWORK_KEYWORDS.items()}
        if scores:
            framework = max(scores.items(), key=lambda x: x[1])[0]

        # Erste Überschrift als Scope
        scope_match = re.search(r'^#\s*(.+)$', content, re.MULTILINE)
        scope = scope_match.group(1).strip() if scope_match else 'Threat-Model (auto-detected)'

        # #2092: `assets`/`threats`/`mitigations` werden NICHT mehr genannt.
        # Sie standen hier als leere Listen und leerten damit ein handgepflegtes
        # Modell — der Autodetect liest aus einer Markdown-Datei und hat zu
        # diesen drei Registern nichts beizutragen. `framework_source` fehlt
        # bewusst weiterhin, damit ein `risk_link` (#938) nicht auf `manual`
        # zurückfällt; `save_threatmodel` behält beides als Teil-Update.
        return {
            'framework': framework,
            'scope': scope,
            'diagram_url': url(path),
            'notizen': f"Auto-erkannt aus {path}",
        }
    return {}


# ─────────────────────────────────────────────────────────────────────────
# Orchestrator
# ─────────────────────────────────────────────────────────────────────────

def _check_repo_access(owner: str, repo: str, *, provider: str = "github",
                       base_url: str = "", token: str | None = None,
                       project: str = "") -> dict[str, Any]:
    """Prüft ob das Repo überhaupt erreichbar ist und gibt Diagnose zurück."""
    if (provider or "github").lower() == "gitlab":
        import urllib.parse
        import requests
        try:
            from shared.gitlab_config import resolve_verify
            verify = resolve_verify()
        except Exception:  # noqa: BLE001
            verify = True
        base = (base_url or "https://gitlab.com").rstrip("/")
        pid = urllib.parse.quote_plus(project or f"{owner}/{repo}")
        hdr = {"PRIVATE-TOKEN": token} if token else {}
        try:
            r = requests.get(f"{base}/api/v4/projects/{pid}", headers=hdr,
                             verify=verify, timeout=30)
            if r.status_code == 200:
                vis = (r.json() or {}).get("visibility", "")
                return {'accessible': True, 'private': vis != 'public',
                        'auth_used': 'token' if token else 'unauthenticated',
                        'rate_limit_hint': 'GitLab'}
            msg = f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001
            msg = str(e)
        hints = ["GitLab-Projekt nicht erreichbar/privat ohne Token.",
                 "Token mit 'api'/'read_api'-Scope in der Repo-Konfiguration hinterlegen."]
        return {'accessible': False, 'error': msg, 'hints': hints}

    from shared.github_config import get_github_token
    try:
        data = _gh_api_json(f"repos/{owner}/{repo}")
        return {
            'accessible': True,
            'private': data.get('private', False),
            'auth_used': 'token' if get_github_token() else 'unauthenticated',
            'rate_limit_hint': '5000/h' if get_github_token() else '60/h',
        }
    except Exception as e:
        msg = str(e)
        hints: list[str] = []
        if '404' in msg:
            hints.append("Repo nicht gefunden ODER privat ohne Token-Zugriff.")
        if 'rate limit' in msg.lower():
            hints.append("Rate-Limit erreicht — GH_TOKEN setzen.")
        if not get_github_token():
            hints.append("Kein GH_TOKEN konfiguriert. Admin → Einstellungen → GitHub.")
        return {'accessible': False, 'error': msg, 'hints': hints}


def autodetect_all(owner: str, repo: str, *, provider: str = "github",
                   base_url: str = "", token: str | None = None,
                   project: str = "") -> dict[str, Any]:
    """Führt alle 5 Detektoren aus und liefert konsolidierten Bericht inkl. Diagnose.

    #2180: provider-agnostisch (GitHub **und** GitLab). Für GitHub ist der Aufruf
    ``autodetect_all(owner, name)`` unverändert; für GitLab wird ``provider``,
    ``base_url``, ``token`` und der volle Projektpfad ``project`` übergeben."""
    pa = dict(provider=provider, base_url=base_url, token=token, project=project)
    access = _check_repo_access(owner, repo, **pa)
    if not access.get('accessible'):
        return {
            'sbom': [], 'psirt': {}, 'vuln': [], 'support_period': {}, 'threatmodel': {},
            'warnings': [f"Repo nicht erreichbar: {access.get('error')}"] + access.get('hints', []),
            'access': access,
        }

    warnings: list[str] = []
    if access.get('private') and access.get('auth_used') == 'unauthenticated':
        warnings.append("Privates Repo aber unauthentifiziert — wahrscheinlich liefert die API überall 404.")

    # #563: Counter resetten BEVOR Detektoren laufen
    reset_permission_counter()

    result = {
        'sbom': detect_sboms(owner, repo, **pa),
        'psirt': detect_psirt(owner, repo, **pa),
        'vuln': detect_vulns(owner, repo, **pa),
        'support_period': detect_support_period(owner, repo, **pa),
        'threatmodel': detect_threatmodel(owner, repo, **pa),
        'access': access,
        'warnings': warnings,
    }

    # #563: Wenn Permission-Denied beim Contents-Endpoint → klare Anleitung
    perm_denied, last_path = get_permission_denied_count()
    if perm_denied > 0:
        result['warnings'].append(
            f"⚠️ Token hat KEINE 'Contents:Read'-Permission ({perm_denied} 403-Antworten). "
            f"Letzter Pfad: {last_path}. "
            "Fix: GitHub → Settings → Developer settings → Personal access tokens → "
            "Token editieren → Repository permissions → Contents: Read-only aktivieren."
        )
        result['permission_denied_count'] = perm_denied

    # Falls trotz Erreichbarkeit nichts gefunden wurde → Hinweis
    total = (len(result['sbom']) + len(result['psirt']) + len(result['vuln'])
             + (1 if result['support_period'] else 0) + (1 if result['threatmodel'] else 0))
    if total == 0 and perm_denied == 0:
        result['warnings'].append(
            "Repo erreichbar, aber keine Pflicht-Doku-Artefakte erkannt. "
            "Erwartet werden z.B. SECURITY.md, Releases, .github/workflows/sbom.yml, docs/threat-model.md."
        )
    return result


def apply_findings(db_path: Path, projekt_name: str, findings: dict[str, Any]) -> dict[str, int]:
    """Schreibt Funde in die Pflicht-Doku-DB.

    Regel: bestehende 1:1-Einträge (PSIRT/SP/TM) werden nur ergänzt wo Felder leer sind.
    Listen-Einträge (SBOM/Vuln) werden hinzugefügt, sofern noch nicht vorhanden.
    """
    counts = {'sbom': 0, 'psirt': 0, 'vuln': 0, 'support_period': 0, 'threatmodel': 0}

    # SBOM: Add-if-not-exists per (release_version, sbom_format, artefakt).
    #
    # #1798: Der Schlüssel war `(version, format)` — der Stand **vor** #1771.
    # Seit dort mehrere SBOMs je Release erlaubt sind (Eindeutigkeit
    # `(projekt, version, format, artefakt)`), verwarf dieser Vergleich jedes
    # weitere Artefakt derselben Version als „schon vorhanden": Von Anwendung
    # und Webserver kam genau einer in die Akte, ohne Meldung. Aufgefallen
    # erst, als die Attestation-Suche erstmals zwei Funde je Version lieferte.
    existing_sboms = {(s['release_version'], s['sbom_format'], s.get('artefakt') or '')
                      for s in list_sbom(db_path, projekt_name)}
    for s in findings.get('sbom') or []:
        key = (s.get('release_version'), s.get('sbom_format'), s.get('artefakt') or '')
        if key not in existing_sboms:
            try:
                sbom_id = save_sbom(db_path, projekt_name, s)
                counts['sbom'] += 1
                # Zwei gleiche Funde in einem Lauf sonst zweimal gezählt.
                existing_sboms.add(key)
                # #1769: Wurde die Datei gelesen, kommt die Komponentenliste
                # gleich mit — sonst stünde die Zahl in der Zeile, und die
                # Liste, auf die sich Art. 13 Abs. 5 stützt, wäre leer.
                komponenten = s.get('komponenten') or []
                if komponenten and sbom_id:
                    from cra.sbom_komponenten import replace_komponenten
                    try:
                        replace_komponenten(db_path, projekt_name, int(sbom_id), komponenten)
                    except Exception as e:  # noqa: BLE001
                        log.warning("Komponentenliste nicht gespeichert: %s", e)
            except Exception as e:
                log.warning("save_sbom failed: %s", e)

    # PSIRT: merge in leere Felder
    psirt = findings.get('psirt') or {}
    if psirt:
        current = load_psirt(db_path, projekt_name) or {}
        merged = dict(current)
        changed = False
        for k, v in psirt.items():
            if v and not current.get(k):
                merged[k] = v
                changed = True
        if changed:
            save_psirt(db_path, projekt_name, merged)
            counts['psirt'] = 1

    # Vuln: Add-if-not-exists per cve_id
    existing_cves = {v['cve_id'] for v in list_vuln(db_path, projekt_name)}
    for v in findings.get('vuln') or []:
        if v.get('cve_id') and v['cve_id'] not in existing_cves:
            try:
                save_vuln(db_path, projekt_name, v)
                counts['vuln'] += 1
            except Exception as e:
                log.warning("save_vuln failed: %s", e)

    # Support-Period: nur setzen wenn leer
    sp = findings.get('support_period') or {}
    if sp:
        current = load_support_period(db_path, projekt_name) or {}
        if not current.get('markteintritt_datum'):
            try:
                save_support_period(db_path, projekt_name, sp)
                counts['support_period'] = 1
            except ValueError as e:
                # #1762: Der Unterstützungszeitraum wird serverseitig geprüft.
                # Der Autodetect setzt den CRA-Default von 5 Jahren und reißt
                # die Prüfung nicht — fällt er doch, darf er den restlichen
                # Lauf (SBOM, PSIRT, Schwachstellen) nicht mitnehmen.
                log.warning("save_support_period failed: %s", e)

    # Threat-Model: nur setzen wenn leer.
    #
    # #2092: Die Leer-Prüfung betrachtete `framework` und `scope`, geschrieben
    # wurden acht Spalten. Sie prüft jetzt auch die **Inhalte** — ein Modell mit
    # gepflegten Assets, Bedrohungen oder Maßnahmen gilt nicht als leer, selbst
    # wenn die Kopffelder auf den Vorgabewerten stehen (plausibel: wer die
    # Inhalte pflegt, fasst `framework`/`scope` oft nicht an). Der eigentliche
    # Schutz liegt in `save_threatmodel` (Teil-Update); dies ist der zweite
    # Boden, damit der Autodetect eine gepflegte Akte gar nicht erst anfasst.
    tm = findings.get('threatmodel') or {}
    if tm:
        current = load_threatmodel(db_path, projekt_name) or {}
        hat_inhalt = any(current.get(k) for k in ('assets', 'threats', 'mitigations'))
        kopf_leer = (not current.get('framework')
                     or (current.get('framework') == 'STRIDE' and not current.get('scope')))
        if kopf_leer and not hat_inhalt:
            save_threatmodel(db_path, projekt_name, tm)
            counts['threatmodel'] = 1

    return counts
