"""Verwaltung der API-Tokens (#2324/#2327) — ``/api/admin/api-tokens``.

Nur ``admin:users``: Ein Token vergibt Zugriff, dieselbe Entscheidung wie ein
Konto. Anlegen verlangt zusätzlich einen frischen Nachweis (Step-up), weil
sonst eine gestohlene Sitzung sich einen dauerhaften Zugang bauen könnte.
"""
from __future__ import annotations

from typing import Any

from flask import Blueprint, request
from flask_jwt_extended import get_jwt_identity

from server.auth import api_tokens as tk
from server.auth.stepup import step_up_or_403
from server.auth.users_db import get_user_by_id, list_users
from server.models.permission import require_permission
from shared import meldungen as _md

api_tokens_bp = Blueprint('api_tokens', __name__)


def _audit(aktion: str, **details: Any) -> None:
    from server.api.admin import _audit_admin
    _audit_admin(aktion, **details)


def _firmen() -> dict[int, str]:
    from firmen.db import DEFAULT_DB_PATH, firmen_zeilen
    return {int(z['id']): z['name'] for z in map(dict, firmen_zeilen(DEFAULT_DB_PATH))}


def _projekte() -> list[dict[str, Any]]:
    """Projekte aller Fachmodule mit ihrer Firma, für die Auswahl."""
    from server.middleware.firma_acl import _DB_DIR, _MODULE_DBFILE
    from shared import db as _sdb
    from shared.firmen_link import MODULE_PROJECT_TABLES
    out: list[dict[str, Any]] = []
    for modul in tk.MODULE:
        datei = _MODULE_DBFILE.get(modul)
        if modul in ('firmen', 'gutachten') or datei not in MODULE_PROJECT_TABLES:
            continue
        tabelle = MODULE_PROJECT_TABLES[datei]
        tabelle = tabelle if isinstance(tabelle, str) else tabelle[0]
        con = None
        try:
            con = _sdb.connect(_DB_DIR / datei)
            for z in con.execute(
                    f'SELECT * FROM {tabelle}').fetchall():  # nosec B608 — Name aus fester Liste
                z = dict(z)
                name = z.get('name') or z.get('projekt_name') or z.get('project_name')
                if name and not z.get('is_deleted'):
                    out.append({'schluessel': f'{modul}:{name}', 'modul': modul,
                                'name': name, 'firmen_id': z.get('firmen_id')})
        except Exception:  # noqa: BLE001 — Modul noch nie benutzt: keine Tabelle
            continue
        finally:
            if con is not None:
                con.close()
    return out


@api_tokens_bp.get('')
@require_permission('admin:users')
def alle():
    firmen = _firmen()
    nutzer = {u['id']: u.get('email', '') for u in list_users()}
    out = tk.liste()
    for t in out:
        t['konto'] = nutzer.get(t['user_id'], t['user_id'])
        t['firmen_namen'] = [firmen.get(f, f'#{f}') for f in t['firmen']]
    return {'items': out}, 200


@api_tokens_bp.get('/optionen')
@require_permission('admin:users')
def optionen():
    return {
        'module': list(tk.MODULE), 'aktionen': list(tk.AKTIONEN), 'max_tage': tk.MAX_TAGE,
        'firmen': [{'id': i, 'name': n} for i, n in
                   sorted(_firmen().items(), key=lambda x: x[1].casefold())],
        'projekte': _projekte(),
        'konten': [{'id': u['id'], 'email': u.get('email', ''),
                    'name': u.get('display_name') or ''}
                   for u in list_users() if u.get('active')],
    }, 200


@api_tokens_bp.post('')
@require_permission('admin:users')
def anlegen():
    d = request.get_json(silent=True) or {}
    wer = str(get_jwt_identity())
    sperre = step_up_or_403(wer, d)
    if sperre:
        return sperre
    konto = get_user_by_id(str(d.get('user_id') or ''))
    if not konto or not konto.get('active'):
        return {'error': _md.m('apiTokenKontoFehlt')}, 400
    try:
        eingabe = tk.pruefe_eingabe(d)
        unbekannt = [f for f in eingabe['firmen'] if f not in _firmen()]
        if unbekannt:
            return {'error': _md.m('apiTokenFirmaFehlt')}, 400
        if eingabe['ki_ziel'] == 'cloud' and d.get('cloud_bestaetigt') is not True:
            return {'error': _md.m('apiTokenCloudBestaetigen'), 'code': 'cloud-bestaetigen'}, 428
        token, klartext = tk.anlegen(d, user_id=konto['id'], erstellt_von=wer)
        # Ein Token, das nie etwas öffnen kann, fällt sonst erst im Betrieb auf.
        try:
            tk.claims_fuer(token, konto)
        except tk.TokenAbgelehnt:
            tk.widerrufe(token['id'], von=wer, grund='Konto hat keine der gewählten Rechte')
            return {'error': _md.m('apiTokenOhneWirkung')}, 400
    except tk.TokenFehler as e:
        return {'error': str(e)}, 400
    _audit('api_token.created', token_id=token['id'], name=token['name'],
           konto=token['user_id'], module=token['module'], aktionen=token['aktionen'],
           firmen='alle' if token['alle_firmen'] else token['firmen'],
           projekte=token['projekte'], ki_ziel=token['ki_ziel'], laeuft_ab=token['laeuft_ab'])
    return {'token': token, 'klartext': klartext}, 201, {'Cache-Control': 'no-store'}


@api_tokens_bp.delete('/<int:token_id>')
@require_permission('admin:users')
def widerrufen(token_id: int):
    if not tk.lade(token_id):
        return {'error': _md.m('apiTokenFehlt')}, 404
    n = tk.widerrufe(token_id, von=str(get_jwt_identity()))
    if n:
        _audit('api_token.revoked', token_id=token_id)
    return {'widerrufen': n}, 200


@api_tokens_bp.post('/alle-widerrufen')
@require_permission('admin:users')
def alle_widerrufen():
    n = tk.widerrufe(None, von=str(get_jwt_identity()), grund='Notschalter')
    _audit('api_token.all_revoked', anzahl=n)
    return {'widerrufen': n}, 200


@api_tokens_bp.get('/<int:token_id>/zugriffe')
@require_permission('admin:users')
def verlauf(token_id: int):
    if not tk.lade(token_id):
        return {'error': _md.m('apiTokenFehlt')}, 404
    return {'items': tk.zugriffe(token_id, limit=request.args.get('limit', 200, type=int)),
            'aufbewahrung_tage': tk.PROTOKOLL_TAGE}, 200
