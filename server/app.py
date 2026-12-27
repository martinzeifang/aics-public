"""Flask Application Factory.

Erstellt und konfiguriert die Flask-App mit allen Blueprints und Middleware.
"""

from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path

from flask import Flask, jsonify, request
from flask_jwt_extended import JWTManager
from flask_cors import CORS

try:
    from flask_limiter import Limiter
    HAS_LIMITER = True
except ImportError:
    HAS_LIMITER = False

try:
    from flasgger import Swagger
    HAS_SWAGGER = True
except ImportError:
    HAS_SWAGGER = False

from server.config.database import initialize_databases
from server.middleware.audit import register_audit_middleware
from server.middleware.prompt_zusatz import register_prompt_zusatz
from server.middleware.namen import register_namen
from shared import meldungen as _md


def create_app(config_file: str | None = None) -> Flask:
    """Erstelle und konfiguriere Flask-App.

    Args:
        config_file: Pfad zu Konfigurationsdatei (optional)

    Returns:
        Konfigurierte Flask-App
    """
    app = Flask(__name__)

    # #739 (AUTH-3/CFG-4): Hinter Reverse-Proxy die echte Client-IP aus
    # X-Forwarded-* übernehmen (für Rate-Limiting/Audit). Anzahl vertrauenswürdiger
    # Proxies über TRUSTED_PROXY_COUNT (Default 1 = nginx). 0 = deaktiviert.
    try:
        import os as _os
        _hops = int(_os.getenv('TRUSTED_PROXY_COUNT', '1'))
        if _hops > 0:
            from werkzeug.middleware.proxy_fix import ProxyFix
            app.wsgi_app = ProxyFix(app.wsgi_app, x_for=_hops, x_proto=_hops,
                                    x_host=_hops, x_port=_hops)
    except Exception:  # noqa: BLE001
        pass

    # Konfiguration
    _configure_security(app)

    # CORS
    _configure_cors(app)

    # Rate Limiting (Legacy für Login)
    app.login_attempts = {}  # {ip: (count, timestamp)}

    # Flask-Limiter (global rate limiting)
    if HAS_LIMITER:
        # #1597: Shared-Storage über gunicorn-Worker/Container hinweg. `memory://`
        # zählt pro Worker-Prozess → Limits greifen effektiv nicht. Ist ein
        # gemeinsamer Store konfiguriert (RATELIMIT_STORAGE_URI oder REDIS_URL),
        # nutzen alle Worker/Container denselben Zähler.
        from server.middleware.api_token import rate_schluessel  # #2326: je Token
        import os as _os
        storage_uri = (_os.environ.get('RATELIMIT_STORAGE_URI')
                       or _os.environ.get('AICS_RATELIMIT_URI') or '').strip()
        if not storage_uri:
            _redis = (_os.environ.get('REDIS_URL') or _os.environ.get('AICS_REDIS_URL') or '').strip()
            if _redis:
                storage_uri = _redis
        if not storage_uri:
            storage_uri = 'memory://'
            app.logger.warning(
                'Rate-Limiter nutzt memory:// — Limits gelten NICHT über '
                'gunicorn-Worker/Container hinweg. Für wirksame Limits '
                'RATELIMIT_STORAGE_URI bzw. REDIS_URL (z. B. redis://redis:6379/0) setzen (#1597).')
        try:
            limiter = Limiter(
                app=app,
                key_func=rate_schluessel,
                default_limits=['1000 per hour', '100 per minute'],
                storage_uri=storage_uri,
            )
        except Exception:  # noqa: BLE001 — unerreichbarer/ungültiger Store darf Start nicht brechen
            app.logger.warning('Rate-Limiter-Storage %r nicht nutzbar → Fallback memory://',
                               storage_uri, exc_info=True)
            limiter = Limiter(
                app=app,
                key_func=rate_schluessel,
                default_limits=['1000 per hour', '100 per minute'],
                storage_uri='memory://',
            )
        # Strenge Limits für Auth + Admin
        limiter.limit('20 per minute')(app.view_functions.get('auth.login') or (lambda: None))
        app.limiter = limiter
    else:
        app.logger.warning('flask-limiter not installed — using fallback Rate-Limiting only on Login')

    # JWT
    jwt = JWTManager(app)

    # Token-Blacklist-Hook: prüft jeden Token gegen revoked_tokens UND die
    # Token-Version des Users (#738 / AUTH-13: Deaktivierung/Rollenänderung
    # invalidiert bestehende Tokens sofort).
    @jwt.token_in_blocklist_loader
    def _check_token_revoked(jwt_header, jwt_payload):
        from server.auth.users_db import is_token_revoked, get_token_version
        jti = jwt_payload.get('jti', '')
        if is_token_revoked(jti):
            return True
        # 2FA-Challenge-Tokens tragen kein 'tv' und sind kurzlebig → nicht prüfen
        if jwt_payload.get('twofa_challenge'):
            return False
        sub = jwt_payload.get('sub')
        tv_claim = jwt_payload.get('tv')
        if sub and tv_claim is not None:
            try:
                if get_token_version(sub) != int(tv_claim):
                    return True  # Token-Version veraltet → revoziert
            except Exception:
                # #2326: Ein API-Token ist nicht prüfbar → gesperrt.
                return jwt_payload.get('atk') is not None
        return False

    # Logging
    _setup_logging(app)

    # Middleware
    register_audit_middleware(app)
    # #1833: Eigene Hinweise des Bearbeiters in jeden Copy/Paste-Prompt. Eine
    # Verdrahtung für alle 60 Prompt-Routen — das Gegenstück für den API-Weg
    # steht in shared/sse.stream_ai_sse.
    register_prompt_zusatz(app)
    register_namen(app)  # #2266

    # Database
    with app.app_context():
        if not initialize_databases():
            app.logger.warning("⚠ Some databases failed health check")

    # OpenAPI/Swagger (#744 / WP-11, OWASP A05): Die Swagger-UI + OpenAPI-Spec
    # legen die komplette API-Oberfläche offen. In Produktion ist das eine
    # unnötige Angriffsfläche → nur ausserhalb von FLASK_ENV=production
    # registrieren (Dev/Test/Staging). Tests laufen mit FLASK_ENV=testing.
    if HAS_SWAGGER and os.getenv('FLASK_ENV', '').lower() != 'production':
        _configure_swagger(app)

    # Blueprints (später: prefill, cra, etc.)
    _register_blueprints(app)
    # #2325: erst hier — vor der Registrierung gibt es die View noch nicht.
    if getattr(app, 'limiter', None):
        app.view_functions['auth.token_tausch'] = app.limiter.limit('20 per minute')(
            app.view_functions['auth.token_tausch'])

    # License-State + Heartbeat (Issue #365)
    try:
        from server import license_state
        license_state.init_app(app)
    except Exception as e:  # noqa: BLE001
        app.logger.warning('License-State-Init fehlgeschlagen: %s', e)

    # C3 In-App-Scheduler (#949) — opt-in via cra.config.json, nie in Tests,
    # nur ein Worker (File-Lock). Schlägt nie hart fehl.
    if os.getenv('FLASK_ENV', '').lower() != 'testing':
        try:
            import atexit
            from cra.config import load_config as _load_cra_cfg
            from shared.scheduler import start_scheduler, stop_scheduler
            start_scheduler(app, _load_cra_cfg())
            atexit.register(stop_scheduler)
        except Exception as e:  # noqa: BLE001
            app.logger.warning('In-App-Scheduler-Init fehlgeschlagen: %s', e)

    # #738 (AUTH-5): 2FA-Challenge-Tokens dürfen NUR die 2FA-Verify-Endpunkte
    # ansprechen — sonst ließe sich der halbfertige 1-Faktor-Token z.B. an
    # /api/auth/refresh zu einem Vollzugriff eskalieren (2FA-Bypass).
    @app.before_request
    def _reject_challenge_tokens():
        from flask import request as _req, jsonify as _jsonify
        if _req.method == 'OPTIONS':
            return None
        allow = (
            '/api/auth/login/verify-2fa',
            '/api/auth/webauthn/login/2fa-options',
            '/api/auth/webauthn/login/2fa-verify',
        )
        if _req.path in allow:
            return None
        try:
            from flask_jwt_extended import verify_jwt_in_request, get_jwt
            verify_jwt_in_request(optional=True)
            claims = get_jwt() or {}
        except Exception:
            return None  # ungültiger/kein Token → normale Handler greifen
        if claims.get('twofa_challenge'):
            return _jsonify({'error': _md.m('faChallengeTokenHierNichtGultig')}), 401
        return None

    # Zentrale serverseitige Autorisierung für Fach-Module (#734 / WP-01).
    # MUSS vor dem Lizenz-Read-Only-Guard registriert werden, damit Unberechtigte
    # 401/403 erhalten und der Lizenzstatus (423) ihnen nicht offenbart wird.
    # #2326: vor dem Modul-Guard — für API-Tokens gilt fail-closed.
    from server.middleware.api_token import register_api_token_guard
    register_api_token_guard(app)
    from server.middleware.authz import register_module_authz
    register_module_authz(app)

    # Read-Only-Mode: bei Lizenz-Verstoß alle Schreib-Endpoints blockieren
    # außer /api/license/*, /api/auth/*, /api/admin/* (Issue #369)
    @app.before_request
    def _enforce_read_only():
        from flask import request as _req
        if _req.method in ('GET', 'HEAD', 'OPTIONS'):
            return None
        path = _req.path or ''
        if not path.startswith('/api/'):
            return None
        # Whitelist: Auth/Admin/License immer durchlassen damit Recovery möglich
        for white in ('/api/auth/', '/api/admin/', '/api/license/', '/api/health'):
            if path.startswith(white):
                return None
        try:
            from server import license_state
            st = license_state.get_state()
            if st.is_read_only:
                return jsonify({
                    'error': 'license-read-only',
                    'reason': st.reason or 'license-violation',
                    'license_state': st.state,
                }), 423

            # #413/#1704: Modul-spezifischer Schutz — Schreib-Endpoints in nicht-
            # lizenzierten Modulen blocken (423). Die Modul-Kategorien (Grundpreis
            # vs. kostenpflichtiges Zusatzmodul vs. ungegated) liegen zentral in
            # shared/licensing/modules.py; der Guard entscheidet nur noch.
            # #1169 (Bindestrich-Area-Prefixe wie dsgvo-tom) steckt in module_for_path.
            from shared.licensing import modules as lic_modules
            mod = lic_modules.module_for_path(path)
            if mod:
                is_ok = lic_modules.is_allowed(mod, st.is_module_allowed)
                if is_ok is False:
                    return jsonify({
                        'error': 'module-not-licensed',
                        'module': mod,
                        'license_state': st.state,
                    }), 423
        except Exception:
            pass
        return None

    # Health Check (sowohl /health für Docker/Nginx-Healthchecks als auch
    # /api/health für die Frontend-StatusBar, damit beide via baseURL=/api funktionieren)
    # #744 (WP-11, OWASP A05): Health-Body minimal halten — keine internen
    # Details (Service-Namen/Versionen) preisgeben. Behält 200 + JSON mit
    # status-Feld, damit Docker/Nginx-Healthchecks + /api/health-Tests grün
    # bleiben.
    def _health():
        return {'status': 'healthy'}, 200
    app.add_url_rule('/health', 'health', _health, methods=['GET'])
    app.add_url_rule('/api/health', 'api_health', _health, methods=['GET'])

    # Security Headers
    _register_security_headers(app)

    # Error Handlers
    _register_error_handlers(app)

    # #1471: Modul-Schemata + Migrationen einmalig beim Worker-Start vorwärmen, damit
    # kein Request den teuren Erst-ensure_db (DDL + ACCESS-EXCLUSIVE-Locks) trägt und
    # keine Migration mit Live-Reads um Locks konkurriert (Ursache des Close-Hängers).
    try:
        from shared.warmup import warm_schemas
        warm_schemas(app.logger)
    except Exception:  # noqa: BLE001 — Warmup darf den Start nie verhindern
        app.logger.warning("Schema-Warmup fehlgeschlagen (App startet trotzdem)", exc_info=True)

    # #1511: firmen_id idempotent über alle Modul-Projekttabellen nachziehen, damit
    # frische Installationen das Risiko-Cockpit ohne Admin-Backfill nutzen können
    # (füllt nur leere firmen_id). Best-effort — darf den Start nie verhindern.
    try:
        from pathlib import Path as _P
        from shared.firmen_link import backfill_all_modules
        res = backfill_all_modules(_P('data/db'))
        _matched = sum(v.get('matched', 0) for v in res.values() if isinstance(v, dict))
        if _matched:
            app.logger.info("firmen_id-Backfill: %d Projekt(e) zugeordnet", _matched)
    except Exception:  # noqa: BLE001
        app.logger.warning("firmen_id-Backfill beim Start fehlgeschlagen", exc_info=True)

    app.logger.info("✓ Flask app initialized")
    return app


