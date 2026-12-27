"""Durchsetzung für Zugriffe mit API-Token (#2326) — **fail-closed**.

Greift nur bei JWTs mit dem Claim ``atk``; normale Anmeldungen bleiben
unverändert. Für sie sind drei Prüfungen im Bestand bewusst fail-open
(Firmen-ACL ohne auflösbare Firma, Routen außerhalb der Fachmodule,
Token-Version bei Datenbankfehler). Für einen Schlüssel, der unbeaufsichtigt
benutzt wird, gilt überall das Gegenteil: Was nicht ausdrücklich erlaubt ist,
ist gesperrt.

Reihenfolge: Token noch gültig → Fachmodul-Pfad → nur lesen → Export-Recht →
Projekt → Firma. Danach laufen der Modul-Guard und die Prüfungen der Endpunkte
wie immer.
"""
from __future__ import annotations

import logging
from typing import Any

from flask import Flask, jsonify, request

from server.auth import api_tokens as tk
from shared import meldungen as _md

log = logging.getLogger(__name__)

#: Projekt- und Firmenlisten: keine Firma im Pfad, aber sie filtern selbst
#: nach ``allowed_firmen`` **und** ``atk_projekte`` (``shared/tenancy``).
LISTEN = frozenset({
    'firmen.list_all_firmen', 'cra.get_projekte', 'nis2.get_projekte', 'aiact.get_projekte',
    'dsgvo.get_projekte', 'wiba.list_projekte', 'risikobewertung.get_projekte',
    'compliance_audit.list_projekte',
})

#: Kataloge ohne Mandantendaten: Rechtstexte, Auswahlwerte, Skalen.
KATALOGE = frozenset({
    'cra.get_constants', 'cra.get_owasp_catalog', 'cra.tm_frameworks',
    'cra_konformitaet.constants', 'cra_meldung.constants', 'cra_akteure.constants',
    'nis2.get_constants', 'nis2.get_kapitel', 'aiact.get_constants',
    'aiact.get_owasp_llm_mapping', 'aiact_art5.catalog', 'aiact_gpai.requirements',
    'dsgvo.get_constants', 'dsgvo.get_kapitel', 'dsgvo_tom.get_ziele',
    'wiba.get_constants', 'wiba.get_catalog', 'wiba.tom_mapping',
    'risikobewertung.list_frameworks', 'risikobewertung.get_framework_felder',
    'firmen.get_constants',
})

_EXPORT = ('/export', '/download', '/docx', '/pdf', '/xlsx', '/report', '/berichte/',
           '.pdf', '.docx', '.xlsx', '.csv', '/nachweis')
_PROJEKT_PARAMETER = ('projekt_name', 'projekt', 'project_name')


def _merk() -> dict[str, Any]:
    """Merkzettel **am Request**, nicht an ``flask.g``: ``g`` hängt am
    App-Kontext und kann mehrere Requests überleben (#2085). Hier hieße das,
    dass ein Zugriff den Bereich eines anderen Tokens erbt."""
    return request.environ.setdefault('aics.api_token', {})


def token_claims() -> dict[str, Any] | None:
    """Claims eines Token-JWT oder ``None`` (keins / normale Anmeldung).

    ``decode_token`` prüft Signatur und Ablauf, aber nicht die Sperrliste —
    absichtlich: Ein nach einer Kontoänderung ungültiges Token-JWT soll hier
    ankommen, abgewiesen **und protokolliert** werden.
    """
    merk = _merk()
    if 'claims' not in merk:
        from flask_jwt_extended import decode_token
        merk['claims'] = None
        kopf = request.headers.get('Authorization', '')
        if kopf.startswith('Bearer ') and not kopf[7:].startswith(tk.PRAEFIX):
            try:
                claims = decode_token(kopf[7:].strip())
                if claims.get('atk') is not None:
                    merk['claims'] = claims
            except Exception:  # noqa: BLE001 — ungültiges JWT weist der Endpunkt ab
                pass
    return merk['claims']


def rate_schluessel() -> str:
    """Limit je Token statt je IP; ohne Token wie bisher."""
    from flask_limiter.util import get_remote_address
    claims = token_claims()
    return f"atk:{claims['atk']}" if claims else get_remote_address()


