"""Compliance-Audit API — Standortbestimmung gegen ein Framework.

Eigenes Modul seit v7.4.0 (vorher Teil von ``server/api/gutachten.py``). Fachlich
ist das etwas anderes als ein Gutachten: Hier wird per Fragenkatalog der
Umsetzungsstand des Kunden gegen ein Framework erhoben und ihm als
**Wasserstandsmeldung** zurückgegeben.

Umfang: Projekte · Framework-Bibliothek (Download/Ingest/Upload) · Fragen
(KI-Generierung, Import, Fragebogen-Export/-Reimport als XLSX) · Auswertung ·
Wasserstandsmeldung (:mod:`compliance_audit.status` + :mod:`compliance_audit.prompts`).

Autorisierung läuft über den zentralen Guard (``server/middleware/authz.py``,
Prefix ``/api/compliance-audit`` → Modul ``compliance_audit`` →
``compliance_audit:read|write|export``); das Lizenz-Gate kennt das Modul als
Grundpreis-Modul (``shared/licensing/modules.py``).

Datenhaltung weiterhin in ``data/db/gutachten.sqlite`` mit den Tabellen
``gutachten_projects``/``gutachten_questions``/``gutachten_assessments``. Die Namen
sind historisch und bleiben, damit bestehende Kundendaten nicht migriert werden
müssen (:mod:`compliance_audit.db` ergänzt nur ``erfuellung`` + ``audit_wasserstand``).
"""

import threading
import shutil
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from server.api.workspace_tmp import workspace_tmpdir
from flask import current_app, Blueprint, request, jsonify, send_file
from flask_jwt_extended import jwt_required, get_jwt, get_jwt_identity

from gutachten.db import (
    list_projects,
    save_project,
    load_project,
    delete_project,
    save_questions,
    append_questions,
    load_questions,
    update_question,
    delete_question,
    update_question_answers,
    save_assessment,
    load_assessments,
    save_gutachten_draft,
    load_gutachten_draft,
    fetch_sections,
    count_sections_by_framework,
    ingest_sections,
)
from compliance_audit import db as audit_db
from compliance_audit.status import ERFUELLUNG, build_status
from compliance_audit.prompts import build_status_prompt, parse_status_response

audit_bp = Blueprint('compliance_audit', __name__, url_prefix='/api/compliance-audit')

DB_PATH = Path('data/db/gutachten.sqlite')

# DB sicherstellen (inkl. erfuellung-Spalte + audit_wasserstand)
try:
    audit_db.ensure_db(DB_PATH)
except Exception:
    pass


# #1726: Geteiltes Berichts-Center (Sprint #35) — gleicher Weg wie CRA/NIS2/
# DSGVO/WiBA. Guarded wie dort: ein Fehler hier darf den App-Start nicht kippen.
try:
    from shared.reports.api import register_report_routes as _register_report_routes
    from compliance_audit import berichte_provider as _audit_berichte
    _register_report_routes(
        audit_bp, modul='compliance_audit', db_path=DB_PATH,
        catalog=_audit_berichte.catalog(), render=_audit_berichte.render,
        project_scoped=True, zeitraum=False,
        summary_context=_audit_berichte.summary_context,
        modul_label='Compliance-Audit',
    )
except Exception as _e:  # pragma: no cover — Berichts-Center optional
    import logging as _logging
    _logging.getLogger(__name__).warning(
        'Compliance-Audit-Berichts-Center nicht registriert: %s', _e)


def _allowlist(body: Any, allowed: tuple) -> Dict[str, Any]:
    """Reduziere ein Request-JSON auf erlaubte Felder (Mass-Assignment-Schutz)."""
    if not isinstance(body, dict):
        return {}
    return {k: body[k] for k in allowed if k in body}


# ============================================================
# Hilfsfunktionen
# ============================================================

def _audit_frage(projekt: Dict[str, Any]) -> str:
    """Freie Audit-Frage eines Projekts lesen (#2133).

    Liegt in ``meta.audit_frage`` (migrationsfrei). Akzeptiert auch eine bereits
    an die Oberfläche gehobene Top-Level-Angabe, damit beide Seiten denselben
    Wert sehen.
    """
    if not isinstance(projekt, dict):
        return ''
    oben = str(projekt.get('audit_frage') or '').strip()
    if oben:
        return oben
    meta = projekt.get('meta') if isinstance(projekt.get('meta'), dict) else {}
    return str((meta or {}).get('audit_frage') or '').strip()


def _audit_modus(projekt: Dict[str, Any]) -> str:
    """Audit-Art eines Projekts (#2133): ``erfuellungsgrad`` oder ``freie_frage``.

    Liegt in ``meta.audit_modus``; Unbekanntes/Leeres → klassischer
    Erfüllungsgrad (Bestandsprojekte verhalten sich unverändert).
    """
    from compliance_audit.status import normalize_modus
    if not isinstance(projekt, dict):
        return normalize_modus(None)
    oben = projekt.get('audit_modus')
    if oben:
        return normalize_modus(oben)
    meta = projekt.get('meta') if isinstance(projekt.get('meta'), dict) else {}
    return normalize_modus((meta or {}).get('audit_modus'))


def _serialize_project(p: Dict[str, Any]) -> Dict[str, Any]:
    return {
        'id': p.get('name'),
        'name': p.get('name', ''),
        'frameworks': p.get('frameworks', []),
        'pruefungsfokus': p.get('pruefungsfokus', ''),
        'audit_frage': _audit_frage(p),
        'audit_modus': _audit_modus(p),
        # Issue #427/#436: Firmen-Bezug
        'unternehmen': p.get('unternehmen', ''),
        'company': p.get('unternehmen', ''),
        'meta': p.get('meta', {}),
        'created_at': p.get('created_at'),
        'updated_at': p.get('updated_at'),
        'projectName': p.get('name', ''),
        'title': p.get('name', ''),
    }


# ============================================================
# Projekte CRUD
# ============================================================

@audit_bp.get('')
@jwt_required()
def list_all():
    """Liste aller Gutachten (auf freigegebene Mandanten gefiltert, #1707)."""
    try:
        from shared.tenancy import scope_current_request
        names = list_projects(DB_PATH)
        result = []
        for name in names:
            p = load_project(DB_PATH, name)
            if p:
                result.append(_serialize_project(p))
        return scope_current_request(result), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.get('/projekte')
@jwt_required()
def list_projekte():
    return list_all()


@audit_bp.get('/<path:project_name>')
@jwt_required()
def get_project(project_name: str):
    try:
        p = load_project(DB_PATH, project_name)
        if not p:
            return {'error': _md.nicht_gefunden('projekt')}, 404
        d = _serialize_project(p)
        d['questions'] = load_questions(DB_PATH, project_name)
        d['assessments'] = load_assessments(DB_PATH, project_name)
        return d, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.post('')
