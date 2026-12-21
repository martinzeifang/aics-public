"""Gutachten Module API — vollständige CRUD: Projekte, Fragen, Sections, Prompt-Generierung,
ChatGPT-Antwort-Import, Gutachten-Generierung + Export."""

import shutil
import json
from pathlib import Path
from typing import Any, Dict

from server.api.workspace_tmp import workspace_tmpdir
from flask import current_app, Blueprint, request, jsonify, send_file
from flask_jwt_extended import jwt_required
from server.models.permission import require_permission, Permission  # #969

# Projekte/Fragen/Sections des Compliance-Audits liegen seit v7.4.0 in
# server/api/compliance_audit.py — hier bleibt nur die Gutachten-Seite.
from gutachten.db import ensure_db
from datetime import datetime

from shared.html_sanitize import sanitize_html

# Rich-Text-Felder, die als HTML gespeichert + per v-html gerendert werden.
# Server-seitige Sanitisierung als Defense-in-Depth (Issue #740, WP-07).
_HTML_TEXT_FIELDS = (
    'beschreibung_text',
    'soll_text',
    'ist_text',
    'kausalitaet_text',
    'bewertung_text',
)


def _sanitize_html_fields(body: Dict[str, Any]) -> Dict[str, Any]:
    """Bereinige bekannte Rich-Text-HTML-Felder im Request-Body (XSS-Härtung)."""
    for field in _HTML_TEXT_FIELDS:
        if field in body and isinstance(body[field], str):
            body[field] = sanitize_html(body[field])
    return body


gutachten_bp = Blueprint('gutachten', __name__, url_prefix='/api/gutachten')

DB_PATH = Path('data/db/gutachten.sqlite')

# DB sicherstellen
try:
    ensure_db(DB_PATH)
except Exception:
    pass


# ============================================================
# Feld-Allowlists für Gerichts-Schreib-Endpunkte (#743, WP-10)
# Statt ungefiltertes **body in die DB-Save-Funktionen zu spritzen, werden nur
# bekannte Felder übernommen (Mass-Assignment-Schutz, OWASP A03/A04, ASVS V5).
# ============================================================

_GERICHTS_PROJEKT_FIELDS = (
    'name', 'gutachten_art', 'gericht', 'kammer', 'aktenzeichen',
    'klaeger_name', 'klaeger_anwalt', 'beklagter_name', 'beklagter_anwalt',
    'beweisbeschluss_datum', 'auftraggeber', 'auftrags_art', 'auftrags_datum',
    'auftrags_nummer', 'thema', 'vertraulichkeit',
    'sv_name', 'sv_zertifizierung', 'sv_anschrift', 'sv_kontakt',
    'erstellt_von', 'status', 'meta',
)
_GERICHTS_BEWEISFRAGE_FIELDS = (
    'id', 'projekt_name', 'nr', 'frage_text', 'antwort_text', 'antwort_kurz',
    'referenz_beurteilung_ids', 'autor_pruefer_id',  # #2109
)
_GERICHTS_BEFUND_FIELDS = (
    'id', 'projekt_name', 'nr', 'titel', 'beschreibung_text', 'methode',
    'werkzeug_name', 'werkzeug_version', 'asset_ids', 'erhebung_datum',
    'erhebung_ort', 'zeugen_text', 'non_liquet', 'non_liquet_grund',
    'autor_pruefer_id',  # #2109
    'beweisfrage_id', 'weitere_beweisfrage_ids', 'reihenfolge',  # #2271
)
_GERICHTS_BEURTEILUNG_FIELDS = (
    'id', 'projekt_name', 'nr', 'titel', 'befund_ids', 'norm_referenz',
    'soll_text', 'ist_text', 'kausalitaet_text', 'bewertung_text',
    'non_liquet', 'non_liquet_grund', 'autor_pruefer_id',  # #2109
    'beweisfrage_id', 'weitere_beweisfrage_ids', 'reihenfolge',  # #2271
)
# #2108/#2110/#2112 — Mehr-Prüfer-Verfahren
_GERICHTS_PRUEFER_FIELDS = (
    'id', 'projekt_name', 'gutachter_profil_id', 'name', 'rolle',
    'benutzer_id', 'aktiv',
)
_GERICHTS_ITEMREVIEW_FIELDS = (
    'id', 'projekt_name', 'objekt_art', 'objekt_id', 'reviewer_pruefer_id',
    'status', 'kommentar',
)
_GERICHTS_NORM_FIELDS = (
    'id', 'projekt_name', 'norm_id', 'norm_titel', 'version', 'quelle', 'notiz',
)
_GERICHTS_ASSET_FIELDS = (
    'id', 'projekt_name', 'bezeichnung', 'sha256', 'akquisitions_utc',
    'akquisitions_ort', 'werkzeug_name', 'werkzeug_version',
    'parteien_anwesend', 'gegengezeichnet_von', 'bemerkungen',
    'original_dateiname',
)
_GERICHTS_VERFAHREN_FIELDS = (
    'id', 'projekt_name', 'ereignis_datum', 'ereignis_typ', 'titel',
    'beschreibung', 'empfaenger',
)


def _allowlist(body: Any, allowed: tuple) -> Dict[str, Any]:
    """Reduziere ein Request-JSON auf erlaubte Felder (Mass-Assignment-Schutz)."""
    if not isinstance(body, dict):
        return {}
    return {k: body[k] for k in allowed if k in body}


# ============================================================
# Phase G0 — Foundation (Sprint ε-A)
# G0-1 Normen-Library | G0-2 Linter | G0-3 Werkzeug-Register | G0-9 Befangenheits-Check
# ============================================================

from gutachten import normen as _normen
from gutachten import linters as _linters
from gutachten import werkzeuge as _werkzeuge
from gutachten import befangenheit as _befangenheit


def _custom_als_katalog(c: dict) -> dict:
    """#2130: eigene Norm im Shape von list_normen()."""
    return {
        'id': c.get('norm_key', ''),
        'titel': c.get('titel', ''),
        'version': c.get('version', ''),
        'domain': c.get('domain', ''),
        'soll_kurz': c.get('soll_kurz', ''),
        'framework': c.get('framework', ''),
        'kategorien_anzahl': 0,
        'eigene': True,
    }


def _alle_normen() -> list[dict]:
    """Built-in-Katalog + eigene Normen (#2130)."""
    try:
        eigene = [_custom_als_katalog(c) for c in _gdb.list_custom_normen(DB_PATH)]
    except Exception:
        eigene = []
    return list(_normen.list_normen()) + eigene


def _norm_aufloesen(norm_id: str) -> dict | None:
    """Norm-ID → {titel, soll_kurz, framework} über Built-in ODER eigene (#2130)."""
    n = _normen.get_norm(norm_id)
    if n:
        return {'titel': n.get('titel', ''), 'soll_kurz': n.get('soll_kurz', ''),
                'framework': n.get('framework', ''), 'norm_id': norm_id}
    c = _gdb.get_custom_norm(DB_PATH, norm_id)
    if c:
        return {'titel': c.get('titel', ''), 'soll_kurz': c.get('soll_kurz', ''),
                'framework': c.get('framework', ''), 'norm_id': norm_id}
    return None


@gutachten_bp.get('/normen')
@jwt_required()
def normen_list():
    """G0-1 — Liste aller Normen (Kurz-Index) inkl. eigener Normen (#2130)."""
    return jsonify({'normen': _alle_normen()})


@gutachten_bp.get('/custom-normen')
@jwt_required()
def custom_normen_list():
    return jsonify({'normen': _gdb.list_custom_normen(DB_PATH)})


@gutachten_bp.post('/custom-normen')
@jwt_required()
def custom_normen_save():
    body = request.get_json(silent=True) or {}
    try:
        return jsonify(_gdb.save_custom_norm(DB_PATH, **body)), 201
    except ValueError as e:
        return jsonify({'error': str(e)}), 400


@gutachten_bp.put('/custom-normen/<int:nid>')
@jwt_required()
def custom_normen_update(nid: int):
    body = request.get_json(silent=True) or {}
    body['id'] = nid
    try:
        return jsonify(_gdb.save_custom_norm(DB_PATH, **body))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400


@gutachten_bp.delete('/custom-normen/<int:nid>')
@jwt_required()
def custom_normen_delete(nid: int):
    _gdb.delete_custom_norm(DB_PATH, nid)
    return '', 204


@gutachten_bp.get('/normen/<norm_id>')
@jwt_required()
def normen_detail(norm_id: str):
    """G0-1 — Voll-Detail einer Norm inkl. Kategorien + Sub-Merkmale."""
    n = _normen.get_norm(norm_id)
    if not n:
        return jsonify({'error': f'Norm "{norm_id}" nicht gefunden'}), 404
    return jsonify(n)


@gutachten_bp.get('/normen/<norm_id>/<kategorie_id>/<sub_id>')
@jwt_required()
def normen_sub_merkmal(norm_id: str, kategorie_id: str, sub_id: str):
    """G0-1 — Einzelnes Sub-Merkmal (für Beurteilungs-Referenzen)."""
    sm = _normen.get_sub_merkmal(norm_id, sub_id)
    if not sm:
        return jsonify({'error': _md.nicht_gefunden('subMerkmal')}), 404
    return jsonify(sm)


@gutachten_bp.get('/normen/status')
@jwt_required()
def normen_status():
    """#2128: Je Katalog-Norm, ob ein lizenzierter Normtext hinterlegt ist.

    ``volltext_abschnitte`` > 0 → über die Framework-Bibliothek (Admin →
    Einstellungen) wurde ein Normtext-PDF hochgeladen und eingelesen; die
    KI-Recherche nutzt ihn dann als belegbaren Normtext. Sonst nur Orientierung.
    """
    try:
        from gutachten.db import count_sections_by_framework
        counts = count_sections_by_framework(DB_PATH)
    except Exception:
        counts = {}
    out = []
    for n in _alle_normen():
        fw = n.get('framework', '')
        out.append({
            'id': n['id'], 'titel': n['titel'], 'framework': fw,
            'eigene': bool(n.get('eigene')),
            'volltext_abschnitte': int(counts.get(fw, 0)) if fw else 0,
        })
    return jsonify({'normen': out})


@gutachten_bp.get('/normen-search')
@jwt_required()
def normen_search():
    """G0-1 — Volltextsuche."""
    q = (request.args.get('q') or '').strip()
    if not q:
        return jsonify({'results': []})
    return jsonify({'results': _normen.search_normen(q)})


@gutachten_bp.post('/lint')
@jwt_required()
def lint_text():
    """G0-2 — Universal-Linter. Body: {text, context: 'audit'|'gerichts', kind: 'sprache'|'cross_ref'|'anonym'|'alle'}."""
    body = request.get_json(silent=True) or {}
    text = body.get('text') or ''
    context = body.get('context') or 'gerichts'
    kind = body.get('kind') or 'sprache'
    return jsonify({'hints': _linters.lint(text, context=context, kind=kind)})


@gutachten_bp.get('/werkzeuge')
@jwt_required()
def werkzeuge_list():
    """G0-3 — Liste aller Werkzeuge im Register."""
    return jsonify({'werkzeuge': _werkzeuge.list_werkzeuge(DB_PATH)})


@gutachten_bp.post('/werkzeuge')
@jwt_required()
def werkzeuge_create():
    """G0-3 — Neues Werkzeug im Register."""
    body = request.get_json(silent=True) or {}
    name = (body.get('tool_name') or '').strip()
    version = (body.get('version') or '').strip()
    if not name or not version:
        return jsonify({'error': _md.m('toolNameVersionSindPflichtfelder')}), 400
    try:
        wid = _werkzeuge.save_werkzeug(
            DB_PATH,
            tool_name=name,
            version=version,
            hersteller=body.get('hersteller', ''),
            zweck=body.get('zweck', ''),
            nachweis_url=body.get('nachweis_url', ''),
            bemerkungen=body.get('bemerkungen', ''),
            erstellt_von=body.get('erstellt_von', ''),
        )
        return jsonify({'id': wid, 'ok': True}), 201
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@gutachten_bp.delete('/werkzeuge/<int:werkzeug_id>')
@jwt_required()
def werkzeuge_delete(werkzeug_id: int):
    """G0-3 — Werkzeug entfernen."""
    _werkzeuge.delete_werkzeug(DB_PATH, werkzeug_id)
    return '', 204


@gutachten_bp.post('/befangenheits-check')
@jwt_required()
def befangenheits_check():
    """G0-9 — Befangenheits-Warnung. Body: {firma, system, partei_namen[], sv_user}."""
    body = request.get_json(silent=True) or {}
    firma = (body.get('firma') or '').strip()
    system = (body.get('system') or '').strip()
    parteien = body.get('partei_namen') or []
    sv_user = body.get('sv_user') or ''
    if not firma:
        return jsonify({'error': _md.m('firmaIstPflichtfeld')}), 400
    treffer = _befangenheit.check(DB_PATH, firma=firma, system=system, parteien=parteien)
    risiko = _befangenheit.aggregate_risk(treffer)
    _befangenheit.log_check(DB_PATH, sv_user=sv_user, firma=firma, system=system,
                            treffer_json=json.dumps(treffer, ensure_ascii=False),
                            entscheidung='pending')
    return jsonify({
        'firma': firma,
        'system': system,
        'treffer': treffer,
        'risiko': risiko,
        'empfehlung': _befangenheit.recommendation(risiko),
    })


@gutachten_bp.post('/befangenheits-check/<int:log_id>/entscheidung')
@jwt_required()
def befangenheits_entscheidung(log_id: int):
    """G0-9 — Markiere Entscheidung (annehmen|ablehnen) zu einem Check."""
    body = request.get_json(silent=True) or {}
    entscheidung = body.get('entscheidung', '')
    if entscheidung not in ('annehmen', 'ablehnen', 'offen'):
        return jsonify({'error': _md.m('entscheidungMussAnnehmenAblehnenOffenSei')}), 400
    _befangenheit.update_entscheidung(DB_PATH, log_id, entscheidung)
    return jsonify({'ok': True})


# ============================================================
# ============================================================
# G0-5 Living-Norms-Watcher
# ============================================================
from gutachten import norms_watcher as _norms_watcher


@gutachten_bp.post('/normen/subscribe')
@jwt_required()
def normen_subscribe():
    body = request.get_json(silent=True) or {}
    norm_id = (body.get('norm_id') or '').strip()
    projekt_typ = body.get('projekt_typ', 'gerichts')
    projekt_name = (body.get('projekt_name') or '').strip()
    if not norm_id or not projekt_name:
        return jsonify({'error': _md.m('normIdProjektNameSindPflicht')}), 400
    try:
        _norms_watcher.subscribe(DB_PATH, norm_id, projekt_typ, projekt_name)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify({'ok': True})


@gutachten_bp.post('/normen/unsubscribe')
@jwt_required()
def normen_unsubscribe():
    body = request.get_json(silent=True) or {}
    _norms_watcher.unsubscribe(
        DB_PATH,
        body.get('norm_id', ''),
        body.get('projekt_typ', 'gerichts'),
        body.get('projekt_name', ''),
    )
    return jsonify({'ok': True})


@gutachten_bp.get('/normen/subscriptions')
@jwt_required()
def normen_subscriptions():
    return jsonify({'subscriptions': _norms_watcher.list_subscriptions(
        DB_PATH,
        norm_id=request.args.get('norm_id'),
        projekt_typ=request.args.get('projekt_typ'),
        projekt_name=request.args.get('projekt_name'),
    )})


@gutachten_bp.post('/normen/check-updates')
@jwt_required()
def normen_check_updates():
    updates = _norms_watcher.check_updates(DB_PATH)
    return jsonify({'updates': updates, 'count': len(updates)})


@gutachten_bp.get('/normen/notifications')
@jwt_required()
def normen_notifications():
    only_open = request.args.get('only_open', 'true').lower() == 'true'
    return jsonify({'notifications': _norms_watcher.list_notifications(DB_PATH, only_open=only_open)})


@gutachten_bp.post('/normen/notifications/<int:notif_id>/ack')
@jwt_required()
def normen_notification_ack(notif_id: int):
    _norms_watcher.acknowledge_notification(DB_PATH, notif_id)
    return jsonify({'ok': True})


# ============================================================
# G0-6/7/8 Cross-View + Audit-Kandidaten + Norm-Zitate
# ============================================================
from gutachten import cross_view as _cross_view


@gutachten_bp.get('/firma/<firma>/gutachten')
@jwt_required()
def cross_view_firma(firma: str):
    """G0-7 — alle Gutachten zum Firmen mit Warnung bei Mischbestand."""
    return jsonify(_cross_view.list_gutachten_for_firma(DB_PATH, firma))


@gutachten_bp.get('/firma/<firma>/audit-kandidaten')
@jwt_required()
def cross_view_kandidaten(firma: str):
    """G0-6 — Read-only Liste von Audit-Bewertungs-Lücken als Kandidaten-Anhaltspunkte."""
    system = request.args.get('system', '')
    return jsonify({
        'firma': firma,
        'kandidaten': _cross_view.list_audit_kandidaten(DB_PATH, firma, system),
        'disclaimer': (
            'Die persönliche Tatsachenfeststellung kann nicht delegiert werden (§ 407a Abs. 2 ZPO). '
            'Die hier gelisteten Audit-Inhalte dienen ausschließlich als Anhaltspunkt — '
            'der Sachverständige muss jeden Befund unabhängig neu erheben und formulieren.'
        ),
    })


@gutachten_bp.post('/audit/<audit_projekt>/norm-zitat')
@jwt_required()
def cross_view_link_norm(audit_projekt: str):
    """G0-8 — markiert, dass ein Audit-Bericht eine Norm zitiert (für Living-Norms-Watcher)."""
    body = request.get_json(silent=True) or {}
    norm_id = (body.get('norm_id') or '').strip()
    if not norm_id:
        return jsonify({'error': 'norm_id Pflicht'}), 400
    _cross_view.link_norm_to_audit(DB_PATH, audit_projekt, norm_id, body.get('kategorie_id', ''))
    return jsonify({'ok': True}), 201


@gutachten_bp.get('/audit/<audit_projekt>/norm-zitate')
@jwt_required()
def cross_view_norm_zitate(audit_projekt: str):
    return jsonify({'zitate': _cross_view.list_norm_zitate(DB_PATH, audit_projekt)})


# ============================================================
# Phase G1 — Gerichtsgutachten (DB + DOCX)
# ============================================================
from gutachten import gerichts_db as _gdb
from gutachten import gerichtsgutachten_gen as _ggen


# ─── #2129 Sichtbarkeits-Scoping je Gutachter ───
def _scope_aktiv() -> bool:
    """Admin-Schalter: Gutachter sehen nur ihre Gutachten (Suite-Config)."""
    try:
        from ai_compliance_suite.config import load_config
        return bool((load_config().get('gutachten') or {}).get('scope_by_gutachter'))
    except Exception:
        return False


def _hat_gutachten_override(claims: dict) -> bool:
    """Admins (admin:config) bzw. ein ausdrückliches 'gutachten:all' sehen alles."""
    perms = set(claims.get('permissions') or [])
    if not perms:
        try:
            from server.models.permission import resolve_permissions
            perms = set(resolve_permissions(claims.get('roles') or [],
                                             claims.get('extra_permissions') or []))
        except Exception:
            perms = set()
    return 'admin:config' in perms or 'gutachten:all' in perms


def _scope_benutzer() -> str | None:
    """None = kein Scoping (Override/aus); sonst die Benutzer-ID, auf die gefiltert wird."""
    if not _scope_aktiv():
        return None
    from flask_jwt_extended import get_jwt, get_jwt_identity
    try:
        if _hat_gutachten_override(get_jwt()):
            return None
        return str(get_jwt_identity() or '')
    except Exception:
        return None


@gutachten_bp.before_request
def _gutachter_scope_guard():
    """#2129: Zugriff auf ein einzelnes Gerichtsgutachten nur, wenn eingetragen.

    Greift nur auf projekt-gebundene Routen (``projekt_name`` im Pfad) und nur,
    wenn der Admin-Schalter an ist und das Konto kein Override hat.
    """
    pn = (request.view_args or {}).get('projekt_name')
    # Nur Gerichtsgutachten-Routen (/gerichts/<projekt>/…); die Audit-Brücke
    # (/<projekt>/audit-summary …) betrifft Compliance-Audit-Projekte.
    if not pn or '/gerichts/' not in request.path or not _scope_aktiv():
        return None
    from flask_jwt_extended import verify_jwt_in_request, get_jwt, get_jwt_identity
    try:
        verify_jwt_in_request(optional=True)
    except Exception:
        return None  # Auth-Fehler behandelt die Route selbst
    ident = get_jwt_identity()
    if not ident or _hat_gutachten_override(get_jwt()):
        return None
    if not _gdb.projekt_sichtbar(DB_PATH, pn, str(ident)):
        return jsonify({'error': 'Kein Zugriff auf dieses Gutachten'}), 403
    return None