def _entscheide(claims: dict[str, Any]) -> str:
    """Leer = erlaubt, sonst der Ablehnungsgrund."""
    from server.auth.users_db import get_token_version
    from server.middleware.authz import _module_for_path
    from server.middleware.firma_acl import request_firmen_id

    token = tk.pruefe_nutzbar(tk.lade(int(claims['atk'])), request.remote_addr or '')
    if get_token_version(str(claims.get('sub'))) != claims.get('tv'):
        raise tk.TokenAbgelehnt('konto-geaendert', token)

    pfad = request.path or ''
    modul = _module_for_path(pfad) or ''
    _merk()['modul'] = modul
    if not modul or request.endpoint is None:
        return 'route-nicht-freigegeben'
    if request.method not in ('GET', 'HEAD'):
        return 'nur-lesen'
    if modul not in (claims.get('allowed_modules') or []):
        return 'modul-nicht-freigegeben'
    if (any(m in pfad.lower() for m in _EXPORT)
            and f'{modul}:export' not in (claims.get('permissions') or [])):
        return 'export-nicht-freigegeben'
    if request.endpoint in LISTEN or request.endpoint in KATALOGE:
        return ''

    erlaubt = claims.get('allowed_firmen')
    if modul == 'gutachten' and erlaubt is not None:
        # Gerichts- und Privatgutachten tragen keine Firma; die Auflösung liefe
        # über die Tabelle des Compliance-Audits und träfe bei gleichem Namen
        # das falsche Projekt.
        return 'firma-nicht-bestimmbar'

    werte = dict(request.view_args or {})
    projekt = next((str(werte[p]) for p in _PROJEKT_PARAMETER if werte.get(p)), '')
    # /risk-cockpit/by-projekt/<module>/<projekt>: Das Projekt gehört zum
    # genannten Modul, nicht zur Risikobewertung. Im falschen Modul aufgelöst
    # ergäbe ein gleichnamiges Projekt die Firma eines anderen Mandanten.
    projekt_modul = str(werte.get('module') or modul).lower().replace('ai_act', 'aiact')
    if projekt and projekt_modul not in (claims.get('allowed_modules') or []):
        return 'modul-nicht-freigegeben'
    _merk()['projekt'] = projekt
    if token['projekte'] and f'{projekt_modul}:{projekt}' not in token['projekte']:
        return 'projekt-nicht-freigegeben'

    firma = request_firmen_id(projekt_modul, werte)
    _merk()['firma'] = firma
    if erlaubt is None:
        return ''
    if firma is None:
        return 'firma-nicht-bestimmbar'
    return '' if firma in erlaubt else 'firma-nicht-freigegeben'


def _datensaetze(response: Any) -> int | None:
    """Umfang der Antwort — nur die Zahl, nie der Inhalt."""
    if not response.is_json or response.is_streamed or (response.content_length or 0) > 2_000_000:
        return None
    daten = response.get_json(silent=True)
    if isinstance(daten, list):
        return len(daten)
    if isinstance(daten, dict):
        laengen = [len(v) for v in daten.values() if isinstance(v, list)]
        return max(laengen) if laengen else 1
    return None


def melde_auffaelliges(befund: dict[str, bool], token_id: int, user_id: str, ip: str) -> None:
    from shared.audit import audit_event
    for schluessel, aktion in (('neue_ip', 'api_token.neue_ip'),
                               ('auffaellig', 'api_token.viele_ablehnungen')):
        if befund.get(schluessel):
            audit_event(aktion, module='admin',
                        details={'token_id': token_id, 'user_id': user_id, 'ip': ip})


def register_api_token_guard(app: Flask) -> None:
    @app.before_request
    def _api_token_guard():  # noqa: ANN202
        if request.method == 'OPTIONS':
            return None
        claims = token_claims()
        if not claims:
            return None
        try:
            grund = _entscheide(claims)
        except tk.TokenAbgelehnt as e:
            _merk()['grund'] = e.grund
            return jsonify({'error': _md.m('apiTokenUngueltig'), 'code': 'api-token-ungueltig'}), 401
        except Exception:  # noqa: BLE001 — nicht prüfbar heißt gesperrt
            log.exception('API-Token nicht prüfbar')
            _merk()['grund'] = 'pruefung-fehlgeschlagen'
            return jsonify({'error': _md.m('apiTokenNichtPruefbar'),
                            'code': 'api-token-nicht-pruefbar'}), 503
        if grund:
            _merk()['grund'] = grund
            return jsonify({'error': _md.m('apiTokenNichtErlaubt'), 'code': grund}), 403
        return None

    @app.after_request
    def _api_token_protokoll(response):  # noqa: ANN001, ANN202
        claims = token_claims()
        if not claims:
            return response
        ip = request.remote_addr or ''
        nutzer = str(claims.get('sub') or '')
        try:
            befund = tk.protokolliere(
                token_id=int(claims['atk']), user_id=nutzer, ip=ip,
                methode=request.method, pfad=request.path, status=response.status_code,
                modul=_merk().get('modul', ''), firmen_id=_merk().get('firma'),
                projekt=_merk().get('projekt', ''), grund=_merk().get('grund', ''),
                datensaetze=_datensaetze(response) if response.status_code < 400 else None)
            melde_auffaelliges(befund, int(claims['atk']), nutzer, ip)
        except Exception:  # noqa: BLE001
            # Zusage: kein Zugriff ohne Protokoll. Dann eben keine Antwort.
            log.exception('API-Token-Zugriff nicht protokollierbar')
            return app.make_response((jsonify({'error': _md.m('apiTokenNichtPruefbar'),
                                               'code': 'protokoll-nicht-verfuegbar'}), 503))
        return response