@jwt_required()
def create_project():
    try:
        data = request.json or {}
        name = (data.get('name') or data.get('projectName') or '').strip()
        if not name:
            return {'error': 'Feld "name" ist Pflicht'}, 400
        # #2305: Der Name ist der Routen-Schlüssel (/<name>/questions …). Ein
        # Schrägstrich machte das Projekt unerreichbar (404, auch beim Löschen).
        # Die Routen nehmen den Namen jetzt als Pfad (Bestand bleibt erreichbar);
        # neu angelegt wird er ohne Schrägstrich, wie im Gutachten (#944).
        if '/' in name or '\\' in name:
            return {'error': 'Der Name darf keine Schrägstriche (/ oder \\) enthalten.'}, 400
        frameworks = data.get('frameworks') or []
        if isinstance(frameworks, str):
            frameworks = [f.strip() for f in frameworks.split(',') if f.strip()]
        meta = dict(data.get('meta') or {})
        if 'audit_frage' in data:
            meta['audit_frage'] = str(data.get('audit_frage') or '').strip()
        if 'audit_modus' in data:
            from compliance_audit.status import normalize_modus
            meta['audit_modus'] = normalize_modus(data.get('audit_modus'))
        save_project(
            DB_PATH,
            name=name,
            frameworks=frameworks,
            pruefungsfokus=data.get('pruefungsfokus', ''),
            meta=meta,
            unternehmen=(data.get('unternehmen') or data.get('company') or '').strip(),
        )
        return _serialize_project(load_project(DB_PATH, name) or {}), 201
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.put('/<path:project_name>')
@jwt_required()
def update_project(project_name: str):
    try:
        existing = load_project(DB_PATH, project_name)
        if not existing:
            return {'error': _md.nicht_gefunden('projekt')}, 404
        data = request.json or {}
        # Issue #436: unternehmen-Wechsel zulassen
        if 'unternehmen' in data or 'company' in data:
            unternehmen = (data.get('unternehmen') or data.get('company') or '').strip()
        else:
            unternehmen = existing.get('unternehmen', '')
        # Teil-Update der Audit-Frage: nur ändern, wenn mitgeschickt — sonst den
        # Bestand behalten (Schutz aus #1540/#1771/#1805).
        meta = dict(data.get('meta', existing.get('meta', {})) or {})
        if 'audit_frage' in data:
            meta['audit_frage'] = str(data.get('audit_frage') or '').strip()
        elif 'audit_frage' in (existing.get('meta') or {}) and 'meta' not in data:
            meta['audit_frage'] = (existing.get('meta') or {}).get('audit_frage', '')
        if 'audit_modus' in data:
            from compliance_audit.status import normalize_modus
            meta['audit_modus'] = normalize_modus(data.get('audit_modus'))
        save_project(
            DB_PATH,
            name=project_name,
            frameworks=data.get('frameworks', existing.get('frameworks', [])),
            pruefungsfokus=data.get('pruefungsfokus', existing.get('pruefungsfokus', '')),
            meta=meta,
            unternehmen=unternehmen,
        )
        return _serialize_project(load_project(DB_PATH, project_name) or {}), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.post('/<path:project_name>/umbenennen')
@jwt_required()
def rename_project(project_name: str):
    """#2307: Projektnamen nachträglich ändern — samt aller Verweise, in einer Transaktion."""
    from compliance_audit.umbenennen import UmbenennenFehler, umbenennen
    try:
        body = request.get_json(silent=True) or {}
        neu = str(body.get('name') or '')
        try:
            zeilen = umbenennen(project_name, neu, audit_db=DB_PATH)
        except UmbenennenFehler as f:
            return {'error': str(f)}, f.code
        neu = neu.strip()
        try:
            from shared.audit import audit_event
            audit_event('compliance_audit.projekt.renamed', module='compliance_audit',
                        details={'alt': project_name, 'neu': neu, 'zeilen': zeilen,
                                 'user_id': str(get_jwt_identity() or '')})
        except Exception:  # noqa: BLE001 — Audit best effort, Umbenennung steht
            current_app.logger.warning('Audit-Eintrag für Umbenennung fehlgeschlagen', exc_info=True)
        return _serialize_project(load_project(DB_PATH, neu) or {}), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.delete('/<path:project_name>')
@jwt_required()
def delete(project_name: str):
    try:
        delete_project(DB_PATH, project_name)
        return {'deleted': True}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


# ============================================================
# Fragen CRUD
# ============================================================

@audit_bp.get('/<path:project_name>/questions')
@jwt_required()
def list_questions(project_name: str):
    try:
        if not load_project(DB_PATH, project_name):
            return {'error': _md.nicht_gefunden('projekt')}, 404
        return load_questions(DB_PATH, project_name), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.put('/questions/<int:question_id>')
@jwt_required()
def edit_question(question_id: int):
    try:
        data = request.json or {}
        update_question(DB_PATH, question_id, data)
        return {'ok': True, 'id': question_id}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.delete('/questions/<int:question_id>')
@jwt_required()
def remove_question(question_id: int):
    try:
        delete_question(DB_PATH, question_id)
        return {'deleted': True, 'id': question_id}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.post('/<path:project_name>/questions')
@jwt_required()
def add_question(project_name: str):
    try:
        if not load_project(DB_PATH, project_name):
            return {'error': _md.nicht_gefunden('projekt')}, 404
        data = request.json or {}
        if not data.get('frage'):
            return {'error': 'Feld "frage" ist Pflicht'}, 400
        n = append_questions(DB_PATH, project_name, [data])
        return {'ok': True, 'added': n}, 201
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.post('/<path:project_name>/questions/bulk-update')
@jwt_required()
def bulk_update_answers(project_name: str):
    try:
        if not load_project(DB_PATH, project_name):
            return {'error': _md.nicht_gefunden('projekt')}, 404
        rows = request.json or []
        if not isinstance(rows, list):
            return {'error': 'Erwartet: Liste'}, 400
        update_question_answers(DB_PATH, rows)
        return {'ok': True, 'updated': len(rows)}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


# ============================================================
# Frameworks: Konfiguration + Verfügbarkeit
# ============================================================