# ─── Projekte ───
@gutachten_bp.get('/gerichts')
@jwt_required()
def gerichts_list():
    return jsonify({'projekte': _gdb.list_gerichts_projekte(DB_PATH, nur_benutzer=_scope_benutzer())})


@gutachten_bp.get('/gerichts/<path:projekt_name>')
@jwt_required()
def gerichts_get(projekt_name: str):
    p = _gdb.load_gerichts_projekt(DB_PATH, projekt_name)
    if not p:
        return jsonify({'error': _md.m('nichtGefunden')}), 404
    return jsonify(p)


@gutachten_bp.post('/gerichts')
@jwt_required()
def gerichts_create():
    body = _allowlist(request.get_json(silent=True), _GERICHTS_PROJEKT_FIELDS)
    try:
        name = _gdb.save_gerichts_projekt(DB_PATH, **body)
        return jsonify({'name': name, 'ok': True}), 201
    except ValueError as e:
        return jsonify({'error': str(e)}), 400


@gutachten_bp.put('/gerichts/<path:projekt_name>')
@jwt_required()
def gerichts_update(projekt_name: str):
    body = _allowlist(request.get_json(silent=True), _GERICHTS_PROJEKT_FIELDS)
    body['name'] = projekt_name
    existing = _gdb.load_gerichts_projekt(DB_PATH, projekt_name) or {}
    cur_status = existing.get('status', 'in_bearbeitung')
    # #966: Vertraulichkeit nach Finalisierung sperren.
    if ('vertraulichkeit' in body
            and cur_status in ('finalisiert', 'eingereicht')
            and (body.get('vertraulichkeit') or '') != (existing.get('vertraulichkeit') or '')):
        return jsonify({'error': 'vertraulichkeit nach Finalisierung gesperrt',
                        'current_status': cur_status}), 409
    try:
        _gdb.save_gerichts_projekt(DB_PATH, **body)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    # #966: Status-Wechsel auditieren.
    new_status = body.get('status', cur_status)
    if new_status != cur_status:
        try:
            from shared.audit import audit_event
            from flask_jwt_extended import get_jwt_identity
            audit_event('gutachten.status_changed', module='gutachten', outcome='success',
                        details={'projekt': projekt_name, 'alt': cur_status, 'neu': new_status,
                                 'user': get_jwt_identity(), 'user_id': get_jwt_identity()})
        except Exception:
            current_app.logger.exception('Audit gutachten.status_changed fehlgeschlagen')
    return jsonify({'ok': True})


@gutachten_bp.delete('/gerichts/<path:projekt_name>')
@jwt_required()
def gerichts_delete(projekt_name: str):
    _gdb.delete_gerichts_projekt(DB_PATH, projekt_name)
    return '', 204


# ─── Beweisfragen ───
@gutachten_bp.get('/gerichts/<projekt_name>/beweisfragen')
@jwt_required()
def gerichts_beweisfragen_list(projekt_name: str):
    return jsonify({'beweisfragen': _gdb.list_beweisfragen(DB_PATH, projekt_name)})


@gutachten_bp.post('/gerichts/<projekt_name>/beweisfragen')
@jwt_required()
def gerichts_beweisfrage_save(projekt_name: str):
    body = _allowlist(request.get_json(silent=True), _GERICHTS_BEWEISFRAGE_FIELDS)
    body['projekt_name'] = projekt_name
    bid = _gdb.save_beweisfrage(DB_PATH, **body)
    return jsonify({'id': bid, 'ok': True}), 201


@gutachten_bp.delete('/gerichts/beweisfragen/<int:bfid>')
@jwt_required()
def gerichts_beweisfrage_delete(bfid: int):
    _gdb.delete_beweisfrage(DB_PATH, bfid)
    return '', 204


# ─── Befunde ───
@gutachten_bp.get('/gerichts/<projekt_name>/befunde')
@jwt_required()
def gerichts_befunde_list(projekt_name: str):
    return jsonify({'befunde': _gdb.list_befunde(DB_PATH, projekt_name)})


@gutachten_bp.post('/gerichts/<projekt_name>/befunde')
@jwt_required()
def gerichts_befund_save(projekt_name: str):
    body = _allowlist(request.get_json(silent=True), _GERICHTS_BEFUND_FIELDS)
    body['projekt_name'] = projekt_name
    _sanitize_html_fields(body)
    bid = _gdb.save_befund(DB_PATH, **body)
    return jsonify({'id': bid, 'ok': True}), 201


@gutachten_bp.delete('/gerichts/befunde/<int:bid>')
@jwt_required()
def gerichts_befund_delete(bid: int):
    _gdb.delete_befund(DB_PATH, bid)
    return '', 204


# ─── Beurteilungen ───
@gutachten_bp.get('/gerichts/<projekt_name>/beurteilungen')
@jwt_required()
def gerichts_beurteilungen_list(projekt_name: str):
    return jsonify({'beurteilungen': _gdb.list_beurteilungen(DB_PATH, projekt_name)})


@gutachten_bp.post('/gerichts/<projekt_name>/beurteilungen')
@jwt_required()
def gerichts_beurteilung_save(projekt_name: str):
    body = _allowlist(request.get_json(silent=True), _GERICHTS_BEURTEILUNG_FIELDS)
    body['projekt_name'] = projekt_name
    _sanitize_html_fields(body)
    bid = _gdb.save_beurteilung(DB_PATH, **body)
    return jsonify({'id': bid, 'ok': True}), 201


@gutachten_bp.delete('/gerichts/beurteilungen/<int:bid>')
@jwt_required()
def gerichts_beurteilung_delete(bid: int):
    _gdb.delete_beurteilung(DB_PATH, bid)
    return '', 204


# ─── #2271 Reihenfolge innerhalb einer Beweisfrage (▲▼) ───
_MAX_REIHENFOLGE = 2000


@gutachten_bp.post('/gerichts/<projekt_name>/<any(befunde, beurteilungen):art>/reihenfolge')
@jwt_required()
def gerichts_reihenfolge(projekt_name: str, art: str):
    ids = (request.get_json(silent=True) or {}).get('ids') or []
    if not isinstance(ids, list):
        return jsonify({'error': 'ids muss eine Liste von Zahlen sein'}), 400
    # Pentest 8.9.1 F-03 (#2294): je ID ein UPDATE — 20.000 IDs hielten eine
    # DB-Verbindung 49 s. Sortiert wird, was das Gutachten hat; mehr als
    # _MAX_REIHENFOLGE Einträge je Liste gibt es fachlich nicht.
    if len(ids) > _MAX_REIHENFOLGE:
        return jsonify({'error': f'Höchstens {_MAX_REIHENFOLGE} Einträge je Sortierung.'}), 400
    try:
        ids = list(dict.fromkeys(int(x) for x in ids))
    except (TypeError, ValueError):
        return jsonify({'error': 'ids muss eine Liste von Zahlen sein'}), 400
    _gdb.set_reihenfolge(DB_PATH, 'befund' if art == 'befunde' else 'beurteilung',
                         projekt_name, ids)
    return jsonify({'ok': True})


# ─── Assets ───
@gutachten_bp.get('/gerichts/<projekt_name>/assets')
@jwt_required()
def gerichts_assets_list(projekt_name: str):
    return jsonify({'assets': _gdb.list_assets(DB_PATH, projekt_name)})


@gutachten_bp.post('/gerichts/<projekt_name>/assets')
@jwt_required()
def gerichts_asset_save(projekt_name: str):
    body = _allowlist(request.get_json(silent=True), _GERICHTS_ASSET_FIELDS)
    body['projekt_name'] = projekt_name
    aid = _gdb.save_asset(DB_PATH, **body)
    return jsonify({'id': aid, 'ok': True}), 201


@gutachten_bp.delete('/gerichts/assets/<int:aid>')
@jwt_required()
def gerichts_asset_delete(aid: int):
    _gdb.delete_asset(DB_PATH, aid)
    return '', 204


@gutachten_bp.post('/gerichts/sha256')
@jwt_required()
def gerichts_sha256():
    """Berechnet SHA-256 für eine hochgeladene Datei (Multipart)."""
    if 'file' not in request.files:
        return jsonify({'error': _md.m('fileFehlt')}), 400
    data = request.files['file'].read()
    return jsonify({'sha256': _gdb.compute_sha256(data), 'size_bytes': len(data)})


# ─── Verfahrensereignisse ───
@gutachten_bp.get('/gerichts/<projekt_name>/verfahren')
@jwt_required()
def gerichts_verfahren_list(projekt_name: str):
    return jsonify({'ereignisse': _gdb.list_verfahrensereignisse(DB_PATH, projekt_name)})


@gutachten_bp.post('/gerichts/<projekt_name>/verfahren')
@jwt_required()
def gerichts_verfahren_save(projekt_name: str):
    body = _allowlist(request.get_json(silent=True), _GERICHTS_VERFAHREN_FIELDS)
    body['projekt_name'] = projekt_name
    eid = _gdb.save_verfahrensereignis(DB_PATH, **body)
    return jsonify({'id': eid, 'ok': True}), 201


@gutachten_bp.delete('/gerichts/verfahren/<int:eid>')
@jwt_required()
def gerichts_verfahren_delete(eid: int):
    _gdb.delete_verfahrensereignis(DB_PATH, eid)
    return '', 204


@gutachten_bp.put('/gerichts/<projekt_name>/verfahren/reorder')
@jwt_required()
def gerichts_verfahren_reorder(projekt_name: str):
    """#979: manuelle Reihenfolge der Verfahrensereignisse setzen. Body: {ordered_ids:[...]}."""
    body = request.get_json(silent=True) or {}
    ids = body.get('ordered_ids') or []
    if not isinstance(ids, list):
        return jsonify({'error': _md.m('orderedIdsMussEineListeSein')}), 400
    _gdb.reorder_verfahrensereignisse(DB_PATH, projekt_name, [int(x) for x in ids])
    return jsonify({'ok': True})


# ─── DOCX-Export + Validator ───
@gutachten_bp.get('/gerichts/<projekt_name>/validate')
@jwt_required()
def gerichts_validate(projekt_name: str):
    errors = _ggen.validate_pflichtfelder(DB_PATH, projekt_name)
    return jsonify({'errors': errors, 'release_ready': not errors})


@gutachten_bp.get('/gerichts/<path:projekt_name>/docx')
@jwt_required()
def gerichts_docx(projekt_name: str):
    # #956/#967/#968: Export-Optionen (alle Default an).
    def _flag(name):
        return request.args.get(name, 'true').lower() != 'false'
    export_options = {
        'include_anhang': _flag('include_anhang'),
        'include_methode_werkzeug': _flag('include_methode_werkzeug'),
        'include_beurteilung_subheadings': _flag('include_beurteilung_subheadings'),
        'include_verfahren_datum': _flag('include_verfahren_datum'),  # #979
        'include_glossar': _flag('include_glossar'),  # #985
    }
    include_anhang = export_options['include_anhang']
    # #2308: Berichtsart + Fragenauswahl. Ungültiges → 400, nie stilles Zurückfallen
    # auf das vollständige Gutachten (sonst ginge mehr heraus als beabsichtigt).
    from gutachten import auszuege as _az
    try:
        art = _az.normalisiere_art(request.args.get('art'))
        frage_ids = _az.parse_fragen(request.args.get('fragen'))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    # #1000: Dateiname-Stamm <Datum>_<Projekt>_<PG|GG>
    _base = _ggen.export_basename(_gdb.load_gerichts_projekt(DB_PATH, projekt_name) or {'name': projekt_name})
    # #957: optional in eine hochgeladene Custom-Vorlage rendern.
    template_id = request.args.get('template_id')
    from io import BytesIO

    if template_id:
        try:
            import json as _json
            from gutachten.template_render import (
                build_template_context, render_with_template,
                render_with_bracket_mapping, template_has_jinja,
            )
            tpl = _gdb.get_template(DB_PATH, int(template_id))
            if not tpl:
                return jsonify({'error': _md.nicht_gefunden('vorlage')}), 404
            tpl_path = Path(tpl['datei_pfad'])
            ctx = build_template_context(DB_PATH, projekt_name, art=art, frage_ids=frage_ids)
            ctx.update(export_options)  # #977: Toggles auch im Vorlagen-Pfad wirksam
            import uuid
            out = _TEMPLATE_DIR.parent / f'_render_{uuid.uuid4().hex}.docx'
            if template_has_jinja(tpl_path):
                render_with_template(tpl_path, ctx, out)
            else:
                mapping = _json.loads(tpl.get('mapping_json') or '{}')
                render_with_bracket_mapping(tpl_path, mapping, ctx, out)
            # #2308: Eine Vorlage kann den Hinweis weglassen — dann setzt der Export ihn ein.
            _az.stelle_hinweis_sicher(out, ctx['bericht'])
            data = out.read_bytes()
            try:
                out.unlink(missing_ok=True)
            except Exception:
                pass
            fname = f"{_base}{ctx['bericht']['dateiname_suffix']}_vorlage.docx"  # #1000/#2308
            return send_file(BytesIO(data),
                             mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                             as_attachment=True, download_name=fname)
        except ValueError as e:
            return jsonify({'error': str(e)}), 400

    try:
        doc = _ggen.build_gerichtsgutachten_docx(projekt_name, DB_PATH, export_options=export_options,
                                                 art=art, frage_ids=frage_ids)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    if art == _az.VOLLSTAENDIG:
        suffix = '' if include_anhang else '_ohne-anhang'
    else:
        _proj = _gdb.load_gerichts_projekt(DB_PATH, projekt_name) or {}
        _bf = _gdb.list_beweisfragen(DB_PATH, projekt_name)
        suffix = _az.waehle(art, _proj, _bf, [], [], frage_ids)['bericht']['dateiname_suffix']
    fname = f"{_base}{suffix}.docx"  # #1000/#2308
    return send_file(buf, mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                     as_attachment=True, download_name=fname)


@gutachten_bp.get('/gerichts/<path:projekt_name>/auszug')
@jwt_required()
def gerichts_auszug_vorschau(projekt_name: str):
    """#2308: Was ein Teilgutachten/eine Kurzfassung enthielte — vor dem Export.

    Liefert Umfang, Hinweistext, Zahl und Nummern der Befunde/Beurteilungen und
    Warnungen (z. B. „nichts einer Beweisfrage zugeordnet“). Dieselbe Auswahl
    wie der Export, damit die Anzeige nicht von der Datei abweicht.
    """
    from gutachten import auszuege as _az
    projekt = _gdb.load_gerichts_projekt(DB_PATH, projekt_name)
    if not projekt:
        return jsonify({'error': _md.nicht_gefunden('gutachten')}), 404
    try:
        aw = _az.waehle(_az.normalisiere_art(request.args.get('art')), projekt,
                        _gdb.list_beweisfragen(DB_PATH, projekt_name),
                        _gdb.list_befunde(DB_PATH, projekt_name),
                        _gdb.list_beurteilungen(DB_PATH, projekt_name),
                        _az.parse_fragen(request.args.get('fragen')))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify({
        'bericht': aw['bericht'],
        'beweisfragen': [{'id': f['id'], 'nr': f.get('nr')} for f in aw['beweisfragen']],
        'befunde': [b.get('nr') for b in aw['befunde']],
        'beurteilungen': [u.get('nr') for u in aw['beurteilungen']],
    })


# ============================================================
# Phase G2 — 5 BISG-Wizards
# ============================================================
from gutachten import wizards as _wizards


@gutachten_bp.get('/gerichts/wizards/selbstcheck-fragen')
@jwt_required()
def gerichts_wizard_selbstcheck_fragen():
    return jsonify({'fragen': _wizards.SELBSTCHECK_FRAGEN})


@gutachten_bp.post('/gerichts/<projekt_name>/wizards/selbstcheck')
@jwt_required()
def gerichts_wizard_selbstcheck(projekt_name: str):
    body = request.get_json(silent=True) or {}
    antworten = body.get('antworten') or {}
    sv_user = body.get('sv_user') or ''
    pruefer_id = body.get('pruefer_id')  # #2120 Selbstcheck je Prüfer
    return jsonify(_wizards.selbstcheck(DB_PATH, projekt_name, antworten, sv_user,
                                        pruefer_id=int(pruefer_id) if pruefer_id else None))


@gutachten_bp.post('/gerichts/<projekt_name>/wizards/asservat/protokoll')
@jwt_required()
def gerichts_wizard_asservat_protokoll(projekt_name: str):
    """Generiert Sicherungsprotokoll für ein Asset (asset-id im Body)."""
    body = request.get_json(silent=True) or {}
    asset_id = body.get('asset_id')
    if not asset_id:
        return jsonify({'error': 'asset_id Pflicht'}), 400
    assets = _gdb.list_assets(DB_PATH, projekt_name)
    asset = next((a for a in assets if a['id'] == int(asset_id)), None)
    if not asset:
        return jsonify({'error': _md.nicht_gefunden('asset')}), 404
    return jsonify(_wizards.sicherungsprotokoll(asset))


@gutachten_bp.post('/gerichts/wizards/befund-validate')
@jwt_required()
def gerichts_wizard_befund_validate():
    """Befund-Text vor Save validieren (live im Editor)."""
    body = request.get_json(silent=True) or {}
    return jsonify(_wizards.validate_befund_text(body.get('text', '')))


@gutachten_bp.post('/gerichts/<projekt_name>/wizards/beurteilung/prompt')
@jwt_required()
def gerichts_wizard_beurteilung_prompt(projekt_name: str):
    body = request.get_json(silent=True) or {}
    norm_id = (body.get('norm_id') or '').strip()
    if not norm_id:
        return jsonify({'error': 'norm_id Pflicht'}), 400
    befund_ids = body.get('befund_ids') or []
    projekt = _gdb.load_gerichts_projekt(DB_PATH, projekt_name)
    if not projekt:
        return jsonify({'error': _md.nicht_gefunden('projekt')}), 404
    all_befunde = _gdb.list_befunde(DB_PATH, projekt_name)
    befunde = [b for b in all_befunde if not befund_ids or b['id'] in befund_ids]
    try:
        prompt = _wizards.build_beurteilung_prompt(projekt, befunde, norm_id, body.get('sub_id'))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify({'prompt': prompt})


@gutachten_bp.post('/gerichts/<projekt_name>/wizards/beurteilung/parse')
@jwt_required()
def gerichts_wizard_beurteilung_parse(projekt_name: str):
    body = request.get_json(silent=True) or {}
    response = body.get('response') or ''
    norm_id = body.get('norm_id') or ''
    sub_id = body.get('sub_id')
    parsed = _wizards.parse_beurteilung_response(response, norm_id, sub_id)
    return jsonify({'parsed': parsed, 'applied': False,
                    'hinweis_407a': 'Bitte vor Speichern persönlich übernehmen (§ 407a Abs. 2 ZPO).'})


@gutachten_bp.get('/gerichts/<projekt_name>/wizards/schluss-validator')
@jwt_required()
def gerichts_wizard_schluss(projekt_name: str):
    return jsonify(_wizards.schluss_validator(DB_PATH, projekt_name))


# ============================================================
# Phase G3 — Schutzschilde
# ============================================================
from gutachten import schutzschilde as _schutz


@gutachten_bp.post('/gerichts/<projekt_name>/parteikommunikation')
@jwt_required()
def gerichts_parteikom_log(projekt_name: str):
    body = request.get_json(silent=True) or {}
    eid = _schutz.log_parteikommunikation(
        DB_PATH, projekt_name,
        titel=body.get('titel', ''),
        beschreibung=body.get('beschreibung', ''),
        empfaenger=body.get('empfaenger') or [],
        ereignis_datum=body.get('ereignis_datum'),
    )
    return jsonify({'id': eid, 'ok': True}), 201


@gutachten_bp.get('/gerichts/<projekt_name>/symmetrie-check')
@jwt_required()
def gerichts_symmetrie(projekt_name: str):
    return jsonify(_schutz.check_symmetrie(DB_PATH, projekt_name))