def _setup_logging(app: Flask):
    """Konfiguriere Logging.

    - app.log: alle Application-Logs (INFO + Exceptions inkl. Traceback)
    - audit.log: HTTP-Request-Audit (separates Format)
    """
    from pathlib import Path
    Path('logs').mkdir(exist_ok=True)

    # App-Logger: schreibt in stderr UND logs/app.log
    fmt = logging.Formatter(
        '%(asctime)s [%(levelname)s] %(name)s: %(message)s',
        datefmt='%Y-%m-%dT%H:%M:%S',
    )

    # Vorhandene Handler entfernen, damit wir nicht doppelt loggen
    app.logger.handlers.clear()
    app.logger.setLevel(logging.INFO)

    stream_h = logging.StreamHandler()
    stream_h.setLevel(logging.INFO)
    stream_h.setFormatter(fmt)
    app.logger.addHandler(stream_h)

    file_h = logging.FileHandler('logs/app.log', encoding='utf-8')
    file_h.setLevel(logging.INFO)
    file_h.setFormatter(fmt)
    app.logger.addHandler(file_h)

    # Werkzeug-Logger anhängen (sonst landen 500-Tracebacks nicht in app.log)
    wz = logging.getLogger('werkzeug')
    wz.addHandler(file_h)
    wz.setLevel(logging.INFO)

    # Globale Error-Handler: jeder unbehandelte Fehler → app.log + 500
    @app.errorhandler(Exception)
    def _handle_uncaught(exc):
        from flask import request as _req, jsonify as _jsonify
        from werkzeug.exceptions import HTTPException
        if isinstance(exc, HTTPException):
            return exc

        # #1815: Eine fehlende Konfiguration ist kein Serverfehler.
        #
        # Die Issue-Anlage steht in mehreren Modulen (cra, nis2, aiact, dsgvo …).
        # Ohne Token schlug `RuntimeError` dort überall bis zum 500er durch: Der
        # Anwender las „etwas ist kaputt", obwohl nur etwas nicht eingerichtet
        # war, und jeder Klick schrieb einen Traceback ins Log, in dem echte
        # Fehler untergehen. Alle neun Stellen einzeln zu reparieren wäre die
        # nächste Spiegel-Liste (#1731/#1735) — deshalb hier **einmal**, über
        # einen eigenen Fehlertyp aus der VCS-Schicht.
        from vcs.errors import IssueBackendFehlt
        if isinstance(exc, IssueBackendFehlt):
            app.logger.info('Issue-Anlage ohne Tracker-Konfiguration auf %s %s: %s',
                            _req.method, _req.path, str(exc))
            return _jsonify({
                'error': str(exc),
                'code': 'issue-tracker-nicht-konfiguriert',
                'hinweis': 'Repository und Zugangstoken in der Repo-Konfiguration '
                           'des Projekts oder unter Administration → Issues hinterlegen.',
            }), 412

        # #1903: Ein Konverter-Fehler ist kein Serverfehler, und „nicht
        # verfügbar" darf nur dastehen, wenn das geprüft wurde.
        #
        # PDF wird an 13 Endpunkten erzeugt. Hier **einmal** zu übersetzen ist
        # nicht nur weniger Arbeit, sondern das Netz für jeden künftigen
        # PDF-Endpunkt: Er antwortet richtig, ohne dass jemand daran denkt
        # (dieselbe Begründung wie bei IssueBackendFehlt oben).
        from shared.pdf_fehler import ist_pdf_fehler, pdf_fehler_antwort
        if ist_pdf_fehler(exc):
            nutzlast, status = pdf_fehler_antwort(exc)
            app.logger.warning('PDF-Konversion auf %s %s — %s: %s',
                               _req.method, _req.path, type(exc).__name__, str(exc))
            return _jsonify(nutzlast), status

        import uuid as _uuid
        request_id = _uuid.uuid4().hex[:12]
        app.logger.exception(
            'Unhandled %s on %s %s [req=%s] — %s',
            type(exc).__name__, _req.method, _req.path, request_id, str(exc),
        )
        # #737: keine internen Details an den Client (Information Disclosure).
        # Exception-Text/Typ nur im Server-Log; Client erhält Korrelations-ID.
        return _jsonify({
            'error': 'Interner Serverfehler',
            'request_id': request_id,
        }), 500

    # Audit Logger (HTTP-Requests)
    audit_logger = logging.getLogger('audit')
    audit_logger.setLevel(logging.INFO)
    audit_logger.propagate = False
    if not audit_logger.handlers:
        h = logging.FileHandler('logs/audit.log', encoding='utf-8')
        h.setFormatter(logging.Formatter('%(message)s'))
        audit_logger.addHandler(h)


