"""Authentication API (#214 - Auth & RBAC).

JWT-basierte Authentifizierung mit User/Role/Permission-Management.
"""

from __future__ import annotations

import logging
import os
import re
import json
from datetime import datetime, timedelta

from flask import Blueprint, request, jsonify, current_app
from flask_jwt_extended import create_access_token, jwt_required, get_jwt_identity, get_jwt
from werkzeug.security import generate_password_hash, check_password_hash

from server.config.database import transaction
from server.models import RoleEnum, Permission, ROLE_PERMISSIONS
from server.auth import get_ldap_authenticator
from server.auth import totp as totp_helper
from server.auth.users_db import (
    ensure_db as users_ensure_db,
    get_user_by_email,
    get_user_by_id,
    verify_password,
    revoke_token,
    update_last_login,
    get_totp_state,
    update_totp_backup_codes,
    create_password_reset_token,
    consume_password_reset_token,
)
from shared import meldungen as _md

log = logging.getLogger(__name__)

EMAIL_REGEX = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
MIN_PASSWORD_LENGTH = 8
MAX_LOGIN_ATTEMPTS = 5
LOGIN_ATTEMPT_WINDOW = 300  # 5 minutes in seconds


auth_bp = Blueprint('auth', __name__)


# ─────────────────────────────────────────────────────────────────────────────
# Models (SQLAlchemy würde hier verwendet, für jetzt: Mocks)
# ─────────────────────────────────────────────────────────────────────────────

# Users werden jetzt aus users.sqlite geladen (siehe server/auth/users_db.py).
# Demo-Users werden nur angelegt wenn ENABLE_DEMO_USERS=true gesetzt ist.
users_ensure_db()