@gutachten_bp.post('/gerichts/befunde/<int:bid>/non-liquet')
@jwt_required()
def gerichts_befund_nonliquet(bid: int):
    body = request.get_json(silent=True) or {}
    grund = (body.get('grund') or '').strip()
    if not grund:
        return jsonify({'error': 'grund Pflicht'}), 400
    _schutz.mark_non_liquet_befund(DB_PATH, bid, grund)
    return jsonify({'ok': True})


@gutachten_bp.post('/gerichts/beurteilungen/<int:uid>/non-liquet')
@jwt_required()
def gerichts_beurteilung_nonliquet(uid: int):
    body = request.get_json(silent=True) or {}
    grund = (body.get('grund') or '').strip()
    if not grund:
        return jsonify({'error': 'grund Pflicht'}), 400
    _schutz.mark_non_liquet_beurteilung(DB_PATH, uid, grund)
    return jsonify({'ok': True})


@gutachten_bp.get('/gerichts/<projekt_name>/non-liquet')
@jwt_required()
def gerichts_nonliquet_list(projekt_name: str):
    return jsonify(_schutz.list_non_liquet(DB_PATH, projekt_name))


@gutachten_bp.get('/gerichts/disclaimer-407a')
@jwt_required()
def gerichts_disclaimer_407a():
    return jsonify({'text': _schutz.DISCLAIMER_407A})


@gutachten_bp.post('/gerichts/<projekt_name>/ki-akzeptanz')
@jwt_required()
def gerichts_ki_akzeptanz_log(projekt_name: str):
    body = request.get_json(silent=True) or {}
    aid = _schutz.log_ki_akzeptanz(
        DB_PATH, projekt_name,
        vorschlag_typ=body.get('vorschlag_typ', ''),
        vorschlag_text=body.get('vorschlag_text', ''),
        akzeptiert_von=body.get('akzeptiert_von', ''),
        akzeptiert=bool(body.get('akzeptiert', True)),
    )
    return jsonify({'id': aid, 'ok': True}), 201


@gutachten_bp.get('/gerichts/<projekt_name>/ki-akzeptanz')
@jwt_required()
def gerichts_ki_akzeptanz_list(projekt_name: str):
    return jsonify({'eintraege': _schutz.list_ki_akzeptanz(DB_PATH, projekt_name)})


# ============================================================
# Phase G4 — Forensik-Workflow
# ============================================================
from gutachten import forensik as _forensik


@gutachten_bp.get('/gerichts/assets/<int:aid>/sicherungsprotokoll.pdf')
@jwt_required()
def gerichts_asset_protokoll_pdf(aid: int):
    """G4-1 — Sicherungsprotokoll als PDF."""
    r = _gdb.get_asset(DB_PATH, aid)
    # Die Route trägt kein Projekt im Pfad → der Scope-Guard (#2129) greift nicht.
    ident = _scope_benutzer() if r else None
    if not r or (ident is not None and not _gdb.projekt_sichtbar(DB_PATH, r['projekt_name'], ident)):
        return jsonify({'error': _md.nicht_gefunden('asset')}), 404
    asset = dict(r)
    if asset.get("parteien_anwesend"):
        try:
            asset["parteien_anwesend"] = json.loads(asset["parteien_anwesend"])
        except Exception:
            asset["parteien_anwesend"] = []
    pdf = _forensik.build_sicherungsprotokoll_pdf(asset)
    from io import BytesIO
    return send_file(BytesIO(pdf), mimetype='application/pdf', as_attachment=True,
                     download_name=f"sicherungsprotokoll_{aid}.pdf")


@gutachten_bp.get('/gerichts/<projekt_name>/werkzeug-validator')
@jwt_required()
def gerichts_werkzeug_validator(projekt_name: str):
    return jsonify(_forensik.validate_werkzeuge_in_befunden(DB_PATH, projekt_name))


@gutachten_bp.get('/gerichts/<projekt_name>/macb')
@jwt_required()
def gerichts_macb_list(projekt_name: str):
    return jsonify({'eintraege': _forensik.list_macb(DB_PATH, projekt_name)})


@gutachten_bp.post('/gerichts/<projekt_name>/macb')
@jwt_required()
def gerichts_macb_save(projekt_name: str):
    body = _allowlist(
        request.get_json(silent=True),
        ('id', 'projekt_name', 'datei_pfad', 'modified_at', 'accessed_at',
         'changed_at', 'born_at', 'bemerkung'),
    )
    body['projekt_name'] = projekt_name
    mid = _forensik.save_macb(DB_PATH, **body)
    return jsonify({'id': mid, 'ok': True}), 201


@gutachten_bp.delete('/gerichts/macb/<int:mid>')
@jwt_required()
def gerichts_macb_delete(mid: int):
    _forensik.delete_macb(DB_PATH, mid)
    return '', 204


@gutachten_bp.get('/gerichts/volatility-checklist')
@jwt_required()
def gerichts_volatility():
    return jsonify({'checklist': _forensik.get_volatility_checklist()})


@gutachten_bp.post('/gerichts/log-classify')
@jwt_required()
def gerichts_log_classify():
    if 'file' not in request.files:
        body = request.get_json(silent=True) or {}
        filename = body.get('filename', '')
        return jsonify({'klasse': _forensik.classify_log(filename)})
    f = request.files['file']
    head = f.read(2000)
    return jsonify({'klasse': _forensik.classify_log(f.filename or '', head),
                    'filename': f.filename})


# ============================================================
# Phase G5 — Qualitäts-Gates + Compliance
# ============================================================
from gutachten import qualitaet as _qual


# G5-2 Peer-Review
@gutachten_bp.post('/gerichts/<projekt_name>/peer-review/request')
@jwt_required()
def gerichts_peer_request(projekt_name: str):
    body = request.get_json(silent=True) or {}
    rid = _qual.request_peer_review(DB_PATH, projekt_name, body.get('reviewer_name', ''))
    return jsonify({'id': rid, 'ok': True}), 201


@gutachten_bp.post('/gerichts/peer-review/<int:rid>/kommentar')
@jwt_required()
def gerichts_peer_kommentar(rid: int):
    body = request.get_json(silent=True) or {}
    try:
        _qual.add_peer_kommentar(DB_PATH, rid, body.get('kapitel', ''),
                                 body.get('text', ''), body.get('author', ''))
    except ValueError as e:
        return jsonify({'error': str(e)}), 404
    return jsonify({'ok': True})


@gutachten_bp.post('/gerichts/peer-review/<int:rid>/close')
@jwt_required()
def gerichts_peer_close(rid: int):
    _qual.close_peer_review(DB_PATH, rid)
    return jsonify({'ok': True})


@gutachten_bp.get('/gerichts/<projekt_name>/peer-review')
@jwt_required()
def gerichts_peer_list(projekt_name: str):
    return jsonify({'reviews': _qual.list_peer_reviews(DB_PATH, projekt_name)})


# ─────────────────────────────────────────────────────────
# #2108 Prüfer-Register | #2110 Item-Review | #2111 Selbstprüfung | #2112 Normen
# ─────────────────────────────────────────────────────────
from shared import vier_augen as _va  # noqa: E402


@gutachten_bp.get('/gerichts/<path:projekt_name>/pruefer')
@jwt_required()
def gerichts_pruefer_list(projekt_name: str):
    return jsonify({'pruefer': _gdb.list_pruefer(DB_PATH, projekt_name)})


@gutachten_bp.post('/gerichts/<path:projekt_name>/pruefer')
@jwt_required()
def gerichts_pruefer_save(projekt_name: str):
    body = _allowlist(request.get_json(silent=True), _GERICHTS_PRUEFER_FIELDS)
    body['projekt_name'] = projekt_name
    try:
        pid = _gdb.save_pruefer(DB_PATH, **body)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify({'id': pid, 'ok': True}), 201


@gutachten_bp.delete('/gerichts/pruefer/<int:pid>')
@jwt_required()
def gerichts_pruefer_delete(pid: int):
    _gdb.delete_pruefer(DB_PATH, pid)
    return '', 204


@gutachten_bp.get('/gerichts/<path:projekt_name>/itemreviews')
@jwt_required()
def gerichts_itemreviews_list(projekt_name: str):
    return jsonify({'itemreviews': _gdb.list_itemreviews(DB_PATH, projekt_name)})


@gutachten_bp.post('/gerichts/<path:projekt_name>/itemreviews')
@jwt_required()
def gerichts_itemreview_save(projekt_name: str):
    body = _allowlist(request.get_json(silent=True), _GERICHTS_ITEMREVIEW_FIELDS)
    body['projekt_name'] = projekt_name
    # #2110 Vier-Augen: ein Prüfer reviewt nicht seinen EIGENEN Inhalt. Verglichen
    # werden die Prüfer-IDs; ist der Autor unbekannt (Altbestand), bleibt es zu
    # (dieselbe_person liefert dann False) — Lehre #1780.
    if not body.get('id'):  # nur bei Neuanlage prüfen
        autor = _gdb.objekt_autor_pruefer_id(
            DB_PATH, body.get('objekt_art', ''), int(body.get('objekt_id', 0) or 0))
        if autor is not None and _va.dieselbe_person(
                body.get('reviewer_pruefer_id'), autor):
            return jsonify({
                'error': 'Ein Prüfer kann seinen eigenen Inhalt nicht reviewen '
                         '(Vier-Augen-Prinzip).', 'code': 'vier_augen'}), 409
    try:
        rid = _gdb.save_itemreview(DB_PATH, **body)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify({'id': rid, 'ok': True}), 201


@gutachten_bp.put('/gerichts/itemreviews/<int:rid>')
@jwt_required()
def gerichts_itemreview_update(rid: int):
    existing = _gdb.get_itemreview(DB_PATH, rid)
    if not existing:
        return jsonify({'error': 'not found'}), 404
    body = _allowlist(request.get_json(silent=True), _GERICHTS_ITEMREVIEW_FIELDS)
    body['id'] = rid
    body['projekt_name'] = existing['projekt_name']
    body['objekt_art'] = existing['objekt_art']
    try:
        _gdb.save_itemreview(DB_PATH, **body)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify({'ok': True})


@gutachten_bp.delete('/gerichts/itemreviews/<int:rid>')
@jwt_required()
def gerichts_itemreview_delete(rid: int):
    _gdb.delete_itemreview(DB_PATH, rid)
    return '', 204


@gutachten_bp.get('/gerichts/<path:projekt_name>/selbstpruefung')
@jwt_required()
def gerichts_selbstpruefung_list(projekt_name: str):
    return jsonify({'selbstpruefung': _gdb.list_selbstpruefung(DB_PATH, projekt_name)})


@gutachten_bp.post('/gerichts/<path:projekt_name>/selbstpruefung')
@jwt_required()
def gerichts_selbstpruefung_save(projekt_name: str):
    body = request.get_json(silent=True) or {}
    if not body.get('pruefer_id'):
        return jsonify({'error': 'pruefer_id ist Pflicht'}), 400
    sid = _gdb.save_selbstpruefung(
        DB_PATH, projekt_name=projekt_name,
        pruefer_id=body.get('pruefer_id'),
        status=body.get('status', 'offen'),
        headline=body.get('headline', ''),
        antworten=body.get('antworten') or {},
    )
    return jsonify({'id': sid, 'ok': True}), 201


@gutachten_bp.post('/gerichts/selbstpruefung/<int:sid>/bestaetigen')
@jwt_required()
def gerichts_selbstpruefung_bestaetigen(sid: int):
    body = request.get_json(silent=True) or {}
    pruefer_id = body.get('pruefer_id')
    if not pruefer_id:
        return jsonify({'error': 'pruefer_id ist Pflicht'}), 400
    sp = _gdb.get_selbstpruefung(DB_PATH, sid)
    if not sp:
        return jsonify({'error': 'not found'}), 404
    # #2111 Vier-Augen: ein Prüfer bestätigt nicht seine EIGENE Selbstprüfung.
    if _va.dieselbe_person(pruefer_id, sp.get('pruefer_id')):
        return jsonify({
            'error': 'Ein Prüfer kann seine eigene Selbstprüfung nicht '
                     'bestätigen (Vier-Augen-Prinzip).', 'code': 'vier_augen'}), 409
    _gdb.bestaetige_selbstpruefung(DB_PATH, sid, int(pruefer_id))
    return jsonify({'ok': True})


@gutachten_bp.delete('/gerichts/selbstpruefung/<int:sid>')
@jwt_required()
def gerichts_selbstpruefung_delete(sid: int):
    _gdb.delete_selbstpruefung(DB_PATH, sid)
    return '', 204


@gutachten_bp.get('/gerichts/<path:projekt_name>/normen')
@jwt_required()
def gerichts_normen_list(projekt_name: str):
    return jsonify({'normen': _gdb.list_projekt_normen(DB_PATH, projekt_name)})


@gutachten_bp.post('/gerichts/<path:projekt_name>/normen')
@jwt_required()
def gerichts_norm_save(projekt_name: str):
    body = _allowlist(request.get_json(silent=True), _GERICHTS_NORM_FIELDS)
    body['projekt_name'] = projekt_name
    # Titel/Version aus der Bibliothek auffüllen, wenn nur norm_id kam (#2112)
    if body.get('norm_id') and not body.get('norm_titel'):
        n = _normen.get_norm(body['norm_id'])
        if n:
            body['norm_titel'] = n.get('titel', '')
            body.setdefault('version', n.get('version', ''))
    nid = _gdb.save_projekt_norm(DB_PATH, **body)
    return jsonify({'id': nid, 'ok': True}), 201


@gutachten_bp.delete('/gerichts/normen/<int:nid>')
@jwt_required()
def gerichts_norm_delete(nid: int):
    _gdb.delete_projekt_norm(DB_PATH, nid)
    return '', 204


# ─────────────────────────────────────────────────────────
# #2115 Projekt-Dokumente (KI-Suchkorpus) | #2116/#2117/#2118 KI-Assistenten
# ─────────────────────────────────────────────────────────
from gutachten import ki_assistenten as _kia  # noqa: E402

_DOK_DIR = Path('data/gutachten/dokumente')
_DOK_ALLOWED = {'pdf': '.pdf', 'docx': '.docx', 'txt': '.txt', 'md': '.md',
                # #2284: Exporte forensischer Werkzeuge
                'json': '.json', 'csv': '.csv'}


@gutachten_bp.get('/gerichts/<path:projekt_name>/dokumente')
@jwt_required()
def gerichts_dokumente_list(projekt_name: str):
    return jsonify({'dokumente': _gdb.list_dokumente(DB_PATH, projekt_name)})


@gutachten_bp.post('/gerichts/<path:projekt_name>/dokumente')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_dokument_upload(projekt_name: str):
    from shared.audit import audit_event
    from flask_jwt_extended import get_jwt_identity
    if not _gdb.load_gerichts_projekt(DB_PATH, projekt_name):
        return jsonify({'error': _md.nicht_gefunden('projekt')}), 404
    f = request.files.get('file')
    if not f:
        return jsonify({'error': 'Keine Datei (Feld "file")'}), 400
    ext = Path(f.filename or '').suffix.lower().lstrip('.')
    if ext not in _DOK_ALLOWED:
        return jsonify({'error': 'Nur PDF, DOCX, TXT, MD, JSON oder CSV erlaubt'}), 400
    user = get_jwt_identity()
    try:
        did, text = _dokument_anlegen(projekt_name, Path(f.filename or '').name,
                                      f.mimetype or '', f.read(), ext, str(user))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    audit_event('gutachten.dokument.uploaded', module='gutachten', outcome='success',
                details={'projekt': projekt_name, 'dok_id': did,
                         'zeichen': len(text), 'user': user})
    return jsonify({'id': did, 'zeichen': len(text),
                    'kein_text': len(text.strip()) == 0}), 201


def _dokument_anlegen(projekt_name: str, dateiname: str, mime: str, data: bytes,
                      ext: str, user: str) -> tuple[int, str]:
    """Prüfen, Text ziehen, ablegen, Datensatz anlegen — für Upload und Dateiablage.

    Ein Weg für beide Eingänge (#2115, #2272): zwei Kopien dieser Prüfung wären
    zwei Regeln dafür, was als Dokument ins Gutachten darf.
    Wirft ``ValueError`` mit Anwendertext, wenn die Datei abgelehnt wird.
    """
    from shared.upload_validation import validate_upload_file
    sha = _gdb.compute_sha256(data)
    tmp = workspace_tmpdir() / f'dok_{sha[:8]}{_DOK_ALLOWED[ext]}'
    tmp.write_bytes(data)
    try:
        validate_upload_file(tmp, suffix=_DOK_ALLOWED[ext])
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise ValueError(f'Datei abgelehnt: {e}') from e
    # Text extrahieren (#2115). Ein Scan ohne Text wird benannt, nicht verschwiegen.
    try:
        from evidence.extract import extract_text
        text = extract_text(tmp) or ''
    except Exception as e:
        current_app.logger.warning('Dokument-Textextraktion fehlgeschlagen: %s', e)
        text = ''
    dest_dir = _DOK_DIR / _safe_seg(projekt_name)
    try:
        from shared.fs_perms import ensure_private_dir
        ensure_private_dir(dest_dir)
    except Exception:
        dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f'{sha[:12]}{_DOK_ALLOWED[ext]}'
    dest.write_bytes(data)
    tmp.unlink(missing_ok=True)
    did = _gdb.save_dokument(DB_PATH, projekt_name=projekt_name, dateiname=dateiname,
                             mime=mime, sha256=sha, datei_pfad=str(dest.resolve()),
                             text=text, hochgeladen_von=user)
    return did, text


@gutachten_bp.post('/gerichts/<path:projekt_name>/dateiablage/<int:fid>/als-dokument')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_dateiablage_als_dokument(projekt_name: str, fid: int):
    """#2272 — Datei aus der Dateiablage (Final-Archiv) als Referenz-Dokument lesbar machen.

    Anwender legen Berichte Dritter in die Dateiablage; der Vorschlags-Assistent
    liest Referenz-Dokumente. Statt einer zweiten Lese-Logik wird die Datei als
    Dokument **kopiert** — die Ablage bleibt unverändert (sie ist unveränderlich,
    #969). Idempotent über den SHA-256.
    """
    from security_utils import ensure_within_root
    from shared.audit import audit_event
    from flask_jwt_extended import get_jwt_identity
    rec = _gdb.get_final_export(DB_PATH, fid)
    if not rec or rec.get('projekt_name') != projekt_name or rec.get('deleted_at'):
        return jsonify({'error': 'Datei nicht gefunden'}), 404
    ext = Path(rec.get('dateiname') or rec.get('datei_pfad') or '').suffix.lower().lstrip('.')
    if ext not in _DOK_ALLOWED:
        return jsonify({'error': 'Nur PDF, DOCX, TXT oder MD lassen sich einlesen'}), 400
    sha = rec.get('sha256') or ''
    for d in _gdb.list_dokumente(DB_PATH, projekt_name):
        if sha and d.get('sha256') == sha:
            return jsonify({'dok_id': int(d['id']), 'titel': d.get('dateiname') or '',
                            'zeichen': d.get('zeichen') or 0, 'neu': False})
    try:
        data = ensure_within_root(Path(rec['datei_pfad']), _FINAL_DIR).read_bytes()
    except Exception:
        return jsonify({'error': 'Die Datei fehlt in der Ablage'}), 409
    user = str(get_jwt_identity())
    try:
        did, text = _dokument_anlegen(projekt_name, rec.get('dateiname') or f'Datei {fid}',
                                      '', data, ext, user)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    audit_event('gutachten.dokument.aus_dateiablage', module='gutachten', outcome='success',
                details={'projekt': projekt_name, 'dok_id': did, 'final_export_id': fid,
                         'zeichen': len(text), 'user_id': user})
    return jsonify({'dok_id': did, 'titel': rec.get('dateiname') or '', 'zeichen': len(text),
                    'neu': True}), 201


@gutachten_bp.get('/gerichts/dokumente/<int:did>/download')
@require_permission(Permission.GUTACHTEN_READ)
def gerichts_dokument_download(did: int):
    rec = _gdb.get_dokument(DB_PATH, did)
    if not rec:
        return jsonify({'error': 'Nicht gefunden'}), 404
    try:
        from security_utils import ensure_within_root
        p = ensure_within_root(Path(rec['datei_pfad']), _DOK_DIR)
    except ValueError:
        return jsonify({'error': 'Nicht gefunden'}), 404
    if not p.exists():
        return jsonify({'error': _md.m('dateiNichtMehrVorhanden')}), 410
    return send_file(str(p), as_attachment=True, download_name=rec.get('dateiname') or p.name)