# Mapping: Framework → (Beschreibung, CELEX-Codes oder None für SPARQL-derived,
#                        Default-Verzeichnis)
FRAMEWORK_CONFIG = {
    'NIS2': {
        'label': 'NIS2 – EU-Richtlinie + nationale Umsetzung',
        'description': 'EU 2022/2555 (NIS2-Richtlinie)',
        'celex_codes': ['32022L2555'],
        'sparql_derived': False,
        'data_dir': 'data/nis2_resources',
    },
    'CRA': {
        'label': 'CRA – Cyber Resilience Act',
        'description': 'EU 2024/2847',
        'celex_codes': ['32024R2847'],
        'sparql_derived': False,
        'data_dir': 'data/cra_resources',
    },
    'DSGVO': {
        'label': 'DSGVO – Datenschutz-Grundverordnung',
        'description': 'EU 2016/679',
        'celex_codes': ['32016R0679'],
        'sparql_derived': False,
        'data_dir': 'data/dsgvo_resources',
    },
    'AI_ACT': {
        'label': 'AI Act – Verordnung über Künstliche Intelligenz',
        'description': 'EU 2024/1689',
        'celex_codes': ['32024R1689'],
        'sparql_derived': False,
        'data_dir': 'data/ai_act_resources',
    },
    'ISO27001': {
        'label': 'ISO 27001 – Audit-Questionnaires + Checklisten',
        'description': 'Manueller Upload — kein EU-Dokument',
        'celex_codes': [],
        'sparql_derived': False,
        'data_dir': 'data/iso27001_questionnaires',
        'extra_resources': [],
    },
    # #2128 Gutachten-/SV-Normen: lizenzpflichtig, daher manueller Upload des
    # erworbenen Normtexts (PDF) — genau wie ISO 27001. Die eingelesenen
    # Abschnitte landen in framework_sections (gutachten-Schema) und werden von
    # der KI-Recherche im Gutachten als belegbarer Normtext genutzt.
    'ISO27002': {
        'label': 'ISO/IEC 27002 — Informationssicherheitsmaßnahmen',
        'description': 'Manueller Upload — lizenzpflichtige Norm',
        'celex_codes': [], 'sparql_derived': False,
        'data_dir': 'data/normen/iso27002', 'extra_resources': [],
    },
    'ISO17025': {
        'label': 'ISO/IEC 17025 — Kompetenz von Prüf-/Kalibrierlaboratorien',
        'description': 'Manueller Upload — lizenzpflichtige Norm',
        'celex_codes': [], 'sparql_derived': False,
        'data_dir': 'data/normen/iso17025', 'extra_resources': [],
    },
    'ISO25010': {
        'label': 'ISO/IEC 25010 — Qualitätsmodell für Software (SQuaRE)',
        'description': 'Manueller Upload — lizenzpflichtige Norm',
        'celex_codes': [], 'sparql_derived': False,
        'data_dir': 'data/normen/iso25010', 'extra_resources': [],
    },
    'ISO27037': {
        'label': 'ISO/IEC 27037 — Digitale Beweissicherung',
        'description': 'Manueller Upload — lizenzpflichtige Norm',
        'celex_codes': [], 'sparql_derived': False,
        'data_dir': 'data/normen/iso27037', 'extra_resources': [],
    },
    'ISO27041': {
        'label': 'ISO/IEC 27041 — Eignung von Untersuchungsmethoden',
        'description': 'Manueller Upload — lizenzpflichtige Norm',
        'celex_codes': [], 'sparql_derived': False,
        'data_dir': 'data/normen/iso27041', 'extra_resources': [],
    },
    'ISO27042': {
        'label': 'ISO/IEC 27042 — Analyse digitaler Beweismittel',
        'description': 'Manueller Upload — lizenzpflichtige Norm',
        'celex_codes': [], 'sparql_derived': False,
        'data_dir': 'data/normen/iso27042', 'extra_resources': [],
    },
    'ISO27043': {
        'label': 'ISO/IEC 27043 — Vorfalluntersuchung (Grundsätze/Prozesse)',
        'description': 'Manueller Upload — lizenzpflichtige Norm',
        'celex_codes': [], 'sparql_derived': False,
        'data_dir': 'data/normen/iso27043', 'extra_resources': [],
    },
    'ISO9001': {
        'label': 'ISO 9001 — Qualitätsmanagementsysteme',
        'description': 'Manueller Upload — lizenzpflichtige Norm',
        'celex_codes': [], 'sparql_derived': False,
        'data_dir': 'data/normen/iso9001', 'extra_resources': [],
    },
    'DINEN16775': {
        'label': 'DIN EN 16775 — Anforderungen an Sachverständigenleistungen',
        'description': 'Manueller Upload — lizenzpflichtige Norm',
        'celex_codes': [], 'sparql_derived': False,
        'data_dir': 'data/normen/dinen16775', 'extra_resources': [],
    },
    # OWASP ist frei lizenziert (CC) → Direkt-Download der offiziellen PDFs.
    'OWASP_ASVS': {
        'label': 'OWASP ASVS 4.0.3 — Application Security Verification Standard',
        'description': 'Frei verfügbar — Direkt-Download (CC)',
        'celex_codes': [], 'sparql_derived': False,
        'data_dir': 'data/normen/owasp_asvs',
        'extra_resources': [{
            'name': 'OWASP ASVS 4.0.3 (EN)',
            'url': 'https://github.com/OWASP/ASVS/releases/download/v4.0.3_release/OWASP.Application.Security.Verification.Standard.4.0.3-en.pdf',
            'filename': 'OWASP_ASVS_4.0.3_en.pdf',
        }],
    },
    'OWASP_WSTG': {
        'label': 'OWASP WSTG 4.2 — Web Security Testing Guide',
        'description': 'Frei verfügbar — Direkt-Download (CC)',
        'celex_codes': [], 'sparql_derived': False,
        'data_dir': 'data/normen/owasp_wstg',
        'extra_resources': [{
            'name': 'OWASP WSTG v4.2 (EN)',
            'url': 'https://github.com/OWASP/wstg/releases/download/v4.2/wstg-v4.2.pdf',
            'filename': 'OWASP_WSTG_4.2_en.pdf',
        }],
    },
    'OWASP_MASVS': {
        'label': 'OWASP MASVS 2.1.0 — Mobile Application Security Verification Standard',
        'description': 'Frei verfügbar — Direkt-Download (CC)',
        'celex_codes': [], 'sparql_derived': False,
        'data_dir': 'data/normen/owasp_masvs',
        'extra_resources': [{
            'name': 'OWASP MASVS v2.1.0',
            'url': 'https://github.com/OWASP/masvs/releases/download/v2.1.0/OWASP_MASVS.pdf',
            'filename': 'OWASP_MASVS_2.1.0.pdf',
        }],
    },
    'BSI': {
        'label': 'BSI IT-Grundschutz',
        'description': 'Kompendium + BSI-Standards (Direkt-Download von bsi.bund.de)',
        'celex_codes': [],
        'sparql_derived': False,
        'data_dir': 'data/bsi_resources',
        'extra_resources': [
            {
                'name': 'BSI IT-Grundschutz Kompendium Edition 2023',
                'url': 'https://www.bsi.bund.de/SharedDocs/Downloads/DE/BSI/Grundschutz/IT-GS-Kompendium/IT_Grundschutz_Kompendium_Edition2023.pdf?__blob=publicationFile&v=4',
                'filename': 'BSI_IT_Grundschutz_Kompendium_2023.pdf',
            },
            {
                'name': 'BSI-Standard 200-1 (ISMS)',
                'url': 'https://www.bsi.bund.de/SharedDocs/Downloads/DE/BSI/Grundschutz/BSI_Standards/standard_200_1.pdf?__blob=publicationFile&v=2',
                'filename': 'BSI_Standard_200-1_ISMS.pdf',
            },
            {
                'name': 'BSI-Standard 200-2 (IT-Grundschutz-Methodik)',
                'url': 'https://www.bsi.bund.de/SharedDocs/Downloads/DE/BSI/Grundschutz/BSI_Standards/standard_200_2.pdf?__blob=publicationFile&v=2',
                'filename': 'BSI_Standard_200-2_Methodik.pdf',
            },
        ],
    },
}


def _effective_framework_config() -> dict:
    """#2130: Built-in-Frameworks + die Slots der eigenen Normen (CUSTOM_*),
    damit deren lizenzierter Normtext hier hochgeladen/eingelesen werden kann."""
    cfg = dict(FRAMEWORK_CONFIG)
    try:
        from gutachten.gerichts_db import list_custom_normen
        for c in list_custom_normen(DB_PATH):
            fw = c.get('framework')
            if fw and fw not in cfg:
                slug = (c.get('norm_key') or fw).replace('/', '_')
                cfg[fw] = {
                    'label': c.get('titel') or fw,
                    'description': 'Eigene Norm — manueller Upload (lizenzpflichtiger Normtext)',
                    'celex_codes': [], 'sparql_derived': False,
                    'data_dir': f'data/normen/{slug}', 'extra_resources': [],
                }
    except Exception:
        pass
    return cfg


@audit_bp.get('/frameworks')
@jwt_required()
def list_frameworks():
    """Framework-Konfiguration + Status pro Framework."""
    from pathlib import Path as _Path
    counts = count_sections_by_framework(DB_PATH)
    result = []
    for fw, cfg in _effective_framework_config().items():
        data_dir = _Path(cfg['data_dir'])
        pdf_count = 0
        if data_dir.exists():
            pdf_count = len(list(data_dir.glob('*.pdf'))) + len(list(data_dir.glob('*.xlsx')))
        extra = cfg.get('extra_resources', []) or []
        result.append({
            'id': fw,
            'label': cfg['label'],
            'description': cfg['description'],
            'celex_codes': cfg['celex_codes'],
            'sparql_derived': cfg['sparql_derived'],
            'extra_resources': [{'name': r['name'], 'filename': r['filename']} for r in extra],
            'has_download': bool(cfg['celex_codes']) or bool(extra),
            'data_dir': cfg['data_dir'],
            'pdf_count': pdf_count,
            'sections_count': counts.get(fw, 0),
        })
    return result, 200