def _configure_swagger(app: Flask):
    """OpenAPI 3.0 / Swagger-UI unter /api/docs."""
    swagger_config = {
        'headers': [],
        'specs': [
            {
                'endpoint': 'apispec',
                'route': '/api/apispec.json',
                'rule_filter': lambda rule: True,
                'model_filter': lambda tag: True,
            }
        ],
        'static_url_path': '/api/flasgger_static',
        'swagger_ui': True,
        'specs_route': '/api/docs/',
    }
    swagger_template = {
        'swagger': '2.0',
        'info': {
            'title': 'AI Compliance Suite API',
            'description': 'REST API für Multi-Modul-Compliance-Verwaltung (CRA, NIS2, AI-Act, Risikobewertung, Firmen).',
            'version': '1.0.0',
            'contact': {
                'name': 'Martin Zeifang',
                'url': 'https://github.com/martinzeifang/AI_Compliance_Suite',
            },
        },
        'basePath': '/api',
        'schemes': ['https', 'http'],
        'securityDefinitions': {
            'Bearer': {
                'type': 'apiKey',
                'name': 'Authorization',
                'in': 'header',
                'description': 'JWT-Token. Login via POST /auth/login → access_token. Format: "Bearer <token>"',
            }
        },
        'security': [{'Bearer': []}],
        'tags': [
            {'name': 'auth', 'description': 'Authentifizierung + JWT-Token'},
            {'name': 'admin', 'description': 'Admin-Funktionen (Settings, Audit, Backup, DB-Viewer)'},
            {'name': 'firmen', 'description': 'Firmenverwaltung + Multi-Produkt + Evidence'},
            {'name': 'cra', 'description': 'Cyber Resilience Act (EU 2024/2847)'},
            {'name': 'nis2', 'description': 'NIS2-Richtlinie (EU 2022/2555)'},
            {'name': 'aiact', 'description': 'EU AI Act (EU 2024/1689)'},
            {'name': 'risikobewertung', 'description': 'Multi-Framework-Risikobewertung'},
            {'name': 'issues', 'description': 'Cross-Modul Issue-Übersicht'},
        ],
    }
    Swagger(app, config=swagger_config, template=swagger_template)