@gutachten_bp.delete('/gerichts/dokumente/<int:did>')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_dokument_delete(did: int):
    rec = _gdb.get_dokument(DB_PATH, did)
    if rec and rec.get('datei_pfad'):
        try:
            from security_utils import ensure_within_root
            p = ensure_within_root(Path(rec['datei_pfad']), _DOK_DIR)
            p.unlink(missing_ok=True)
        except Exception:
            pass
    _gdb.delete_dokument(DB_PATH, did)
    return '', 204


# ─────────────────────────────────────────────────────────
# #2272/#2273 — Formulierungsvorschläge aus Dokument oder Compliance-Audit
# Nichts davon speichert einen Befund, außer ``…/vorschlaege/uebernehmen``:
# Die KI liefert Entwürfe, der Sachverständige übernimmt sie einzeln.
# ─────────────────────────────────────────────────────────
from gutachten import vorschlaege as _vs  # noqa: E402

_VS_NUM_CTX = 16384        # wie die Pentest-Extraktion (#1583): ein Teil + Antwort


def _audit_sichtbar(audit: str) -> bool:
    """Pentest 8.9.1 F-01 (#2292): Darf das Konto dieses Compliance-Audit lesen?

    Das Gutachten ist nicht mandantengebunden, das Audit schon — die Firmen-ACL
    der Middleware prüft aber nur ``projekt_name`` (das Gutachten), nicht den
    Audit-Namen in Pfad oder Body. Hier dieselben zwei Regeln wie im Modul
    selbst: Recht ``compliance_audit:read`` und die Firmen-Whitelist. Ist die
    Firma des Audits nicht bestimmbar (z. B. neu angelegt, noch ohne
    ``firmen_id``), gilt für ein beschränktes Konto **verweigert** — wie beim
    Listen-Scoping (#1703/S4), nicht fail-open wie im Detail-Guard.
    """
    from flask_jwt_extended import get_jwt
    from server.models.permission import has_permission
    from server.middleware.firma_acl import project_firmen_id
    from shared.tenancy import scope_projekt_items
    try:
        claims = get_jwt() or {}
    except Exception:  # noqa: BLE001 — ohne JWT-Kontext (Tests/CLI) kein Filter
        return True
    if not has_permission(claims.get('roles') or [], Permission.COMPLIANCE_AUDIT_READ,
                          claims.get('extra_permissions') or []):
        return False
    allowed = claims.get('allowed_firmen')
    if not isinstance(allowed, list):
        return True
    fid = project_firmen_id('compliance_audit', audit)
    if fid is not None:
        return fid in {int(x) for x in allowed}
    from gutachten.db import load_project
    p = load_project(DB_PATH, audit) or {}
    return bool(scope_projekt_items([{'name': audit, 'unternehmen': p.get('unternehmen') or ''}], claims))


def _vs_quelle(projekt_name: str, q: Any) -> dict[str, Any]:
    """Quelle aus dem Request. Wirft QuelleFehlt / VorbefassungOffen / ValueError."""
    q = q if isinstance(q, dict) else {}
    if q.get('art') == 'dokument':
        return _vs.quelle_dokument(DB_PATH, projekt_name, int(q.get('dok_id') or 0), dok_root=_DOK_DIR)
    if q.get('art') == 'audit':
        if not _audit_sichtbar(str(q.get('audit_projekt') or '')):
            raise _vs.QuelleFehlt(f"Compliance-Audit „{q.get('audit_projekt')}“ nicht gefunden oder ohne Fragen.")
        _vs.pruefe_vorbefassung(bool(q.get('einheitlicher_auftrag')),
                                bool(q.get('befangenheits_akzeptanz')))
        quelle = _vs.quelle_audit(DB_PATH, str(q.get('audit_projekt') or ''),
                                  [int(x) for x in (q.get('frage_ids') or [])])
        quelle['einheitlicher_auftrag'] = bool(q.get('einheitlicher_auftrag'))
        quelle['befangenheits_akzeptanz'] = bool(q.get('befangenheits_akzeptanz'))
        return quelle
    if q.get('art') == 'befunde':
        # #2311: Beurteilungen aus Befunden, die schon im Gutachten stehen
        return {'art': 'befunde', 'titel': 'Befunde des Gutachtens', 'text': ''}
    raise ValueError('Quelle fehlt (art: dokument, audit oder befunde)')


def _vs_fehler(e: Exception):
    if isinstance(e, _vs.VorbefassungOffen):
        return jsonify({'error': str(e), 'code': 'vorbefassung'}), 428
    if isinstance(e, _vs.QuelleFehlt):
        return jsonify({'error': str(e)}), 409
    return jsonify({'error': str(e)}), 400


def _vs_frage(projekt_name: str, frage_id: Any) -> dict[str, Any] | None:
    if frage_id in (None, '', 0):
        return None
    return next((f for f in _gdb.list_beweisfragen(DB_PATH, projekt_name)
                 if int(f['id']) == int(frage_id)), None)


def _vs_projekt_oder_404(projekt_name: str):
    if not _gdb.load_gerichts_projekt(DB_PATH, projekt_name):
        return jsonify({'error': _md.nicht_gefunden('projekt')}), 404
    return None


@gutachten_bp.get('/gerichts/<path:projekt_name>/vorschlaege/audits')
@require_permission(Permission.GUTACHTEN_READ)
def gerichts_vs_audits(projekt_name: str):
    """Compliance-Audits zur Auswahl; dazu die im Gutachten hinterlegte Audit-Quelle."""
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    p = _gdb.load_gerichts_projekt(DB_PATH, projekt_name) or {}
    meta = p.get('meta') if isinstance(p.get('meta'), dict) else {}
    return jsonify({'audits': [x for x in _a2pg.list_audit_projekte(DB_PATH) if _audit_sichtbar(x.get('name') or '')],
                    'audit_source': meta.get('audit_source') or {}})


@gutachten_bp.get('/gerichts/<path:projekt_name>/vorschlaege/audits/<audit>/fragen')
@require_permission(Permission.GUTACHTEN_READ)
def gerichts_vs_audit_fragen(projekt_name: str, audit: str):
    einheitlich = request.args.get('einheitlicher_auftrag', '').lower() in ('1', 'true', 'yes')
    fragen = _vs.audit_fragen(DB_PATH, audit) if _audit_sichtbar(audit) else []
    if not fragen:
        return jsonify({'error': f'Compliance-Audit „{audit}“ nicht gefunden oder ohne Fragen.'}), 404
    return jsonify({'fragen': fragen,
                    'vorbefassung': _vs.vorbefassung(DB_PATH, audit, einheitlicher_auftrag=einheitlich)})


@gutachten_bp.post('/gerichts/<path:projekt_name>/dokumente/<int:did>/als-asservat')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_dokument_als_asservat(projekt_name: str, did: int):
    """Dokument als Beweismittel einlesen: Asservat mit dem SHA-256 des Uploads (idempotent)."""
    from shared.audit import audit_event
    from flask_jwt_extended import get_jwt_identity
    try:
        aid, neu = _vs.als_asservat(DB_PATH, projekt_name, did)
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)
    if neu:
        audit_event('gutachten.dokument.als_asservat', module='gutachten', outcome='success',
                    details={'projekt': projekt_name, 'dok_id': did, 'asset_id': aid,
                             'user_id': get_jwt_identity()})
    return jsonify({'asset_id': aid, 'neu': neu}), 201 if neu else 200


def _vs_befund_prompt(projekt_name: str, data: dict[str, Any]):
    quelle = _vs_quelle(projekt_name, data.get('quelle'))
    teile = _vs.teile(quelle)
    nr = max(1, min(int(data.get('teil') or 1), len(teile)))
    frage = _vs_frage(projekt_name, data.get('beweisfrage_id'))
    return quelle, teile, nr, _vs.prompt_befunde(quelle, teile[nr - 1], nr=nr, von=len(teile),
                                                 beweisfrage=frage)


@gutachten_bp.post('/gerichts/<path:projekt_name>/vorschlaege/befunde/prompt')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_vs_befunde_prompt(projekt_name: str):
    """Copy/Paste-Weg: Prompt für Teil ``teil`` (gleicher Text wie beim Direktlauf)."""
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    try:
        _q, teile, nr, prompt = _vs_befund_prompt(projekt_name, request.get_json(silent=True) or {})
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)
    return jsonify({'teil': nr, 'teile': len(teile), 'system': _vs.SYSTEM_BEFUND, 'prompt': prompt})


@gutachten_bp.post('/gerichts/<path:projekt_name>/vorschlaege/befunde/parse')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_vs_befunde_parse(projekt_name: str):
    """Eingefügte Antwort(en) je Teil → Entwürfe. Gespeichert wird nichts."""
    data = request.get_json(silent=True) or {}
    try:
        quelle = _vs_quelle(projekt_name, data.get('quelle'))
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)
    antworten = data.get('antworten') if isinstance(data.get('antworten'), list) else [data.get('antwort') or '']
    listen, warnungen = [], []
    for i, a in enumerate(antworten, 1):
        if not str(a or '').strip():
            continue
        try:
            liste, info = _vs.parse_befunde_info(str(a), quelle)
            listen.append(liste)
            if info['verworfen']:
                warnungen.append(f"Teil {i}: {info['verworfen']} von {info['roh']} Einträgen der "
                                 "KI-Antwort waren nicht lesbar (ohne Text).")
        except ValueError as ve:
            warnungen.append(f'Teil {i}: {ve}')
    if warnungen and not listen:
        return jsonify({'error': '; '.join(warnungen)}), 400
    vorschlaege = _vs.zusammenfuehren(listen)
    offen = _vs.nicht_abgedeckt(vorschlaege, quelle['text']) if quelle['art'] == 'audit' else []
    return jsonify({'vorschlaege': vorschlaege, 'warnungen': warnungen, 'nicht_abgedeckt': offen})


@gutachten_bp.post('/gerichts/<path:projekt_name>/vorschlaege/befunde/stream')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_vs_befunde_stream(projekt_name: str):
    """„⚡ Direkt mit KI“ für Teil ``teil`` (SSE). Ohne ``confirmed`` → 428 (#1519)."""
    from shared.ki_engine import OHNE_OBJEKT, KiAuftrag, ki_lauf_sse
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    if not data.get('confirmed'):
        return jsonify({'error': _md.m('bestatigungDerDatenubermittlungErforderl')}), 428
    try:
        quelle, teile, nr, prompt = _vs_befund_prompt(projekt_name, data)
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)

    def _fertig(voll: str) -> dict[str, Any]:
        liste, info = _vs.parse_befunde_info(voll, quelle)
        # #2274: ohne Ergebnis die Antwort mitgeben — „nichts gefunden“ und
        # „nicht lesbar“ sehen sonst gleich aus.
        offen = _vs.nicht_abgedeckt(liste, teile[nr - 1]) if quelle['art'] == 'audit' else []
        return {'vorschlaege': liste, 'teil': nr, 'teile': len(teile), 'info': info,
                'nicht_abgedeckt': offen,   # #2275: kompakt, aber nichts verlieren
                'antwort_vorschau': '' if liste else voll[:1500]}

    auftrag = KiAuftrag(prompt=prompt, herkunft=OHNE_OBJEKT, antwortform='json',
                        aufgabe='extraktion', system=_vs.SYSTEM_BEFUND, temperatur=0.1,
                        num_ctx=_VS_NUM_CTX, modul='gutachten', projekt=projekt_name,
                        vertraulichkeit='sensibel', egress_pflicht=True)
    return ki_lauf_sse(auftrag, finalize=_fertig)


def _vs_beurteilung_prompt(projekt_name: str, data: dict[str, Any]):
    ids = {int(x) for x in (data.get('befund_ids') or [])}
    befunde = [b for b in _gdb.list_befunde(DB_PATH, projekt_name) if int(b['id']) in ids]
    if not befunde:
        raise _vs.QuelleFehlt('Bitte mindestens einen übernommenen Befund auswählen.')
    normen = [f"{n.get('norm_titel', '')} {n.get('version', '')}".strip()
              for n in _gdb.list_projekt_normen(DB_PATH, projekt_name)]
    frage = _vs_frage(projekt_name, data.get('beweisfrage_id'))
    return befunde, _vs.prompt_beurteilungen(befunde, beweisfrage=frage, normen=[n for n in normen if n])


@gutachten_bp.post('/gerichts/<path:projekt_name>/vorschlaege/beurteilungen/prompt')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_vs_beurteilungen_prompt(projekt_name: str):
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    try:
        _b, prompt = _vs_beurteilung_prompt(projekt_name, request.get_json(silent=True) or {})
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)
    return jsonify({'system': _vs.SYSTEM_BEURTEILUNG, 'prompt': prompt})


@gutachten_bp.post('/gerichts/<path:projekt_name>/vorschlaege/beurteilungen/parse')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_vs_beurteilungen_parse(projekt_name: str):
    data = request.get_json(silent=True) or {}
    try:
        befunde, _p = _vs_beurteilung_prompt(projekt_name, data)
        return jsonify({'vorschlaege': _vs.parse_beurteilungen(str(data.get('antwort') or ''), befunde)})
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)


@gutachten_bp.post('/gerichts/<path:projekt_name>/vorschlaege/beurteilungen/stream')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_vs_beurteilungen_stream(projekt_name: str):
    from shared.ki_engine import OHNE_OBJEKT, KiAuftrag, ki_lauf_sse
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    if not data.get('confirmed'):
        return jsonify({'error': _md.m('bestatigungDerDatenubermittlungErforderl')}), 428
    try:
        befunde, prompt = _vs_beurteilung_prompt(projekt_name, data)
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)

    def _fertig(voll: str) -> dict[str, Any]:
        return {'vorschlaege': _vs.parse_beurteilungen(voll, befunde)}

    auftrag = KiAuftrag(prompt=prompt, herkunft=OHNE_OBJEKT, antwortform='json',
                        aufgabe='entwurf', menge=len(befunde), system=_vs.SYSTEM_BEURTEILUNG,
                        temperatur=0.2, num_ctx=_VS_NUM_CTX, modul='gutachten',
                        projekt=projekt_name, vertraulichkeit='sensibel', egress_pflicht=True)
    return ki_lauf_sse(auftrag, finalize=_fertig)


@gutachten_bp.post('/gerichts/<path:projekt_name>/vorschlaege/uebernehmen')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_vs_uebernehmen(projekt_name: str):
    """Einen vom Sachverständigen überarbeiteten Entwurf speichern.

    Body: ``{art: befund|beurteilung, eintrag: {...}, quelle: {...}, provider}``.
    Die Vorbefassung wird hier erneut geprüft (die Übernahme ist der Schritt,
    der zählt); HTML wird wie in den übrigen Speicherwegen gesäubert.
    """
    from shared.audit import audit_event
    from flask_jwt_extended import get_jwt_identity
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    eintrag = data.get('eintrag') if isinstance(data.get('eintrag'), dict) else {}
    _sanitize_html_fields(eintrag)
    person = str(get_jwt_identity() or '')
    try:
        quelle = _vs_quelle(projekt_name, data.get('quelle'))
        eid = _vs.uebernehmen(DB_PATH, projekt_name, str(data.get('art') or ''), eintrag, quelle,
                              person=person, provider=str(data.get('provider') or '')[:40])
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)
    audit_event('gutachten.vorschlag.uebernommen', module='gutachten', outcome='success',
                details={'projekt': projekt_name, 'art': data.get('art'), 'id': eid,
                         'quelle': _vs.quelle_fuer_audit_trail(quelle), 'user_id': person})
    return jsonify({'id': eid, 'ok': True}), 201


@gutachten_bp.get('/gerichts/<path:projekt_name>/ki/quellen')
@jwt_required()
def gerichts_ki_quellen(projekt_name: str):
    """#2122: verfügbare Recherche-Quellen (Dokumente, Rechtstexte, Normen-Katalog)."""
    dokumente = [{'id': d['id'], 'dateiname': d['dateiname'], 'zeichen': d['zeichen']}
                 for d in _gdb.list_dokumente(DB_PATH, projekt_name)]
    verordnungen = []
    try:
        from shared import verordnungen as _vo
        for s in _vo.status():
            verordnungen.append({'schluessel': s.get('schluessel'), 'titel': s.get('titel'),
                                 'vorhanden': bool(s.get('vorhanden'))})
    except Exception:
        current_app.logger.warning('Verordnungs-Status nicht ladbar', exc_info=True)
    normen_katalog = [{'id': n['id'], 'titel': n['titel']} for n in _normen.list_normen()]
    return jsonify({'dokumente': dokumente, 'verordnungen': verordnungen,
                    'normen_katalog': normen_katalog})


@gutachten_bp.post('/gerichts/<path:projekt_name>/ki/recherche/prompt')
@jwt_required()
def gerichts_ki_recherche_prompt(projekt_name: str):
    projekt = _gdb.load_gerichts_projekt(DB_PATH, projekt_name)
    if not projekt:
        return jsonify({'error': _md.nicht_gefunden('projekt')}), 404
    body = request.get_json(silent=True) or {}
    frage = (body.get('frage') or '').strip()
    if not frage:
        return jsonify({'error': 'frage ist Pflicht'}), 400
    verlauf = body.get('verlauf') or []
    quellen = body.get('quellen')  # None = Vorgabe (alle Dokumente + Auto-Normen)
    dokumente = _gdb.list_dokumente(DB_PATH, projekt_name, mit_text=True)
    vo_keys: list[str] = []
    normen_treffer = None
    if quellen is not None:
        dok_ids = {int(x) for x in (quellen.get('dokument_ids') or []) if str(x).strip()}
        dokumente = [d for d in dokumente if int(d['id']) in dok_ids]
        vo_keys = [str(k) for k in (quellen.get('verordnungen') or [])]
        norm_ids = [str(i) for i in (quellen.get('normen') or [])]
        if norm_ids:
            normen_treffer = []
            for nid in norm_ids:
                # #2130 Built-in ODER eigene Norm auflösen
                n = _norm_aufloesen(nid)
                if n:
                    normen_treffer.append({'titel': n['titel'], 'quelle': 'katalog',
                                           'soll_kurz': n['soll_kurz'],
                                           'norm_id': n['norm_id'],
                                           'framework': n['framework']})
        else:
            normen_treffer = []
    dok_treffer = _kia.waehle_dokument_treffer(frage, dokumente)
    vo_treffer = _kia.waehle_verordnung_treffer(frage, vo_keys)
    if normen_treffer is None:
        projekt_normen = _gdb.list_projekt_normen(DB_PATH, projekt_name)
        normen_treffer = _kia.waehle_normen_treffer(frage, projekt_normen)
    # #2130 Treffer ohne Framework über eigene Normen anreichern (Auto-Pfad)
    for t in normen_treffer:
        if not t.get('framework'):
            aufgeloest = _norm_aufloesen(t.get('norm_id') or '')
            if aufgeloest and aufgeloest['framework']:
                t['framework'] = aufgeloest['framework']
    # #2128 Hinterlegte lizenzierte Normtexte (framework_sections) als belegbare Auszüge
    norm_text_treffer = _kia.norm_volltext_treffer(frage, normen_treffer, DB_PATH)
    return jsonify(_kia.build_recherche_prompt(frage, projekt, dok_treffer, normen_treffer,
                                               vo_treffer, verlauf, norm_text_treffer))


@gutachten_bp.post('/gerichts/<path:projekt_name>/ki/formulierung/prompt')
@jwt_required()
def gerichts_ki_formulierung_prompt(projekt_name: str):
    projekt = _gdb.load_gerichts_projekt(DB_PATH, projekt_name)
    if not projekt:
        return jsonify({'error': _md.nicht_gefunden('projekt')}), 404
    body = request.get_json(silent=True) or {}
    stichworte = (body.get('stichworte') or '').strip()
    feld = body.get('feld', 'befund')
    if not stichworte:
        return jsonify({'error': 'stichworte ist Pflicht'}), 400
    return jsonify({'prompt': _kia.build_formulierung_prompt(stichworte, feld, projekt)})


@gutachten_bp.post('/gerichts/<path:projekt_name>/ki/beweisfragen/prompt')
@jwt_required()
def gerichts_ki_beweisfragen_prompt(projekt_name: str):
    projekt = _gdb.load_gerichts_projekt(DB_PATH, projekt_name)
    if not projekt:
        return jsonify({'error': _md.nicht_gefunden('projekt')}), 404
    fliesstext = ((request.get_json(silent=True) or {}).get('fliesstext') or '').strip()
    if not fliesstext:
        return jsonify({'error': 'fliesstext ist Pflicht'}), 400
    return jsonify({'prompt': _kia.build_beweisfragen_prompt(fliesstext, projekt)})


