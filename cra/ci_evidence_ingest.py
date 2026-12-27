"""Import CI artifacts (SBOM/OSV/Evidence Pack) into Evidence DB.

Current implementation targets GitHub Actions via `gh` CLI.
"""

from __future__ import annotations

import json
import logging
import subprocess
import tempfile

logger = logging.getLogger(__name__)
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shared.audit import audit_event


@dataclass(frozen=True)
class IngestedArtifact:
    kind: str
    local_path: Path
    run_id: int
    head_sha: str


def _gh_json(args: list[str]) -> Any:
    p = subprocess.run(
        ["gh", *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout or "gh failed").strip())
    out = (p.stdout or "").strip()
    return json.loads(out) if out else None


def _latest_success_run_id(repo: str, workflow: str, branch: str) -> tuple[int, str] | None:
    runs = _gh_json(
        [
            "run",
            "list",
            "--repo",
            repo,
            "--workflow",
            workflow,
            "--branch",
            branch,
            "--limit",
            "20",
            "--json",
            "databaseId,conclusion,headSha",
        ]
    )
    if not isinstance(runs, list):
        return None
    for r in runs:
        if isinstance(r, dict) and r.get("conclusion") == "success":
            try:
                return int(r.get("databaseId")), str(r.get("headSha") or "")
            except Exception:
                continue
    return None


def _download_artifact(repo: str, run_id: int, artifact_name: str, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    p = subprocess.run(
        [
            "gh",
            "run",
            "download",
            str(run_id),
            "--repo",
            repo,
            "--name",
            artifact_name,
            "--dir",
            str(out_dir),
        ],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout or "gh run download failed").strip())
    return [p for p in out_dir.rglob("*") if p.is_file()]


def ingest_latest_github_ci_artifacts(
    *,
    repo: str,
    branch: str,
    evidence_db_path: Path,
    firmen_id: str = "",
) -> list[str]:
    """Download latest successful CI artifacts and add them to Evidence DB.

    Returns list of evidence document IDs.
    """
    from evidence import db as ev_db
    from evidence.chunking import chunk_text
    from evidence.extract import extract_text

    workflows = [
        # workflow file, artifact name, kind
        ("cra-sbom.yml", "cra-sbom-cyclonedx", "sbom"),
        ("cra-osv-scan.yml", "cra-osv-results", "osv"),
        ("cra-evidence-pack.yml", "cra-evidence-pack", "evidence_pack"),
    ]

    doc_ids: list[str] = []
    audit_event(
        "cra.ci_ingest",
        module="cra",
        outcome="start",
        details={"repo": repo, "branch": branch, "evidence_db": str(evidence_db_path), "firmen_id": firmen_id},
    )
    try:
        with tempfile.TemporaryDirectory(prefix="cra-ci-ingest-") as td:
            base = Path(td)
            for wf, artifact, kind in workflows:
                run = _latest_success_run_id(repo, wf, branch)
                if not run:
                    continue
                run_id, head_sha = run
                files = _download_artifact(repo, run_id, artifact, base / f"{kind}_{run_id}")
                for f in files:
                    # Keep the original file name in the evidence library.
                    ev = ev_db.add_document(
                        evidence_db_path,
                        f,
                        doc_type="ci-artifact",
                        owner=repo,
                        version=head_sha,
                        tags=["cra", "ci", "github", kind],
                        firmen_id=firmen_id,
                    )
                    # Extract + chunk immediately so the prefill/mapping UI can cite it.
                    try:
                        text = extract_text(Path(ev.stored_path))
                        ev_db.upsert_extracted_text(evidence_db_path, ev.id, text)
                        chunks = chunk_text(text)
                        ev_db.replace_chunks(
                            evidence_db_path,
                            ev.id,
                            [(c.idx, c.text) for c in chunks],
                            citation_kind="ci",
                        )
                    except Exception as exc:
                        logger.warning("Failed to ingest CI artifact %s: %s", ev.id, exc)
                    doc_ids.append(ev.id)
    except Exception as exc:
        audit_event(
            "cra.ci_ingest",
            module="cra",
            outcome="fail",
            details={"repo": repo, "error": str(exc)},
        )
        raise

    audit_event(
        "cra.ci_ingest",
        module="cra",
        outcome="success",
        details={"repo": repo, "documents": len(doc_ids)},
    )
    return doc_ids


# ── GitLab CI (#2173) ───────────────────────────────────────────────────────
import io
import os
import re
import urllib.parse
import zipfile

import requests

_SBOM_PAT = re.compile(r"(sbom|cyclonedx|\.cdx\.|spdx|bom\.json)", re.IGNORECASE)
_OSV_PAT = re.compile(r"(osv|dependency-scanning|gl-dependency|gl-sast)", re.IGNORECASE)
_MAX_ARTIFACT_BYTES = 60 * 1024 * 1024  # 60 MB je Job-Archiv


def _gl_art_kind(name: str) -> str | None:
    if _SBOM_PAT.search(name):
        return "sbom"
    if _OSV_PAT.search(name):
        return "osv"
    return None


def _gl_tok(token_env: str) -> str:
    nm = (token_env or "GITLAB_TOKEN").strip() or "GITLAB_TOKEN"
    tok = (os.getenv(nm) or "").strip()
    if not tok:
        raise RuntimeError(f"GitLab Token fehlt. Bitte Env Var '{nm}' setzen.")
    return tok