@audit_bp.post('/frameworks/<fw>/download')
@jwt_required()
def download_framework(fw: str):
    """Downloadet Regulierungs-PDFs für ein Framework via EUR-Lex SPARQL.

    Body: { force: bool, lang: 'DEU'|'ENG' }
    Long-running. Nur NIS2/CRA/DSGVO/AI_ACT.
    """
    _fw = _effective_framework_config()
    if fw not in _fw:
        return {'error': f'Unbekanntes Framework: {fw}'}, 400
    cfg = _fw[fw]
    extra = cfg.get('extra_resources', []) or []
    if not cfg['celex_codes'] and not extra:
        return {'error': f'{fw} unterstützt keinen automatischen Download (manueller Upload nötig)'}, 400

    body = request.json or {}
    force = bool(body.get('force', False))
    lang = (body.get('lang') or 'DEU').upper()

    from pathlib import Path as _Path
    data_dir = _Path(cfg['data_dir'])
    data_dir.mkdir(parents=True, exist_ok=True)

    log_lines: List[str] = []
    def log(msg: str):
        log_lines.append(msg)
        current_app.logger.info('[%s download] %s', fw, msg)

    try:
        from gutachten.file_download import (
            build_requests_session,
            discover_regulations_based_on,
            resolve_work_uri_for_celex,
            download_doc,
            download_extra_resource,
            Doc,
            ExtraResource,
            normalize_lang,
            safe_filename,
            compute_logical_filename,
            resolve_pdf_item_and_title,
            resolve_publication_date_for_celex,
        )

        session = build_requests_session()
        celexes = list(cfg['celex_codes'])
        log(f'Starte Download für {fw} ({len(celexes)} CELEX, {len(cfg.get("extra_resources", []) or [])} Direkt-URLs, lang={lang})')

        if cfg['sparql_derived']:
            try:
                base_work = resolve_work_uri_for_celex(session, celexes[0])
                derived = discover_regulations_based_on(session, base_work)
                for c in derived:
                    if c not in celexes:
                        celexes.append(c)
                log(f'  SPARQL: {len(celexes)} Dokumente (Basis + {len(celexes)-1} abgeleitet)')
            except Exception as e:
                log(f'  WARNUNG: SPARQL-Discovery fehlgeschlagen: {e}')

        ok = 0
        failed = 0
        downloaded = []
        for celex in celexes:
            doc = Doc(title=f'CELEX {celex}', celex=celex, kind=fw, lang=lang)
            try:
                url, title = resolve_pdf_item_and_title(session, celex, lang)
                doc.pdf_item_url = url
                doc.title = title
                try:
                    doc.publication_date = resolve_publication_date_for_celex(session, celex)
                except Exception:
                    pass
            except Exception as e:
                log(f'  x {celex}: Metadaten nicht abrufbar — {e}')
                failed += 1
                continue

            desired_name = compute_logical_filename(doc) if cfg['sparql_derived'] else safe_filename(f'{celex}_{lang}.pdf')
            out_path = data_dir / desired_name
            if force and out_path.exists():
                out_path.unlink(missing_ok=True)
            elif out_path.exists():
                log(f'  - {desired_name} (bereits vorhanden, übersprungen)')
                ok += 1
                downloaded.append(desired_name)
                continue

            try:
                res = download_doc(session, doc, out_path)
                size_mb = res.bytes_written / (1024 * 1024)
                log(f'  ✓ {desired_name} ({size_mb:.1f} MB)')
                ok += 1
                downloaded.append(desired_name)
            except Exception as e:
                log(f'  x {desired_name}: {e}')
                failed += 1

        # Direkt-URL-Downloads (BSI etc.)
        for r in (cfg.get('extra_resources') or []):
            res_obj = ExtraResource(name=r['name'], url=r['url'], filename=r['filename'])
            out_path = data_dir / r['filename']
            if not force and out_path.exists():
                log(f'  - {r["filename"]} (bereits vorhanden, übersprungen)')
                ok += 1
                downloaded.append(r['filename'])
                continue
            log(f'  -> {r["filename"]}')
            try:
                ex_res = download_extra_resource(session, res_obj, data_dir, force=force)
                if ex_res.ok:
                    size_mb = ex_res.bytes_written / (1024 * 1024)
                    log(f'     ✓ {size_mb:.1f} MB — {r["name"]}')
                    ok += 1
                    downloaded.append(r['filename'])
                else:
                    log(f'     x FEHLER: {ex_res.error}')
                    failed += 1
            except Exception as e:
                log(f'     x {e}')
                failed += 1

        log(f'Fertig: {ok} OK, {failed} Fehler')
        return {
            'framework': fw,
            'ok': ok,
            'failed': failed,
            'downloaded': downloaded,
            'log': log_lines,
            'data_dir': str(data_dir),
        }, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        log_lines.append(f'FEHLER: {e}')
        return {'error': str(e), 'type': type(e).__name__, 'log': log_lines}, 500


@audit_bp.post('/frameworks/<fw>/ingest')
@jwt_required()
def ingest_framework(fw: str):
    """Einlesen **im Hintergrund** starten (#2022) — 202, nicht 200.

    Vorher lief das Einlesen synchron im Request. Gemessen am 09.11.2026
    braucht das BSI-Verzeichnis **3 668 s**, der AI Act 305 s, die DSGVO 180 s;
    das Frontend gab nach 300 s auf und zeigte einen Fehler, während der Server
    weiterarbeitete und ein Ergebnis erzeugte, von dem niemand erfuhr. Ein
    größeres Zeitlimit wäre die falsche Antwort — es lässt den Browser eine
    Stunde auf eine Antwort warten, die ein Thread im Server hält.

    Zweiter Lauf für dasselbe Framework → **409**: Zwei gleichzeitige Läufe
    über dasselbe Verzeichnis schreiben dieselben Abschnitte doppelt (dieselbe
    Regel wie beim CRA-Schwachstellen-Sync, #937).
    """
    _fw = _effective_framework_config()
    if fw not in _fw:
        return {'error': f'Unbekanntes Framework: {fw}'}, 400
    cfg = _fw[fw]

    from pathlib import Path as _Path
    data_dir = _Path(cfg['data_dir'])
    if not data_dir.exists():
        return {'error': f'Verzeichnis existiert nicht: {data_dir}'}, 404

    from compliance_audit import ingest_runs as _runs

    try:
        offen = _runs.laeuft(DB_PATH, fw)
    except Exception as e:  # noqa: BLE001
        current_app.logger.exception('ingest-Zustand nicht lesbar: %s', e)
        offen = None
    if offen:
        return {'error': 'ingest-laeuft-bereits', 'framework': fw,
                'lauf': offen}, 409

    pdfs = sorted(data_dir.glob('*.pdf'))
    try:
        lauf_id = _runs.starten(DB_PATH, fw,
                                von=str(get_jwt_identity() or ''),
                                dateien=len(pdfs))
    except Exception as e:  # noqa: BLE001
        current_app.logger.exception('ingest-Lauf nicht anlegbar: %s', e)
        return {'error': 'Interner Serverfehler'}, 500

    app = current_app._get_current_object()

    def _arbeite() -> None:
        with app.app_context():
            try:
                from gutachten.io_pdf import ingest_framework_dir

                _runs.fortschritt(DB_PATH, lauf_id,
                                  f'{len(pdfs)} Datei(en) werden gelesen')
                n_sections, errors = ingest_framework_dir(
                    db_path=DB_PATH, dir_path=data_dir, framework=fw)
                app.logger.info('[%s ingest] %d sections aus %s, %d Fehler',
                                fw, n_sections, data_dir, len(errors))
                _runs.beenden(DB_PATH, lauf_id, zustand='fertig',
                              abschnitte=n_sections, log=list(errors))
            except Exception as e:  # noqa: BLE001 — der Lauf trägt seinen Fehler
                app.logger.exception('[%s ingest] gescheitert: %s', fw, e)
                try:
                    _runs.beenden(DB_PATH, lauf_id, zustand='fehler',
                                  log=[f'{type(e).__name__}: {e}'])
                except Exception:  # noqa: BLE001
                    pass

    threading.Thread(target=_arbeite, name=f'ingest-{fw}', daemon=True).start()
    return {'framework': fw, 'lauf_id': lauf_id, 'dateien': len(pdfs),
            'status': 'gestartet',
            'hinweis': ('Das Einlesen läuft im Hintergrund — der Stand steht '
                        'unter .../ingest/status.')}, 202