@gutachten_bp.post('/gerichts/<path:projekt_name>/ki/beweisfragen/parse')
@jwt_required()
def gerichts_ki_beweisfragen_parse(projekt_name: str):
    response = (request.get_json(silent=True) or {}).get('response', '')
    return jsonify({'fragen': _kia.parse_beweisfragen(response)})


# G5-3 PDF + QES
@gutachten_bp.get('/gerichts/<projekt_name>/pdf')
@jwt_required()
def gerichts_pdf(projekt_name: str):
    try:
        doc = _ggen.build_gerichtsgutachten_docx(projekt_name, DB_PATH)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    from io import BytesIO
    docx_buf = BytesIO()
    doc.save(docx_buf)
    pdf_bytes = _qual.docx_to_pdf_bytes(docx_buf.getvalue())
    return send_file(BytesIO(pdf_bytes), mimetype='application/pdf', as_attachment=True,
                     download_name=f"Gerichtsgutachten_{projekt_name}.pdf")


@gutachten_bp.get('/gerichts/<projekt_name>/pdf/sha256')
@jwt_required()
def gerichts_pdf_hash(projekt_name: str):
    try:
        doc = _ggen.build_gerichtsgutachten_docx(projekt_name, DB_PATH)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    from io import BytesIO
    docx_buf = BytesIO()
    doc.save(docx_buf)
    pdf_bytes = _qual.docx_to_pdf_bytes(docx_buf.getvalue())
    return jsonify({
        'sha256': _qual.compute_hash_sidecar(pdf_bytes),
        'qes_hinweis': _qual.QES_HINWEIS,
    })


# G5-5 10-Jahre-Aufbewahrung + Archiv
@gutachten_bp.post('/gerichts/<projekt_name>/aufbewahrung')
@jwt_required()
def gerichts_aufbewahrung_set(projekt_name: str):
    body = request.get_json(silent=True) or {}
    jahre = int(body.get('jahre') or 10)
    bis = _qual.set_aufbewahrung(DB_PATH, projekt_name, jahre)
    return jsonify({'archiv_bis_datum': bis, 'ok': True})


@gutachten_bp.get('/gerichts/<projekt_name>/aufbewahrung')
@jwt_required()
def gerichts_aufbewahrung_get(projekt_name: str):
    # #2029: Hier stand ``(jsonify({}), 404)``. Eine noch nicht gesetzte
    # Aufbewahrungsfrist ist der **Normalzustand** jedes neu angelegten
    # Gutachtens — und wurde als Fehler ausgeliefert; im Screenshot-Durchlauf
    # war es der einzige HTTP-Fehler über 91 Bilder. Dieselbe Klasse wie #1995
    # („Eine leere Liste ist eine Antwort, kein Fehler"), hier mit umgekehrtem
    # Vorzeichen. 200 mit leerem Objekt ist die ehrliche Antwort: Das Gutachten
    # existiert, die Frist ist nur nicht erfasst.
    d = _qual.get_aufbewahrung(DB_PATH, projekt_name)
    return jsonify(d or {}), 200


@gutachten_bp.get('/gerichts/archive-due')
@jwt_required()
def gerichts_archive_due():
    return jsonify({'projekte': _qual.list_archive_due(DB_PATH)})


@gutachten_bp.get('/gerichts/<projekt_name>/archiv.zip')
@jwt_required()
def gerichts_archiv(projekt_name: str):
    from io import BytesIO
    docx_bytes = None
    try:
        doc = _ggen.build_gerichtsgutachten_docx(projekt_name, DB_PATH)
        buf = BytesIO()
        doc.save(buf)
        docx_bytes = buf.getvalue()
    except ValueError:
        pass
    zip_bytes = _qual.build_archiv_zip(DB_PATH, projekt_name, docx_bytes=docx_bytes)
    return send_file(BytesIO(zip_bytes), mimetype='application/zip', as_attachment=True,
                     download_name=f"Archiv_{projekt_name}.zip")


# ============================================================
# Phase G6 — Kreative Ideen
# ============================================================
from gutachten import ideen as _ideen


# G6-1 Hypothesen-Tree
@gutachten_bp.get('/gerichts/hypothesen/beurteilung/<int:bid>')
@jwt_required()
def gerichts_hypothesen_list(bid: int):
    return jsonify({'hypothesen': _ideen.list_hypothesen(DB_PATH, beurteilung_id=bid)})


@gutachten_bp.get('/gerichts/<projekt_name>/hypothesen')
@jwt_required()
def gerichts_hypothesen_projekt(projekt_name: str):
    return jsonify({'hypothesen': _ideen.list_hypothesen(DB_PATH, projekt_name=projekt_name)})


@gutachten_bp.post('/gerichts/hypothesen')
@jwt_required()
def gerichts_hypothese_save():
    body = request.get_json(silent=True) or {}
    if not str(body.get('hypothese_text') or '').strip():
        return jsonify({'error': 'Bitte die Hypothese formulieren.'}), 400
    bf = body.get('beweisfrage_id')
    hid = _ideen.save_hypothese(
        DB_PATH,
        beurteilung_id=int(body.get('beurteilung_id') or 0) or None,
        hypothese_text=body.get('hypothese_text', ''),
        status=body.get('status', 'offen'),
        begruendung=body.get('begruendung', ''),
        # #2287: je Beweisfrage, mit Spuren dafür/dagegen
        projekt_name=str(body.get('projekt_name') or ''),
        beweisfrage_id=int(bf) if str(bf or '').isdigit() else None,
        spuren_dafuer=body.get('spuren_dafuer'), spuren_dagegen=body.get('spuren_dagegen'),
        pfad=body.get('pfad'), fehlende_beweise=body.get('fehlende_beweise'),
        typ=str(body.get('typ') or ''),
    )
    return jsonify({'id': hid, 'ok': True}), 201


@gutachten_bp.put('/gerichts/hypothesen/<int:hid>')
@jwt_required()
def gerichts_hypothese_update(hid: int):
    body = request.get_json(silent=True) or {}
    _ideen.aendere_hypothese(DB_PATH, hid, body)   # #2287 Teil-Update statt Leeren
    return jsonify({'ok': True})


@gutachten_bp.delete('/gerichts/hypothesen/<int:hid>')
@jwt_required()
def gerichts_hypothese_delete(hid: int):
    _ideen.delete_hypothese(DB_PATH, hid)
    return '', 204


# ── #2289/#2290 KI-Hypothesenvorschläge aus den Spuren ──────────────────────
from gutachten import hypothesen_ki as _hki  # noqa: E402


def _hki_grundlage(projekt_name: str, data: dict[str, Any]) -> tuple[str, set[int], list[str]]:
    """Prompt, erlaubte Spur-IDs und Warnungen — für Prompt **und** Stream dieselbe Stelle."""
    bf = data.get('beweisfrage_id')
    bf_id = int(bf) if str(bf or '').isdigit() else None
    alle = _sp.liste(DB_PATH, projekt_name)
    ids = [int(i) for i in (data.get('spur_ids') or []) if str(i).isdigit()]
    spuren, warn = _hki.spuren_auswahl(alle, beweisfrage_id=bf_id, ids=ids or None)
    vorhandene = [h for h in _ideen.list_hypothesen(DB_PATH, projekt_name=projekt_name)
                  if h.get('status') != 'verworfen'
                  and (not bf_id or not h.get('beweisfrage_id') or int(h['beweisfrage_id']) == bf_id)]
    prompt = _hki.prompt(spuren, beweisfrage=_vs_frage(projekt_name, bf_id), vorhandene=vorhandene)
    return prompt, {int(s['id']) for s in alle}, warn


@gutachten_bp.post('/gerichts/<path:projekt_name>/hypothesen/ki/prompt')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_hypothesen_ki_prompt(projekt_name: str):
    """Copy/Paste-Weg: Prompt aus den Spuren (``beweisfrage_id``/``spur_ids`` optional)."""
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    try:
        prompt, _erlaubt, warn = _hki_grundlage(projekt_name, request.get_json(silent=True) or {})
    except ValueError as e:
        return jsonify({'error': str(e)}), 409
    return jsonify({'prompt': prompt, 'system': _hki.SYSTEM, 'warnungen': warn})


@gutachten_bp.post('/gerichts/<path:projekt_name>/hypothesen/ki/parse')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_hypothesen_ki_parse(projekt_name: str):
    """Eingefügte KI-Antwort → Vorschläge (nichts wird gespeichert)."""
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    erlaubt = {int(s['id']) for s in _sp.liste(DB_PATH, projekt_name)}
    try:
        vs, warn = _hki.parse(str(data.get('antwort') or ''), erlaubt)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify({'vorschlaege': vs, 'warnungen': warn})


@gutachten_bp.post('/gerichts/<path:projekt_name>/hypothesen/ki/stream')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_hypothesen_ki_stream(projekt_name: str):
    """„⚡ Direkt mit KI“ (SSE). Ohne ``confirmed`` → 428 (#1519/#1840)."""
    from shared.ki_engine import OHNE_OBJEKT, KiAuftrag, ki_lauf_sse
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    if not data.get('confirmed'):
        return jsonify({'error': _md.m('bestatigungDerDatenubermittlungErforderl')}), 428
    try:
        prompt, erlaubt, warn0 = _hki_grundlage(projekt_name, data)
    except ValueError as e:
        return jsonify({'error': str(e)}), 409

    def _fertig(voll: str) -> dict[str, Any]:
        try:
            vs, w = _hki.parse(voll, erlaubt)
        except ValueError as ve:
            vs, w = [], [str(ve)]
        return {'vorschlaege': vs, 'warnungen': warn0 + w,
                'antwort_vorschau': '' if vs else voll[:1500]}

    auftrag = KiAuftrag(prompt=prompt, herkunft=OHNE_OBJEKT, antwortform='json',
                        # 5 Hypothesen mit Pfad + fehlenden Beweisen: „analyse“ (2048) schnitte ab
                        aufgabe='analyse', budget=8192, system=_hki.SYSTEM, temperatur=0.3,
                        num_ctx=_VS_NUM_CTX, modul='gutachten', projekt=projekt_name,
                        vertraulichkeit='sensibel', egress_pflicht=True)
    return ki_lauf_sse(auftrag, finalize=_fertig)


@gutachten_bp.post('/gerichts/<path:projekt_name>/hypothesen/ki/uebernehmen')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_hypothesen_ki_uebernehmen(projekt_name: str):
    """Einen geprüften Vorschlag als Hypothese speichern (Status „offen“, Herkunft KI).

    Die Übernahme ist der Akt, in dem ein Mensch den Entwurf liest und
    verantwortet (#1773) — deshalb mit ``uebernommen_von`` vermerkt.
    """
    from flask_jwt_extended import get_jwt_identity
    from shared.audit import audit_event
    from shared import ki_herkunft
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    v = data.get('vorschlag') if isinstance(data.get('vorschlag'), dict) else {}
    text = str(v.get('hypothese') or v.get('hypothese_text') or '').strip()
    if not text:
        return jsonify({'error': 'Bitte die Hypothese formulieren.'}), 400
    bf = data.get('beweisfrage_id')
    hid = _ideen.save_hypothese(
        DB_PATH, None, text[:2000], 'offen', _hki.begruendung_text(v),
        projekt_name=projekt_name,
        beweisfrage_id=int(bf) if str(bf or '').isdigit() else None,
        spuren_dafuer=v.get('spuren_dafuer'), spuren_dagegen=v.get('spuren_dagegen'),
        pfad=v.get('pfad'), fehlende_beweise=v.get('fehlende_beweise'),
        typ=str(v.get('typ') or ''), herkunft='ki')
    user = str(get_jwt_identity() or '')
    try:
        ki_herkunft.vermerken_viele('gutachten', projekt_name, 'gutachten_hypothese', [str(hid)],
                                    provider=str(data.get('provider') or ''), uebernommen_von=user)
    except Exception:  # noqa: BLE001 — der Vermerk darf die Übernahme nicht kippen
        current_app.logger.warning('ki_herkunft für Hypothese %s nicht geschrieben', hid)
    audit_event('gutachten.hypothese.ki_uebernommen', module='gutachten', outcome='success',
                details={'projekt': projekt_name, 'hypothese_id': hid, 'user_id': user})
    return jsonify({'id': hid}), 201


@gutachten_bp.post('/gerichts/<path:projekt_name>/hypothesen/<int:hid>/luecke-als-spur')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_hypothese_luecke_als_spur(projekt_name: str, hid: int):
    """Fehlenden Beweis Nr. ``index`` als Spur der Art „luecke“ festhalten (#2290).

    So steht die Lücke in der Zeitleiste und im Gutachten — nicht nur an der
    Hypothese, wo sie beim Schreiben der Beurteilung niemand mehr sieht.
    """
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    h = next((x for x in _ideen.list_hypothesen(DB_PATH, projekt_name=projekt_name)
              if int(x['id']) == hid), None)
    if not h:
        return jsonify({'error': 'Hypothese nicht gefunden.'}), 404
    idx = (request.get_json(silent=True) or {}).get('index')
    fb = list(h.get('fehlende_beweise') or [])
    if not isinstance(idx, int) or not 0 <= idx < len(fb):
        return jsonify({'error': 'Unbekannter Eintrag.'}), 400
    f = fb[idx]
    if f.get('spur_id'):
        return jsonify({'spur_id': f['spur_id'], 'vorhanden': True})
    from flask_jwt_extended import get_jwt_identity
    ids = _sp.speichern_viele(DB_PATH, projekt_name, [{
        'art': 'luecke', 'titel': f['beweis'][:300],
        'beschreibung': ' — '.join(x for x in (f.get('warum'), f.get('wo') and f"Fundort: {f['wo']}") if x),
        'beweisfrage_id': h.get('beweisfrage_id'),
        'quelle': f"Hypothese: {str(h.get('hypothese_text') or '')[:120]}"}],
        dokument_id=None, asset_id=None, herkunft='manuell',
        erstellt_von=str(get_jwt_identity() or ''))
    fb[idx] = {**f, 'spur_id': ids[0] if ids else None}
    _ideen.aendere_hypothese(DB_PATH, hid, {'fehlende_beweise': fb})
    return jsonify({'spur_id': fb[idx]['spur_id']}), 201


# G6-6 Cross-Ref-Linter für Gerichtsgutachten
@gutachten_bp.get('/gerichts/<projekt_name>/cross-ref-check')
@jwt_required()
def gerichts_cross_ref_check(projekt_name: str):
    return jsonify(_ideen.cross_ref_check_gerichts(DB_PATH, projekt_name))


# G6-7 Anonymisierte Projekt-Daten
@gutachten_bp.get('/gerichts/<projekt_name>/anonymized')
@jwt_required()
def gerichts_anonymized(projekt_name: str):
    return jsonify(_ideen.anonymize_gerichts_data(DB_PATH, projekt_name))


# ============================================================
# Hilfen (#671) — BISG-Schulungs-Kontext pro Workflow-Punkt
# ============================================================
# ─────────────────────────────────────────────────────────
# #2311/#2312 — KI-Assistenten an der Beurteilung: Kausalität, rechtliche
# Einordnung, Logikprüfung. Alles Vorschlag; gespeichert wird hier nichts.
# ─────────────────────────────────────────────────────────
from gutachten import beurteilung_ki as _bki  # noqa: E402
from gutachten import korrektur as _kor  # noqa: E402
from gutachten import logik_verlauf as _lv  # noqa: E402

_KOR_HERKUNFT = {'befund': 'gutachten_befund', 'beurteilung': 'gutachten_beurteilung',
                 'frage': 'gutachten_beweisfrage'}


def _kor_akte(projekt_name: str, *weitere: dict[str, Any]) -> str:
    """Alle Texte des Gutachtens: Nur was hier steht, gilt in einer Korrektur als belegt."""
    return _kor.akte(_gdb.list_beweisfragen(DB_PATH, projekt_name), _gdb.list_befunde(DB_PATH, projekt_name),
                     _gdb.list_beurteilungen(DB_PATH, projekt_name), _gdb.list_assets(DB_PATH, projekt_name),
                     list(weitere))


def _kor_eintrag(projekt_name: str, art: str, eintrag_id: Any) -> dict[str, Any]:
    """Eintrag **dieses** Gutachtens — eine fremde ID wird nicht gefunden."""
    liste = {'befund': _gdb.list_befunde, 'beurteilung': _gdb.list_beurteilungen,
             'frage': _gdb.list_beweisfragen}.get(art)
    if liste is None:
        raise ValueError('Unbekanntes Ziel der Korrektur.')
    e = next((x for x in liste(DB_PATH, projekt_name) if str(x['id']) == str(eintrag_id)), None)
    if e is None:
        raise _vs.QuelleFehlt('Der Eintrag wurde nicht gefunden.')
    return e