def _gl_verify():
    try:
        from shared.gitlab_config import resolve_verify
        return resolve_verify()
    except Exception:  # noqa: BLE001
        return True


def ingest_latest_gitlab_ci_artifacts(
    *,
    base_url: str,
    project: str,
    token_env: str,
    branch: str,
    evidence_db_path: Path,
    firmen_id: str = "",
) -> list[str]:
    """Jüngste erfolgreiche GitLab-Pipeline auf ``branch`` → SBOM/OSV-Artefakte
    aus den Job-Archiven in die Evidence-DB (#2173).

    Analog zum GitHub-Weg, aber über die GitLab-REST-API (kein ``gh``-CLI): Es
    wird je Job mit Artefakt-Archiv das ZIP geholt und nur die Dateien
    übernommen, deren Name auf SBOM/OSV deutet — ein ganzes Build-Archiv in die
    Akte zu kippen wäre Rauschen.
    """
    from evidence import db as ev_db
    from evidence.chunking import chunk_text
    from evidence.extract import extract_text

    base = (base_url or "https://gitlab.com").rstrip("/")
    pid = project if str(project).isdigit() else urllib.parse.quote_plus(str(project))
    headers = {"PRIVATE-TOKEN": _gl_tok(token_env)}
    verify = _gl_verify()
    api = f"{base}/api/v4/projects/{pid}"

    audit_event("cra.ci_ingest", module="cra", outcome="start",
                details={"repo": project, "branch": branch, "provider": "gitlab",
                         "evidence_db": str(evidence_db_path), "firmen_id": firmen_id})
    doc_ids: list[str] = []
    try:
        rp = requests.get(f"{api}/pipelines", headers=headers, verify=verify, timeout=60,
                          params={"ref": branch, "status": "success",
                                  "order_by": "id", "sort": "desc", "per_page": 1})
        if rp.status_code != 200:
            raise RuntimeError(f"GitLab pipelines HTTP {rp.status_code}")
        pls = rp.json() if rp.headers.get("content-type", "").startswith("application/json") else []
        if not pls:
            audit_event("cra.ci_ingest", module="cra", outcome="success",
                        details={"repo": project, "documents": 0, "hinweis": "keine erfolgreiche Pipeline"})
            return []
        pipe_id = pls[0].get("id")
        sha = str(pls[0].get("sha") or "")
        rj = requests.get(f"{api}/pipelines/{pipe_id}/jobs", headers=headers, verify=verify,
                          timeout=60, params={"per_page": 100})
        jobs = rj.json() if rj.status_code == 200 else []
        with tempfile.TemporaryDirectory(prefix="cra-gl-ci-") as td:
            tmp = Path(td)
            for job in jobs:
                if not isinstance(job, dict) or not job.get("artifacts_file"):
                    continue
                ja = requests.get(f"{api}/jobs/{job['id']}/artifacts", headers=headers,
                                  verify=verify, timeout=120)
                if ja.status_code != 200 or len(ja.content) > _MAX_ARTIFACT_BYTES:
                    continue
                try:
                    zf = zipfile.ZipFile(io.BytesIO(ja.content))
                except Exception:  # noqa: BLE001 — kein ZIP / defekt
                    continue
                for name in zf.namelist():
                    kind = _gl_art_kind(name)
                    if not kind:
                        continue
                    try:
                        data = zf.read(name)
                    except Exception:  # noqa: BLE001
                        continue
                    out = tmp / Path(name).name
                    out.write_bytes(data)
                    ev = ev_db.add_document(
                        evidence_db_path, out, doc_type="ci-artifact",
                        owner=str(project), version=sha,
                        tags=["cra", "ci", "gitlab", kind], firmen_id=firmen_id)
                    try:
                        text = extract_text(Path(ev.stored_path))
                        ev_db.upsert_extracted_text(evidence_db_path, ev.id, text)
                        chunks = chunk_text(text)
                        ev_db.replace_chunks(evidence_db_path, ev.id,
                                             [(c.idx, c.text) for c in chunks], citation_kind="ci")
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("GitLab CI-Artefakt nicht aufbereitet %s: %s", ev.id, exc)
                    doc_ids.append(ev.id)
    except Exception as exc:
        audit_event("cra.ci_ingest", module="cra", outcome="fail",
                    details={"repo": project, "provider": "gitlab", "error": str(exc)})
        raise
    audit_event("cra.ci_ingest", module="cra", outcome="success",
                details={"repo": project, "provider": "gitlab", "documents": len(doc_ids)})
    return doc_ids


def ingest_latest_ci_artifacts(
    *,
    provider: str,
    repo: str,
    branch: str,
    evidence_db_path: Path,
    firmen_id: str = "",
    base_url: str = "",
    token_env: str = "GITLAB_TOKEN",
) -> list[str]:
    """Provider-agnostischer Einstieg (#2173). GitHub über ``gh``-CLI, GitLab über
    die REST-API. Der frühere Endpunkt importierte einen Namen, den es nie gab —
    daher lief der CI-Ingest nie (immer 503)."""
    if (provider or "github").strip().lower() == "gitlab":
        return ingest_latest_gitlab_ci_artifacts(
            base_url=base_url, project=repo, token_env=token_env, branch=branch,
            evidence_db_path=evidence_db_path, firmen_id=firmen_id)
    return ingest_latest_github_ci_artifacts(
        repo=repo, branch=branch, evidence_db_path=evidence_db_path, firmen_id=firmen_id)