@audit_bp.get('/frameworks/<fw>/ingest/status')
@jwt_required()
def ingest_status(fw: str):
    """Stand des Einlesens (#2022).

    Liegt in der Datenbank und nicht im Prozess: Ein Lauf, der in Worker A
    startet, wäre in einem Dict von Worker B unsichtbar, und die Abfrage
    landete per Zufall beim richtigen oder beim falschen.
    """
    if fw not in _effective_framework_config():
        return {'error': f'Unbekanntes Framework: {fw}'}, 400
    from compliance_audit import ingest_runs as _runs

    try:
        return {'framework': fw,
                'laeuft': _runs.laeuft(DB_PATH, fw),
                'letzter': _runs.letzter(DB_PATH, fw),
                'historie': _runs.historie(DB_PATH, fw, grenze=10)}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method,
                                     request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@audit_bp.post('/frameworks/<fw>/upload')
@jwt_required()
def upload_framework_pdf(fw: str):
    """PDF/XLSX manuell ins Framework-Verzeichnis hochladen (für ISO27001/BSI)."""
    _fw = _effective_framework_config()
    if fw not in _fw:
        return {'error': f'Unbekanntes Framework: {fw}'}, 400
    f = request.files.get('file')
    if not f or not f.filename:
        return {'error': 'Datei-Feld "file" fehlt'}, 400
    name_low = f.filename.lower()
    if not (name_low.endswith('.pdf') or name_low.endswith('.xlsx')):
        return {'error': _md.m('nurPdfOderXlsxErlaubt')}, 400

    from pathlib import Path as _Path
    from werkzeug.utils import secure_filename
    cfg = _fw[fw]
    data_dir = _Path(cfg['data_dir'])
    data_dir.mkdir(parents=True, exist_ok=True)

    # #743 (WP-10): einheitlich secure_filename; leere/punkt-only Namen ablehnen.
    safe_name = secure_filename(f.filename)
    ext = _Path(safe_name).suffix.lower()
    if not safe_name or ext not in ('.pdf', '.xlsx'):
        return {'error': _md.m('ungultigerDateiname')}, 400
    out_path = data_dir / safe_name
    f.save(str(out_path))
    # Magic-Byte- + (für xlsx) Zip-Bomb-Prüfung nach dem Speichern.
    from shared.upload_validation import validate_upload_file, UploadValidationError
    try:
        validate_upload_file(out_path, suffix=ext)
    except UploadValidationError as ve:
        out_path.unlink(missing_ok=True)
        return {'error': str(ve)}, 400
    current_app.logger.info('[%s upload] %s (%d bytes)', fw, safe_name, out_path.stat().st_size)
    return {'framework': fw, 'filename': safe_name, 'size': out_path.stat().st_size}, 200


# ============================================================
# Sections (Regulierungstexte)
# ============================================================

@audit_bp.get('/sections/count')
@jwt_required()
def sections_count():
    try:
        return count_sections_by_framework(DB_PATH), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


#: Wie viele Abschnitte eine Anfrage höchstens herausgibt (#2087/3).
#: Keine Vorgabe, sondern eine Schranke: ``framework_sections.text`` ist der
#: **Verordnungstext** je Abschnitt, und auf Demo liegen 1848 Abschnitte —
#: unpaginiert sind das 2–7 MB JSON je Aufruf.
SECTIONS_GRENZE = 500


@audit_bp.get('/sections')
@jwt_required()
def list_sections():
    """Abschnitte eines Fragenkatalogs — **mit Pflichtangabe** (#2087/3).

    Bis v8.6.3 gab ein Aufruf ohne Parameter **alle** Abschnitte aller
    Frameworks heraus, jeden mit seinem Verordnungstext. Die Route hat im
    Frontend keinen Aufrufer (dort läuft nur ``/sections/count``), war aber
    für jedes angemeldete Konto erreichbar.

    Die Zahl gibt es weiter ohne Angabe: ``count_sections_by_framework`` ist
    die vorhandene Antwort auf „wie viele?", und dafür braucht niemand den
    Text. Für **Inhalte** ist das Framework jetzt Pflicht, dazu
    ``limit``/``offset`` mit Schranke.
    """
    try:
        fw_q = request.args.get('framework', '')
        frameworks = [f.strip() for f in fw_q.split(',') if f.strip()] or None
        if not frameworks:
            return {'error': 'framework ist Pflicht — ohne Angabe gäbe diese '
                             'Route alle Abschnitte aller Frameworks samt '
                             'Verordnungstext heraus. Die reine Anzahl liefert '
                             'GET /sections/count.',
                    'code': 'framework-pflicht'}, 400
        try:
            grenze = min(int(request.args.get('limit') or SECTIONS_GRENZE),
                         SECTIONS_GRENZE)
            ab = max(int(request.args.get('offset') or 0), 0)
        except (TypeError, ValueError):
            return {'error': 'limit/offset müssen Zahlen sein'}, 400
        secs = fetch_sections(DB_PATH, frameworks)
        # Geschnitten wird hier und nicht in der Abfrage: ``fetch_sections``
        # hat vier weitere Aufrufer, und ein LIMIT in der gemeinsamen Funktion
        # würde ihnen stillschweigend Abschnitte wegnehmen (#1805/#1870).
        return {'items': secs[ab:ab + grenze], 'total': len(secs),
                'limit': grenze, 'offset': ab}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.post('/sections/ingest')
@jwt_required()
def ingest_sections_endpoint():
    """Manuelle Sections-Ingest. Body: { framework, doc_name, sections: [{section_ref, title, text}] }"""
    try:
        data = request.json or {}
        fw = (data.get('framework') or '').strip()
        doc_name = (data.get('doc_name') or '').strip()
        sections = data.get('sections') or []
        if not fw or not doc_name:
            return {'error': '"framework" und "doc_name" sind Pflicht'}, 400
        if not isinstance(sections, list) or not sections:
            return {'error': '"sections" muss nicht-leere Liste sein'}, 400
        n = ingest_sections(DB_PATH, fw, doc_name, sections)
        return {'ok': True, 'inserted': n}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


# ============================================================
# Prompt-Generierung (Fragen) — Kern-Feature
# ============================================================

@audit_bp.post('/<path:project_name>/fragen/prompt')
@jwt_required()
def build_fragen_prompt(project_name: str):
    """Erstellt ChatGPT-Prompt(s) zur Fragen-Generierung.

    Body: { batch_size: 15, test_mode: false }
    Returns: { prompts: [{framework, content, filename}] }
    """
    try:
        projekt = load_project(DB_PATH, project_name)
        if not projekt:
            return {'error': _md.nicht_gefunden('projekt')}, 404
        data = request.json or {}
        batch_size = int(data.get('batch_size', 15))
        test_mode = bool(data.get('test_mode', False))

        from gutachten.prompts import _build_fragen_prompt, _pick_representative_sections
        from gutachten.config import load_config, cfg_get

        frameworks = projekt.get('frameworks') or []
        if not frameworks:
            return {'error': _md.m('projektHatKeineFrameworksErstFrameworksB')}, 400

        cfg = load_config()
        header = cfg_get(cfg, 'prompt.fragen_header', '')
        bewertung_skala = cfg_get(cfg, 'prompt.bewertung_skala', [])
        effective_batch = 5 if test_mode else batch_size

        # #2133: Fragenzahl je Norm aus der Empfehlung (`verteilung`), sonst
        # gleichmäßig `effective_batch`. Eine Norm mit 0 wird übersprungen —
        # die Empfehlung kann einer gewählten Norm bewusst keine Frage geben.
        audit_frage = _audit_frage(projekt)
        counts: Dict[str, int] = {}
        for v in (data.get('verteilung') or []):
            if isinstance(v, dict) and v.get('framework'):
                try:
                    counts[str(v['framework'])] = max(0, int(v.get('anzahl') or 0))
                except (TypeError, ValueError):
                    continue
        if test_mode:
            counts = {fw: min(n, 5) for fw, n in counts.items()}

        def _fw_count(fw: str) -> int:
            return counts.get(fw, effective_batch) if counts else effective_batch

        kontext_cap = min(50, max([effective_batch] + list(counts.values()) + [1]))
        sections = fetch_sections(DB_PATH, frameworks)
        representative = _pick_representative_sections(
            sections, frameworks, max_per_framework=kontext_cap,
        )

        prompts = []
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        for fw in frameworks:
            fw_count = _fw_count(fw)
            if counts and fw_count <= 0:
                continue  # Empfehlung: diese Norm trägt zur Audit-Frage nichts bei
            fw_sections = [s for s in representative if s.get('framework') == fw]
            content = _build_fragen_prompt(
                projekt_name=project_name,
                pruefungsfokus=projekt.get('pruefungsfokus', ''),
                frameworks=[fw],
                sections=fw_sections,
                batch_size=fw_count,
                header=header,
                bewertung_skala=bewertung_skala,
                audit_frage=audit_frage,
            )
            safe_proj = ''.join(c if c.isalnum() or c in '-_' else '_' for c in project_name)
            safe_fw = fw.replace('/', '_')
            prompts.append({
                'framework': fw,
                'content': content,
                'filename': f'Fragebogen_{safe_proj}_{safe_fw}_{ts}.md',
                'section_count': len(fw_sections),
            })
        current_app.logger.info('Gutachten Prompt-Build: projekt=%r %d Prompts (%d Sections gesamt)',
                                project_name, len(prompts), len(sections))
        return {'prompts': prompts, 'frameworks': frameworks, 'sections_total': len(sections)}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.post('/<path:project_name>/fragen/import')