def _configure_security(app: Flask):
    """Konfiguriere Security-Settings."""
    app.config['JSON_SORT_KEYS'] = False
    app.config['JSONIFY_PRETTYPRINT_REGULAR'] = True

    jwt_secret = os.getenv('JWT_SECRET_KEY')
    if not jwt_secret:
        raise RuntimeError(
            'JWT_SECRET_KEY environment variable is required. '
            'Generate with: python -c "import secrets; print(secrets.token_hex(32))"'
        )

    if len(jwt_secret) < 32:
        raise RuntimeError(f'JWT_SECRET_KEY must be at least 32 bytes, got {len(jwt_secret)}')

    app.config['JWT_SECRET_KEY'] = jwt_secret
    app.config['PREFERRED_URL_SCHEME'] = 'https'

    # #743 (WP-10 / OWASP A04, ASVS V12): Globales Limit für Request-Bodies.
    # Flask lehnt zu große Uploads/Requests automatisch mit 413 ab, bevor sie
    # vollständig in den Speicher gelesen werden. Default 64 MB, per ENV
    # MAX_CONTENT_LENGTH_MB überschreibbar.
    try:
        max_mb = int(os.getenv('MAX_CONTENT_LENGTH_MB', '64'))
    except (TypeError, ValueError):
        max_mb = 64
    if max_mb <= 0:
        max_mb = 64
    app.config['MAX_CONTENT_LENGTH'] = max_mb * 1024 * 1024

    # #1807: Der Backup-Upload ist von dieser Grenze ausgenommen.
    #
    # #1785 hob die Grenze in `admin._upload_grenze()` auf 4 GB, mit der
    # richtigen Begründung — „eine Grenze, die das Zurückspielen der eigenen
    # Sicherung verhindert, ist keine Schutzmaßnahme, sondern ein Ausfall".
    # Nur lag sie **hinter** dieser hier: Flask lehnt den Request ab, bevor die
    # Route läuft, also wurde die 4-GB-Prüfung nie erreicht. Aus dem Betrieb
    # kam das als „Fehler beim Upload" bei einem 56-MB-Archiv zurück.
    #
    # `request.max_content_length` je Request zu setzen ist der Weg, den
    # Werkzeug dafür vorsieht; die globale Schranke aus #743 bleibt für jeden
    # anderen Endpunkt unverändert.
    @app.before_request
    def _backup_upload_ohne_globale_grenze():  # noqa: ANN202
        if request.path == '/api/admin/backup/upload':
            try:
                from server.api.admin import _upload_grenze
                request.max_content_length = _upload_grenze()
            except Exception:  # noqa: BLE001 — Grenze bleibt dann die globale
                pass

    _guard_at_rest_encryption(app)