def _bki_rechtstexte(e: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    """Auszüge aus den **hinterlegten** Rechtstexten (kein Download) + Hinweis, was fehlt."""
    try:
        from shared import verordnungen as _vo
        # Die ZPO regelt das Verfahren, nicht den Gegenstand der Begutachtung.
        titel = {s['schluessel']: s.get('titel') or s['schluessel'] for s in _vo.status()
                 if s.get('vorhanden') and s.get('schluessel') != 'zpo'}
    except Exception:  # noqa: BLE001
        current_app.logger.warning('Verordnungs-Status nicht ladbar', exc_info=True)
        titel = {}
    bereit, offen = _kia.rechtstexte_bereit(list(titel))
    hinweis = ''
    if offen:
        hinweis = ('Diese Rechtstexte werden gerade zum ersten Mal eingelesen und fehlen im Prompt: '
                   + ', '.join(titel[k] for k in offen) + '. In etwa zwei Minuten erneut versuchen.')
    elif not titel:
        hinweis = 'Es sind keine Rechtstexte hinterlegt. Fundstellen lassen sich deshalb nicht belegen.'
    return _kia.waehle_verordnung_treffer(_bki.rechtstext_suchtext(e), bereit), hinweis


def _bki_grundlage(projekt_name: str, zweck: str, data: dict[str, Any]) -> dict[str, Any]:
    """Prompt, Bezugsdaten und Vorprüfung — für Prompt, Parse und Stream dieselbe Stelle."""
    if zweck not in _bki.ZWECKE:
        raise ValueError('Unbekannter Assistent')
    projekt = _gdb.load_gerichts_projekt(DB_PATH, projekt_name) or {}
    befunde_alle = _gdb.list_befunde(DB_PATH, projekt_name)
    umfang = str(data.get('umfang') or 'beurteilung')
    g: dict[str, Any] = {'projekt': projekt, 'befunde_alle': befunde_alle, 'rechtstexte': [],
                         'vorpruefung': [], 'umfang': umfang}
    if zweck == 'logik' and umfang == 'beweisfrage':
        fid = data.get('beweisfrage_id')
        frage = _vs_frage(projekt_name, fid)
        if not frage:
            raise _vs.QuelleFehlt('Beweisfrage nicht gefunden.')
        befunde = _bki.zu_frage(befunde_alle, int(frage['id']))
        beurt = _bki.zu_frage(_gdb.list_beurteilungen(DB_PATH, projekt_name), int(frage['id']))
        g.update(befunde=befunde, beurteilungen=beurt,
                 prompt=_bki.prompt_logik_frage(frage, befunde, beurt, projekt),
                 vorpruefung=_bki.vorpruefung_frage(frage, befunde, beurt, befunde_alle, projekt),
                 korrektur={'eintraege': [(_kor.ziel(a, x['id'], x.get('nr')), x) for a, liste in
                                          (('befund', befunde), ('beurteilung', beurt), ('frage', [frage]))
                                          for x in liste],
                            'quelle': _kor_akte(projekt_name), 'privat': _bki.ist_privat(projekt)},
                 nummern={str(b.get('nr')) for b in befunde} | {str(u.get('nr')) for u in beurt})
        return _bki_verlauf(projekt_name, g, 'beweisfrage', int(frage['id']))
    verlauf_id = data.get('beurteilung_id') or data.get('ziel_id')
    if zweck == 'logik' and data.get('beurteilung_id'):      # gespeicherter Stand statt Formular
        data = _kor_eintrag(projekt_name, 'beurteilung', data['beurteilung_id'])
    e = _bki.entwurf(data)
    ids = set(e['befund_ids'])
    befunde = [b for b in befunde_alle if int(b['id']) in ids]
    g.update(entwurf=e, befunde=befunde, nummern={str(b.get('nr')) for b in befunde})
    if zweck == 'kausalitaet':
        g['prompt'] = _bki.prompt_kausalitaet(e, befunde)
    elif zweck == 'rechtlich':
        g['rechtstexte'], g['hinweis'] = _bki_rechtstexte(e)
        g['prompt'] = _bki.prompt_rechtlich(e, befunde, projekt, g['rechtstexte'])
    else:
        nr = str(data.get('nr') or '')
        e.update(nr=nr, id=data.get('id'))
        g['korrektur'] = {'eintraege': [(_kor.ziel('beurteilung', data.get('id'), nr), data)],
                          'quelle': _kor_akte(projekt_name, data), 'privat': _bki.ist_privat(projekt)}
        g['vorpruefung'] = _bki.vorpruefung_beurteilung(e, befunde_alle, projekt, nr=nr)
        g['prompt'] = _bki.prompt_logik_beurteilung(e, befunde, projekt)
        ziel = None
        if verlauf_id:      # Formular einer neuen Beurteilung: noch kein Verlauf
            try:
                ziel = int(_kor_eintrag(projekt_name, 'beurteilung', verlauf_id)['id'])
            except (_vs.QuelleFehlt, ValueError, TypeError):
                ziel = None
        return _bki_verlauf(projekt_name, g, 'beurteilung', ziel)
    return g


def _bki_verlauf(projekt_name: str, g: dict[str, Any], ziel_art: str, ziel_id: int | None) -> dict[str, Any]:
    """#2316: Stand, Entscheidungen und letzter Lauf — damit die Prüfung zur Ruhe kommt."""
    g.update(verlauf=None, stand=_lv.stand(g['prompt']), entschiedene=[], letzter_lauf=None, von='')
    if ziel_id is None:
        return g
    try:
        from flask_jwt_extended import get_jwt_identity
        g['von'] = str(get_jwt_identity() or '')
    except Exception:  # noqa: BLE001
        g['von'] = ''
    g['verlauf'] = (ziel_art, ziel_id)
    g['entschiedene'] = _lv.entschiedene(DB_PATH, projekt_name, ziel_art, ziel_id)
    g['prompt'] = _bki.mit_entscheidungen(g['prompt'], _lv.prompt_block(g['entschiedene']))
    g['letzter_lauf'] = _lv.letzter_lauf(DB_PATH, projekt_name, ziel_art, ziel_id, g['stand'])
    g['projekt_name'] = projekt_name
    return g


def _bki_auswerten(zweck: str, g: dict[str, Any], antwort: str) -> dict[str, Any]:
    if zweck == 'kausalitaet':
        return _bki.parse_kausalitaet(antwort, g['befunde'])
    if zweck == 'rechtlich':
        return (_bki.parse_rechtlich(antwort, g['befunde'], g['projekt'], g['rechtstexte'])
                | {'rechtstexte_hinweis': g['hinweis']})
    r = _bki.parse_logik(antwort, g['nummern'], g['korrektur'])
    r['hinweise'], r['unterdrueckt'] = _lv.filtern(r['hinweise'], g['entschiedene'])
    r['schluessig'] = not any(h['gewicht'] == 'wesentlich' for h in r['hinweise'])
    if g.get('verlauf'):
        r = _lv.speichern(DB_PATH, g['projekt_name'], *g['verlauf'], g['stand'], r, g['von'])
    return r | {'vorpruefung': g['vorpruefung'], 'verlauf': bool(g.get('verlauf'))}


def _bki_route_pruefen(projekt_name: str, zweck: str):
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    if zweck not in _bki.ZWECKE:
        return jsonify({'error': 'Unbekannter Assistent'}), 404
    return None


@gutachten_bp.post('/gerichts/<path:projekt_name>/beurteilung-ki/logik/vorpruefung')
@require_permission(Permission.GUTACHTEN_READ)
def gerichts_bki_vorpruefung(projekt_name: str):
    """#2312: Formale Prüfung ohne KI (keine Datenübermittlung)."""
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    try:
        g = _bki_grundlage(projekt_name, 'logik', request.get_json(silent=True) or {})
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)
    return jsonify({'vorpruefung': g['vorpruefung'], 'letzter_lauf': g.get('letzter_lauf'),
                    'entschieden': len(g.get('entschiedene') or []), 'verlauf': bool(g.get('verlauf'))})


@gutachten_bp.put('/gerichts/<path:projekt_name>/beurteilung-ki/logik/hinweise/<int:hinweis_id>')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_bki_entscheidung(projekt_name: str, hinweis_id: int):
    """#2316: Hinweis übernommen oder bewusst so belassen — der nächste Lauf kennt es."""
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    from flask_jwt_extended import get_jwt_identity
    data = request.get_json(silent=True) or {}
    try:
        return jsonify(_lv.entscheiden(DB_PATH, projekt_name, hinweis_id, str(data.get('entscheidung') or ''),
                                       str(data.get('begruendung') or ''), str(get_jwt_identity() or '')))
    except LookupError as e:
        return jsonify({'error': str(e)}), 404
    except ValueError as e:
        return jsonify({'error': str(e)}), 400


@gutachten_bp.post('/gerichts/<path:projekt_name>/beurteilung-ki/<zweck>/prompt')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_bki_prompt(projekt_name: str, zweck: str):
    """Copy/Paste-Weg: derselbe Prompt wie beim Direktlauf."""
    if (r := _bki_route_pruefen(projekt_name, zweck)):
        return r
    try:
        g = _bki_grundlage(projekt_name, zweck, request.get_json(silent=True) or {})
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)
    return jsonify({'prompt': g['prompt'], 'system': _bki.SYSTEM[zweck],
                    'vorpruefung': g['vorpruefung'], 'rechtstexte_hinweis': g.get('hinweis', '')})


@gutachten_bp.post('/gerichts/<path:projekt_name>/beurteilung-ki/<zweck>/parse')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_bki_parse(projekt_name: str, zweck: str):
    """Eingefügte Antwort → Vorschlag. Gespeichert wird nichts."""
    if (r := _bki_route_pruefen(projekt_name, zweck)):
        return r
    data = request.get_json(silent=True) or {}
    try:
        g = _bki_grundlage(projekt_name, zweck, data)
        return jsonify(_bki_auswerten(zweck, g, str(data.get('antwort') or '')))
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)


@gutachten_bp.post('/gerichts/<path:projekt_name>/beurteilung-ki/<zweck>/stream')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_bki_stream(projekt_name: str, zweck: str):
    """„⚡ Direkt mit KI“ (SSE). Ohne ``confirmed`` → 428 (#1519/#1840)."""
    from shared.ki_engine import OHNE_OBJEKT, KiAuftrag, ki_lauf_sse
    if (r := _bki_route_pruefen(projekt_name, zweck)):
        return r
    data = request.get_json(silent=True) or {}
    if not data.get('confirmed'):
        return jsonify({'error': _md.m('bestatigungDerDatenubermittlungErforderl')}), 428
    try:
        g = _bki_grundlage(projekt_name, zweck, data)
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)

    def _fertig(voll: str) -> dict[str, Any]:
        try:
            return {'ergebnis': _bki_auswerten(zweck, g, voll)}
        except ValueError as ve:
            return {'ergebnis': None, 'fehler': str(ve), 'antwort_vorschau': voll[:1500],
                    'vorpruefung': g['vorpruefung']}

    auftrag = KiAuftrag(prompt=g['prompt'], herkunft=OHNE_OBJEKT, antwortform='json',
                        aufgabe='analyse', budget=8192 if zweck == 'logik' else 4096,
                        system=_bki.SYSTEM[zweck], temperatur=0.0 if zweck == 'logik' else 0.2,
                        num_ctx=_VS_NUM_CTX,
                        modul='gutachten', projekt=projekt_name, vertraulichkeit='sensibel',
                        egress_pflicht=True)
    return ki_lauf_sse(auftrag, finalize=_fertig)


# ─────────────────────────────────────────────────────────
# #2314 — Nachvollziehbarkeit je Beweisfrage (ersetzt G6-2 Drittgutachter-
# Simulator). Prüft den gespeicherten Stand; gespeichert wird hier nichts.
# ─────────────────────────────────────────────────────────
from gutachten import nachvollzug as _nv  # noqa: E402


def _nv_grundlage(projekt_name: str, data: dict[str, Any]) -> dict[str, Any]:
    frage = _vs_frage(projekt_name, data.get('beweisfrage_id'))
    if not frage:
        raise _vs.QuelleFehlt('Beweisfrage nicht gefunden.')
    befunde_alle = _gdb.list_befunde(DB_PATH, projekt_name)
    fid = int(frage['id'])
    return {'projekt': _gdb.load_gerichts_projekt(DB_PATH, projekt_name) or {}, 'frage': frage,
            'befunde_alle': befunde_alle, 'befunde': _bki.zu_frage(befunde_alle, fid),
            'beurteilungen': _bki.zu_frage(_gdb.list_beurteilungen(DB_PATH, projekt_name), fid),
            'assets': _gdb.list_assets(DB_PATH, projekt_name), 'quelle': _kor_akte(projekt_name)}


@gutachten_bp.post('/gerichts/<path:projekt_name>/nachvollzug/plan')
@require_permission(Permission.GUTACHTEN_READ)
def gerichts_nachvollzug_plan(projekt_name: str):
    """Formale Prüfung (ohne KI) und die Schritte des Laufs."""
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    try:
        g = _nv_grundlage(projekt_name, data)
        mit = bool(data.get('mit_beurteilung', True))
        return jsonify({
            'befunde': [{'id': b['id'], 'nr': b.get('nr'), 'titel': b.get('titel'),
                         'angaben': _nv.angaben(b, g['assets'])} for b in g['befunde']],
            'vorpruefung': _bki.vorpruefung_frage(g['frage'], g['befunde'], g['beurteilungen'],
                                                  g['befunde_alle'], g['projekt']) if mit else [],
            'schritte': _nv.schritte(g, mit_beurteilung=mit)})
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)


@gutachten_bp.post('/gerichts/<path:projekt_name>/nachvollzug/prompt')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_nachvollzug_prompt(projekt_name: str):
    """Copy/Paste-Weg: derselbe Prompt wie beim Direktlauf."""
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    try:
        g = _nv_grundlage(projekt_name, data)
        return jsonify({'prompt': _nv.prompt(g, data.get('schritt') or {}), 'system': _nv.SYSTEM})
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)


@gutachten_bp.post('/gerichts/<path:projekt_name>/nachvollzug/parse')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_nachvollzug_parse(projekt_name: str):
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    try:
        return jsonify(_nv.lies(_nv_grundlage(projekt_name, data), data.get('schritt') or {},
                                str(data.get('antwort') or '')))
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)


@gutachten_bp.post('/gerichts/<path:projekt_name>/nachvollzug/stream')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_nachvollzug_stream(projekt_name: str):
    """Ein Prüfschritt direkt mit KI (SSE). Ohne ``confirmed`` → 428."""
    from shared.ki_engine import OHNE_OBJEKT, KiAuftrag, ki_lauf_sse
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    if not data.get('confirmed'):
        return jsonify({'error': _md.m('bestatigungDerDatenubermittlungErforderl')}), 428
    schritt = data.get('schritt') or {}
    try:
        g = _nv_grundlage(projekt_name, data)
        prompt = _nv.prompt(g, schritt)
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)

    def _fertig(voll: str) -> dict[str, Any]:
        try:
            return {'ergebnis': _nv.lies(g, schritt, voll)}
        except ValueError as ve:
            return {'ergebnis': None, 'fehler': str(ve), 'antwort_vorschau': voll[:1500]}

    return ki_lauf_sse(KiAuftrag(
        prompt=prompt, herkunft=OHNE_OBJEKT, antwortform='json', aufgabe='analyse', budget=8192,
        system=_nv.SYSTEM, temperatur=0.2, num_ctx=_VS_NUM_CTX, modul='gutachten', projekt=projekt_name,
        vertraulichkeit='sensibel', egress_pflicht=True), finalize=_fertig)


# ─────────────────────────────────────────────────────────
# #2314 — Korrekturen aus Logik- und Nachvollziehbarkeitsprüfung.
# ``uebernehmen`` ist der einzige Weg, der speichert: ein Feld, ein Klick.
# ─────────────────────────────────────────────────────────

def _kor_grundlage(projekt_name: str, data: dict[str, Any]) -> dict[str, Any]:
    """Ziel, aktueller Feldinhalt und Maßstab; ohne Ziel-ID gilt der Formularstand."""
    z = data.get('ziel') if isinstance(data.get('ziel'), dict) else {}
    art, feld = str(z.get('art') or ''), str(data.get('feld') or '')
    sp = _kor.spalte(art, feld)
    if z.get('id'):
        eintrag, weitere = _kor_eintrag(projekt_name, art, z['id']), []
    elif art == 'beurteilung' and isinstance(data.get('entwurf'), dict):
        eintrag = data['entwurf']
        weitere = [eintrag]
    else:
        raise ValueError('Ziel der Korrektur fehlt.')
    angabe = str(data.get('angabe') or '').strip()[:4000]
    projekt = _gdb.load_gerichts_projekt(DB_PATH, projekt_name) or {}
    return {'ziel': _kor.ziel(art, z.get('id'), eintrag.get('nr')), 'feld': feld, 'spalte': sp, 'eintrag': eintrag,
            'inhalt': str(eintrag.get(sp) or ''), 'angabe': angabe, 'privat': _bki.ist_privat(projekt),
            'quelle': _kor_akte(projekt_name, *weitere) + '\n' + angabe}


def _kor_prompt(projekt_name: str, data: dict[str, Any], g: dict[str, Any]) -> str:
    e, befunde = g['eintrag'], _gdb.list_befunde(DB_PATH, projekt_name)
    if g['ziel']['art'] == 'beurteilung':
        ids = {str(i) for i in [*(e.get('befund_ids') or []), data.get('befund_id')] if i}
        kontext = (_bki._beurteilung_block(_bki.entwurf(e), nr=g['ziel']['nr']) + '\n\n'
                   + _bki._befund_block([b for b in befunde if str(b['id']) in ids]))
    elif g['ziel']['art'] == 'frage':
        beurt = _bki.zu_frage(_gdb.list_beurteilungen(DB_PATH, projekt_name), int(e['id']))
        kontext = '\n\n'.join([f"Beweisfrage: {e.get('frage_text') or ''}",
                               f"Antwort (kurz): {e.get('antwort_kurz') or '(leer)'}",
                               *(_bki._beurteilung_block(_bki.entwurf(u), nr=str(u.get('nr') or '')) for u in beurt)])
    else:
        kontext = _nv._befund_text(e, _gdb.list_assets(DB_PATH, projekt_name), _nv.MAX_BEFUND)
    return _kor.prompt(label=_kor.bezeichnung(g['ziel'], g['feld']), problem=str(data.get('problem') or ''),
                       vorschlag=str(data.get('vorschlag') or ''), angabe=g['angabe'],
                       inhalt=_vs.html_zu_text(g['inhalt']), kontext=kontext, privat=g['privat'])


def _kor_lies(g: dict[str, Any], antwort: str) -> dict[str, Any]:
    o = _bki._objekt(antwort)
    roh = o.get('korrektur') if isinstance(o.get('korrektur'), dict) else o
    k = _kor.aus_ki({**roh, 'feld': g['feld']}, g['ziel'], g['feld'], g['eintrag'], quelle=g['quelle'],
                    privat=g['privat'])
    if not k['art']:
        raise ValueError('Die Antwort enthält keine Korrektur.')
    return k


@gutachten_bp.post('/gerichts/<path:projekt_name>/korrektur/prompt')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_korrektur_prompt(projekt_name: str):
    """„Korrektur formulieren“: Hinweis und Angabe des Sachverständigen → Prompt."""
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    try:
        return jsonify({'prompt': _kor_prompt(projekt_name, data, _kor_grundlage(projekt_name, data)),
                        'system': _kor.SYSTEM})
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)


@gutachten_bp.post('/gerichts/<path:projekt_name>/korrektur/parse')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_korrektur_parse(projekt_name: str):
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    try:
        return jsonify(_kor_lies(_kor_grundlage(projekt_name, data), str(data.get('antwort') or '')))
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)


@gutachten_bp.post('/gerichts/<path:projekt_name>/korrektur/stream')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_korrektur_stream(projekt_name: str):
    """Korrektur direkt mit KI formulieren (SSE). Ohne ``confirmed`` → 428."""
    from shared.ki_engine import OHNE_OBJEKT, KiAuftrag, ki_lauf_sse
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    if not data.get('confirmed'):
        return jsonify({'error': _md.m('bestatigungDerDatenubermittlungErforderl')}), 428
    try:
        g = _kor_grundlage(projekt_name, data)
        prompt = _kor_prompt(projekt_name, data, g)
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)

    def _fertig(voll: str) -> dict[str, Any]:
        try:
            return {'ergebnis': _kor_lies(g, voll)}
        except ValueError as ve:
            return {'ergebnis': None, 'fehler': str(ve), 'antwort_vorschau': voll[:1500]}

    return ki_lauf_sse(KiAuftrag(
        prompt=prompt, herkunft=OHNE_OBJEKT, antwortform='json', aufgabe='analyse', budget=3072,
        system=_kor.SYSTEM, temperatur=0.2, num_ctx=_VS_NUM_CTX, modul='gutachten', projekt=projekt_name,
        vertraulichkeit='sensibel', egress_pflicht=True), finalize=_fertig)


@gutachten_bp.post('/gerichts/<path:projekt_name>/korrektur/uebernehmen')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_korrektur_uebernehmen(projekt_name: str):
    """Eine Korrektur anwenden.

    Mit Ziel-ID wird genau dieses Feld gespeichert, ohne ID (Formular) nur der
    neue Feldinhalt zurückgegeben. Ein unveränderter KI-Text wird erneut geprüft;
    ``bearbeitet`` heißt, der Sachverständige hat den Wortlaut selbst festgelegt.
    """
    from flask_jwt_extended import get_jwt_identity
    from shared import ki_herkunft
    from shared.audit import audit_event
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    k = {'art': data.get('art'), 'alt': str(data.get('alt') or ''), 'neu': str(data.get('neu') or '')}
    try:
        g = _kor_grundlage(projekt_name, data)
        if _kor.PLATZHALTER.lower() in k['neu'].lower():
            raise ValueError('Der Text enthält noch eine offene Angabe.')
        if not data.get('bearbeitet') and (grund := _kor.bedenken(k, quelle=g['quelle'], privat=g['privat'])):
            raise ValueError(grund)
        inhalt = _kor.anwenden(g['inhalt'], k, sp=g['spalte'])
        befund_ids = None
        if data.get('befund_id') and g['ziel']['art'] == 'beurteilung':
            neu_id = int(_kor_eintrag(projekt_name, 'befund', data['befund_id'])['id'])
            befund_ids = list(dict.fromkeys([*(int(i) for i in g['eintrag'].get('befund_ids') or []), neu_id]))
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)
    if g['spalte'] not in _kor.NUR_TEXT:
        inhalt = sanitize_html(inhalt)
    z = g['ziel']
    antwort = {'ok': True, 'ziel': z, 'spalte': g['spalte'], 'inhalt': inhalt, 'vorher': g['inhalt'],
               'befund_ids': befund_ids, 'gespeichert': bool(z['id'])}
    if not z['id']:
        return jsonify(antwort)
    if not _gdb.setze_textfeld(DB_PATH, projekt_name, z['art'], z['id'], g['spalte'], alt=g['inhalt'], neu=inhalt,
                               befund_ids=befund_ids):
        return jsonify({'error': 'Das Feld wurde inzwischen geändert. Bitte erneut prüfen.'}), 409
    person = str(get_jwt_identity() or '')
    ki_herkunft.vermerken_viele('gutachten', projekt_name, _KOR_HERKUNFT[z['art']], [str(z['id'])],
                                provider=str(data.get('provider') or '')[:40], uebernommen_von=person)
    audit_event('gutachten.korrektur.uebernommen', module='gutachten', outcome='success',
                details={'projekt': projekt_name, 'art': z['art'], 'id': z['id'], 'feld': g['feld'],
                         'bearbeitet': bool(data.get('bearbeitet')), 'user_id': person})
    return jsonify(antwort)


from gutachten import bisg_help as _help


@gutachten_bp.get('/help/keys')
@jwt_required()
def help_keys():
    return jsonify({'keys': _help.list_keys()})


@gutachten_bp.get('/help/<key>')
@jwt_required()
def help_get(key: str):
    h = _help.get_help(key)
    if not h:
        return jsonify({'error': f'Hilfe-Key "{key}" nicht gefunden'}), 404
    return jsonify(h)