@jwt_required()
def import_fragen_from_chatgpt(project_name: str):
    """Importiert ChatGPT-JSON-Antwort als Fragen.

    Body: { raw: '<chatgpt-text>', replace: true|false (default false=append), source_file: '<optional>' }
    """
    try:
        if not load_project(DB_PATH, project_name):
            return {'error': _md.nicht_gefunden('projekt')}, 404
        data = request.json or {}
        raw = data.get('raw') or ''
        if not raw:
            return {'error': 'Feld "raw" mit der ChatGPT-Antwort ist Pflicht'}, 400
        replace = bool(data.get('replace', False))
        source_file = data.get('source_file', 'manual')

        from gutachten.prompts import validate_fragen_payload
        import re

        try:
            obj = json.loads(raw)
        except Exception:
            m = re.search(r'```json\s*([\[\{].*?[\]\}])\s*```', raw, re.DOTALL)
            if m:
                obj = json.loads(m.group(1))
            else:
                m = re.search(r'(\[.*\])', raw, re.DOTALL)
                if not m:
                    return {'error': 'Keine JSON-Liste in der Antwort gefunden'}, 400
                obj = json.loads(m.group(1))

        try:
            fragen = validate_fragen_payload(obj)
        except ValueError as e:
            return {'error': f'Validierung fehlgeschlagen: {e}'}, 400

        for f in fragen:
            f['source_file'] = source_file

        if replace:
            save_questions(DB_PATH, project_name, fragen)
            n = len(fragen)
        else:
            n = append_questions(DB_PATH, project_name, fragen)

        # #1836/E5: Herkunft der importierten Fragen festhalten. Die
        # Objektart `audit_question` war in `ARTEN` deklariert und wurde
        # **nie** geschrieben — obwohl ein importierter Fragebogen genau das
        # ist: KI-erzeugter Inhalt in der Akte. Ohne Vermerk wüsste später
        # niemand mehr, dass die Fragen nicht von einem Auditor stammen.
        #
        # **Ohne** `uebernommen_von`: Der Import ist kein Lesen. Wer einen
        # Fragebogen einfügt, hat nicht jede einzelne Frage fachlich geprüft
        # — anders als bei der Gruppenübernahme in #1773, wo der Akt selbst
        # die Prüfung ist. Die Einträge bleiben also ungeprüft.
        try:
            from gutachten.db import load_questions
            from shared.ki_herkunft import vermerken_viele
            alle = load_questions(DB_PATH, project_name) or []
            betroffen = alle if replace else alle[-n:] if n else []
            vermerken_viele('compliance_audit', project_name, 'audit_question',
                            [str(q.get('id')) for q in betroffen],
                            provider=str(data.get('provider') or 'copy-paste'))
        except Exception:  # noqa: BLE001 — darf den Import nicht verwerfen
            current_app.logger.warning('KI-Herkunft der Fragen nicht vermerkt',
                                       exc_info=True)

        current_app.logger.info('Gutachten Fragen-Import: projekt=%r imported=%d (replace=%s)',
                                project_name, n, replace)
        return {'ok': True, 'imported': n}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


# ============================================================
# Fragenzahl-Empfehlung zur Audit-Frage (#2133)
# ============================================================

def _section_info(frameworks: list) -> list:
    """Je Framework ``{framework, count, titel}`` für die Empfehlung.

    Gibt der KI einen Überblick, welches Normmaterial vorliegt, ohne den ganzen
    Normtext in den Prompt zu heben.
    """
    sections = fetch_sections(DB_PATH, frameworks) or []
    nach_fw: Dict[str, Dict[str, Any]] = {
        str(fw): {'framework': str(fw), 'count': 0, 'titel': []} for fw in frameworks}
    for s in sections:
        fw = str(s.get('framework') or '')
        eintrag = nach_fw.get(fw)
        if eintrag is None:
            continue
        eintrag['count'] += 1
        if len(eintrag['titel']) < 6:
            t = (s.get('title') or s.get('section_ref') or '').strip()
            if t:
                eintrag['titel'].append(t)
    return [nach_fw[str(fw)] for fw in frameworks if str(fw) in nach_fw]


@audit_bp.post('/<path:project_name>/fragen/empfehlung/prompt')
@jwt_required()
def fragen_empfehlung_prompt(project_name: str):
    """Prompt für die Empfehlung, wie viele Fragen die Audit-Frage braucht.

    Body: {}  — die Audit-Frage und die Normen stehen am Projekt.
    """
    try:
        projekt = load_project(DB_PATH, project_name)
        if not projekt:
            return {'error': _md.nicht_gefunden('projekt')}, 404
        frameworks = projekt.get('frameworks') or []
        if not frameworks:
            return {'error': _md.m('projektHatKeineFrameworksErstFrameworksB')}, 400
        projekt = dict(projekt)
        projekt['audit_frage'] = _audit_frage(projekt)
        if not projekt['audit_frage']:
            return {'error': 'Keine Audit-Frage hinterlegt'}, 400

        from compliance_audit.frageplan import build_empfehlung_prompt
        prompt = build_empfehlung_prompt(projekt, _section_info(frameworks))
        return {'prompt': prompt, 'frameworks': frameworks}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@audit_bp.post('/<path:project_name>/fragen/empfehlung/import')
@jwt_required()
def fragen_empfehlung_import(project_name: str):
    """KI-Antwort zur Fragenzahl parsen und absichern.

    Body: { response | raw | text: '<ki-text>' }
    Returns: { empfehlung: {gesamt, verteilung, begruendung} }
    """
    try:
        projekt = load_project(DB_PATH, project_name)
        if not projekt:
            return {'error': _md.nicht_gefunden('projekt')}, 404
        body = request.get_json(silent=True) or {}
        roh = body.get('response') or body.get('raw') or body.get('text') or ''
        if not str(roh).strip():
            return {'error': 'Feld "response" fehlt'}, 400

        from compliance_audit.frageplan import parse_empfehlung_response
        try:
            empfehlung = parse_empfehlung_response(str(roh), projekt.get('frameworks') or [])
        except (ValueError, TypeError) as e:
            return {'error': f'Antwort nicht lesbar: {e}'}, 400
        return {'empfehlung': empfehlung}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


# ============================================================
# Auditbericht
# ============================================================