def _guard_at_rest_encryption(app: Flask):
    """#1189: At-Rest-Verschlüsselung erfordert einen SEPARATEN Schlüssel.

    Ist Verschlüsselung aktiv (security.at_rest_encryption.enabled/encrypt_evidence/
    encrypt_backups), aber nur ``JWT_SECRET_KEY`` ohne separaten ``AICS_AT_REST_KEY``
    vorhanden, koppelt der Fallback Signatur- und Verschlüsselungsschlüssel
    (Datenschutz-Risiko). Produktivstart → fail-closed (RuntimeError); Dev → Warnung.
    """
    try:
        from ai_compliance_suite.config import load_config
        sec = ((load_config() or {}).get('security', {}) or {}).get('at_rest_encryption', {}) or {}
    except Exception:
        sec = {}
    # Nur der Master-Flag entscheidet, ob Verschlüsselung aktiv ist — encrypt_backups/
    # encrypt_evidence sind im Verschlüsselungs-Code ohnehin durch `enabled` gegated
    # (evidence/db.py). Sonst würde der Default `encrypt_backups: true` (bei enabled:false)
    # den Prod-Start ohne Key fälschlich blockieren.
    enabled = bool(sec.get('enabled'))
    if not enabled or (os.getenv('AICS_AT_REST_KEY') or '').strip():
        return
    msg = ('At-Rest-Verschlüsselung ist aktiv, aber kein separater AICS_AT_REST_KEY gesetzt — '
           'der Fallback auf JWT_SECRET_KEY koppelt Signatur- und Verschlüsselungsschlüssel '
           '(Datenschutz-Risiko, #1189). Bitte AICS_AT_REST_KEY setzen.')
    is_prod = os.getenv('FLASK_ENV', '').lower() not in ('development', 'testing')
    if is_prod:
        raise RuntimeError(msg + ' Produktivstart abgebrochen (fail-closed).')
    app.logger.warning('⚠ %s', msg)


def _configure_cors(app: Flask):
    """Konfiguriere CORS restrictiv (#744 / WP-11, OWASP A05).

    Fail-closed: ohne explizite CORS_ORIGINS-Konfiguration werden in Produktion
    KEINE Cross-Origin-Requests erlaubt (leere Allow-Liste). HTTP-Origins
    (unverschlüsselt) gibt es nur als Default im Dev-Profil
    (FLASK_ENV != production), wo Vite über localhost spricht. In Produktion
    müssen erlaubte (HTTPS-)Origins explizit per CORS_ORIGINS gesetzt werden.
    """
    is_production = os.getenv('FLASK_ENV', '').lower() == 'production'

    if is_production:
        # Produktion: keine HTTP-Defaults — nur was explizit gesetzt wurde.
        default_origins = ''
    else:
        # Dev/Test: Vite-Dev-Ports (5173-5175) mit HTTP+HTTPS, plus 3000.
        default_origins = (
            'https://localhost:5173,https://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:5173,'
            'https://localhost:5174,https://127.0.0.1:5174,http://localhost:5174,http://127.0.0.1:5174,'
            'https://localhost:5175,https://127.0.0.1:5175,http://localhost:5175,http://127.0.0.1:5175,'
            'http://localhost:3000'
        )

    allowed_origins = os.getenv('CORS_ORIGINS', default_origins).split(',')
    allowed_origins = [o.strip() for o in allowed_origins if o.strip()]

    # In Produktion zusätzlich unverschlüsselte (http://) Origins verwerfen —
    # auch wenn sie versehentlich per CORS_ORIGINS gesetzt wurden.
    if is_production:
        allowed_origins = [o for o in allowed_origins if not o.lower().startswith('http://')]

    cors_config = {
        "origins": allowed_origins,
        "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        "allow_headers": ["Content-Type", "Authorization"],
        "expose_headers": ["Content-Type"],
        "supports_credentials": True,
        "max_age": 3600,
    }

    CORS(app, resources={r"/api/*": cors_config})