@gutachten_bp.get('/help-search')
@jwt_required()
def help_search():
    q = (request.args.get('q') or '').strip()
    return jsonify({'results': _help.search_help(q)})


# ============================================================
# Phase H — Audit-Bericht → Privatgutachten Konversion
# (Issues #680-#689)
# ============================================================
from gutachten import audit_to_pg as _a2pg
from shared import meldungen as _md


@gutachten_bp.get('/<projekt_name>/audit-summary')
@jwt_required()
def audit_summary(projekt_name: str):
    """H-A — Audit-Bericht Summary für Wizard Step 1."""
    s = _a2pg.get_audit_summary(DB_PATH, projekt_name)
    if not s:
        return jsonify({'error': f"Audit '{projekt_name}' nicht gefunden"}), 404
    return jsonify(s)


@gutachten_bp.get('/<projekt_name>/vorbefassung-warning')
@jwt_required()
def vorbefassung_warning(projekt_name: str):
    """H-A #682 — Vorbefassungs-Warnung. #705: ?einheitlicher_auftrag=1 → Variante 2."""
    einheitlich = request.args.get('einheitlicher_auftrag', '').lower() in ('1', 'true', 'yes')
    return jsonify(_a2pg.get_vorbefassungs_warning(
        DB_PATH, projekt_name, audit_teil_des_gutachtens=einheitlich))


@gutachten_bp.get('/<projekt_name>/audit-gaps')
@jwt_required()
def audit_gaps(projekt_name: str):
    """H-B #685 — Befund-Kandidaten (Score<70)."""
    max_score = int(request.args.get('max_score', '70'))
    return jsonify({'gaps': _a2pg.get_audit_gap_candidates(DB_PATH, projekt_name, max_score)})


@gutachten_bp.get('/<projekt_name>/abgeleitete-pgs')
@jwt_required()
def abgeleitete_pgs(projekt_name: str):
    """H-A #681 — Cross-Ref Audit → PGs (bidirektional, hier Audit→PGs)."""
    return jsonify({'pgs': _a2pg.list_konvertierungen(DB_PATH, audit_projekt=projekt_name)})


@gutachten_bp.get('/gerichts/<projekt_name>/audit-source')
@jwt_required()
def gerichts_audit_source(projekt_name: str):
    """H-A #681 — Audit-Quelle des PGs (bidirektional, hier PG→Audit)."""
    from gutachten import gerichts_db as _gdb
    p = _gdb.load_gerichts_projekt(DB_PATH, projekt_name)
    if not p:
        return jsonify({'error': f"PG '{projekt_name}' nicht gefunden"}), 404
    meta = p.get('meta', {}) if isinstance(p.get('meta'), dict) else {}
    src = meta.get('audit_source') or {}
    konv = _a2pg.list_konvertierungen(DB_PATH, pg_projekt=projekt_name)
    return jsonify({'audit_source': src, 'konvertierungen': konv})


@gutachten_bp.post('/<projekt_name>/konvertieren-zu-pg')
@jwt_required()
def konvertieren_zu_pg(projekt_name: str):
    """H-A #680 — Audit → PG Konversion (Wizard-Abschluss)."""
    payload = request.get_json(force=True) or {}
    try:
        result = _a2pg.convert_audit_to_pg(
            DB_PATH,
            audit_projekt_name=projekt_name,
            pg_name=payload.get('pg_name', ''),
            sv_name=payload.get('sv_name', ''),
            auftrags_art=payload.get('auftrags_art', 'Tauglichkeitsprüfung'),
            auftrags_datum=payload.get('auftrags_datum'),
            auftrags_nummer=payload.get('auftrags_nummer'),
            thema=payload.get('thema'),
            befangenheits_akzeptanz=bool(payload.get('befangenheits_akzeptanz', False)),
            audit_teil_des_gutachtens=bool(payload.get('audit_teil_des_gutachtens', False)),
        )
        return jsonify(result), 201
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        return jsonify({'error': f'Konversion fehlgeschlagen: {e}'}), 500


@gutachten_bp.post('/<projekt_name>/build-pg-questions-prompt')
@jwt_required()
def build_pg_questions_prompt(projekt_name: str):
    """H-B #684 — Beweisfragen-Prompt aus Audit-Summary."""
    payload = request.get_json(force=True) or {}
    summary = _a2pg.get_audit_summary(DB_PATH, projekt_name)
    prompt = _a2pg.build_pg_questions_prompt(
        summary,
        auftrags_art=payload.get('auftrags_art', 'Tauglichkeitsprüfung'),
        kategorien=payload.get('kategorien'),
    )
    return jsonify({'prompt': prompt})


@gutachten_bp.post('/gerichts/<pg_name>/import-pg-questions')
@jwt_required()
def import_pg_questions(pg_name: str):
    """H-B #684 — geparste Beweisfragen ins PG übernehmen."""
    payload = request.get_json(force=True) or {}
    raw = payload.get('raw_response', '')
    fragen = _a2pg.parse_pg_questions_response(raw)
    count = _a2pg.apply_questions_to_pg(DB_PATH, pg_name, fragen)
    return jsonify({'imported': count, 'fragen': fragen})


@gutachten_bp.post('/gerichts/<pg_name>/befund-from-gap')
@jwt_required()
def befund_from_gap(pg_name: str):
    """H-B #685 — Befund-Skeleton aus einem Audit-Gap erzeugen (§ 407a-Disclaimer)."""
    payload = request.get_json(force=True) or {}
    gap = payload.get('gap', {})
    nr = payload.get('nr', 'B-1')
    bid = _a2pg.create_befund_skeleton_from_gap(DB_PATH, pg_name, gap, nr)
    return jsonify({'befund_id': bid, 'disclaimer': _a2pg.PG_BEFUND_DISCLAIMER})


@gutachten_bp.post('/<projekt_name>/smart-suggestions-prompt')
@jwt_required()
def smart_suggestions_prompt(projekt_name: str):
    """H-C #688 — Top-3-Lows Smart-Suggestions Prompt."""
    summary = _a2pg.get_audit_summary(DB_PATH, projekt_name)
    return jsonify({'prompt': _a2pg.build_smart_suggestions_prompt(summary)})


@gutachten_bp.post('/parse-smart-suggestions')
@jwt_required()
def parse_smart_suggestions():
    """H-C #688 — parse ChatGPT-Antwort."""
    payload = request.get_json(force=True) or {}
    raw = payload.get('raw_response', '')
    return jsonify(_a2pg.parse_smart_suggestions_response(raw))


@gutachten_bp.get('/framework-norm-map')
@jwt_required()
def framework_norm_map():
    """H-C #687 — Framework→Norm Mapping-Tabelle."""
    return jsonify({'map': _a2pg.FRAMEWORK_TO_NORM_MAP})


@gutachten_bp.get('/<projekt_name>/auto-thema')
@jwt_required()
def auto_thema(projekt_name: str):
    """H-C #689 — Thema-Auto-Befüllung aus Audit."""
    auftrags_art = request.args.get('auftrags_art', 'Tauglichkeitsprüfung')
    summary = _a2pg.get_audit_summary(DB_PATH, projekt_name)
    if not summary:
        return jsonify({'thema': ''})
    return jsonify({'thema': _a2pg.generate_pg_thema_from_audit(summary, auftrags_art)})


# ============================================================
# #955 — Stammdaten: Gutachter-Profile + Hilfspersonen
# ============================================================

@gutachten_bp.get('/gutachter')
@jwt_required()
def gutachter_list():
    only_active = request.args.get('aktiv') == 'true'
    return jsonify({'gutachter': _gdb.list_gutachter(DB_PATH, only_active)})


@gutachten_bp.post('/gutachter')
@jwt_required()
def gutachter_save():
    body = request.get_json(silent=True) or {}
    try:
        gid = _gdb.save_gutachter(DB_PATH, **body)
        return jsonify({'id': gid, 'ok': True}), 201
    except ValueError as e:
        return jsonify({'error': str(e)}), 400


@gutachten_bp.put('/gutachter/<int:gid>')
@jwt_required()
def gutachter_update(gid: int):
    body = request.get_json(silent=True) or {}
    body['id'] = gid
    try:
        _gdb.save_gutachter(DB_PATH, **body)
        return jsonify({'ok': True})
    except ValueError as e:
        return jsonify({'error': str(e)}), 400


@gutachten_bp.delete('/gutachter/<int:gid>')
@jwt_required()
def gutachter_delete(gid: int):
    _gdb.delete_gutachter(DB_PATH, gid)
    return '', 204


@gutachten_bp.get('/hilfspersonen')
@jwt_required()
def hilfspersonen_list():
    only_active = request.args.get('aktiv') == 'true'
    return jsonify({'hilfspersonen': _gdb.list_hilfspersonen(DB_PATH, only_active)})


@gutachten_bp.post('/hilfspersonen')
@jwt_required()
def hilfsperson_save():
    body = request.get_json(silent=True) or {}
    try:
        hid = _gdb.save_hilfsperson(DB_PATH, **body)
        return jsonify({'id': hid, 'ok': True}), 201
    except ValueError as e:
        return jsonify({'error': str(e)}), 400


@gutachten_bp.put('/hilfspersonen/<int:hid>')
@jwt_required()
def hilfsperson_update(hid: int):
    body = request.get_json(silent=True) or {}
    body['id'] = hid
    try:
        _gdb.save_hilfsperson(DB_PATH, **body)
        return jsonify({'ok': True})
    except ValueError as e:
        return jsonify({'error': str(e)}), 400


@gutachten_bp.delete('/hilfspersonen/<int:hid>')
@jwt_required()
def hilfsperson_delete(hid: int):
    _gdb.delete_hilfsperson(DB_PATH, hid)
    return '', 204


# ============================================================
# #957 — Custom-Word-Vorlagen (Upload + CRUD + Render)
# ============================================================

_TEMPLATE_DIR = Path('data/gutachten/templates')


def _safe_template_name(filename: str) -> str:
    import re
    base = Path(filename or 'vorlage.docx').name  # kein Pfad
    base = re.sub(r'[^A-Za-z0-9._-]', '_', base)
    return base[:120] or 'vorlage.docx'


@gutachten_bp.get('/templates')
@jwt_required()
def templates_list():
    import json as _json
    out = []
    for t in _gdb.list_templates(DB_PATH):
        t['variablen'] = _json.loads(t.get('variablen_json') or '[]')
        out.append(t)
    return jsonify({'templates': out})


@gutachten_bp.get('/templates/schema')
@jwt_required()
def templates_schema():
    """Kanonische Ziel-Variablen für Mapping-Wizard + Variablen-Hilfe (#959/#962).

    Jede Variable bekommt zusätzlich ihren direkt einsetzbaren Platzhalter-Token
    ``[key]`` — kopierbar in die Word-Vorlage, wird beim Export automatisch
    befüllt (kein manuelles Mapping nötig).
    """
    from gutachten.template_schema import TEMPLATE_VARIABLES
    out = [{**v, 'token': f"[{v['key']}]"} for v in TEMPLATE_VARIABLES]
    return jsonify({'variables': out})


@gutachten_bp.get('/templates/<int:tid>')
@jwt_required()
def template_detail(tid: int):
    """Vorlagen-Detail inkl. erkannter Platzhalter + aktuellem Mapping (Wizard, #959)."""
    import json as _json
    t = _gdb.get_template(DB_PATH, tid)
    if not t:
        return jsonify({'error': _md.nicht_gefunden('vorlage')}), 404
    t['variablen'] = _json.loads(t.get('variablen_json') or '[]')
    t['mapping'] = _json.loads(t.get('mapping_json') or '{}')
    return jsonify(t)


@gutachten_bp.post('/templates')
@jwt_required()
def template_upload():
    import json as _json
    from gutachten.template_render import validate_template_bytes
    f = request.files.get('file')
    if not f:
        return jsonify({'error': 'Keine Datei hochgeladen (Feld "file")'}), 400
    data = f.read()
    errors = validate_template_bytes(data, f.filename or '')
    if errors:
        return jsonify({'error': 'Vorlage abgelehnt', 'details': errors}), 400

    name = (request.form.get('name') or Path(f.filename or 'Vorlage').stem).strip()
    art = request.form.get('gutachten_art', 'beide')
    bericht_art = request.form.get('bericht_art') or 'vollstaendig'  # #2308
    try:
        from shared.fs_perms import ensure_private_dir
        ensure_private_dir(_TEMPLATE_DIR)
    except Exception:
        _TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)

    safe = _safe_template_name(f.filename or f'{name}.docx')
    sha = _gdb.compute_sha256(data)
    dest = _TEMPLATE_DIR / f"{sha[:12]}__{safe}"
    dest.write_bytes(data)

    # Platzhalter erkennen. Bevorzugt [Klammer]-Stil (reale Vorlagen, #959),
    # sonst docxtpl-{{ }} (Power-User). Auto-Mapping vorschlagen.
    from gutachten.template_render import (
        detect_bracket_placeholders, suggest_mapping, template_has_jinja,
    )
    engine = 'jinja' if template_has_jinja(dest) else 'bracket'
    placeholders: list[str] = []
    suggested: dict = {}
    if engine == 'bracket':
        placeholders = detect_bracket_placeholders(dest)
        suggested = suggest_mapping(placeholders)
    else:
        try:
            from gutachten.template_render import extract_variables
            placeholders = sorted(extract_variables(dest))
        except Exception as e:
            current_app.logger.info('docxtpl-Extraktion übersprungen: %s', e)

    variablen = [{'token': t, 'engine': engine} for t in placeholders]
    try:
        tid = _gdb.save_template(
            DB_PATH, name=name, gutachten_art=art, bericht_art=bericht_art, datei_pfad=str(dest),
            datei_sha256=sha, variablen_json=_json.dumps(variablen, ensure_ascii=False),
            mapping_json=_json.dumps(suggested, ensure_ascii=False),
            hochgeladen_von=request.form.get('user', ''))
    except ValueError as e:
        dest.unlink(missing_ok=True)
        return jsonify({'error': str(e)}), 400
    return jsonify({'id': tid, 'ok': True, 'engine': engine,
                    'placeholders': placeholders, 'suggested_mapping': suggested,
                    'placeholder_count': len(placeholders)}), 201


@gutachten_bp.post('/templates/standard')
@jwt_required()
def template_standard_einspielen():
    """#2308: Mitgelieferte Vorlagen für Teilgutachten und Kurzfassung einspielen.

    Idempotent über den Namen: Eine vorhandene Vorlage gleichen Namens wird
    **nicht** überschrieben — sie kann längst angepasst sein.
    """
    import json as _json
    from gutachten import vorlagen_standard as _vs
    from gutachten.template_render import detect_bracket_placeholders, suggest_mapping
    try:
        from shared.fs_perms import ensure_private_dir
        ensure_private_dir(_TEMPLATE_DIR)
    except Exception:
        _TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
    vorhanden = {t['name'] for t in _gdb.list_templates(DB_PATH)}
    ergebnis = []
    for art, (name, datei) in _vs.STANDARD.items():
        if name in vorhanden:
            ergebnis.append({'name': name, 'bericht_art': art, 'status': 'vorhanden'})
            continue
        data = _vs.erzeuge(art)
        sha = _gdb.compute_sha256(data)
        dest = _TEMPLATE_DIR / f"{sha[:12]}__{datei}"
        dest.write_bytes(data)
        tokens = detect_bracket_placeholders(dest)
        tid = _gdb.save_template(
            DB_PATH, name=name, gutachten_art='beide', bericht_art=art,
            datei_pfad=str(dest), datei_sha256=sha,
            variablen_json=_json.dumps([{'token': t, 'engine': 'bracket'} for t in tokens],
                                       ensure_ascii=False),
            mapping_json=_json.dumps(suggest_mapping(tokens), ensure_ascii=False),
            hochgeladen_von='System (#2308)',
            notizen='Mitgelieferte Standardvorlage. Herunterladen, in Word anpassen, neu hochladen.')
        ergebnis.append({'name': name, 'bericht_art': art, 'status': 'angelegt', 'id': tid})
    return jsonify({'vorlagen': ergebnis})