def build_login_response(user: dict) -> dict:
    """Erzeugt Access-Token + User-Payload für einen erfolgreich authentifizierten User.

    Gemeinsamer Helper für Passwort-Login, 2FA-Login und Passkey-Login (Sprint ε),
    damit Permission-Auflösung + Token-Claims an genau einer Stelle leben.
    """
    from server.models.permission import resolve_permissions, allowed_modules_for
    # #1779: Gruppenrechte auflösen, BEVOR Permissions gerechnet werden. Die
    # Berechtigungen stehen im Token, nicht in einer Abfrage je Request — wer
    # hier nicht auflöst, hat die Gruppe nirgends. ``effektiv`` liefert eine
    # Kopie; das Konto selbst wird nicht verändert.
    try:
        from server.auth.groups_db import effektiv
        user = effektiv(user)
    except Exception:  # noqa: BLE001
        log.warning("Gruppenrechte konnten nicht aufgelöst werden", exc_info=True)
    extra_perms = user.get('extra_permissions', []) or []
    permissions = resolve_permissions(user['roles'], extra_perms)
    allowed_modules = allowed_modules_for(
        user['roles'], extra_perms, user.get('allowed_modules'),
    )
    # #1185: Objekt-RBAC — Firmen-Whitelist. Admins (admin-Rolle) sind nie eingeschränkt
    # (None = alle Firmen); für andere wird die User-Whitelist übernommen.
    is_admin = 'admin' in (user.get('roles') or [])
    allowed_firmen = None if is_admin else user.get('allowed_firmen')
    try:
        expires_hours = int(os.getenv('JWT_EXPIRES_HOURS', '24'))
    except ValueError:
        expires_hours = 24

    access_token = create_access_token(
        identity=user['id'],
        additional_claims={
            'email': user['email'],
            'roles': user['roles'],
            'permissions': permissions,
            'extra_permissions': extra_perms,
            'allowed_modules': allowed_modules,
            'allowed_firmen': allowed_firmen,  # #1185 Objekt-RBAC (None = alle)
            'display_name': user.get('display_name', ''),
            # #738 (AUTH-13): Token-Version für sofortige Revocation
            'tv': int(user.get('token_version', 0) or 0),
        },
        expires_delta=timedelta(hours=expires_hours),
    )
    # Sprint ε Phase D: MFA-Enforcement-Status anhängen (lockout-sicher — Flag,
    # kein Block; Frontend erzwingt Einrichtung nach Ablauf der Grace-Period).
    mfa: dict = {}
    try:
        from server.auth.mfa_policy import evaluate_enforcement
        mfa = evaluate_enforcement(user)
    except Exception:
        log.warning("MFA-Enforcement-Status konnte nicht ermittelt werden", exc_info=True)
        mfa = {}
    return {
        'access_token': access_token,
        'user': {
            'id': user['id'],
            'email': user['email'],
            'roles': user['roles'],
            'permissions': permissions,
            'extra_permissions': extra_perms,
            'allowed_modules': allowed_modules,
            'display_name': user.get('display_name', ''),
            # #1779: woher die Rechte kommen. Die Oberfläche muss das nicht
            # auswerten; es beantwortet die Frage „warum darf ich das?".
            'gruppen': [g.get('name') for g in (user.get('gruppen') or [])],
            # #2105: erzwungene Kennwortänderung bei nächster Anmeldung.
            'must_change_password': bool(user.get('must_change_password')),
        },
        'mfa': mfa,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────────────────────────


def _validate_email(email: str) -> tuple[bool, str | None]:
    """Validiere Email-Format."""
    if not email or len(email) > 254:
        return False, 'Invalid email format'
    if not re.match(EMAIL_REGEX, email):
        return False, 'Invalid email format'
    return True, None


def _validate_password(password: str) -> tuple[bool, str | None]:
    """Validiere Password."""
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return False, f'Password must be at least {MIN_PASSWORD_LENGTH} characters'
    return True, None


def _audit_auth(action: str, outcome: str = 'success', **details):
    """Semantisches Auth-Audit-Event (#739 / CFG-3). Darf den Flow nie blockieren."""
    try:
        from shared.audit import audit_event
        audit_event(action, module='auth', outcome=outcome, details=details)
    except Exception:
        # Audit-Schreibfehler dürfen den Auth-Flow nicht blockieren, aber NICHT
        # still verschluckt werden (Nachvollziehbarkeit/Compliance).
        log.exception("Auth-Audit-Event '%s' konnte nicht geschrieben werden", action)


def _check_rate_limit(client_ip: str) -> tuple[bool, str | None]:
    """Prüft (ohne zu zählen), ob die IP ihr Limit erreicht hat.

    #739 (AUTH-8): zählt NUR fehlgeschlagene Versuche (via _record_failed_attempt),
    nicht jeden Aufruf — erfolgreiche Logins erhöhen das Limit nicht.
    """
    attempts_dict = current_app.login_attempts
    now = datetime.now().timestamp()
    entry = attempts_dict.get(client_ip)
    if not entry:
        return True, None
    count, timestamp = entry
    if now - timestamp > LOGIN_ATTEMPT_WINDOW:
        attempts_dict.pop(client_ip, None)  # Fenster abgelaufen
        return True, None
    if count >= MAX_LOGIN_ATTEMPTS:
        return False, 'Too many attempts. Try again later.'
    return True, None


def _record_failed_attempt(client_ip: str):
    """Zählt einen fehlgeschlagenen Auth-/Reset-Versuch der IP (#739)."""
    attempts_dict = current_app.login_attempts
    now = datetime.now().timestamp()
    entry = attempts_dict.get(client_ip)
    if not entry or (now - entry[1] > LOGIN_ATTEMPT_WINDOW):
        attempts_dict[client_ip] = (1, now)
    else:
        attempts_dict[client_ip] = (entry[0] + 1, entry[1])


def _reset_rate_limit(client_ip: str):
    """Setze Rate Limit nach erfolgreichem Login zurück."""
    current_app.login_attempts.pop(client_ip, None)


@auth_bp.post('/login')
def login():
    """Benutzer-Login mit Email + Passwort
    ---
    tags:
      - auth
    security: []
    parameters:
      - in: body
        name: credentials
        required: true
        schema:
          type: object
          required: [email, password]
          properties:
            email:
              type: string
              format: email
            password:
              type: string
              format: password
    responses:
      200:
        description: Login erfolgreich
        schema:
          type: object
          properties:
            access_token:
              type: string
              description: JWT Bearer Token (24h gültig)
            user:
              type: object
              properties:
                id: {type: string}
                email: {type: string}
                roles: {type: array, items: {type: string}}
                permissions: {type: array, items: {type: string}}
      400:
        description: Validierungsfehler (Email/Passwort-Format)
      401:
        description: Ungültige Credentials
      429:
        description: Zu viele Login-Versuche
    """

    # Rate Limit Check
    client_ip = request.remote_addr or 'unknown'
    rate_ok, rate_error = _check_rate_limit(client_ip)
    if not rate_ok:
        _audit_auth('auth.login', outcome='rate_limited', ip=client_ip)
        return {'error': rate_error}, 429

    data = request.get_json() or {}
    email = data.get('email', '').strip()
    password = data.get('password', '')

    valid_email, email_error = _validate_email(email)
    if not valid_email:
        return {'error': email_error}, 400

    valid_password, password_error = _validate_password(password)
    if not valid_password:
        return {'error': password_error}, 400

    # Try LDAP authentication first (if enabled)
    user = None
    ldap_user_info = None

    ldap_auth = get_ldap_authenticator()
    if ldap_auth:
        ldap_user_info = ldap_auth.authenticate(email, password)
        if ldap_user_info:
            # Map LDAP groups to roles
            group_mapping_json = os.getenv('LDAP_GROUP_MAPPING', '{}')
            try:
                group_mapping = json.loads(group_mapping_json)
            except json.JSONDecodeError:
                group_mapping = {}

            from server.auth.ldap import map_ldap_groups_to_roles
            roles = map_ldap_groups_to_roles(ldap_user_info.get('groups', []), group_mapping)
            if not roles:
                # #1184: fail-closed — KEIN impliziter Modulzugriff ohne Gruppen-Mapping.
                # Ein expliziter Default-Rollen-Opt-in (Risikoakzeptanz des Admins) ist
                # nur über LDAP_DEFAULT_ROLE möglich; ohne den wird der Login verweigert.
                from shared.redaction import mask_email  # lokal (Import unten erst später)
                default_role = (os.getenv('LDAP_DEFAULT_ROLE') or '').strip()
                if default_role:
                    roles = [default_role]
                    _audit_auth('auth.ldap.default_role', outcome='success',
                                ip=client_ip, email=mask_email(email),
                                groups=ldap_user_info.get('groups', []), role=default_role)
                else:
                    _audit_auth('auth.ldap.no_role_mapping', outcome='fail',
                                ip=client_ip, email=mask_email(email),
                                groups=ldap_user_info.get('groups', []))
                    return {'error': 'LDAP-Login erfolgreich, aber keine Rolle zugeordnet. '
                            'Bitte Gruppen-Mapping (LDAP_GROUP_MAPPING) durch einen '
                            'Administrator konfigurieren.'}, 403

            ldap_user_info['roles'] = roles
            user = ldap_user_info

    # Fallback to local authentication (SQLite users.sqlite)
    if not user:
        local_user = get_user_by_email(email)
        if local_user:
            # Account-Lockout-Check (Phase 6.2)
            from server.auth.users_db import is_account_locked, record_failed_login
            locked, remaining = is_account_locked(local_user['id'])
            if locked:
                minutes = max(1, remaining // 60)
                _audit_auth('auth.login', outcome='locked', ip=client_ip,
                            user_id=local_user['id'])
                return {
                    'error': f'Account gesperrt. Bitte in {minutes} Min. erneut versuchen oder Admin kontaktieren.',
                    'locked': True,
                    'retry_after_seconds': remaining,
                }, 423  # 423 Locked
            if verify_password(local_user, password):
                user = local_user
                update_last_login(local_user['id'])
            else:
                # Failed-Login-Counter erhöhen
                count, locked_for = record_failed_login(local_user['id'])
                _record_failed_attempt(client_ip)
                if locked_for > 0:
                    _audit_auth('auth.login', outcome='locked', ip=client_ip,
                                user_id=local_user['id'], reason='too_many_failures')
                    return {
                        'error': f'Zu viele Fehlversuche. Account für {locked_for // 60} Min. gesperrt.',
                        'locked': True,
                    }, 423

    if not user:
        # #1177: E-Mail eines Fehlversuchs maskiert ablegen (kein PII-Volltext im Audit).
        from shared.redaction import mask_email
        _audit_auth('auth.login', outcome='fail', ip=client_ip, email=mask_email(email))
        _record_failed_attempt(client_ip)
        return {'error': 'Invalid email or password'}, 401

    # 2FA-Check (Phase 7.3): nur für lokale Accounts; LDAP-User haben kein totp-Feld
    if user.get('id') and not ldap_user_info:
        totp_state = get_totp_state(user['id'])
        # #738 (AUTH-4): MFA ist aktiv, wenn TOTP aktiviert ODER mind. ein Passkey
        # registriert ist. Passkey-only-MFA wurde bislang beim Passwort-Login
        # übersprungen (Bypass) — jetzt wird in beiden Fällen ein 2. Faktor verlangt.
        from server.auth.users_db import count_webauthn_credentials
        passkey_count = count_webauthn_credentials(user['id'])
        mfa_active = totp_state['enabled'] or passkey_count > 0
        if mfa_active:
            totp_code = str(data.get('totp_code', '')).strip()
            # TOTP-Erstfaktor-Pfad nur, wenn TOTP aktiv UND Code mitgeliefert.
            if totp_state['enabled'] and totp_code:
                verified = totp_helper.verify_code(totp_state['secret'] or '', totp_code)
                if not verified:
                    matched, remaining_hashes = totp_helper.consume_backup_code(
                        totp_state['backup_code_hashes'], totp_code,
                    )
                    if matched:
                        update_totp_backup_codes(user['id'], remaining_hashes)
                        verified = True
                if not verified:
                    _audit_auth('auth.login', outcome='fail', ip=client_ip,
                                user_id=user['id'], reason='totp_invalid')
                    _record_failed_attempt(client_ip)
                    return {'error': _md.m('ungultigerAuthenticatorCode')}, 401
            else:
                # Kein gültiger TOTP-Erstfaktor → 2. Faktor zwingend via Challenge.
                # Passkey-only-User MÜSSEN den WebAuthn-2FA-Flow durchlaufen.
                challenge = create_access_token(
                    identity=user['id'],
                    additional_claims={'twofa_challenge': True, 'email': user['email']},
                    expires_delta=timedelta(minutes=5),
                )
                methods = (['totp'] if totp_state['enabled'] else []) + \
                          (['passkey'] if passkey_count > 0 else [])
                antwort = {
                    'totp_required': True,
                    'mfa_required': True,
                    'challenge_token': challenge,
                    'methods': methods,
                }
                # #1811: Ein Passkey gilt nur für die Domain, unter der er
                # registriert wurde (RP-ID). Wird die Anwendung später unter
                # einem anderen Namen aufgerufen, verlangt das Konto einen
                # zweiten Faktor, den es nicht mehr erfüllen kann — und der
                # Anwender sucht den Fehler beim Kennwort. Passt die RP-ID
                # nicht zu einem hinterlegten Passkey, sagt die Antwort das.
                if passkey_count and not totp_state['enabled']:
                    hinweis = _passkey_domain_hinweis(user['id'])
                    if hinweis:
                        antwort['passkey_domain_hinweis'] = hinweis
                return jsonify(antwort), 200

    # Reset rate limit on successful login
    _reset_rate_limit(client_ip)
    _audit_auth('auth.login', outcome='success', ip=client_ip, user_id=user.get('id'))

    return jsonify(build_login_response(user)), 200


def _passkey_domain_hinweis(user_id: str) -> str:
    """Passt wenigstens ein Passkey zur aktuellen Domain? (#1811)

    Gibt einen Hinweistext zurück, wenn **keiner** passt — sonst einen leeren
    String. Passkeys ohne vermerkte RP-ID (Altbestand vor #1811) gelten als
    unbekannt und lösen keinen Hinweis aus: „könnte passen" ist keine Grundlage
    für eine Warnung, die den Anwender vom richtigen Weg abbringt.
    """
    try:
        from server.auth import users_db as _u
        from shared import webauthn as wa

        aktuell = str((wa.get_rp_config() or {}).get('rp_id') or '')
        if not aktuell:
            return ''
        hinterlegt = [str(c.get('rp_id') or '') for c in _u.list_webauthn_credentials(user_id)]
        bekannt = [r for r in hinterlegt if r]
        if not bekannt or any(r == aktuell for r in bekannt):
            return ''
        return (f"Für dieses Konto ist ein Passkey hinterlegt, der für "
                f"„{bekannt[0]}“ gilt. Unter „{aktuell}“ ist er nicht nutzbar — "
                f"entweder die Anwendung über den gewohnten Namen aufrufen oder "
                f"die Administration den zweiten Faktor zurücksetzen lassen.")
    except Exception:  # noqa: BLE001 — ein Hinweis darf keine Anmeldung verhindern
        return ''


@auth_bp.post('/login/verify-2fa')
def login_verify_2fa():
    """Zweiter Schritt des 2FA-Logins: tauscht Challenge-Token + Code → Access-Token.

    Body: { "challenge_token": "...", "code": "123456" }
    """
    # #739 (AUTH-8): Rate-Limit auch auf die 2FA-Verifikation (Brute-Force des
    # 6-stelligen Codes verhindern).
    client_ip = request.remote_addr or 'unknown'
    rate_ok, rate_error = _check_rate_limit(client_ip)
    if not rate_ok:
        _audit_auth('auth.2fa_verify', outcome='rate_limited', ip=client_ip)
        return {'error': rate_error}, 429

    data = request.get_json() or {}
    challenge = str(data.get('challenge_token', '')).strip()
    code = str(data.get('code', '')).strip()

    if not challenge or not code:
        return {'error': _md.m('challengeTokenUndCodeErforderlich')}, 400

    # Challenge-Token validieren (handled by flask_jwt_extended via header normally —
    # hier dekodieren wir manuell, da es im Body kommt)
    from flask_jwt_extended import decode_token
    try:
        decoded = decode_token(challenge)
    except Exception:
        log.warning("2FA-Challenge-Token ungültig oder abgelaufen", exc_info=True)
        return {'error': _md.m('challengeTokenUngultigOderAbgelaufen')}, 401

    if not decoded.get('twofa_challenge'):
        return {'error': 'Falscher Token-Typ'}, 401

    user_id = decoded.get('sub')
    user = get_user_by_id(user_id) if user_id else None
    if not user:
        return {'error': _md.nicht_gefunden('user')}, 404

    totp_state = get_totp_state(user_id)
    if not totp_state['enabled']:
        return {'error': _md.m('faIstNichtAktiviert')}, 400

    verified = totp_helper.verify_code(totp_state['secret'] or '', code)
    if not verified:
        matched, remaining_hashes = totp_helper.consume_backup_code(
            totp_state['backup_code_hashes'], code,
        )
        if matched:
            update_totp_backup_codes(user_id, remaining_hashes)
            verified = True
    if not verified:
        _audit_auth('auth.2fa_verify', outcome='fail', ip=client_ip, user_id=user_id)
        _record_failed_attempt(client_ip)
        return {'error': _md.m('codeUngultigOderAbgelaufen')}, 401

    update_last_login(user_id)
    _reset_rate_limit(client_ip)
    _audit_auth('auth.2fa_verify', outcome='success', ip=client_ip, user_id=user_id)
    return jsonify(build_login_response(user)), 200


@auth_bp.get('/profile')
@jwt_required()
def get_profile():
    """Aktueller User mit Rollen und Permissions
    ---
    tags:
      - auth
    security:
      - Bearer: []
    responses:
      200:
        description: User-Profil
        schema:
          type: object
          properties:
            id: {type: string}
            email: {type: string}
            roles: {type: array, items: {type: string}}
            permissions: {type: array, items: {type: string}}
      401:
        description: Token fehlt oder ungültig (z.B. revoked)
    """
    user_id = get_jwt_identity()
    claims = get_jwt()
    # Issue #388: globaler Modul-Deaktivierungs-Filter aus app config
    disabled_modules: list[str] = []
    try:
        from ai_compliance_suite.config import load_config
        cfg = load_config()
        disabled_modules = list((cfg.get('modules') or {}).get('disabled') or [])
    except Exception:
        log.warning("Modul-Deaktivierungs-Filter konnte nicht geladen werden", exc_info=True)

    # Modul-Whitelist aus Lizenz (#370 + #413 + #1510)
    # WICHTIG (#1510): Ein **leeres** ``[]`` ist das toxische Signal für das
    # Frontend (= „blockiere ALLE Module", fail-CLOSED). Auf RAM-armen Servern
    # liefert ein kalt gestarteter/transient fehlgeschlagener Worker fälschlich
    # einen leeren License-State → die UI zeigte „Modul nicht lizenziert", ein
    # zweiter Klick (warmer Worker) ging. Deshalb:
    #   - state ok/demo  → konkrete Modul-Liste (['*'] = alle, sonst Whitelist)
    #   - sonst (no-license/read-only/kalt) → **null** (NICHT []), damit das
    #     Frontend fail-OPEN filtert (Module sichtbar). Der Backend-Write-Gate
    #     erzwingt die Lizenz weiterhin — Sichtbarkeit ≠ Schreibrecht.
    #   - leeres [] wird nur bei *bestätigt* aktiver Lizenz mit 0 Modulen gesendet.
    #
    # #1712: Zusätzlich die **aufgelöste** Modul-Liste mitsenden
    # (``license_effective_modules``). Bisher musste das Frontend die
    # Lizenzregeln selbst nachbauen — dabei fiel WiBA durch, obwohl es als
    # Grundpreis-Modul (shared/licensing/modules.BASE_MODULES) immer enthalten
    # ist. Jetzt ist das Backend die einzige Quelle; ``null`` behält die
    # #1510-Fail-Open-Semantik.
    license_state: dict = {}
    license_modules: list[str] | None = None
    license_effective_modules: list[str] | None = None
    try:
        from server import license_state as _ls
        st = _ls.get_state()
        license_state = st.to_dict()
        if st.state in ('ok', 'demo'):
            license_modules = list(st.modules)
            try:
                from shared.licensing import modules as _lic
                license_effective_modules = _lic.effective_modules(st.is_module_allowed)
            except Exception:
                log.warning("Effektive Lizenz-Module konnten nicht aufgelöst werden",
                            exc_info=True)
    except Exception:
        log.warning("Lizenz-Modul-Whitelist konnte nicht geladen werden", exc_info=True)

    # #2105: erzwungene Kennwortänderung — aus der DB, nicht aus Claims (das Flag
    # ändert sich ohne neues Token). Best-effort: fehlt der Zugriff, kein Zwang.
    must_change = False
    try:
        _u = get_user_by_id(user_id)
        must_change = bool(_u.get('must_change_password')) if _u else False
    except Exception:
        log.warning("must_change_password konnte nicht geladen werden", exc_info=True)

    # #2225: Rechte so rechnen, wie das Backend sie bei JEDER Anfrage prüft
    # (``require_permission`` → ``has_permission(rollen, recht, extra)``): aus den
    # Rollen im Token mit der AKTUELLEN Zuordnung Rolle → Recht. Bis hierhin kam
    # die beim Login eingefrorene Liste zurück — eine Berechtigung, die ein Update
    # neu einführt, fehlte damit bis zu 24 h in der Oberfläche, obwohl der Server
    # sie längst gewährte. Ein Admin mit Sitzung von vor 8.9.0-beta.2 landete beim
    # Klick auf „Unterschriften" stumm in der Firmenübersicht. Rollenänderungen
    # wirken weiter erst mit neuem Token (die Rollen stammen aus ihm) — nur die
    # Zuordnung ist aktuell. ``allowed_modules`` bleibt bewusst der Claim: er
    # enthält eine explizite Whitelist, die sich daraus nicht zurückgewinnen
    # lässt; neu zu rechnen könnte ein eingeschränktes Konto ERWEITERN.
    from server.models.permission import resolve_permissions as _rechte
    _rollen = claims.get('roles') or []
    _extra = claims.get('extra_permissions') or []
    if not _rollen and isinstance(claims.get('sub'), dict):   # Legacy wie require_permission
        _rollen = claims['sub'].get('roles', []) or []
        _extra = claims['sub'].get('extra_permissions', _extra) or []

    return jsonify({
        'id': user_id,
        'email': claims.get('email', ''),
        'roles': claims.get('roles', []),
        'permissions': _rechte(_rollen, _extra),
        'extra_permissions': claims.get('extra_permissions', []),
        'allowed_modules': claims.get('allowed_modules'),
        'display_name': claims.get('display_name', ''),
        'must_change_password': must_change,  # #2105
        'disabled_modules': disabled_modules,
        'license_modules': license_modules,
        'license_effective_modules': license_effective_modules,  # #1712
        'license_state': license_state,
        # #1908: Welchen Stand diese Installation wirklich fährt.
        #
        # Die Fußzeile zeigte bisher `version` aus `frontend/package.json` —
        # den **Build-Wert des Frontends**. Auf einem Dev-Image steht dort eine
        # Release-Nummer, obwohl der Stand keine ist; bei v8.2.1 war das live
        # so. Wer einen Befund dokumentiert, muss den Stand benennen können,
        # also kommt er vom Server und nicht aus dem Bundle.
        'app_stand': _app_stand(),
    }), 200


def _app_stand() -> dict:
    """Version und Reife des laufenden Stands — für die Fußzeile.

    Bewusst **keine** Infrastrukturdetails (Quellrepo, Digest): Die stehen in
    der Administration hinter ``admin:config``. Hier geht es nur darum, ob der
    Stand eine Freigabe ist — das muss jeder sehen, der mit der Akte arbeitet.
    """
    import os

    from shared.deploy.kanal import ist_vorabfassung

    version = (os.environ.get('APP_VERSION') or '').strip()
    tag = (os.environ.get('APP_IMAGE_TAG') or '').strip()
    return {
        'version': version or 'unknown',
        'vorabfassung': ist_vorabfassung(version),
        'unveroeffentlicht': bool(tag) and (
            tag == 'main' or tag.startswith('sha-') or tag.startswith('pr-')),
    }


@auth_bp.post('/logout')
@jwt_required()
def logout():
    """Logout — Token in Blacklist
    ---
    tags:
      - auth
    security:
      - Bearer: []
    responses:
      200:
        description: Logout erfolgreich
        schema:
          type: object
          properties:
            message: {type: string}
    """
    jwt_data = get_jwt()
    jti = jwt_data.get('jti', '')
    expires_at = int(jwt_data.get('exp', 0))
    user_id = get_jwt_identity() or ''
    revoke_token(jti, user_id=user_id if isinstance(user_id, str) else '', expires_at=expires_at)
    return jsonify({'message': 'Successfully logged out'}), 200


@auth_bp.get('/public-config')
def public_config():
    """#417: Frontend-Config, vor Login lesbar. Kein Auth — bewusst public.

    Liefert nur Boolean-Flags, keine sensitiven Daten.
    """
    # #1737: Was hier gemeldet wird, muss dem entsprechen, was die Anwendung TUT.
    # Vorher stand hier der rohe ENV-Wert: ein Produktiv-Stack mit geerbtem
    # ENABLE_DEMO_USERS=true meldete 'demo_users_enabled: true' und 'development',
    # obwohl gar keine Demo-User angelegt werden (fail-closed seit #744). Der Login
    # zeigte also "Test-Umgebung" auf Produktiv — genau dort, wo ein Bediener sich
    # orientiert, ob er scharf arbeitet — und lud zum Durchprobieren der
    # dokumentierten Demo-Zugänge ein.
    from server.auth.password_policy import demo_mode_aktiv
    demo_enabled = demo_mode_aktiv()
    is_production = (os.getenv('FLASK_ENV', '').lower() == 'production') and not demo_enabled
    # #1905: Der Portal-Modus (``AICS_PORTAL=soc``) ist mit dem SOC entfallen.
    # Die Variable wird nicht mehr gelesen — ein Stack, in dessen Umgebung sie
    # noch steht, startet unverändert. Sie zu beanstanden hieße, einen
    # Container an einer Angabe scheitern zu lassen, die nichts mehr bedeutet.
    return jsonify({
        'demo_users_enabled': demo_enabled,
        'sso_enabled': False,  # noch nicht implementiert
        'env': 'production' if is_production else 'development',
    }), 200


@auth_bp.post('/password/forgot')
def password_forgot():
    """Self-Service Reset-Anforderung (#407 Option A).

    Liefert immer 200 mit der gleichen Meldung (Enumeration-Schutz). Wenn die
    E-Mail existiert wird intern ein Single-Use-Token erzeugt. Solange kein
    SMTP konfiguriert ist, wird der Reset-Link im app.log + im Response für
    DEV-Modus ausgegeben (nur wenn ENABLE_DEMO_USERS=true).
    """
    import logging
    data = request.get_json(silent=True) or {}
    email = str(data.get('email') or '').strip().lower()
    log = logging.getLogger(__name__)

    response_payload = {
        'ok': True,
        'message': _md.m('fallsDieEMailExistiertWurdeEinResetLinkV'),
    }

    # #739 (AUTH-11): Rate-Limit gegen Token-Generierungs-/Enumeration-Spam.
    # Antwort bleibt einheitlich 200 (Enumeration-Schutz) — bei Überschreitung 429.
    client_ip = request.remote_addr or 'unknown'
    rate_ok, rate_error = _check_rate_limit(client_ip)
    if not rate_ok:
        _audit_auth('auth.password_reset_requested', outcome='rate_limited', ip=client_ip)
        return {'error': rate_error}, 429
    # Jeder Aufruf zählt (Volumen-Drosselung, unabhängig ob E-Mail existiert).
    _record_failed_attempt(client_ip)

    if not email or not re.match(EMAIL_REGEX, email):
        return jsonify(response_payload), 200

    user = get_user_by_email(email)
    if not user:
        return jsonify(response_payload), 200

    token = create_password_reset_token(user['id'], ttl_seconds=3600)
    # #737: Reset-Token ist ein Authentifizierungs-Geheimnis → NIEMALS ins Log
    # (Log-Leser könnten beliebige Accounts übernehmen). Nur Event auditieren.
    try:
        from shared.audit import audit_event
        audit_event('auth.password_reset_requested', module='auth',
                    details={'user_id': user['id']})
    except Exception:
        log.exception("Audit-Event 'auth.password_reset_requested' konnte nicht geschrieben werden")

    # Nur im DEV-/Demo-Modus den Token zurückgeben, damit man ohne SMTP testen kann.
    # #1737: NIE in Produktion. Dieser Endpunkt ist unauthentifiziert — wer eine
    # E-Mail-Adresse kennt, bekam hier einen gültigen Single-Use-Reset-Link für
    # dieses Konto und damit das Konto selbst, Administratoren eingeschlossen.
    # Auf Stack 50 (Produktiv) war ENABLE_DEMO_USERS=true gesetzt; der Vorbehalt
    # aus #744 (fail-closed bei FLASK_ENV=production) fehlte an dieser Stelle.
    from server.auth.password_policy import demo_mode_aktiv
    if demo_mode_aktiv():
        response_payload['reset_url'] = f'/account/reset?token={token}'

    return jsonify(response_payload), 200


@auth_bp.post('/password/reset')
def password_reset():
    """Single-Use-Token einlösen und neues Passwort setzen."""
    from server.auth.password_policy import validate_password as _validate_pw, PasswordPolicyError

    data = request.get_json(silent=True) or {}
    token = str(data.get('token') or '')
    new_pw = str(data.get('new_password') or '')

    if not token or not new_pw:
        return jsonify({'error': 'token + new_password erforderlich'}), 400

    try:
        _validate_pw(new_pw)
    except PasswordPolicyError as e:
        return jsonify({'error': str(e)}), 400

    ok, user_id, err = consume_password_reset_token(token, new_pw)
    if not ok:
        return jsonify({'error': err or 'Token ungültig'}), 400

    # #1182: bestehende Sessions invalidieren (Token-Version erhöhen) + auditieren —
    # nach erfolgreichem Reset dürfen alte JWTs nicht weitergelten.
    try:
        from server.auth.users_db import bump_token_version
        bump_token_version(user_id)
    except Exception:  # noqa: BLE001 — Reset selbst ist erfolgt; Logging unten
        current_app.logger.exception('bump_token_version nach Passwort-Reset fehlgeschlagen')
    try:
        from shared.audit import audit_event
        audit_event('auth.password_reset', module='auth',
                    details={'user_id': user_id, 'sessions_invalidated': True})
    except Exception:  # noqa: BLE001
        pass

    return jsonify({'ok': True, 'user_id': user_id}), 200


@auth_bp.post('/password/change')
@jwt_required()
def password_change():
    """#2105: Angemeldeter Benutzer ändert sein eigenes Kennwort.

    Landepunkt für die erzwungene Kennwortänderung (``must_change_password``).
    Prüft das alte Kennwort, setzt das neue nach Policy, invalidiert bestehende
    Tokens (``token_version``) und stellt sofort ein **frisches** Token aus, damit
    die laufende Sitzung weiterläuft, während ältere Tokens ungültig werden.
    """
    from server.auth.password_policy import validate_password as _validate_pw, PasswordPolicyError
    from server.auth.users_db import change_own_password, bump_token_version

    user_id = get_jwt_identity()
    data = request.get_json(silent=True) or {}
    old_pw = str(data.get('old_password') or data.get('current_password') or '')
    new_pw = str(data.get('new_password') or '')
    if not old_pw or not new_pw:
        return jsonify({'error': 'old_password + new_password erforderlich'}), 400

    user = get_user_by_id(user_id)
    if not user:
        return jsonify({'error': 'Benutzer nicht gefunden'}), 404
    try:
        _validate_pw(new_pw, email=user.get('email', ''))
    except PasswordPolicyError as e:
        return jsonify({'error': str(e)}), 400
    if old_pw == new_pw:
        return jsonify({'error': 'Das neue Kennwort muss sich vom alten unterscheiden'}), 400

    ok, err = change_own_password(user_id, old_pw, new_pw)
    if not ok:
        return jsonify({'error': err or 'Kennwortänderung fehlgeschlagen'}), 400

    # Alte Tokens entwerten; danach frisches Token mit der neuen Version ausstellen.
    try:
        bump_token_version(user_id)
    except Exception:  # noqa: BLE001
        current_app.logger.exception('bump_token_version nach Kennwortänderung fehlgeschlagen')
    try:
        from shared.audit import audit_event
        audit_event('auth.password_change', module='auth',
                    details={'user_id': user_id, 'sessions_invalidated': True})
    except Exception:  # noqa: BLE001
        pass

    fresh = get_user_by_id(user_id)  # trägt neue token_version + gelöschtes Flag
    return jsonify(build_login_response(fresh)), 200


@auth_bp.post('/refresh')
@jwt_required()
def refresh():
    """Refresh Access Token.

    #738 (AUTH-6): Rechte/Status werden aus der DB NEU geladen (nicht aus den
    alten Claims kopiert) — entzogene Rechte/deaktivierte Accounts greifen sofort.
    Ablauf respektiert JWT_EXPIRES_HOURS (kein hartkodiertes 24h).
    """
    user_id = get_jwt_identity()
    user = get_user_by_id(user_id)
    if not user or not int(user.get('active', 1) or 0):
        return {'error': _md.m('accountNichtAktiv')}, 401
    return jsonify(build_login_response(user)), 200


@auth_bp.post('/token')
def token_tausch():
    """API-Token gegen ein kurzlebiges JWT tauschen (#2325).

    Die Antwort verrät nicht, ob ein Token unbekannt, abgelaufen oder
    widerrufen ist; der Grund steht im Zugriffsprotokoll.
    """
    from server.auth import api_tokens as tk
    from server.middleware.api_token import melde_auffaelliges
    from shared import meldungen as _md

    kopf = request.headers.get('Authorization', '')
    klartext = kopf[7:].strip() if kopf.startswith('Bearer ') else ''
    ip = request.remote_addr or ''
    basis = {'ip': ip, 'methode': 'POST', 'pfad': '/api/auth/token'}
    try:
        erg = tk.tausche(klartext, ip)
    except tk.TokenAbgelehnt as e:
        t = e.token or {}
        befund = tk.protokolliere(token_id=t.get('id'), user_id=t.get('user_id', ''),
                                  status=401, grund=e.grund, **basis)
        if t:
            melde_auffaelliges(befund, t['id'], t['user_id'], ip)
        return {'error': _md.m('apiTokenUngueltig'), 'code': 'api-token-ungueltig'}, 401
    t = erg['token']
    befund = tk.protokolliere(token_id=t['id'], user_id=t['user_id'], status=200, **basis)
    melde_auffaelliges(befund, t['id'], t['user_id'], ip)
    jwt = create_access_token(identity=t['user_id'], additional_claims=erg['claims'],
                              expires_delta=timedelta(seconds=erg['sekunden']))
    return {'access_token': jwt, 'expires_in': erg['sekunden'],
            'bereich': {k: t[k] for k in ('name', 'module', 'aktionen', 'projekte',
                                          'alle_firmen', 'laeuft_ab', 'ki_ziel')}}, 200, {
        'Cache-Control': 'no-store'}