def _register_blueprints(app: Flask):
    """Registriere alle Blueprints."""
    # Auth
    from server.api.auth import auth_bp
    app.register_blueprint(auth_bp, url_prefix='/api/auth')

    # License (Issue #367)
    from server.api.license import license_bp
    app.register_blueprint(license_bp, url_prefix='/api/license')

    # 2FA / TOTP (Phase 7.3)
    from server.api.twofa import twofa_bp
    app.register_blueprint(twofa_bp, url_prefix='/api/auth/2fa')

    # WebAuthn / Passkeys (Sprint ε)
    from server.api.webauthn import webauthn_bp
    app.register_blueprint(webauthn_bp, url_prefix='/api/auth/webauthn')

    # Zertifikats-Verwaltung (Self-Signed-Wizard + CSR für PKI)
    from server.api.certificates import certificates_bp
    app.register_blueprint(certificates_bp, url_prefix='/api/admin/certificates')

    # Admin
    from server.api.admin import admin_bp
    app.register_blueprint(admin_bp, url_prefix='/api/admin')
    from server.api.api_tokens import api_tokens_bp  # #2324
    app.register_blueprint(api_tokens_bp, url_prefix='/api/admin/api-tokens')

    # Cross-Module Word-Vorlagen-Engine (#988)
    from server.api.templates import templates_bp
    app.register_blueprint(templates_bp, url_prefix='/api/templates')

    # Benutzerhandbuch-PDF (#1473) — aus dem Daten-Volume über den Hilfe-Dialog
    from server.api.handbook import handbook_bp
    app.register_blueprint(handbook_bp, url_prefix='/api/handbook')

    # Firmen Management (vormals „Kunden", #1003)
    from server.api.firmen import firmen_bp
    app.register_blueprint(firmen_bp, url_prefix='/api/firmen')
    # Deprecation-Alias: alte Route /api/kunden bleibt ≥1 Release erhalten
    app.register_blueprint(firmen_bp, url_prefix='/api/kunden', name='kunden_alias')
    # Pentest-Berichte als Nachweis je Firma (Sprint #46 · #1581)
    from server.api.pentest import pentest_bp
    app.register_blueprint(pentest_bp, url_prefix='/api/pentest')

    # CRA Module
    from server.api.cra import cra_bp
    app.register_blueprint(cra_bp, url_prefix='/api/cra')

    # CRA Art. 14 Melde-Workflow + Nutzer-Advisory (Milestone #28, #1192/#1209)
    from server.api.cra_meldung import cra_meldung_bp
    app.register_blueprint(cra_meldung_bp, url_prefix='/api/cra-meldung')

    # CRA Art. 32/Annex VIII Konformitätsbewertung + DoC/CE (Milestone #28, #1201)
    from server.api.cra_konformitaet import cra_konformitaet_bp
    app.register_blueprint(cra_konformitaet_bp, url_prefix='/api/cra-konformitaet')

    # CRA Art. 13(4) Wesentliche Änderung + Release-Versionierung (Milestone #28, #1208)
    from server.api.cra_release import cra_release_bp
    app.register_blueprint(cra_release_bp, url_prefix='/api/cra-release')

    # CRA Art. 18-22, 24 Wirtschaftsakteure-Register (Milestone #28, #1200)
    from server.api.cra_akteure import cra_akteure_bp
    app.register_blueprint(cra_akteure_bp, url_prefix='/api/cra-akteure')

    # CRA Art. 13(19)-(22) Korrekturmaßnahmen/Rückruf (Milestone #28, #1202)
    from server.api.cra_korrektur import cra_korrektur_bp
    app.register_blueprint(cra_korrektur_bp, url_prefix='/api/cra-korrektur')

    # CRA Art. 52-56 Marktüberwachung: Behördenvorgänge, Fristen, Unterlagen (#1762)
    from server.api.cra_marktueberwachung import cra_marktueberwachung_bp
    app.register_blueprint(cra_marktueberwachung_bp,
                           url_prefix='/api/cra-marktueberwachung')

    # CRA Art. 13(1)/Annex VII Traceability + Vollständigkeitsmatrix (Milestone #28, #1217)
    from server.api.cra_traceability import cra_traceability_bp
    app.register_blueprint(cra_traceability_bp, url_prefix='/api/cra-traceability')

    # WiBA Module (BSI Weg in die Basis-Absicherung)
    from server.api.wiba import wiba_bp
    app.register_blueprint(wiba_bp, url_prefix='/api/wiba')

    # Dokumenten-Unterschrift (Epic #2187) — eIDAS SES/AES/QES, anbieter-offen.
    from server.api.signatur import signatur_bp
    app.register_blueprint(signatur_bp, url_prefix='/api/signatur')

    # Risikobewertung Module
    from server.api.risikobewertung import rb_bp
    app.register_blueprint(rb_bp, url_prefix='/api/risikobewertung')

    # DSGVO Module
    from server.api.dsgvo import dsgvo_bp
    app.register_blueprint(dsgvo_bp, url_prefix='/api/dsgvo')

    # DSGVO DSMS-Bereiche (Sprint #23): eigene Blueprints je Bereich
    from server.api.dsgvo_tom import dsgvo_tom_bp
    app.register_blueprint(dsgvo_tom_bp, url_prefix='/api/dsgvo-tom')
    from server.api.dsgvo_betroffenenrechte import dsgvo_betroffenenrechte_bp
    app.register_blueprint(dsgvo_betroffenenrechte_bp, url_prefix='/api/dsgvo-betroffenenrechte')
    from server.api.dsgvo_transfer import dsgvo_transfer_bp
    app.register_blueprint(dsgvo_transfer_bp, url_prefix='/api/dsgvo-transfer')
    from server.api.dsgvo_loeschkonzept import dsgvo_loeschkonzept_bp
    app.register_blueprint(dsgvo_loeschkonzept_bp, url_prefix='/api/dsgvo-loeschkonzept')
    from server.api.dsgvo_einwilligung import dsgvo_einwilligung_bp
    app.register_blueprint(dsgvo_einwilligung_bp, url_prefix='/api/dsgvo-einwilligung')
    from server.api.dsgvo_dsb import dsgvo_dsb_bp
    app.register_blueprint(dsgvo_dsb_bp, url_prefix='/api/dsgvo-dsb')
    from server.api.dsgvo_cockpit import dsgvo_cockpit_bp
    app.register_blueprint(dsgvo_cockpit_bp, url_prefix='/api/dsgvo-cockpit')
    # DS-K (#1129–#1131): Jährlicher Kontrollplan + Anhänge
    from server.api.dsgvo_kontrollen import dsgvo_kontrollen_bp
    app.register_blueprint(dsgvo_kontrollen_bp, url_prefix='/api/dsgvo-kontrollen')
    # DS-J (#1132–#1134): Jahresbericht + Freigabe/Signatur
    from server.api.dsgvo_jahresbericht import dsgvo_jahresbericht_bp
    app.register_blueprint(dsgvo_jahresbericht_bp, url_prefix='/api/dsgvo-jahresbericht')
    # DS-B (#1135–#1138): Einzelberichte / Berichts-Center
    from server.api.dsgvo_berichte import dsgvo_berichte_bp
    app.register_blueprint(dsgvo_berichte_bp, url_prefix='/api/dsgvo-berichte')
    # Sprint #26 — Compliance-Vervollständigung
    # DS-P (#1193): Art.-33-72h-Frist + Aufsichts-Meldeformular
    from server.api.dsgvo_datenpannen import dsgvo_datenpannen_bp
    app.register_blueprint(dsgvo_datenpannen_bp, url_prefix='/api/dsgvo-datenpannen')
    # DS-LIA (#1205): LIA-Register (Art. 6(1)(f))
    from server.api.dsgvo_lia import dsgvo_lia_bp
    app.register_blueprint(dsgvo_lia_bp, url_prefix='/api/dsgvo-lia')
    # DS-SUB (#1214): Subprozessor-Register (Art. 28(2)/(4))
    from server.api.dsgvo_subprozessoren import dsgvo_subprozessoren_bp
    app.register_blueprint(dsgvo_subprozessoren_bp, url_prefix='/api/dsgvo-subprozessoren')
    # DS-ZA (#1215): Kompatibilitätstest Zweckänderung (Art. 6(4))
    from server.api.dsgvo_zweckaenderung import dsgvo_zweckaenderung_bp
    app.register_blueprint(dsgvo_zweckaenderung_bp, url_prefix='/api/dsgvo-zweckaenderung')
    # DS-JC (#1216): Joint-Controller-Register (Art. 26)
    from server.api.dsgvo_joint_controller import dsgvo_joint_controller_bp
    app.register_blueprint(dsgvo_joint_controller_bp, url_prefix='/api/dsgvo-joint')
    # DS-EUV (#1219): EU-Vertreter-Benennung (Art. 27)
    from server.api.dsgvo_eu_vertreter import dsgvo_eu_vertreter_bp
    app.register_blueprint(dsgvo_eu_vertreter_bp, url_prefix='/api/dsgvo-eu-vertreter')

    # Dokumenten-Management (Sprint #24, #1149): generisch für 5 Module
    from pathlib import Path as _Path
    from server.api.documents import register_document_blueprints
    register_document_blueprints(app, _Path('data/db'))

    # NIS2 Module
    from server.api.nis2 import nis2_bp
    app.register_blueprint(nis2_bp, url_prefix='/api/nis2')
    # N-INC (#1194): Art. 23 Vorfall-/Meldungs-Register (24h/72h/1M-Lifecycle)
    from server.api.nis2_incidents import nis2_incidents_bp
    app.register_blueprint(nis2_incidents_bp, url_prefix='/api/nis2-incidents')
    # N-SCOPE (#1210/#1211): Art. 2/3 Betroffenheitsanalyse + Art. 26 Jurisdiktion
    from server.api.nis2_scoping import nis2_scoping_bp
    app.register_blueprint(nis2_scoping_bp, url_prefix='/api/nis2-scoping')
    # N-REG (#1203): Art. 27 BSI-Registrierungs-Stammdatensatz
    from server.api.nis2_registrierung import nis2_registrierung_bp
    app.register_blueprint(nis2_registrierung_bp, url_prefix='/api/nis2-registrierung')
    # N-AUD (#1204): Art. 32 Audit-/Konformitätsbewertungs-Register + CAPA
    from server.api.nis2_audit import nis2_audit_bp
    app.register_blueprint(nis2_audit_bp, url_prefix='/api/nis2-audit')
    # N-GOV (#1212): Art. 20 Governance-Nachweis-Register (Beschluss/Review/Schulung)
    from server.api.nis2_governance import nis2_governance_bp
    app.register_blueprint(nis2_governance_bp, url_prefix='/api/nis2-governance')
    # N-FRIST (#1213): Kontrollzyklus-/Wiedervorlage-Dashboard (Art. 21(2)f/27(4))
    from server.api.nis2_fristen import nis2_fristen_bp
    app.register_blueprint(nis2_fristen_bp, url_prefix='/api/nis2-fristen')
    # N-DVO (#1220 B): DVO (EU) 2024/2690 Sektor-Set + Erheblichkeits-Schwellenwerte
    from server.api.nis2_dvo import nis2_dvo_bp
    app.register_blueprint(nis2_dvo_bp, url_prefix='/api/nis2-dvo')

    # BASO und ICT sind mit #1955 entfallen (Desktop-Rückbau).
    #
    # Die beiden Blueprints lagen unter ``/api/baso`` und ``/api/ict`` und
    # waren **tote Web-Oberfläche**: kein Aufruf im Frontend, nicht im
    # Lizenz-Gate (``shared/licensing/modules.py``), keine Permissions — sieben
    # Endpunkte, die ausschließlich die SQLite-Datenbanken der abgekündigten
    # Desktop-Fragebögen lasen. Weil sie **nicht gegated** waren, ist ihr
    # Wegfall sogar eine Verbesserung: Jeder angemeldete Nutzer konnte sie
    # aufrufen.

    # Gutachten Module
    from server.api.gutachten import gutachten_bp
    app.register_blueprint(gutachten_bp, url_prefix='/api/gutachten')
    # Compliance-Audit: eigenes Modul seit v7.4.0 (vorher Teil von Gutachten).
    from server.api.compliance_audit import audit_bp
    app.register_blueprint(audit_bp, url_prefix='/api/compliance-audit')

    # AI Act Module
    from server.api.aiact import aiact_bp
    app.register_blueprint(aiact_bp, url_prefix='/api/aiact')

    # AI Act — Vertikalen Milestone #28 (Sprint #26)
    from server.api.aiact_art5 import aiact_art5_bp
    app.register_blueprint(aiact_art5_bp, url_prefix='/api/aiact-art5')
    from server.api.aiact_literacy import aiact_literacy_bp
    app.register_blueprint(aiact_literacy_bp, url_prefix='/api/aiact-literacy')
    from server.api.aiact_incidents import aiact_incidents_bp
    app.register_blueprint(aiact_incidents_bp, url_prefix='/api/aiact-incidents')
    from server.api.aiact_fria import aiact_fria_bp
    app.register_blueprint(aiact_fria_bp, url_prefix='/api/aiact-fria')
    from server.api.aiact_conformity import aiact_conformity_bp
    app.register_blueprint(aiact_conformity_bp, url_prefix='/api/aiact-conformity')
    # #1756: Änderungsverwaltung je KI-System (Art. 43 Abs. 4)
    from server.api.aiact_aenderungen import aiact_aenderungen_bp
    app.register_blueprint(aiact_aenderungen_bp, url_prefix='/api/aiact-aenderungen')
    from server.api.aiact_gpai import aiact_gpai_bp
    app.register_blueprint(aiact_gpai_bp, url_prefix='/api/aiact-gpai')

    # Cross-Modul Issues Overview
    from server.api.issues import issues_bp
    app.register_blueprint(issues_bp, url_prefix='/api/issues')

    # Zentrales Risiko-Cockpit (Sprint #21 — S8, #1078)
    from server.api.risk_cockpit import risk_cockpit_bp
    app.register_blueprint(risk_cockpit_bp, url_prefix='/api/risk-cockpit')

    # KI-Provider-Status (Sprint #16 — KI-Transparenz, #867/#877)
    from server.api.ai_status import ai_status_bp
    app.register_blueprint(ai_status_bp, url_prefix='/api/ai')

    # #1878: Die Hilfe fragbar machen. Nur der geerdete Prompt — ausgefuehrt
    # wird er ueber /api/ai/run-stream, damit Egress-Tor, eigene Hinweise und
    # Revisionseintrag gelten (kein sechster Transport, #1841).
    from server.api.hilfe import hilfe_bp
    app.register_blueprint(hilfe_bp, url_prefix='/api/hilfe')