@gutachten_bp.get('/templates/<int:tid>/download')
@jwt_required()
def template_download(tid: int):
    """#2308: Vorlage herunterladen, um sie in Word anzupassen."""
    t = _gdb.get_template(DB_PATH, tid)
    if not t:
        return jsonify({'error': _md.nicht_gefunden('vorlage')}), 404
    pfad = Path(t['datei_pfad']).resolve()
    basis = _TEMPLATE_DIR.resolve()
    # Der Pfad steht in der Datenbank; ausgeliefert wird nur aus dem Vorlagenverzeichnis.
    if basis not in pfad.parents or not pfad.is_file():
        return jsonify({'error': _md.nicht_gefunden('vorlage')}), 404
    return send_file(str(pfad), as_attachment=True, download_name=pfad.name.split('__', 1)[-1],
                     mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document')


@gutachten_bp.put('/templates/<int:tid>/mapping')
@jwt_required()
def template_mapping(tid: int):
    import json as _json
    body = request.get_json(silent=True) or {}
    t = _gdb.get_template(DB_PATH, tid)
    if not t:
        return jsonify({'error': _md.nicht_gefunden('vorlage')}), 404
    _gdb.save_template(DB_PATH, id=tid, name=t['name'], gutachten_art=t['gutachten_art'],
                       datei_pfad=t['datei_pfad'], datei_sha256=t['datei_sha256'],
                       variablen_json=t['variablen_json'],
                       mapping_json=_json.dumps(body.get('mapping') or {}, ensure_ascii=False),
                       ist_default=t['ist_default'], aktiv=t['aktiv'])
    return jsonify({'ok': True})


@gutachten_bp.post('/templates/<int:tid>/default')
@jwt_required()
def template_set_default(tid: int):
    art = (request.get_json(silent=True) or {}).get('gutachten_art', 'beide')
    if not _gdb.get_template(DB_PATH, tid):
        return jsonify({'error': _md.nicht_gefunden('vorlage')}), 404
    _gdb.set_default_template(DB_PATH, tid, art)
    return jsonify({'ok': True})


@gutachten_bp.delete('/templates/<int:tid>')
@jwt_required()
def template_delete(tid: int):
    pfad = _gdb.delete_template(DB_PATH, tid)
    if pfad:
        try:
            Path(pfad).unlink(missing_ok=True)
        except Exception:
            pass
    return '', 204


@gutachten_bp.get('/gerichts/<path:projekt_name>/hilfspersonen')
@jwt_required()
def gerichts_hilfspersonen_get(projekt_name: str):
    return jsonify({'hilfspersonen': _gdb.list_hilfspersonen_for_projekt(DB_PATH, projekt_name)})


@gutachten_bp.put('/gerichts/<path:projekt_name>/hilfspersonen')
@jwt_required()
def gerichts_hilfspersonen_set(projekt_name: str):
    body = request.get_json(silent=True) or {}
    entries = body.get('hilfspersonen') or body.get('entries') or []
    _gdb.link_hilfspersonen(DB_PATH, projekt_name, entries)
    return jsonify({'ok': True})


# ============================================================
# #969 — Final-Archiv (SHA-256, Admin-only-Delete, Soft-Delete)
# ============================================================

_FINAL_DIR = Path('data/gutachten/final_exports')
_FINAL_ALLOWED = {'docx': '.docx', 'pdf': '.pdf'}


def _safe_seg(name: str) -> str:
    import re
    return re.sub(r'[^A-Za-z0-9._-]', '_', name or 'x')[:80] or 'x'


@gutachten_bp.post('/gerichts/<path:projekt_name>/final-export')
@require_permission(Permission.GUTACHTEN_WRITE)
def final_export_upload(projekt_name: str):
    from shared.upload_validation import validate_upload_file
    from shared.audit import audit_event
    from flask_jwt_extended import get_jwt_identity
    if not _gdb.load_gerichts_projekt(DB_PATH, projekt_name):
        return jsonify({'error': _md.nicht_gefunden('projekt')}), 404
    f = request.files.get('file')
    if not f:
        return jsonify({'error': 'Keine Datei (Feld "file")'}), 400
    ext = Path(f.filename or '').suffix.lower().lstrip('.')
    if ext not in _FINAL_ALLOWED:
        return jsonify({'error': _md.m('nurDOCXOderPDFErlaubt')}), 400
    data = f.read()
    sha = _gdb.compute_sha256(data)
    # Magic-Bytes/Zip-Bomb-Validierung auf Temp-Datei mit korrekter Endung.
    tmp = workspace_tmpdir() / f'final_{sha[:8]}{_FINAL_ALLOWED[ext]}'
    tmp.write_bytes(data)
    try:
        validate_upload_file(tmp, suffix=_FINAL_ALLOWED[ext])
    except Exception as e:
        tmp.unlink(missing_ok=True)
        return jsonify({'error': f'Datei abgelehnt: {e}'}), 400
    from datetime import datetime, timezone
    dest_dir = _FINAL_DIR / _safe_seg(projekt_name)
    try:
        from shared.fs_perms import ensure_private_dir
        ensure_private_dir(dest_dir)
    except Exception:
        dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H%M%S')
    dest = dest_dir / f'{stamp}__{sha[:8]}{_FINAL_ALLOWED[ext]}'
    dest.write_bytes(data)
    tmp.unlink(missing_ok=True)
    user = get_jwt_identity()
    fid = _gdb.save_final_export(DB_PATH, projekt_name=projekt_name,
                                 dateiname=Path(f.filename or '').name, format=ext,
                                 datei_pfad=str(dest.resolve()), datei_groesse=len(data),
                                 sha256=sha, hochgeladen_von=str(user),
                                 bemerkung=request.form.get('bemerkung', ''))
    audit_event('gutachten.final_export.uploaded', module='gutachten', outcome='success',
                details={'projekt': projekt_name, 'final_id': fid, 'sha256': sha,
                         'format': ext, 'datei_groesse': len(data), 'user': user})
    return jsonify({'id': fid, 'sha256': sha, 'format': ext, 'datei_groesse': len(data)}), 201


@gutachten_bp.get('/gerichts/<path:projekt_name>/final-exports')
@require_permission(Permission.GUTACHTEN_READ)
def final_export_list(projekt_name: str):
    rows = _gdb.list_final_exports(DB_PATH, projekt_name)
    for r in rows:
        r['deleted'] = bool(r.get('deleted_at'))
        r.pop('datei_pfad', None)  # internen Pfad nicht ausliefern
    return jsonify({'final_exports': rows})


@gutachten_bp.get('/gerichts/<path:projekt_name>/final-export/<int:fid>/download')
@require_permission(Permission.GUTACHTEN_READ)
def final_export_download(projekt_name: str, fid: int):
    from shared.audit import audit_event
    from flask_jwt_extended import get_jwt_identity
    rec = _gdb.get_final_export(DB_PATH, fid)
    if not rec or rec.get('projekt_name') != projekt_name:
        return jsonify({'error': 'Nicht gefunden'}), 404
    if rec.get('deleted_at'):
        return jsonify({'error': _md.m('eintragWurdeGeloscht'), 'deleted_at': rec['deleted_at']}), 410
    # #1180: Pfad-Containment unter dem Final-Export-Store erzwingen.
    try:
        from security_utils import ensure_within_root
        p = ensure_within_root(Path(rec['datei_pfad']), _FINAL_DIR)
    except ValueError:
        current_app.logger.error("final_export_download: Pfad außerhalb des Stores: %r",
                                  rec.get('datei_pfad'))
        return jsonify({'error': 'Nicht gefunden'}), 404
    if not p.exists():
        return jsonify({'error': _md.m('dateiNichtMehrVorhanden')}), 410
    audit_event('gutachten.final_export.downloaded', module='gutachten', outcome='success',
                details={'projekt': projekt_name, 'final_id': fid, 'sha256': rec.get('sha256'),
                         'user': get_jwt_identity()})
    mime = ('application/pdf' if rec['format'] == 'pdf'
            else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    return send_file(str(p), mimetype=mime, as_attachment=True, download_name=rec['dateiname'])


@gutachten_bp.delete('/gerichts/<path:projekt_name>/final-export/<int:fid>')
@require_permission(Permission.GUTACHTEN_FINAL_DELETE)
def final_export_delete(projekt_name: str, fid: int):
    from shared.audit import audit_event
    from flask_jwt_extended import get_jwt_identity
    body = request.get_json(silent=True) or {}
    reason = (body.get('reason') or '').strip()
    if len(reason) < 10:
        return jsonify({'error': _md.m('begrundungMindZeichenIstPflicht')}), 400
    rec = _gdb.get_final_export(DB_PATH, fid)
    if not rec or rec.get('projekt_name') != projekt_name:
        return jsonify({'error': 'Nicht gefunden'}), 404
    if rec.get('deleted_at'):
        return jsonify({'error': _md.m('bereitsGeloscht')}), 409
    user = get_jwt_identity()
    _gdb.soft_delete_final_export(DB_PATH, fid, str(user), reason)
    try:
        # #1180: nur löschen, wenn der Pfad innerhalb des Final-Export-Stores liegt.
        from security_utils import ensure_within_root
        ensure_within_root(Path(rec['datei_pfad']), _FINAL_DIR).unlink(missing_ok=True)
    except Exception:
        current_app.logger.exception('Final-Export-Datei-Löschung fehlgeschlagen')
    audit_event('gutachten.final_export.deleted', module='gutachten', outcome='success',
                details={'projekt': projekt_name, 'final_id': fid, 'sha256': rec.get('sha256'),
                         'reason': reason, 'deleted_by': user})
    return jsonify({'ok': True}), 200


# ============================================================
# #983/#984 — Glossar (CRUD + Auto-Generierung)
# ============================================================

@gutachten_bp.get('/gerichts/<path:projekt_name>/glossar')
@jwt_required()
def glossar_list(projekt_name: str):
    return jsonify({'glossar': _gdb.list_glossar(DB_PATH, projekt_name)})


@gutachten_bp.post('/gerichts/<path:projekt_name>/glossar')
@jwt_required()
def glossar_save(projekt_name: str):
    body = request.get_json(silent=True) or {}
    body['projekt_name'] = projekt_name
    body.pop('id', None)
    try:
        gid = _gdb.save_glossar_eintrag(DB_PATH, **body)
        return jsonify({'id': gid, 'ok': True}), 201
    except ValueError as e:
        return jsonify({'error': str(e)}), 400


@gutachten_bp.put('/gerichts/<path:projekt_name>/glossar/<int:gid>')
@jwt_required()
def glossar_update(projekt_name: str, gid: int):
    body = request.get_json(silent=True) or {}
    body['projekt_name'] = projekt_name
    body['id'] = gid
    body.setdefault('quelle', 'manuell')  # Bearbeitung = manuell (vor Auto-Gen geschützt)
    try:
        _gdb.save_glossar_eintrag(DB_PATH, **body)
        return jsonify({'ok': True})
    except ValueError as e:
        return jsonify({'error': str(e)}), 400


@gutachten_bp.delete('/gerichts/<path:projekt_name>/glossar/<int:gid>')
@jwt_required()
def glossar_delete(projekt_name: str, gid: int):
    _gdb.delete_glossar_eintrag(DB_PATH, gid)
    return '', 204


@gutachten_bp.post('/gerichts/<path:projekt_name>/glossar/generate')
@jwt_required()
def glossar_generate(projekt_name: str):
    """#984: Glossar automatisch aus DB-Daten + Seed erzeugen (idempotent)."""
    if not _gdb.load_gerichts_projekt(DB_PATH, projekt_name):
        return jsonify({'error': _md.nicht_gefunden('projekt')}), 404
    stats = _gdb.generate_glossar(DB_PATH, projekt_name)
    return jsonify({'ok': True, 'stats': stats, 'glossar': _gdb.list_glossar(DB_PATH, projekt_name)})


# ─────────────────────────────────────────────────────────
# #2283–#2287 Forensik: Spuren aus Untersuchungsberichten, Zeitleiste
# ─────────────────────────────────────────────────────────
from gutachten import spuren as _sp  # noqa: E402

_SP_FORMATE = {'json': 'json', 'csv': 'csv', 'pdf': 'pdf', 'txt': 'pdf', 'md': 'pdf', 'docx': 'pdf'}


def _sp_format(dateiname: str) -> str:
    return _SP_FORMATE.get(Path(dateiname or '').suffix.lower().lstrip('.'), 'pdf')


def _sp_vorschau(projekt_name: str, did: int) -> dict[str, Any]:
    """Dokument → Asservat (idempotent) + bei JSON/CSV die gelesenen Spur-Entwürfe."""
    rec = _gdb.get_dokument(DB_PATH, did, mit_text=True)
    if not rec or rec.get('projekt_name') != projekt_name:
        raise _vs.QuelleFehlt('Dokument nicht gefunden')
    aid, neu = _vs.als_asservat(DB_PATH, projekt_name, did)
    fmt = _sp_format(rec.get('dateiname') or '')
    out: dict[str, Any] = {'dok_id': did, 'asset_id': aid, 'asservat_neu': neu, 'format': fmt,
                           'dateiname': rec.get('dateiname') or '', 'sha256': rec.get('sha256') or ''}
    if fmt == 'pdf':
        q = _vs.quelle_dokument(DB_PATH, projekt_name, did, dok_root=_DOK_DIR)
        out['teile'] = len(_sp.teile(q['text']))
        return out
    text = str(rec.get('text') or '')
    spuren, warn = (_sp.parse_json if fmt == 'json' else _sp.parse_csv)(text)
    out.update({'vorschau': spuren, 'warnungen': warn})
    return out


@gutachten_bp.get('/gerichts/<path:projekt_name>/spuren')
@require_permission(Permission.GUTACHTEN_READ)
def gerichts_spuren_list(projekt_name: str):
    return jsonify({'spuren': _sp.liste(DB_PATH, projekt_name), 'arten': _sp.ART_LABEL})


@gutachten_bp.post('/gerichts/<path:projekt_name>/spuren/import')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_spuren_import(projekt_name: str):
    """Bericht hochladen (Feld ``file``) oder vorhandenes Dokument (``dok_id``) lesen.

    Gespeichert werden Dokument und Asservat (Chain of Custody ab Eingang);
    Spuren sind bis zur Übernahme nur Vorschau.
    """
    from shared.audit import audit_event
    from flask_jwt_extended import get_jwt_identity
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    user = str(get_jwt_identity())
    f = request.files.get('file')
    try:
        if f:
            ext = Path(f.filename or '').suffix.lower().lstrip('.')
            if ext not in _DOK_ALLOWED:
                return jsonify({'error': 'Nur PDF, DOCX, TXT, MD, JSON oder CSV erlaubt'}), 400
            did, _t = _dokument_anlegen(projekt_name, Path(f.filename or '').name,
                                        f.mimetype or '', f.read(), ext, user)
            audit_event('gutachten.dokument.uploaded', module='gutachten', outcome='success',
                        details={'projekt': projekt_name, 'dok_id': did, 'zweck': 'spuren',
                                 'user_id': user})
        else:
            did = int((request.get_json(silent=True) or {}).get('dok_id') or 0)
        return jsonify(_sp_vorschau(projekt_name, did))
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)


def _sp_pdf_prompt(projekt_name: str, data: dict[str, Any]):
    q = _vs.quelle_dokument(DB_PATH, projekt_name, int(data.get('dok_id') or 0), dok_root=_DOK_DIR)
    teile = _sp.teile(q['text'])
    nr = max(1, min(int(data.get('teil') or 1), len(teile)))
    return teile, nr, _sp.prompt_pdf(q['titel'], teile[nr - 1], nr=nr, von=len(teile))


@gutachten_bp.post('/gerichts/<path:projekt_name>/spuren/ki/prompt')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_spuren_ki_prompt(projekt_name: str):
    try:
        teile, nr, prompt = _sp_pdf_prompt(projekt_name, request.get_json(silent=True) or {})
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)
    return jsonify({'teil': nr, 'teile': len(teile), 'system': _sp.SYSTEM_PDF, 'prompt': prompt})


@gutachten_bp.post('/gerichts/<path:projekt_name>/spuren/ki/parse')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_spuren_ki_parse(projekt_name: str):
    data = request.get_json(silent=True) or {}
    antworten = data.get('antworten') if isinstance(data.get('antworten'), list) else [data.get('antwort') or '']
    listen, warn = [], []
    for i, a in enumerate(antworten, 1):
        if not str(a or '').strip():
            continue
        try:
            sp, w = _sp.parse_ki(str(a))
            listen.append(sp)
            warn += [f'Teil {i}: {x}' for x in w]
        except ValueError as ve:
            warn.append(f'Teil {i}: {ve}')
    if not listen:
        return jsonify({'error': '; '.join(warn) or 'Keine Antwort eingefügt.'}), 400
    return jsonify({'vorschau': _sp.zusammenfuehren(listen), 'warnungen': warn})


@gutachten_bp.post('/gerichts/<path:projekt_name>/spuren/ki/stream')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_spuren_ki_stream(projekt_name: str):
    """„⚡ Direkt mit KI“ für Teil ``teil`` (SSE). Ohne ``confirmed`` → 428 (#1519)."""
    from shared.ki_engine import OHNE_OBJEKT, KiAuftrag, ki_lauf_sse
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    if not data.get('confirmed'):
        return jsonify({'error': _md.m('bestatigungDerDatenubermittlungErforderl')}), 428
    try:
        teile, nr, prompt = _sp_pdf_prompt(projekt_name, data)
    except Exception as e:  # noqa: BLE001
        return _vs_fehler(e)

    def _fertig(voll: str) -> dict[str, Any]:
        try:
            sp, w = _sp.parse_ki(voll)
        except ValueError as ve:
            sp, w = [], [str(ve)]
        return {'vorschau': sp, 'warnungen': w, 'teil': nr, 'teile': len(teile),
                'antwort_vorschau': '' if sp else voll[:1500]}

    auftrag = KiAuftrag(prompt=prompt, herkunft=OHNE_OBJEKT, antwortform='json',
                        aufgabe='extraktion', system=_sp.SYSTEM_PDF, temperatur=0.1,
                        num_ctx=_VS_NUM_CTX, modul='gutachten', projekt=projekt_name,
                        vertraulichkeit='sensibel', egress_pflicht=True)
    return ki_lauf_sse(auftrag, finalize=_fertig)


@gutachten_bp.post('/gerichts/<path:projekt_name>/spuren')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_spuren_uebernehmen(projekt_name: str):
    """Geprüfte Spuren speichern: ``{spuren, dok_id?, asset_id?, herkunft, provider?}``."""
    from shared.audit import audit_event
    from flask_jwt_extended import get_jwt_identity
    if (r := _vs_projekt_oder_404(projekt_name)):
        return r
    data = request.get_json(silent=True) or {}
    spuren = [s for s in (data.get('spuren') or []) if isinstance(s, dict)]
    if not spuren:
        return jsonify({'error': 'Keine Spuren ausgewählt.'}), 400
    herkunft = str(data.get('herkunft') or 'manuell')
    if herkunft not in ('json', 'csv', 'pdf-ki', 'manuell'):
        herkunft = 'manuell'
    did = int(data.get('dok_id') or 0) or None
    aid = int(data.get('asset_id') or 0) or None
    if did:
        rec = _gdb.get_dokument(DB_PATH, did)
        if not rec or rec.get('projekt_name') != projekt_name:
            return jsonify({'error': 'Dokument nicht gefunden'}), 404
    if aid and not any(int(a['id']) == aid for a in _gdb.list_assets(DB_PATH, projekt_name)):
        return jsonify({'error': 'Asservat gehört nicht zu diesem Gutachten'}), 400
    user = str(get_jwt_identity())
    ids = _sp.speichern_viele(DB_PATH, projekt_name, spuren, dokument_id=did, asset_id=aid,
                              herkunft=herkunft, erstellt_von=user)
    if herkunft == 'pdf-ki' and ids:
        from shared import ki_herkunft
        ki_herkunft.vermerken_viele('gutachten', projekt_name, 'gutachten_spur', [str(i) for i in ids],
                                    provider=str(data.get('provider') or ''), uebernommen_von=user)
    audit_event('gutachten.spuren.uebernommen', module='gutachten', outcome='success',
                details={'projekt': projekt_name, 'anzahl': len(ids), 'herkunft': herkunft,
                         'dok_id': did, 'asset_id': aid, 'user_id': user})
    return jsonify({'ids': ids}), 201


def _sp_eigene(projekt_name: str, sid: int) -> dict[str, Any] | None:
    s = _sp.hole(DB_PATH, sid)
    return s if s and s.get('projekt_name') == projekt_name else None


@gutachten_bp.put('/gerichts/<path:projekt_name>/spuren/<int:sid>')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_spur_aendern(projekt_name: str, sid: int):
    if not _sp_eigene(projekt_name, sid):
        return jsonify({'error': 'Spur nicht gefunden'}), 404
    _sp.aendern(DB_PATH, sid, request.get_json(silent=True) or {})
    return jsonify(_sp.hole(DB_PATH, sid))


@gutachten_bp.delete('/gerichts/<path:projekt_name>/spuren/<int:sid>')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_spur_loeschen(projekt_name: str, sid: int):
    from shared.audit import audit_event
    from flask_jwt_extended import get_jwt_identity
    s = _sp_eigene(projekt_name, sid)
    if not s:
        return jsonify({'error': 'Spur nicht gefunden'}), 404
    if s.get('befund_id'):
        return jsonify({'error': 'Die Spur ist Grundlage eines Befundes. Statt zu löschen: '
                                 'als „verworfen“ mit Begründung markieren.'}), 409
    _sp.loeschen(DB_PATH, sid)
    audit_event('gutachten.spur.geloescht', module='gutachten', outcome='success',
                details={'projekt': projekt_name, 'spur_id': sid, 'user_id': get_jwt_identity()})
    return '', 204


def _sp_auswahl(projekt_name: str, ids: Any) -> list[dict[str, Any]]:
    gewollt = {int(x) for x in (ids or []) if str(x).isdigit()}
    return [s for s in _sp.liste(DB_PATH, projekt_name) if int(s['id']) in gewollt]


@gutachten_bp.post('/gerichts/<path:projekt_name>/spuren/befund-entwurf')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_spuren_befund_entwurf(projekt_name: str):
    """Ausgewählte Spuren → Befund-Entwurf zum Bearbeiten. Gespeichert wird nichts."""
    auswahl = _sp_auswahl(projekt_name, (request.get_json(silent=True) or {}).get('ids'))
    if not auswahl:
        return jsonify({'error': 'Keine Spuren ausgewählt.'}), 400
    docs = {int(s['dokument_id']) for s in auswahl if s.get('dokument_id')}
    titel = ''
    if len(docs) == 1:
        titel = (_gdb.get_dokument(DB_PATH, docs.pop()) or {}).get('dateiname') or ''
    return jsonify(_sp.befund_entwurf(auswahl, quelle_titel=titel))


@gutachten_bp.post('/gerichts/<path:projekt_name>/spuren/befund')
@require_permission(Permission.GUTACHTEN_WRITE)
def gerichts_spuren_befund_anlegen(projekt_name: str):
    """Bearbeiteten Entwurf als Befund speichern und die Spuren daran binden."""
    from shared.audit import audit_event
    from flask_jwt_extended import get_jwt_identity
    data = request.get_json(silent=True) or {}
    auswahl = _sp_auswahl(projekt_name, data.get('spur_ids'))
    if not auswahl:
        return jsonify({'error': 'Keine Spuren ausgewählt.'}), 400
    b = data.get('befund') if isinstance(data.get('befund'), dict) else {}
    if not str(b.get('titel') or '').strip():
        return jsonify({'error': 'Bitte einen Titel für den Befund angeben.'}), 400
    felder = {k: b.get(k) for k in ('titel', 'beschreibung_text', 'methode', 'werkzeug_name',
                                    'werkzeug_version', 'erhebung_datum', 'erhebung_ort',
                                    'beweisfrage_id', 'weitere_beweisfrage_ids', 'asset_ids')
              if k in b}
    _sanitize_html_fields(felder)   # Pentest 8.9.1 F-04 (#2295): wie jeder Befund-Speicherweg
    bid = _gdb.save_befund(DB_PATH, projekt_name=projekt_name, **felder)
    n = _sp.mit_befund_verknuepfen(DB_PATH, projekt_name, [int(s['id']) for s in auswahl], bid)
    audit_event('gutachten.befund.aus_spuren', module='gutachten', outcome='success',
                details={'projekt': projekt_name, 'befund_id': bid, 'spuren': n,
                         'user_id': get_jwt_identity()})
    return jsonify({'befund_id': bid, 'spuren': n}), 201


@gutachten_bp.get('/gerichts/<path:projekt_name>/zeitleiste')
@require_permission(Permission.GUTACHTEN_READ)
def gerichts_zeitleiste(projekt_name: str):
    return jsonify(_sp.zeitleiste(DB_PATH, projekt_name))