@audit_bp.post('/<path:project_name>/bericht/prompt')
@jwt_required()
def bericht_prompt(project_name: str):
    """Prompt fuer den Auditbericht (#1723)."""
    try:
        projekt = load_project(DB_PATH, project_name)
        if not projekt:
            return {'error': _md.nicht_gefunden('projekt')}, 404

        questions = load_questions(DB_PATH, project_name)
        if not questions:
            return {'error': _md.m('keineFragenVorhandenErstFragenGenerieren')}, 400

        # #1723: Eigener Auditbericht-Prompt. Vorher lief das ueber
        # gutachten.prompts._build_gutachten_prompt — mit einer Signatur, die nicht
        # mehr zur Aufrufstelle passte (TypeError: unexpected keyword argument
        # 'pruefungsfokus') und damit HTTP 500. Fachlich war es ohnehin falsch:
        # hier entsteht ein Auditbericht, kein Gutachten.
        from compliance_audit.prompts import build_bericht_prompt

        content = build_bericht_prompt(projekt, questions, _status_fuer(project_name),
                                       audit_frage=_audit_frage(projekt))
        return {
            'prompt': content,
            'questions_count': len(questions),
            'frameworks': projekt.get('frameworks', []),
        }, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.post('/<path:project_name>/bericht/import')
@jwt_required()
def bericht_import(project_name: str):
    """KI-Antwort zum Auditbericht uebernehmen und als Entwurf ablegen."""
    try:
        if not load_project(DB_PATH, project_name):
            return {'error': _md.nicht_gefunden('projekt')}, 404
        data = request.json or {}
        raw = data.get('raw') or ''
        if not raw:
            return {'error': 'Feld "raw" ist Pflicht'}, 400

        # #1723: Eigener Parser (tolerant gegen ```json-Rahmen und Beitext) und
        # eigenes Pflichtfeld-Set. Das Zielschema bleibt unveraendert, damit
        # /bericht/export (DOCX) weiter funktioniert.
        from compliance_audit.prompts import parse_bericht_response

        try:
            payload = parse_bericht_response(raw)
        except ValueError as e:
            return {'error': f'Antwort nicht lesbar: {e}'}, 400

        save_gutachten_draft(DB_PATH, project_name, json.dumps(payload, ensure_ascii=False))
        return {'ok': True, 'draft': payload}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.get('/<path:project_name>/bericht/draft')
@jwt_required()
def get_draft(project_name: str):
    try:
        if not load_project(DB_PATH, project_name):
            return {'error': _md.nicht_gefunden('projekt')}, 404
        s = load_gutachten_draft(DB_PATH, project_name)
        if not s:
            return {'draft': None}, 200
        try:
            return {'draft': json.loads(s)}, 200
        except Exception:
            return {'draft': None, 'raw': s}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.put('/<path:project_name>/bericht/draft')
@jwt_required()
def save_draft(project_name: str):
    try:
        if not load_project(DB_PATH, project_name):
            return {'error': _md.nicht_gefunden('projekt')}, 404
        body = request.json or {}
        save_gutachten_draft(DB_PATH, project_name, json.dumps(body, ensure_ascii=False))
        return {'ok': True}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


# ============================================================
# Export
# ============================================================

@audit_bp.get('/<path:project_name>/fragebogen/export')
@jwt_required()
def export_fragebogen_endpoint(project_name: str):
    try:
        projekt = load_project(DB_PATH, project_name)
        if not projekt:
            return {'error': _md.nicht_gefunden('projekt')}, 404
        questions = load_questions(DB_PATH, project_name)
        if not questions:
            return {'error': 'Keine Fragen vorhanden'}, 400

        from gutachten.io_xlsx import export_fragebogen, fragebogen_filename
        out_dir = workspace_tmpdir('gutachten_xlsx_')
        path = out_dir / fragebogen_filename(project_name)
        export_fragebogen(
            questions=questions,
            out_path=path,
            projekt_name=project_name,
            frameworks=projekt.get('frameworks', []),
        )
        return send_file(str(path), as_attachment=True, download_name=path.name)
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@audit_bp.post('/<path:project_name>/bericht/export')
@jwt_required()
def export_gutachten_endpoint(project_name: str):
    try:
        if not load_project(DB_PATH, project_name):
            return {'error': _md.nicht_gefunden('projekt')}, 404
        body = request.json or {}
        draft = body if body else None
        if not draft:
            s = load_gutachten_draft(DB_PATH, project_name)
            if not s:
                return {'error': 'Kein Gutachten-Entwurf vorhanden'}, 400
            draft = json.loads(s)

        from gutachten.gutachten_gen import generate_gutachten_from_dict
        out_dir = workspace_tmpdir('gutachten_docx_')
        path = generate_gutachten_from_dict(
            payload=draft,
            projekt_name=project_name,
            db_path=DB_PATH,
            out_dir=out_dir,
        )
        return send_file(str(path), as_attachment=True, download_name=path.name)
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


# ============================================================
# Excel-Import (ausgefüllter Fragebogen)
# ============================================================

@audit_bp.post('/<path:projekt_name>/fragebogen/import')
@jwt_required()
def import_fragebogen_endpoint(projekt_name: str):
    """Excel-Fragebogen importieren (multipart/form-data, Feld 'file')."""
    if not load_project(DB_PATH, projekt_name):
        return {'error': _md.nicht_gefunden('projekt')}, 404
    f = request.files.get('file')
    if not f or not f.filename:
        return {'error': 'Datei-Feld "file" fehlt'}, 400
    if not f.filename.lower().endswith('.xlsx'):
        return {'error': _md.m('nurXlsxWirdUnterstutzt')}, 400

    tmp_dir = workspace_tmpdir('gutachten_import_')
    try:
        tmp_path = tmp_dir / 'upload.xlsx'
        f.save(str(tmp_path))
        # #743 (WP-10): Magic-Byte- + Zip-Bomb-Prüfung vor dem Parsen.
        from shared.upload_validation import validate_upload_file
        validate_upload_file(tmp_path, suffix='.xlsx')
        from gutachten.io_xlsx import import_fragebogen as do_import
        _detected_name, items = do_import(tmp_path)
        rows = [
            {
                'framework': getattr(q, 'framework', ''),
                'section_ref': getattr(q, 'section_ref', ''),
                'thema': getattr(q, 'thema', ''),
                'frage': getattr(q, 'frage', ''),
                'antwort': getattr(q, 'antwort', ''),
                'bewertung': getattr(q, 'bewertung', ''),
                'kommentar': getattr(q, 'kommentar', ''),
                'source_file': f.filename,
            }
            for q in items
        ]
        if rows:
            save_questions(DB_PATH, projekt_name, rows)
        return {'imported': len(rows)}, 200
    except ValueError as e:
        return {'error': str(e)}, 400
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ============================================================
# Wasserstandsmeldung (v7.4.0)
# Die Compliance-Stufe wird BERECHNET (compliance_audit.status), nicht von der KI
# vergeben — sie ist eine Zusage an den Kunden und muss reproduzierbar sein.
# Die KI formuliert nur den Text zur feststehenden Stufe.
# ============================================================

def _aktueller_nutzer() -> str:
    """Lesbare Person für die Herkunft einer Wasserstandsmeldung (best effort).

    #1783: Hier stand zuletzt ``user-001`` im Vermerk „überarbeitet von …" —
    dieselbe Verwechslung wie beim Prüfvermerk in #1765. Das Feld beantwortet
    die Frage „wer verantwortet diesen Text?", und eine interne Kennung
    beantwortet sie nicht. Im Audit-Trail bleibt die ID der stabile Schlüssel.
    """
    try:
        claims = get_jwt() or {}
    except Exception:  # noqa: BLE001 — ohne JWT-Kontext (Tests) einfach leer
        return ''
    anzeige = claims.get('display_name')
    if isinstance(anzeige, str) and anzeige.strip():
        return anzeige.strip()
    for key in ('email', 'username', 'sub'):
        wert = claims.get(key)
        if isinstance(wert, str) and wert:
            return wert
        if isinstance(wert, dict) and wert.get('email'):
            return str(wert['email'])
    return ''


def _status_fuer(project_name: str, *, luecken_limit: int = 0,
                 modus: str | None = None) -> Dict[str, Any]:
    if modus is None:
        modus = _audit_modus(load_project(DB_PATH, project_name) or {})
    return build_status(load_questions(DB_PATH, project_name),
                        luecken_limit=luecken_limit, modus=modus)