def _build_csp() -> str:
    """Baue eine strikte Content-Security-Policy (Issue #740, WP-07).

    Sicher per Default: ``script-src 'self'`` OHNE ``unsafe-inline``/``unsafe-eval``.
    Ein Vue-3-Production-Build (vorkompilierte Templates) benötigt KEIN ``unsafe-eval``.
    ``style-src`` behält ``'unsafe-inline'``, da Vue Inline-Styles injiziert.

    Vollständig per Umgebungsvariable ``CONTENT_SECURITY_POLICY`` überschreibbar.
    """
    override = os.getenv('CONTENT_SECURITY_POLICY')
    if override:
        return override
    return '; '.join([
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "frame-ancestors 'none'",
    ])


def _register_security_headers(app: Flask):
    """Registriere Security Headers."""
    csp = _build_csp()

    @app.after_request
    def set_security_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['X-XSS-Protection'] = '1; mode=block'
        response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
        response.headers['Content-Security-Policy'] = csp
        return response


def _register_error_handlers(app: Flask):
    """Registriere Error-Handler."""

    @app.errorhandler(401)
    def unauthorized(e):
        return {'error': 'Unauthorized'}, 401

    @app.errorhandler(403)
    def forbidden(e):
        return {'error': 'Forbidden'}, 403

    @app.errorhandler(404)
    def not_found(e):
        return {'error': 'Not Found'}, 404

    @app.errorhandler(500)
    def internal_error(e):
        app.logger.exception(e)
        return {'error': 'Internal Server Error'}, 500