@audit_bp.get('/<path:project_name>/status')
@jwt_required()
def audit_status(project_name: str):
    """Berechneter Compliance-Stand — ohne KI, jederzeit live abrufbar."""
    try:
        if not load_project(DB_PATH, project_name):
            return {'error': _md.nicht_gefunden('projekt')}, 404
        return jsonify(_status_fuer(project_name)), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@audit_bp.put('/questions/<int:question_id>/erfuellung')
@jwt_required()
def set_question_erfuellung(question_id: int):
    """Kanonische Erfüllung einer Frage setzen (Basis der Stufenberechnung)."""
    try:
        body = request.get_json(silent=True) or {}
        wert = str(body.get('erfuellung') or '')
        if wert not in ERFUELLUNG:
            return {'error': _md.m('ungultigeErfullung'), 'erlaubt': list(ERFUELLUNG)}, 400
        if not audit_db.set_erfuellung(DB_PATH, question_id, wert):
            return {'error': _md.m('ungultigeErfullung')}, 400
        return {'id': question_id, 'erfuellung': wert, 'saved': True}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@audit_bp.post('/<path:project_name>/erfuellung/backfill')
@jwt_required()
def backfill_erfuellung_endpoint(project_name: str):
    """Erfüllung aus der alten Freitext-Bewertung ableiten (Projekte vor v7.4.0).

    Überschreibt keine bereits gesetzten Werte.
    """
    try:
        if not load_project(DB_PATH, project_name):
            return {'error': _md.nicht_gefunden('projekt')}, 404
        n = audit_db.backfill_erfuellung(DB_PATH, project_name)
        return {'uebernommen': n, 'status': _status_fuer(project_name)}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@audit_bp.post('/<path:project_name>/wasserstand/prompt')
@jwt_required()
def wasserstand_prompt(project_name: str):
    """Prompt für die Wasserstandsmeldung (Copy/Paste-Weg)."""
    try:
        projekt = load_project(DB_PATH, project_name)
        if not projekt:
            return {'error': _md.nicht_gefunden('projekt')}, 404
        modus = _audit_modus(projekt)
        status = _status_fuer(project_name, luecken_limit=40, modus=modus)
        fragen = load_questions(DB_PATH, project_name) if modus == 'freie_frage' else None
        return {'prompt': build_status_prompt(
                    projekt, status, audit_frage=_audit_frage(projekt),
                    modus=modus, fragen=fragen),
                'status': status}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@audit_bp.post('/<path:project_name>/wasserstand/import')
@jwt_required()
def wasserstand_import(project_name: str):
    """KI-Antwort übernehmen und als Wasserstandsmeldung ablegen."""
    try:
        projekt = load_project(DB_PATH, project_name)
        if not projekt:
            return {'error': _md.nicht_gefunden('projekt')}, 404
        body = request.get_json(silent=True) or {}
        roh = body.get('response') or body.get('text') or ''
        if not str(roh).strip():
            return {'error': 'Feld "response" fehlt'}, 400
        try:
            ki = parse_status_response(str(roh))
        except (ValueError, TypeError) as e:
            return {'error': f'Antwort nicht lesbar: {e}'}, 400
        # Neu rechnen statt dem Client zu glauben — die Stufe ist unsere Aussage.
        status = _status_fuer(project_name, luecken_limit=40)
        rid = audit_db.save_wasserstand(
            DB_PATH, project_name, status=status, ki=ki,
            provider=str(body.get('provider') or 'copy-paste'),
            erstellt_von=_aktueller_nutzer())
        return {'id': rid, 'status': status, 'ki': ki}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@audit_bp.post('/<path:project_name>/wasserstand/stream')
@jwt_required()
def wasserstand_stream(project_name: str):
    """Wasserstandsmeldung direkt über den KI-Provider (SSE, #1366/#1519)."""
    try:
        projekt = load_project(DB_PATH, project_name)
        if not projekt:
            return {'error': _md.nicht_gefunden('projekt')}, 404
        modus = _audit_modus(projekt)
        status = _status_fuer(project_name, luecken_limit=40, modus=modus)
        fragen = load_questions(DB_PATH, project_name) if modus == 'freie_frage' else None
        prompt = build_status_prompt(projekt, status, audit_frage=_audit_frage(projekt),
                                     modus=modus, fragen=fragen)
        nutzer = _aktueller_nutzer()

        def _finalize(text: str, provider: str = '') -> Dict[str, Any]:
            try:
                ki = parse_status_response(text)
            except (ValueError, TypeError):
                return {'error': _md.m('antwortNichtLesbar'), 'saved': False}
            rid = audit_db.save_wasserstand(
                DB_PATH, project_name, status=status, ki=ki,
                provider=provider or 'ki', erstellt_von=nutzer)
            return {'id': rid, 'status': status, 'ki': ki, 'saved': True}

        from compliance_audit.prompts import SYSTEM_PROMPT, FREIE_FRAGE_SYSTEM
        from shared.sse import stream_ai_sse
        system = FREIE_FRAGE_SYSTEM if modus == 'freie_frage' else SYSTEM_PROMPT
        return stream_ai_sse(system, prompt, finalize=_finalize,
                             force_json=True, temperature=0.2, num_predict=4096)
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@audit_bp.get('/<path:project_name>/wasserstand')
@jwt_required()
def wasserstand_list(project_name: str):
    """Verlauf der Wasserstandsmeldungen (neueste zuerst)."""
    try:
        if not load_project(DB_PATH, project_name):
            return {'error': _md.nicht_gefunden('projekt')}, 404
        return jsonify(audit_db.list_wasserstand(DB_PATH, project_name)), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@audit_bp.put('/<path:project_name>/wasserstand/<int:report_id>')
@jwt_required()
def wasserstand_bearbeiten(project_name: str, report_id: int):
    """Den formulierten Text einer Meldung überarbeiten (#1783).

    Der gerechnete Stand bleibt unberührt — überarbeitet wird nur, was
    formuliert wurde. Ohne diesen Weg war die Aufforderung „fachlich zu prüfen"
    eine Sackgasse: Prüfen hieß neu erzeugen lassen.
    """
    try:
        w = audit_db.load_wasserstand(DB_PATH, report_id)
        if not w or w.get('project_name') != project_name:
            return {'error': 'Nicht gefunden'}, 404
        body = request.json or {}
        ki = body.get('ki') if isinstance(body.get('ki'), dict) else body
        aktualisiert = audit_db.update_wasserstand_text(
            DB_PATH, report_id, ki,
            von=_aktueller_nutzer() or str(get_jwt_identity() or ''))
        try:
            from shared.audit import audit_event
            audit_event('compliance_audit.wasserstand.bearbeitet',
                        module='compliance_audit',
                        details={'projekt': project_name, 'report_id': report_id})
        except Exception:  # noqa: BLE001 — der Revisionseintrag darf nichts blockieren
            pass
        return jsonify(aktualisiert), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path,
                                     type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500

@audit_bp.get('/<path:project_name>/wasserstand/<int:report_id>')
@jwt_required()
def wasserstand_detail(project_name: str, report_id: int):
    """Eine Wasserstandsmeldung samt gerechnetem Stand und KI-Text."""
    try:
        w = audit_db.load_wasserstand(DB_PATH, report_id)
        if not w or w.get('project_name') != project_name:
            return {'error': 'Nicht gefunden'}, 404
        return jsonify(w), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


# #1835: Gespeicherte Prompt-Hinweise (Wasserstand, Auditbericht). Unter dem
# Modul-Prefix, damit authz und Firmen-ACL greifen — und mit dem
# Pfad-Parameter `projekt_name`, den der ACL-Resolver erwartet. Die übrigen
# Audit-Routen schreiben `project_name`; das ist Bestand aus #1713 und wird
# hier nicht mitgeändert.
from shared.prompt_hinweise_api import register_routes as _register_prompt_hinweise  # noqa: E402
from shared import meldungen as _md
_register_prompt_hinweise(audit_bp, "compliance_audit")
