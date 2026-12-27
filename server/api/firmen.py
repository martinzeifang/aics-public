"""Firmen Management API — vollständige CRUD + Multi-Produkt + Evidence + Impressum."""

from flask import current_app, Blueprint, request, jsonify
from flask_jwt_extended import get_jwt_identity, jwt_required
from pathlib import Path
from typing import Any, Dict, List
import json

from werkzeug.utils import secure_filename
import tempfile
import os

from cra.requirements import LEGACY_PRODUKTKLASSEN as _LEGACY_PRODUKTKLASSEN
from cra.requirements import PRODUKTKLASSEN as _PRODUKTKLASSEN
from cra.requirements import normalisiere_klasse as _normalisiere_klasse
from evidence.db import (
    ensure_db as evidence_ensure_db,
    add_document,
    add_web_document,
    list_documents,
    delete_document,
    upsert_extracted_text,
    get_extracted_text,
)

EVIDENCE_DB = Path('data/db/evidence.sqlite')
EVIDENCE_STORE = Path('data/evidence')
ALLOWED_FILE_EXTENSIONS = {'.pdf', '.docx', '.txt', '.md', '.csv', '.xlsx'}
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB

evidence_ensure_db(EVIDENCE_DB)

from firmen import db as _fdb
from shared import sprache as _sprache
from firmen.db import (
    list_firmen,
    list_firmen_rows,
    list_deleted_firmen,
    load_firma,
    save_firma,
    delete_firma as db_delete_firma,
    restore_firma as db_restore_firma,
    hard_delete_firma as db_hard_delete_firma,
    disable_module as db_disable_module,
    list_produkte,
    save_produkt,
    delete_produkt as db_delete_produkt,
    restore_produkt as db_restore_produkt,
    hard_delete_produkt as db_hard_delete_produkt,
    set_default_produkt as db_set_default_produkt,
    ensure_db,
)

# Issue #430: Auto-Anlage von Modul-Projekten beim Aktivieren eines Moduls
# am Firmen. Jedes Modul hat eine eigene save_projekt-Signatur, die wir
# hier wrappen. Gutachten ist ausgenommen (braucht Frameworks-Auswahl).
from cra.db import (
    save_projekt as cra_save_projekt,
    load_projekt as cra_load_projekt,
    list_projekte_fuer_firma as cra_list_fuer_firma,
    ensure_db as cra_ensure_db,
)
from nis2.db import (
    save_projekt as nis2_save_projekt, load_projekt as nis2_load_projekt,
    ensure_db as nis2_ensure_db,
)
from dsgvo.db import (
    save_projekt as dsgvo_save_projekt, load_projekt as dsgvo_load_projekt,
    ensure_db as dsgvo_ensure_db,
)
from ai_act.db import (
    save_projekt as aiact_save_projekt, load_projekt as aiact_load_projekt,
    ensure_db as aiact_ensure_db,
)
from risikobewertung.db import (
    save_projekt as rb_save_projekt,
    load_projekt as rb_load_projekt,
    list_projekte_fuer_firma as rb_list_fuer_firma,
)

firmen_bp = Blueprint('firmen', __name__)

# v7.0.0: Firmen-Berichts-Center (Gesamtbericht, Risikobericht, KI-Management-Zusammenfassung)
# über das geteilte Framework — Routen unter /api/firmen/projekte/<firma>/berichte…
try:
    from shared.reports.api import register_report_routes as _register_report_routes
    from firmen import berichte_provider as _firmen_berichte
    _register_report_routes(
        firmen_bp, modul='firmen', db_path=Path('data/db/firmen.sqlite'),
        catalog=_firmen_berichte.catalog(), render=_firmen_berichte.render,
        project_scoped=True, zeitraum=False,
        summary_context=_firmen_berichte.summary_context, modul_label='Firma (Gesamtüberblick)',
    )
except Exception as _e:  # pragma: no cover — Berichts-Center optional
    import logging as _logging
    _logging.getLogger(__name__).warning("Firmen-Berichts-Center nicht registriert: %s", _e)

DB_PATH = Path('data/db/firmen.sqlite')

# Sicherstellen, dass DB initialisiert ist
ensure_db(DB_PATH)

# Bugfix (Docker): Beim Firmen-Anlegen schreibt dieses Blueprint in die
# Modul-DBs (cra/nis2/dsgvo/ai_act). Diese Module legen ihre Tabellen NICHT
# self-initialisierend beim Connect an (anders als risikobewertung), sondern
# erst via ensure_db(). In einem frischen Docker-Volume — Firma anlegen, bevor
# das jeweilige Modul je geöffnet wurde — fehlen die Tabellen sonst
# ("no such table: cra_projekte"). Daher hier beim Blueprint-Import einmal
# idempotent initialisieren.
for _ensure, _path in (
    (cra_ensure_db, Path('data/db/cra.sqlite')),
    (nis2_ensure_db, Path('data/db/nis2.sqlite')),
    (dsgvo_ensure_db, Path('data/db/dsgvo.sqlite')),
    (aiact_ensure_db, Path('data/db/ai_act.sqlite')),
):
    try:
        _ensure(_path)
    except Exception:  # noqa: BLE001 — Init darf den Blueprint-Import nie blockieren
        pass


# ============================================================
# Hilfsfunktionen
# ============================================================

ALLOWED_MODULES = {'risikobewertung', 'gutachten', 'cra', 'dsgvo', 'nis2', 'ai_act',
                   'wiba', 'compliance_audit'}
ALLOWED_RB_FRAMEWORKS = {'STRIDE', 'Finanzinstitute', 'HEAVENS', 'OCTAVE', 'TARA'}
ALLOWED_GUTACHTEN_FRAMEWORKS = {'NIS2', 'CRA', 'ISO27001', 'DSGVO', 'AI_ACT', 'BSI'}
# #1919: Aus dem Katalog, nicht als Literal daneben. Die frühere Menge liess
# 'critical_i'/'critical_ii' zu — erfundene Klassen, denn Anhang IV ist nicht
# in Klassen gegliedert — und kannte **'critical' überhaupt nicht**. Ein
# kritisches Produkt war über diesen Weg nicht erfassbar.
# Die Alt-Schlüssel bleiben annehmbar (Bestand), werden aber abgebildet.
ALLOWED_PRODUKTKLASSEN = set(_PRODUKTKLASSEN) | set(_LEGACY_PRODUKTKLASSEN)


def _serialize_firma(firma: Dict[str, Any]) -> Dict[str, Any]:
    """Konvertiert DB-Firma zu API-Response-Format (deutsche und englische Felder)."""
    if not firma:
        return {}

    # frameworks_json kann String oder Liste sein
    frameworks = firma.get('frameworks_json') or []
    if isinstance(frameworks, str):
        try:
            frameworks = json.loads(frameworks)
        except Exception:
            frameworks = []

    return {
        'id': firma.get('name'),
        # #1185: numerische PK (firmen.id) zusätzlich exponieren — Objekt-RBAC/firmen_link
        # keyen auf diese; das Legacy-`id`-Feld bleibt der Name (URL-Adressierung).
        'firmen_id': firma.get('id'),
        'name': firma.get('name', ''),
        'company': firma.get('unternehmen', ''),
        'unternehmen': firma.get('unternehmen', ''),
        'advisor': firma.get('berater', ''),
        'berater': firma.get('berater', ''),
        'description': firma.get('beschreibung', ''),
        'beschreibung': firma.get('beschreibung', ''),
        # #1892: Anschrift des Mandanten — gebraucht von jeder
        # Konformitätserklärung, jedem VVT und jedem Briefkopf.
        **{feld: firma.get(feld, '') for feld in _fdb.ANSCHRIFT_FELDER},
        'anschrift_text': _fdb.anschrift_text(firma),
        # #1954: Inhaltssprache des Mandanten. `sprache` ist der rohe Wert
        # ('' = nie entschieden), `sprache_wirksam` der, der tatsächlich gilt.
        # Beide, weil die Maske den Unterschied zeigen muss: Ein leeres Feld
        # neben dem Hinweis "es gilt Deutsch" ist eine Aussage, ein auf 'de'
        # vorbelegtes Feld behauptet eine Entscheidung, die niemand getroffen
        # hat (die Falle aus #1858, wo eine Spalte mit DEFAULT 1 in der DB an
        # war, während die Kachel leer aussah).
        'sprache': _sprache.normalisiere(firma.get('sprache')),
        'sprache_wirksam': _sprache.oder_standard(firma.get('sprache')),
        'frameworks': frameworks,
        'pruefungsfokus': firma.get('pruefungsfokus', ''),
        'rb_framework': firma.get('rb_framework', 'STRIDE'),
        'produkt': firma.get('produkt', ''),
        'produktklasse': firma.get('produktklasse', 'default'),
        'modules': {
            'risikobewertung': bool(firma.get('module_risikobewertung', 1)),
            'gutachten': bool(firma.get('module_gutachten', 1)),
            'cra': bool(firma.get('module_cra', 1)),
            'dsgvo': bool(firma.get('module_dsgvo', 1)),
            'nis2': bool(firma.get('module_nis2', 1)),
            'ai_act': bool(firma.get('module_ai_act', 1)),
            'wiba': bool(firma.get('module_wiba', 1)),
            'compliance_audit': bool(firma.get('module_compliance_audit', 1)),
        },
        'created_at': firma.get('created_at'),
        'updated_at': firma.get('updated_at'),
    }


def _firma_save_fields(data: Dict[str, Any]) -> Dict[str, Any]:
    """Mapping von API-Body zu firmen/db.py-save_firma-Argumenten."""
    fields: Dict[str, Any] = {}

    # Allgemeine Felder
    for src, dst in [('company', 'unternehmen'), ('unternehmen', 'unternehmen'),
                     ('advisor', 'berater'), ('berater', 'berater'),
                     ('description', 'beschreibung'), ('beschreibung', 'beschreibung'),
                     ('pruefungsfokus', 'pruefungsfokus'),
                     ('produkt', 'produkt')]:
        if src in data:
            fields[dst] = data[src] or ''

    # #1892: Anschrift und gesetzlicher Vertreter. Nur was der Aufrufer
    # **nennt** — sonst leert jedes Speichern die übrigen Angaben (die Falle
    # aus #1540/#1771/#1805).
    for feld in _fdb.ANSCHRIFT_FELDER:
        if feld in data:
            fields[feld] = str(data[feld] or '').strip()

    # #1954: Inhaltssprache. Positivliste statt Freitext -- ein Tippfehler
    # ('eng', 'EN-US') wäre sonst eine Firma, deren Sprache nie greift, und das
    # fällt erst am fertigen Bericht auf. Ausdrücklich leer bleibt leer: das ist
    # "nie entschieden" und nicht "Deutsch" (siehe firmen/db.py SCHEMA).
    if 'sprache' in data:
        roh = str(data['sprache'] or '').strip()
        if roh and not _sprache.normalisiere(roh):
            raise ValueError(
                f'sprache muss eines sein von: {sorted(_sprache.SPRACHEN)}')
        fields['sprache'] = _sprache.normalisiere(roh)

    # rb_framework validieren
    if 'rb_framework' in data:
        v = data['rb_framework']
        if v and v not in ALLOWED_RB_FRAMEWORKS:
            raise ValueError(f'rb_framework muss eines sein von: {sorted(ALLOWED_RB_FRAMEWORKS)}')
        fields['rb_framework'] = v or 'STRIDE'

    # produktklasse validieren
    if 'produktklasse' in data:
        v = data['produktklasse']
        if v and v not in ALLOWED_PRODUKTKLASSEN:
            raise ValueError(f'produktklasse muss eines sein von: {sorted(ALLOWED_PRODUKTKLASSEN)}')
        v = _normalisiere_klasse(v) if v else v
        fields['produktklasse'] = v or 'default'

    # frameworks (Gutachten-Frameworks-Auswahl)
    if 'frameworks' in data:
        fws = data['frameworks'] or []
        if not isinstance(fws, list):
            raise ValueError('frameworks muss eine Liste sein')
        invalid = [f for f in fws if f not in ALLOWED_GUTACHTEN_FRAMEWORKS]
        if invalid:
            raise ValueError(f'Ungültige Gutachten-Frameworks: {invalid}')
        fields['frameworks_json'] = json.dumps(fws)

    # Module
    if 'modules' in data:
        mods = data['modules'] or {}
        if not isinstance(mods, dict):
            raise ValueError('modules muss ein Objekt sein')
        for m in ALLOWED_MODULES:
            if m in mods:
                fields[f'module_{m}'] = 1 if mods[m] else 0

    return fields


# Issue #430: Auto-Anlage von Modul-Projekten
# DB-Pfade liegen relativ zum Workspace.
_RB_DB = Path('data/db/risikobewertung.sqlite')
_CRA_DB = Path('data/db/cra.sqlite')
_NIS2_DB = Path('data/db/nis2.sqlite')
_DSGVO_DB = Path('data/db/dsgvo.sqlite')
_AIACT_DB = Path('data/db/ai_act.sqlite')
_WIBA_DB = Path('data/db/wiba.sqlite')
from wiba.db import (
    save_projekt as wiba_save_projekt,
    load_projekt as wiba_load_projekt,
)
from shared import meldungen as _md


def _ensure_module_projects(firma: Dict[str, Any]) -> List[str]:
    """Legt fuer jedes aktivierte Modul ein Projekt mit dem Firmen-Namen
    an, falls noch nicht existent. Idempotent.

    Gutachten ausgenommen — braucht eine Frameworks-Auswahl, die hier
    nicht sinnvoll vorbelegbar ist.

    Returns die Liste der angelegten/gefundenen Modul-Schluessel.
    """
    if not firma:
        return []
    name = (firma.get('name') or '').strip()
    if not name:
        return []

    unternehmen = (firma.get('unternehmen') or firma.get('name') or '').strip()
    beschreibung = (firma.get('beschreibung') or '').strip()
    berater = (firma.get('berater') or '').strip()
    produkt = (firma.get('produkt') or '').strip()
    produktklasse = (firma.get('produktklasse') or 'default').strip()
    rb_framework = (firma.get('rb_framework') or 'STRIDE').strip()

    created: List[str] = []

    def _safe_save(label: str, exists_fn, save_fn) -> None:
        try:
            if exists_fn() is None:
                save_fn()
                created.append(label)
        except Exception as e:  # noqa: BLE001
            # Nicht den Firmen-Save fallen lassen, nur protokollieren.
            current_app.logger.warning(
                'Auto-Anlage Modul-Projekt %s fuer Firma %s fehlgeschlagen: %s',
                label, name, e,
            )

    if bool(firma.get('module_risikobewertung', 1)):
        # Issue #433: RB erlaubt mehrere Projekte pro Firma. Auto-Anlage
        # nur, wenn der Firma noch GAR KEIN RB-Projekt hat (per
        # unternehmen-Match). Existiert bereits eines, ueberlassen wir
        # weitere Projekte dem User.
        rb_projekt_name = name  # initial: Firmen-Name als Default
        # Falls bereits ein Projekt mit name=firma.name existiert, aber
        # ohne unternehmen-Feld (Altdaten), nichts tun. Sonst frischer
        # Default-Name '<Firma> - Risikoanalyse', falls Konflikt.
        existing_for_firma = []
        try:
            existing_for_firma = rb_list_fuer_firma(_RB_DB, name)
        except Exception:  # noqa: BLE001
            pass
        if not existing_for_firma:
            # Kein Projekt fuer den Firmen vorhanden — Initialprojekt
            # anlegen. Namens-Konflikt mit anderem Firmen-Projekt
            # auffangen.
            try:
                if rb_load_projekt(_RB_DB, rb_projekt_name) is not None:
                    rb_projekt_name = f"{name} – Risikoanalyse"
            except Exception:  # noqa: BLE001
                pass
            _safe_save(
                'risikobewertung',
                lambda: rb_load_projekt(_RB_DB, rb_projekt_name),
                lambda: rb_save_projekt(
                    _RB_DB, name=rb_projekt_name, framework=rb_framework,
                    beschreibung=beschreibung,
                    unternehmen=unternehmen, produkt=produkt, berater=berater,
                ),
            )

    if bool(firma.get('module_cra', 1)):
        _safe_save(
            'cra',
            lambda: cra_load_projekt(_CRA_DB, name),
            lambda: cra_save_projekt(
                _CRA_DB, name=name, unternehmen=unternehmen, produkt=produkt,
                produktklasse=produktklasse, beschreibung=beschreibung,
                berater=berater,
            ),
        )

    if bool(firma.get('module_nis2', 1)):
        _safe_save(
            'nis2',
            lambda: nis2_load_projekt(_NIS2_DB, name),
            lambda: nis2_save_projekt(
                _NIS2_DB, name=name, unternehmen=unternehmen,
                beschreibung=beschreibung, berater=berater,
            ),
        )

    if bool(firma.get('module_dsgvo', 1)):
        _safe_save(
            'dsgvo',
            lambda: dsgvo_load_projekt(_DSGVO_DB, name),
            lambda: dsgvo_save_projekt(
                _DSGVO_DB, name=name, unternehmen=unternehmen,
                beschreibung=beschreibung, berater=berater,
            ),
        )

    if bool(firma.get('module_ai_act', 1)):
        _safe_save(
            'ai_act',
            lambda: aiact_load_projekt(_AIACT_DB, name),
            lambda: aiact_save_projekt(
                _AIACT_DB, name=name, organisation=unternehmen,
                produkt=produkt, beschreibung=beschreibung,
            ),
        )

    if bool(firma.get('module_wiba', 1)):
        _safe_save(
            'wiba',
            lambda: wiba_load_projekt(_WIBA_DB, name),
            lambda: wiba_save_projekt(
                _WIBA_DB, name=name, unternehmen=unternehmen,
                beschreibung=beschreibung, berater=berater,
            ),
        )

    return created


def _ensure_cra_projekt_fuer_produkt(firma: Dict[str, Any], produkt: Dict[str, Any]) -> str | None:
    """Issue #435: Pro Produkt eines Firmen ein CRA-Projekt anlegen
    (idempotent). Naming: '<Firma> – <Produkt>'. Default-Produkt nutzt
    nur den Firmen-Namen, damit ein bereits via _ensure_module_projects
    angelegtes Projekt nicht doppelt entsteht.

    Returns den Projekt-Namen, falls neu angelegt; sonst None.
    """
    if not firma or not produkt:
        return None
    if not bool(firma.get('module_cra', 1)):
        # CRA fuer diesen Firmen nicht aktiv → kein Auto-Anlage
        return None
    firma_name = (firma.get('name') or '').strip()
    produkt_name = (produkt.get('name') or '').strip()
    if not firma_name or not produkt_name:
        return None

    is_default = bool(produkt.get('is_default'))
    # Standard-Produkt → CRA-Projekt hat den Firmen-Namen (kompatibel mit
    # _ensure_module_projects). Andere Produkte bekommen den Composite-Namen.
    cra_name = firma_name if is_default else f"{firma_name} – {produkt_name}"

    try:
        if cra_load_projekt(_CRA_DB, cra_name) is not None:
            # Vorhandenes Projekt updaten — Produkt-Felder synchronisieren.
            cra_save_projekt(
                _CRA_DB,
                name=cra_name,
                unternehmen=firma_name,
                produkt=produkt_name,
                produktklasse=(produkt.get('produktklasse') or 'default'),
                beschreibung=(produkt.get('beschreibung') or ''),
                berater=(firma.get('berater') or ''),
            )
            return None
        # Neu anlegen
        cra_save_projekt(
            _CRA_DB,
            name=cra_name,
            unternehmen=firma_name,
            produkt=produkt_name,
            produktklasse=(produkt.get('produktklasse') or 'default'),
            beschreibung=(produkt.get('beschreibung') or ''),
            berater=(firma.get('berater') or ''),
        )
        return cra_name
    except Exception as e:  # noqa: BLE001
        current_app.logger.warning(
            'CRA-Auto-Anlage fuer Produkt %s (Firma %s) fehlgeschlagen: %s',
            produkt_name, firma_name, e,
        )
        return None


def _sync_cra_projekte_fuer_firma(firma_name: str) -> List[str]:
    """Issue #435: Alle Produkte eines Firmen in CRA durchsyncen.
    Wird aus dem sync-projekte-Endpoint aufgerufen. Returns Liste der
    neu angelegten CRA-Projekt-Namen."""
    k = load_firma(DB_PATH, firma_name)
    if not k or not bool(k.get('module_cra', 1)):
        return []
    created: List[str] = []
    try:
        produkte = list_produkte(DB_PATH, firma_name)
    except Exception:  # noqa: BLE001
        return created
    for p in produkte:
        n = _ensure_cra_projekt_fuer_produkt(k, p)
        if n:
            created.append(n)
    return created


def _mandanten_kontingent_hinweis() -> Dict[str, Any] | None:
    """#1713: Hinweis, wenn das Mandanten-Kontingent der Lizenz überschritten ist.

    **Blockiert bewusst nicht.** ``max_firmen`` ist ein kaufmännisches
    *Kontingent* („300 Kunden inklusive“), keine technische Schranke: der
    Lizenznehmer legt Mandanten an, wann er will, und der Überhang wird
    abgerechnet. Ein Vertriebsthema darf nie die Arbeit am Mandanten blockieren.

    Returns:
        ``None`` im Kontingent, sonst ein Hinweis-Dict (Antwortfeld
        ``lizenz_hinweis``, HTTP bleibt 201).
    """
    try:
        from server.license_state import get_state
        kontingent = int(getattr(get_state(), 'max_firmen', 0) or 0)
        if kontingent <= 0:
            return None  # 0 = unbegrenzt / kein Kontingent vereinbart
        aktuell = len(list_firmen(DB_PATH))
        if aktuell <= kontingent:
            return None
        return {
            'code': 'mandanten-kontingent-ueberschritten',
            'message': (f'{aktuell} Mandanten angelegt, Lizenz-Kontingent {kontingent} — '
                        f'{aktuell - kontingent} über Kontingent. Wird abgerechnet, '
                        f'nicht blockiert.'),
            'max_firmen': kontingent,
            'firmen_count': aktuell,
            'ueberhang': aktuell - kontingent,
        }
    except Exception:  # noqa: BLE001 — rein informativ
        current_app.logger.warning('Mandanten-Kontingent-Prüfung fehlgeschlagen',
                                   exc_info=True)
        return None


# ============================================================
# Firmen CRUD
# ============================================================

@firmen_bp.get('')
@jwt_required()
def list_all_firmen():
    """Liste aller aktiven Firmen.

    Query-Parameter (#1709, für große Mandantenbestände):
      * ``q``      — Freitextsuche über Name, Unternehmen, Berater
      * ``limit``/``offset`` — Paginierung (``limit=0``/fehlend = alles)
      * ``modul``  — nur Firmen, bei denen dieses Modul gebucht ist

    Antwortformat bleibt für Bestandsclients eine **Liste**; nur bei gesetztem
    ``limit`` wird ein Objekt mit ``items``/``total`` geliefert.
    """
    try:
        q = (request.args.get('q') or '').strip()
        try:
            limit = max(0, int(request.args.get('limit') or 0))
            offset = max(0, int(request.args.get('offset') or 0))
        except ValueError:
            return {'error': _md.m('limitOffsetMussenZahlenSein')}, 400
        modul = (request.args.get('modul') or '').strip().lower()

        # Modul-Filter erst nach dem Serialisieren → Paginierung dann erst danach,
        # damit keine Lücken entstehen. Ohne Modul-Filter paginiert die DB.
        rows, total = list_firmen_rows(
            DB_PATH, q=q, limit=0 if modul else limit, offset=0 if modul else offset)
        out = [_serialize_firma(r) for r in rows]

        if modul:
            key = 'ai_act' if modul in ('aiact', 'ai-act') else modul
            out = [f for f in out if (f.get('modules') or {}).get(key)]
            total = len(out)
            if limit:
                out = out[offset:offset + limit]

        # #1185: Objekt-RBAC — Liste auf die für den Nutzer freigegebenen Firmen filtern.
        try:
            from flask_jwt_extended import get_jwt
            from server.middleware.firma_acl import filter_allowed_firmen_ids
            claims = get_jwt()
            if isinstance(claims.get('allowed_firmen'), list):
                allowed = set(filter_allowed_firmen_ids(
                    claims, [f.get('firmen_id') for f in out if f.get('firmen_id') is not None]))
                vorher = len(out)
                out = [f for f in out if f.get('firmen_id') in allowed]
                total -= (vorher - len(out))
        except Exception:
            from server.middleware.api_token import token_claims
            if token_claims():  # #2326: nicht filterbar → nichts zeigen
                out, total = [], 0

        if limit:
            return {'items': out, 'total': max(total, len(out)),
                    'limit': limit, 'offset': offset}, 200
        return out, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.get('/releases-offen')
@jwt_required()
def releases_offen_alle_firmen():
    """#1749: Offene CRA-Release-Vorgänge je Mandant (Spalte „Releases offen“).

    Quer-Sicht für CRA as a Service — wo liegt Arbeit. Eine Antwort für alle
    Mandanten, damit die Mandanten-Übersicht nicht je Zeile nachfragt; die
    Aggregation kostet zwei Abfragen insgesamt und löst **kein**
    ``konformitaet_gate.evaluate`` aus (siehe ``firmen/uebersicht.py``).

    Mandantenfähigkeit fail-closed (#1703/S4): Ein Nutzer mit Firmen-Whitelist
    bekommt ausschließlich seine Mandanten; eine Firma ohne auflösbare
    ``firmen_id`` fällt heraus. Anders als beim fail-open Detail-Guard ist das
    hier richtig — eine Liste darf keine fremden Mandantennamen preisgeben.
    """
    try:
        from firmen.uebersicht import releases_offen_je_firma

        rows, _total = list_firmen_rows(DB_PATH, q='', limit=0, offset=0)
        firmen = [_serialize_firma(r) for r in rows]

        from flask_jwt_extended import get_jwt
        from server.middleware.firma_acl import filter_allowed_firmen_ids
        claims = get_jwt() or {}
        if isinstance(claims.get('allowed_firmen'), list):
            allowed = set(filter_allowed_firmen_ids(
                claims, [f['firmen_id'] for f in firmen if f.get('firmen_id') is not None]))
            firmen = [f for f in firmen if f.get('firmen_id') in allowed]

        return {'firmen': releases_offen_je_firma(firmen)}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.get('/deleted')
@jwt_required()
def list_deleted():
    """Liste gelöschter Firmen mit Lösch-Datum."""
    try:
        return list_deleted_firmen(DB_PATH), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.get('/<firma_name>')
@jwt_required()
def get_firma(firma_name: str):
    """Einen Firmen vollständig laden."""
    try:
        k = load_firma(DB_PATH, firma_name)
        if not k:
            return {'error': _md.nicht_gefunden('firma')}, 404
        return _serialize_firma(k), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.post('')
@jwt_required()
def create_firma():
    """Neuen Firmen anlegen."""
    try:
        data = request.json or {}
        name = (data.get('name') or '').strip()
        if not name:
            return {'error': 'Feld "name" ist Pflicht'}, 400
        if load_firma(DB_PATH, name):
            return {'error': 'Firma existiert bereits'}, 409

        fields = _firma_save_fields(data)
        save_firma(DB_PATH, name, **fields)

        k = load_firma(DB_PATH, name)
        # Issue #430: Modul-Projekte fuer aktivierte Module idempotent anlegen
        if k:
            _ensure_module_projects(k)
        out = _serialize_firma(k)

        # #1713: Mandant ist die Abrechnungseinheit → Anlage auditieren und das
        # Lizenz-Kontingent als *Hinweis* mitgeben (ohne zu blockieren).
        try:
            from shared.audit import audit_event
            audit_event('licensing.mandant_created', module='licensing',
                        details={'mandant': name, 'firmen_id': out.get('firmen_id')})
        except Exception:  # noqa: BLE001 — Audit darf die Anlage nicht verhindern
            current_app.logger.warning('Audit der Mandantenanlage fehlgeschlagen',
                                       exc_info=True)
        hinweis = _mandanten_kontingent_hinweis()
        if hinweis:
            out['lizenz_hinweis'] = hinweis
        return out, 201
    except ValueError as e:
        return {'error': str(e)}, 400
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.put('/<firma_name>')
@jwt_required()
def update_firma(firma_name: str):
    """Firmen aktualisieren."""
    try:
        k = load_firma(DB_PATH, firma_name)
        if not k:
            return {'error': _md.nicht_gefunden('firma')}, 404

        data = request.json or {}
        fields = _firma_save_fields(data)
        save_firma(DB_PATH, firma_name, **fields)

        updated = load_firma(DB_PATH, firma_name)
        # Issue #430: Modul-Projekte synchronisieren (idempotent — nur neue
        # Modul-Aktivierungen erzeugen Projekte, vorhandene bleiben unangetastet)
        if updated:
            _ensure_module_projects(updated)
        return _serialize_firma(updated), 200
    except ValueError as e:
        return {'error': str(e)}, 400
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.get('/<firma_name>/uebersicht')
@jwt_required()
def get_firmen_uebersicht(firma_name: str):
    """v7.0.0: Gesamtüberblick einer Firma — Umsetzungsgrad aller Module, Risiko-Cockpit,
    DSGVO-TOM/WiBA, offene Aufgaben, Produkte, Nachweise, letzte Berichte.

    #1749: zusätzlich ``cra_releases`` — die Release-Vorgänge je CRA-Produkt
    (``None`` ohne CRA-Projekt)."""
    try:
        from firmen.uebersicht import build_uebersicht
        return build_uebersicht(firma_name), 200
    except LookupError:
        return {'error': _md.nicht_gefunden('firma')}, 404
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.get('/<firma_name>/rb-projekte')
@jwt_required()
def list_rb_projekte_fuer_firma(firma_name: str):
    """Issue #433: Liste aller RB-Projekte fuer einen Firmen.
    Wird von FirmenView genutzt, um pro Firma mehrere Projekte zu zeigen."""
    try:
        from risikobewertung.db import load_risiken as rb_load_risiken
        rows = rb_list_fuer_firma(_RB_DB, firma_name)
        out = []
        for r in rows:
            try:
                risiken_count = len(rb_load_risiken(_RB_DB, r['name']))
            except Exception:  # noqa: BLE001
                risiken_count = 0
            out.append({
                'name': r.get('name', ''),
                'framework': r.get('framework', 'STRIDE'),
                'beschreibung': r.get('beschreibung', ''),
                'unternehmen': r.get('unternehmen', ''),
                'produkt': r.get('produkt', ''),
                'berater': r.get('berater', ''),
                'risiken_count': risiken_count,
                'updated_at': r.get('updated_at'),
            })
        return out, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.get('/<firma_name>/cra-projekte')
@jwt_required()
def list_cra_projekte_fuer_firma(firma_name: str):
    """Issue #435: CRA-Projekte fuer einen Firmen — pro Produkt eines."""
    try:
        rows = cra_list_fuer_firma(_CRA_DB, firma_name)
        out = []
        for r in rows:
            out.append({
                'name': r.get('name', ''),
                'unternehmen': r.get('unternehmen', ''),
                'produkt': r.get('produkt', ''),
                'produktklasse': r.get('produktklasse', 'default'),
                'beschreibung': r.get('beschreibung', ''),
                'berater': r.get('berater', ''),
                'updated_at': r.get('updated_at'),
            })
        return out, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.post('/<firma_name>/sync-projekte')
@jwt_required()
def sync_module_projects(firma_name: str):
    """Issue #430 + #435: Modul-Projekte fuer einen Firmen nachtraeglich
    anlegen — fuer alle aktivierten Module + fuer jedes Produkt ein
    CRA-Projekt."""
    try:
        k = load_firma(DB_PATH, firma_name)
        if not k:
            return {'error': _md.nicht_gefunden('firma')}, 404
        created = _ensure_module_projects(k)
        cra_created = _sync_cra_projekte_fuer_firma(firma_name)
        return {
            'created': created,
            'cra_per_produkt': cra_created,
            'firma': firma_name,
        }, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.delete('/<firma_name>')
@jwt_required()
def soft_delete_firma(firma_name: str):
    """Firmen soft-delete (Archivierung)."""
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        db_delete_firma(DB_PATH, firma_name)
        return {'deleted': True}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.post('/<firma_name>/restore')
@jwt_required()
def restore_firma(firma_name: str):
    """Gelöschten Firmen reaktivieren."""
    try:
        db_restore_firma(DB_PATH, firma_name)
        k = load_firma(DB_PATH, firma_name)
        if not k:
            return {'error': 'Restore fehlgeschlagen'}, 500
        return _serialize_firma(k), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.delete('/<firma_name>/permanent')
@jwt_required()
def hard_delete_firma(firma_name: str):
    """Firmen endgültig löschen."""
    try:
        db_hard_delete_firma(DB_PATH, firma_name)
        return {'deleted': True, 'permanent': True}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.patch('/<firma_name>/modules')
@jwt_required()
def patch_modules(firma_name: str):
    """Nur Module-Aktivierung aktualisieren."""
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        data = request.json or {}
        mods = data.get('modules') or data
        if not isinstance(mods, dict):
            return {'error': _md.m('modulesMussEinObjektSein')}, 400
        fields = {}
        for m in ALLOWED_MODULES:
            if m in mods:
                fields[f'module_{m}'] = 1 if mods[m] else 0
        save_firma(DB_PATH, firma_name, **fields)
        return _serialize_firma(load_firma(DB_PATH, firma_name)), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


# ============================================================
# Produkte (Sub-Entity je Firma)
# ============================================================

@firmen_bp.get('/<firma_name>/produkte')
@jwt_required()
def get_produkte(firma_name: str):
    """Produkte eines Firmen listen."""
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        produkte = list_produkte(DB_PATH, firma_name)
        return produkte, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.post('/<firma_name>/produkte')
@jwt_required()
def create_produkt(firma_name: str):
    """Produkt zu einem Firmen anlegen."""
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        data = request.json or {}
        name = (data.get('name') or '').strip()
        if not name:
            return {'error': 'Feld "name" ist Pflicht'}, 400

        produktklasse = data.get('produktklasse', 'default')
        if produktklasse not in ALLOWED_PRODUKTKLASSEN:
            return {'error': f'Ungültige produktklasse: {produktklasse}'}, 400
        produktklasse = _normalisiere_klasse(produktklasse)

        produkt_id = save_produkt(
            DB_PATH,
            firma_name,
            name=name,
            beschreibung=data.get('beschreibung', '') or data.get('description', ''),
            produktklasse=produktklasse,
            is_default=bool(data.get('is_default', False)),
        )
        # Issue #435: CRA-Projekt fuer dieses Produkt anlegen
        k = load_firma(DB_PATH, firma_name)
        produkt = {
            'id': produkt_id, 'name': name,
            'beschreibung': data.get('beschreibung', '') or data.get('description', ''),
            'produktklasse': produktklasse,
            'is_default': bool(data.get('is_default', False)),
        }
        _ensure_cra_projekt_fuer_produkt(k or {}, produkt)
        return {'id': produkt_id, 'name': name, 'created': True}, 201
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.put('/<firma_name>/produkte/<int:produkt_id>')
@jwt_required()
def update_produkt(firma_name: str, produkt_id: int):
    """Produkt aktualisieren."""
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        data = request.json or {}
        produktklasse = data.get('produktklasse', 'default')
        if produktklasse not in ALLOWED_PRODUKTKLASSEN:
            return {'error': f'Ungültige produktklasse: {produktklasse}'}, 400
        produktklasse = _normalisiere_klasse(produktklasse)

        save_produkt(
            DB_PATH,
            firma_name,
            name=data.get('name'),
            beschreibung=data.get('beschreibung', '') or data.get('description', ''),
            produktklasse=produktklasse,
            is_default=bool(data.get('is_default', False)),
            produkt_id=produkt_id,
        )
        # Issue #435: CRA-Projekt-Daten mitziehen
        k = load_firma(DB_PATH, firma_name)
        produkt = {
            'id': produkt_id,
            'name': data.get('name'),
            'beschreibung': data.get('beschreibung', '') or data.get('description', ''),
            'produktklasse': produktklasse,
            'is_default': bool(data.get('is_default', False)),
        }
        _ensure_cra_projekt_fuer_produkt(k or {}, produkt)
        return {'id': produkt_id, 'updated': True}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.post('/<firma_name>/produkte/<int:produkt_id>/default')
@jwt_required()
def set_default(firma_name: str, produkt_id: int):
    """Produkt als Standard markieren."""
    try:
        db_set_default_produkt(DB_PATH, firma_name, produkt_id)
        return {'updated': True}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.delete('/<firma_name>/produkte/<int:produkt_id>')
@jwt_required()
def delete_produkt(firma_name: str, produkt_id: int):
    """Produkt soft-delete."""
    try:
        db_delete_produkt(DB_PATH, produkt_id)
        return {'deleted': True}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.post('/<firma_name>/produkte/<int:produkt_id>/restore')
@jwt_required()
def restore_produkt(firma_name: str, produkt_id: int):
    """Gelöschtes Produkt reaktivieren."""
    try:
        db_restore_produkt(DB_PATH, produkt_id)
        return {'restored': True}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


# ============================================================
# Impressum-Parser (F1d Vorbereitung)
# ============================================================

@firmen_bp.post('/parse-impressum')
@jwt_required()
def parse_impressum():
    """Website crawlen und Impressum-Daten extrahieren."""
    try:
        data = request.json or {}
        url = (data.get('url') or '').strip()
        max_pages = int(data.get('max_pages', 5))
        if not url:
            return {'error': 'Feld "url" ist Pflicht'}, 400
        if max_pages < 1 or max_pages > 50:
            return {'error': _md.m('maxPagesMussZwischenUndSein')}, 400

        # #741 (SSRF): Ziel-URL serverseitig prüfen, bevor gecrawlt wird —
        # blockt Loopback/RFC1918/Link-Local/Cloud-Metadata (169.254.169.254).
        from shared.net_validation import SSRFError, validate_outbound_url
        try:
            validate_outbound_url(url)
        except SSRFError as e:
            return {'error': f'URL nicht erlaubt: {e}'}, 400

        try:
            from firmen.impressum import bootstrap_from_url
        except Exception as e:
            return {'error': f'Impressum-Parser nicht verfügbar: {e}'}, 503

        result = bootstrap_from_url(url, max_pages=max_pages)
        if not result:
            return {'error': 'Keine Impressum-Daten erkannt'}, 404

        # Result ist ImpressumData-Dataclass — als Dict zurückgeben
        return {
            'unternehmen': getattr(result, 'unternehmen', '') or '',
            'rechtsform': getattr(result, 'rechtsform', '') or '',
            'strasse': getattr(result, 'strasse', '') or '',
            'plz': getattr(result, 'plz', '') or '',
            'ort': getattr(result, 'ort', '') or '',
            'vertreter': getattr(result, 'vertreter', []) or [],
            'email': getattr(result, 'email', '') or '',
            'telefon': getattr(result, 'telefon', '') or '',
            'ust_id': getattr(result, 'ust_id', '') or '',
            'hrb': getattr(result, 'hrb', '') or '',
            'pages_crawled': getattr(result, 'pages_crawled', 0),
            'beschreibung': result.as_beschreibung() if hasattr(result, 'as_beschreibung') else '',
            'source_url': url,
        }, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


# ============================================================
# Konstanten-Endpoints (für Frontend-Dropdowns)
# ============================================================

@firmen_bp.get('/constants')
@jwt_required()
def get_constants():
    """Konstanten für Dropdowns: rb_frameworks, gutachten_frameworks, produktklassen."""
    return {
        'rb_frameworks': sorted(ALLOWED_RB_FRAMEWORKS),
        'gutachten_frameworks': sorted(ALLOWED_GUTACHTEN_FRAMEWORKS),
        # #1919: Die Auswahl kommt aus dem Katalog, nicht als vierte
        # Literal-Liste daneben. Angeboten werden nur Klassen, die der
        # Anforderungskatalog kennt — 'critical_i'/'critical_ii' standen hier
        # und gibt es in der Verordnung nicht (Anhang IV ist nicht in Klassen
        # gegliedert). Die Alt-Schlüssel bleiben annehmbar, werden aber nicht
        # mehr angeboten.
        'produktklassen': [
            {'key': k, 'label': str(v.get('label') or k)}
            for k, v in _PRODUKTKLASSEN.items()
        ],
        # #1954: Die Sprachen kommen aus `shared/sprache.py`, nicht als
        # Literal-Liste hier -- dieselbe Quelle, die die Validierung oben und
        # der Wächtertest lesen. Benannt in der Anzeigesprache des Aufrufers.
        'sprachen': _sprache.auswahl(_sprache.anzeige_sprache()),
        'sprache_standard': _sprache.STANDARD,
    }, 200


# ============================================================
# Evidence (Sub-Entity je Firma)
# ============================================================

@firmen_bp.get('/<firma_name>/evidence')
@jwt_required()
def list_evidence(firma_name: str):
    """Evidence-Dokumente eines Firmen listen."""
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        docs = list_documents(EVIDENCE_DB, firmen_id=firma_name)
        # #1984: Der Erschließungsstand gehört in die Liste. Ohne ihn zeigt die
        # Zeile nicht, ob das Dokument lesbar ist — und „Extrahieren" sah aus
        # wie ein Knopf ohne Wirkung, obwohl der Server 200 antwortete.
        from evidence.db import dateistand, erschliessungsstand
        stand = erschliessungsstand(EVIDENCE_DB, [d.id for d in docs])
        # #1974: Ob die Datei überhaupt noch da ist. Ohne das zählt die Liste
        # Nachweise, die sich nicht vorlegen lassen — auf Produktiv 31 von 34.
        # Die Zeile bleibt stehen (dass das Dokument einmal da war, ist selbst
        # eine Aussage), sie sagt es nur.
        datei = dateistand(docs)
        result = []
        for d in docs:
            # EvidenceDocument-Dataclass zu Dict
            entry = {
                'id': d.id,
                'filename': d.filename,
                'doc_type': d.doc_type,
                'doc_kind': getattr(d, 'doc_kind', 'file'),
                'url': getattr(d, 'url', ''),
                'tags': d.tags if isinstance(d.tags, list) else [],
                'added_at': d.added_at,
                'updated_at': d.updated_at,
                'owner': d.owner,
                'version': d.version,
                'abschnitte': stand.get(d.id, {}).get('abschnitte', 0),
                'zeichen': stand.get(d.id, {}).get('zeichen', 0),
                'datei': datei.get(d.id, 'ohne_datei'),
            }
            result.append(entry)
        return result, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.post('/<firma_name>/evidence/file')
@jwt_required()
def upload_evidence_file(firma_name: str):
    """Evidence-Datei hochladen."""
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404

        if 'file' not in request.files:
            return {'error': 'Feld "file" (multipart) erforderlich'}, 400
        upload = request.files['file']
        if not upload.filename:
            return {'error': _md.m('keineDateiAusgewahlt')}, 400

        # #743: secure_filename + leere/punkt-only/endungslose Namen ablehnen
        filename = secure_filename(upload.filename)
        if not filename or filename in {'.', '..'}:
            return {'error': _md.m('ungultigerDateiname')}, 400
        ext = Path(filename).suffix.lower()
        if not ext:
            return {'error': _md.m('dateiOhneEndungWirdAbgelehnt')}, 400
        if ext not in ALLOWED_FILE_EXTENSIONS:
            return {'error': f'Dateityp {ext} nicht erlaubt. Erlaubt: {sorted(ALLOWED_FILE_EXTENSIONS)}'}, 400

        # Größe prüfen
        upload.seek(0, os.SEEK_END)
        size = upload.tell()
        upload.seek(0)
        if size > MAX_FILE_SIZE:
            return {'error': f'Datei zu groß: max {MAX_FILE_SIZE // (1024*1024)} MB'}, 413

        # Temporär speichern, dann via add_document() in den Store kopieren
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            upload.save(tmp.name)
            tmp_path = Path(tmp.name)

        try:
            # #743 (WP-10): Inhaltsprüfung via Magic-Bytes (nicht nur Endung)
            # + Zip-Bomb-Schutz für Office-Archive VOR der Weiterverarbeitung.
            from shared.upload_validation import (
                validate_upload_file,
                UploadValidationError,
            )
            try:
                validate_upload_file(tmp_path, suffix=ext)
            except UploadValidationError as ve:
                tmp_path.unlink(missing_ok=True)
                return {'error': str(ve)}, 400
            tags = request.form.get('tags', '').split(',')
            tags = [t.strip() for t in tags if t.strip()]
            doc_type = request.form.get('doc_type', '')

            doc = add_document(
                EVIDENCE_DB,
                tmp_path,
                store_dir=EVIDENCE_STORE,
                doc_type=doc_type,
                tags=tags,
                firmen_id=firma_name,
                # #1982: Der hochgeladene Name, nicht der der Zwischendatei.
                # Er wurde oben geprüft und dann verworfen — in der Akte stand
                # `tmpoqguoy01.md`, und mit diesem Namen kam der Beleg auch
                # beim Herunterladen heraus.
                filename=upload.filename,
            )
            # #1861: Text und Abschnitte gleich mit erschließen. `add_document`
            # legt nur die Datei ab; diese Kette rief bisher **ausschließlich**
            # die Tkinter-Oberfläche. Damit lieferte
            # `evidence_context.firm_upload_items` für jedes über das Web
            # hochgeladene Dokument leeren Text, und der Nachweis-Block jeder
            # KI-Bewertung (#1485) war inhaltsleer — ein stiller
            # Funktionsverlust zwischen Desktop und Web.
            #
            # Kein KI-Lauf, kostet also nichts; deshalb ohne Knopfdruck. Best
            # effort: Ein nicht lesbares PDF darf den Upload nicht scheitern
            # lassen, die Datei ist ja da.
            auszug = _erschliesse_text(doc.id)
            return {
                'id': doc.id,
                'filename': doc.filename,
                'doc_type': doc.doc_type,
                'tags': doc.tags if isinstance(doc.tags, list) else [],
                'abschnitte': auszug.get('abschnitte', 0),
                'zeichen': auszug.get('zeichen', 0),
            }, 201
        finally:
            tmp_path.unlink(missing_ok=True)
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.post('/<firma_name>/evidence/url')
@jwt_required()
def add_evidence_url(firma_name: str):
    """Evidence von URL crawlen."""
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        data = request.json or {}
        url = (data.get('url') or '').strip()
        max_pages = int(data.get('max_pages', 5))
        doc_type = data.get('doc_type', 'web')
        tags = data.get('tags', [])
        if not url:
            return {'error': 'Feld "url" ist Pflicht'}, 400

        # #1025: Inhalt SSRF-sicher abrufen, dann mit korrekter Signatur speichern
        # (title + text Pflicht; store_dir/max_pages gibt es nicht → war 500-Bug).
        from evidence.web_fetch import fetch_page, WebFetchError
        try:
            res = fetch_page(url)
        except WebFetchError as e:
            current_app.logger.warning('firmen evidence url fetch failed (%s): %s', url, e)
            return {'error': f'URL konnte nicht geladen werden: {e}'}, 400
        doc = add_web_document(
            EVIDENCE_DB,
            url=res.url,
            title=res.title or url,
            text=res.text,
            doc_type=doc_type,
            tags=tags if isinstance(tags, list) else [],
            firmen_id=firma_name,
        )
        return {
            'id': doc.id,
            'filename': doc.filename,
            'url': getattr(doc, 'url', url),
            'doc_type': doc.doc_type,
            'tags': doc.tags if isinstance(doc.tags, list) else [],
        }, 201
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


@firmen_bp.post('/<firma_name>/evidence/<doc_id>/extract')
@jwt_required()
def extract_evidence(firma_name: str, doc_id: str):
    """Text aus Evidence-Dokument extrahieren."""
    try:
        from evidence.extract import extract_text
        # Das Doc finden
        docs = list_documents(EVIDENCE_DB, firmen_id=firma_name)
        doc = next((d for d in docs if d.id == doc_id), None)
        if not doc:
            return {'error': _md.nicht_gefunden('dokument')}, 404
        if doc.stored_path:
            text = extract_text(Path(doc.stored_path))
            upsert_extracted_text(EVIDENCE_DB, doc_id, text)
            # #1861: Abschnitte gleich mit. Ohne sie gibt es keine zitierbaren
            # Fundstellen — und damit keine Erschließung.
            auszug = _erschliesse_text(doc_id)
            return {'extracted': True, 'chars': len(text),
                    'abschnitte': auszug.get('abschnitte', 0)}, 200
        return {'error': _md.m('keinPfadFurExtraktion')}, 400
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)


# ── Nachweise erschließen (#1861) ───────────────────────────────────────────

def _erschliesse_text(doc_id: str) -> dict:
    """Volltext **und** Abschnitte eines Dokuments herstellen.

    Die Kette `extract_text` → `upsert_extracted_text` → `chunk_text` →
    `replace_chunks` rief bisher nur die Tkinter-Oberfläche. Im Web gab es den
    Volltext allenfalls auf Knopfdruck (`/extract`) und **Abschnitte nie** —
    damit fehlte der Erschließung ihre Grundlage, und
    `evidence_context.firm_upload_items` las für frisch hochgeladene Dateien
    leer. Kein KI-Lauf, kostet nichts, läuft deshalb ohne Zutun.

    Best effort: Ein nicht lesbares PDF darf den Upload nicht scheitern lassen.
    """
    try:
        from evidence.chunking import chunk_text
        from evidence.db import get_document, list_chunks, replace_chunks
        from evidence.extract import extract_text

        doc = get_document(EVIDENCE_DB, doc_id)
        if not doc:
            return {'abschnitte': 0, 'zeichen': 0}
        text = get_extracted_text(EVIDENCE_DB, doc_id) or ''
        if not text.strip() and getattr(doc, 'stored_path', ''):
            text = extract_text(Path(doc.stored_path))
            if text.strip():
                upsert_extracted_text(EVIDENCE_DB, doc_id, text)
        if not text.strip():
            return {'abschnitte': 0, 'zeichen': 0}
        stuecke = chunk_text(text)
        if stuecke:
            replace_chunks(EVIDENCE_DB, doc_id,
                           [(c.idx, c.text) for c in stuecke])
        return {'abschnitte': len(list_chunks(EVIDENCE_DB, doc_id)),
                'zeichen': len(text)}
    except Exception as e:  # noqa: BLE001
        current_app.logger.warning('evidence erschliessen (%s): %s', doc_id, e)
        return {'abschnitte': 0, 'zeichen': 0}


def _evidence_doc(firma_name: str, doc_id: str):
    """Dokument **dieser** Firma — oder None.

    Die Firma kommt aus dem Pfad, und `list_documents(firmen_id=...)` grenzt
    ein: Ein Dokument eines anderen Mandanten darf über diese Route nicht
    erreichbar sein (die Preisgabe aus #1703/S4 in ihrer kleinen Form).
    """
    docs = list_documents(EVIDENCE_DB, firmen_id=firma_name)
    return next((d for d in docs if d.id == doc_id), None)


def _chunks_als_dicts(doc_id: str) -> list[dict]:
    """Die Abschnitte eines Dokuments — und zieht sie **selbst nach**, wenn
    es keine gibt.

    Vorher meldete die Erschließung „Dokument ist noch nicht erschlossen" und
    verlangte einen eigenen Knopfdruck davor. Das war ein Stolperstein, den
    der Anwender erst kennen muss: Zwei Knöpfe in der richtigen Reihenfolge
    für eine Handlung, die er als eine versteht. Die Extraktion kostet nichts
    (kein KI-Lauf), also gibt es keinen Grund zu fragen.

    Der Knopf im Dialog bleibt — für den Fall, dass ein Dokument ersetzt wurde
    und die Abschnitte neu entstehen sollen.
    """
    from evidence.db import list_chunks
    chunks = list_chunks(EVIDENCE_DB, doc_id)
    if not chunks:
        _erschliesse_text(doc_id)
        chunks = list_chunks(EVIDENCE_DB, doc_id)
    return [{'doc_id': c.doc_id, 'chunk_idx': c.chunk_idx, 'text': c.text}
            for c in chunks]


@firmen_bp.post('/<firma_name>/evidence/<doc_id>/abschnitte')
@jwt_required()
def evidence_abschnitte(firma_name: str, doc_id: str):
    """Volltext und Abschnitte nachziehen (#1861) — für Bestandsdokumente.

    Ohne diesen Weg passiert es für alles bisher Hochgeladene nie.
    """
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        if not _evidence_doc(firma_name, doc_id):
            return {'error': _md.nicht_gefunden('dokument')}, 404
        return _erschliesse_text(doc_id), 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@firmen_bp.post('/<firma_name>/evidence/abschnitte')
@jwt_required()
def evidence_abschnitte_alle(firma_name: str):
    """Volltext und Abschnitte für **alle** Dokumente der Firma nachziehen.

    Für Bestandsinstallationen: Was vor #1861 hochgeladen wurde, hat weder
    Volltext noch Abschnitte, und ohne beides rechnet der Nachweis-Block jeder
    KI-Bewertung (#1485) mit leeren Händen. Kein KI-Lauf, kostet nichts.
    """
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        docs = list_documents(EVIDENCE_DB, firmen_id=firma_name)
        ergebnis = []
        for d in docs:
            auszug = _erschliesse_text(d.id)
            ergebnis.append({'id': d.id, 'filename': d.filename,
                             'abschnitte': auszug.get('abschnitte', 0),
                             'zeichen': auszug.get('zeichen', 0)})
        ohne = [e['filename'] for e in ergebnis if not e['abschnitte']]
        return {'dokumente': len(ergebnis), 'items': ergebnis,
                # Benannt, nicht verschwiegen: Ein Scan ohne Texterkennung
                # liefert keinen Text, und das ist kein Fehler der Anwendung.
                'ohne_text': ohne}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@firmen_bp.get('/<firma_name>/evidence/<doc_id>/erschliessen/prompt')
@jwt_required()
def evidence_erschliessen_prompt(firma_name: str, doc_id: str):
    """Der Prompt zum Kopieren (#1861) — der Copy/Paste-Weg bleibt erhalten."""
    from evidence.erschliessung import (ErschliessungFehler, MODULE,
                                        prompt_fuer_kopieren)
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        doc = _evidence_doc(firma_name, doc_id)
        if not doc:
            return {'error': _md.nicht_gefunden('dokument')}, 404
        modul = (request.args.get('modul') or '').strip().lower()
        if modul not in MODULE:
            return {'error': f'Unbekannter Katalog: {modul}',
                    'module': list(MODULE)}, 400
        try:
            prompt = prompt_fuer_kopieren(
                doc_id=doc_id, dokument_name=doc.filename, modul=modul,
                chunks=_chunks_als_dicts(doc_id))
        except ErschliessungFehler as e:
            return {'error': str(e)}, 409
        return {'prompt': prompt, 'modul': modul}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@firmen_bp.post('/<firma_name>/evidence/<doc_id>/erschliessen')
@jwt_required()
def evidence_erschliessen(firma_name: str, doc_id: str):
    """Erschließungslauf über die KI (#1861) — **auf Knopfdruck**.

    Body: ``{modul, confirmed}``. Ohne ``confirmed`` → 428 (#1519): Hier gehen
    Kundenunterlagen an den Provider, das ist der Fall, für den die
    Egress-Bestätigung gebaut wurde.
    """
    from evidence.db import ersetze_vorschlaege
    from evidence.erschliessung import ErschliessungFehler, MODULE, erschliesse
    from shared.ki_engine import EgressNichtBestaetigt
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        doc = _evidence_doc(firma_name, doc_id)
        if not doc:
            return {'error': _md.nicht_gefunden('dokument')}, 404
        daten = request.json or {}
        modul = str(daten.get('modul') or '').strip().lower()
        if modul not in MODULE:
            return {'error': f'Unbekannter Katalog: {modul}',
                    'module': list(MODULE)}, 400
        try:
            erg = erschliesse(doc_id=doc_id, dokument_name=doc.filename,
                              modul=modul, chunks=_chunks_als_dicts(doc_id),
                              firmen_id=firma_name, projekt=firma_name)
        except EgressNichtBestaetigt as e:
            return {'error': str(e), 'code': 'egress-bestaetigung'}, 428
        except ErschliessungFehler as e:
            return {'error': str(e)}, 409
        n = ersetze_vorschlaege(EVIDENCE_DB, doc_id, modul, erg['vorschlaege'],
                                firmen_id=firma_name, provider=erg.get('provider', ''),
                                erzeugt_von=str(get_jwt_identity() or ''))
        return {'ok': True, 'vorschlaege': n, 'verworfen': erg['verworfen'],
                'provider': erg.get('provider', ''), 'laeufe': erg.get('laeufe', 0)}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@firmen_bp.post('/<firma_name>/evidence/<doc_id>/erschliessen/import')
@jwt_required()
def evidence_erschliessen_import(firma_name: str, doc_id: str):
    """Eine von Hand eingefügte KI-Antwort übernehmen (#1861, Copy/Paste-Weg).

    Geprüft wird **genauso** wie beim Direktlauf: erfundene Anforderungs-IDs
    und erfundene Fundstellen werden verworfen. Ein zweiter, laxerer
    Prüfpfad wäre die Lücke, durch die ungeprüfte Belege in die Akte kommen.
    """
    from evidence.db import ersetze_vorschlaege
    from evidence.erschliessung import (ErschliessungFehler, MODULE, katalog,
                                        parse_antwort)
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        doc = _evidence_doc(firma_name, doc_id)
        if not doc:
            return {'error': _md.nicht_gefunden('dokument')}, 404
        daten = request.json or {}
        modul = str(daten.get('modul') or '').strip().lower()
        if modul not in MODULE:
            return {'error': f'Unbekannter Katalog: {modul}'}, 400
        roh = daten.get('response') or daten.get('raw') or ''
        if not str(roh).strip():
            return {'error': _md.m('keineAntwortUbergeben')}, 400

        eintraege = katalog(modul)
        if not eintraege:
            return {'error': f'Für „{modul}“ liegt kein Katalog vor'}, 409
        chunks = _chunks_als_dicts(doc_id)
        try:
            vorschlaege, verworfen = parse_antwort(
                roh, erlaubte_ids={e.id for e in eintraege},
                erlaubte_zitate={(doc_id, int(c['chunk_idx'])) for c in chunks})
        except ErschliessungFehler as e:
            return {'error': str(e)}, 400
        n = ersetze_vorschlaege(EVIDENCE_DB, doc_id, modul, vorschlaege,
                                firmen_id=firma_name, provider='copy-paste',
                                erzeugt_von=str(get_jwt_identity() or ''))
        return {'ok': True, 'vorschlaege': n, 'verworfen': verworfen}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@firmen_bp.get('/<firma_name>/evidence/vorschlaege')
@jwt_required()
def evidence_vorschlaege(firma_name: str):
    """Offene Zuordnungs-Vorschläge der Firma (#1861)."""
    from evidence.db import list_vorschlaege
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        doc_id = request.args.get('doc_id') or None
        return {'items': list_vorschlaege(EVIDENCE_DB, doc_id=doc_id,
                                          firmen_id=firma_name)}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


def _antwort_aus_freigabe(firma_name: str, v: dict, daten: dict,
                          nutzer: str) -> dict:
    """Die freigegebene Zuordnung schließt die Anforderung ab (#1991).

    Fallabschließend, aber nicht geraten: ``antwort`` kommt aus der Maske, und
    ohne sie bleibt alles wie vor #1991 — der Beleg wirkt dann nur im Prompt
    (#1985/#1989).

    Gilt für **alle** Module des Erschließungs-Katalogs: die vier Score-Module
    setzen eine Bewertung 0–5, WiBA eine Antwort ja/nein/nicht relevant. Die
    Zuordnung und das Schreiben liegen in ``shared/nachweis_abschluss`` — ein
    zweiter Schreibweg wäre eine zweite Wahrheit über denselben
    Erfüllungsstand (#1726/#1727).
    """
    antwort = str(daten.get('antwort') or '').strip()
    if not antwort:
        return {'gesetzt': False, 'grund': 'keine Antwort angefordert'}
    modul = str(v.get('modul') or '')
    try:
        from datetime import datetime as _dt

        from shared.nachweis_abschluss import (MODULE, AbschlussFehler,
                                               abschliessen,
                                               projekte_der_firma)
    except Exception as e:  # noqa: BLE001
        return {'gesetzt': False, 'grund': f'Abschluss nicht verfügbar: {e}'}
    if modul not in MODULE:
        return {'gesetzt': False,
                'grund': f'Für Modul {modul!r} ist kein Abschluss vorgesehen'}

    projekte = projekte_der_firma(modul, firma_name)
    gewaehlt = str(daten.get('projekt') or '').strip()
    if gewaehlt and gewaehlt not in projekte:
        return {'gesetzt': False, 'projekte': projekte,
                'grund': f'{gewaehlt!r} ist kein {modul}-Projekt dieser Firma'}
    if not gewaehlt:
        if not projekte:
            return {'gesetzt': False,
                    'grund': f'Für diese Firma gibt es kein {modul}-Projekt'}
        if len(projekte) > 1:
            # Nicht raten: Zwei Projekte einer Firma sind zwei Akten, und eine
            # Bewertung in der falschen ist ein stiller Fehler — sie sieht aus
            # wie eine Aussage.
            return {'gesetzt': False, 'projekte': projekte,
                    'grund': f'Mehrere {modul}-Projekte — bitte wählen'}
        gewaehlt = projekte[0]

    # Dateinamen statt doc_id: Eine Fundstelle, die nur eine Kennung nennt, ist
    # in einer Akte keine Fundstelle.
    doc_ids = [str(c.get('doc_id') or '') for c in (v.get('citations') or [])]
    doc_ids = [d for d in doc_ids if d]
    namen = {d.id: d.filename
             for d in list_documents(EVIDENCE_DB, firmen_id=firma_name)}
    dokumente = sorted({namen.get(d, d) for d in doc_ids})
    try:
        bericht = abschliessen(
            modul, projekt=gewaehlt, objekt_id=v['requirement_id'],
            antwort=antwort, claim=str(v.get('claim') or ''),
            dokumente=dokumente, doc_ids=doc_ids,
            rationale=str(v.get('rationale') or ''), person=nutzer,
            datum=_dt.now().strftime('%d.%m.%Y'))
    except AbschlussFehler as e:
        return {'gesetzt': False, 'grund': str(e)}

    try:
        from shared.audit import audit_event
        audit_event(f'{modul}.bewertung.aus_nachweis', module=modul, details={
            'user_id': nutzer, 'projekt': gewaehlt,
            'objekt_id': v['requirement_id'], 'antwort': antwort,
            'vorher': bericht['vorher'], 'firma': firma_name,
        })
    except Exception:  # noqa: BLE001
        pass
    if modul == 'wiba':
        try:
            # #1575: Die WiBA-Antwort speist den TOM-Status. Ohne das bleibt
            # die DSGVO-Seite auf dem alten Stand, und niemand sieht, warum.
            from dsgvo.tom_wiba import sync_for_wiba_projekt
            sync_for_wiba_projekt(gewaehlt)
        except Exception:  # noqa: BLE001
            pass
    return {'gesetzt': True, **bericht}


@firmen_bp.post('/<firma_name>/evidence/vorschlaege/<vorschlag_id>/freigeben')
@jwt_required()
def evidence_vorschlag_freigeben(firma_name: str, vorschlag_id: str):
    """Ein Mensch gibt einen Vorschlag frei (#1861).

    **Erst hier** wird aus einer Vermutung ein Beleg: Der Eintrag wandert nach
    `evidence_mappings_approved` und wirkt von dort über den bestehenden Weg
    (#1483) in jede künftige KI-Bewertung. Wer freigegeben hat, steht im
    Datensatz und im Revisionspfad — die Frage, die ein Prüfer stellt.
    """
    from evidence.db import (get_vorschlag, loesche_vorschlag,
                             save_approved_mapping)
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        v = get_vorschlag(EVIDENCE_DB, vorschlag_id)
        if not v or str(v.get('firmen_id') or '') != firma_name:
            return {'error': _md.nicht_gefunden('vorschlag')}, 404
        daten = request.json or {}
        nutzer = str(get_jwt_identity() or '')
        # #1988: `neu` sagt, ob daraus eine Zeile wurde. Der Schlüssel ist
        # (requirement_id, claim); ein gleichlautender Beleg **ersetzt** die
        # frühere Freigabe samt Urheber und Zeitpunkt. Auf Produktiv standen
        # deshalb 103 Freigaben im Revisionspfad und 91 Zeilen in der Tabelle
        # — und niemand hat es erfahren, weil jede Antwort 200 war.
        neu = save_approved_mapping(
            EVIDENCE_DB, requirement_id=v['requirement_id'], claim=v['claim'],
            citations=v['citations'], confidence=v['confidence'],
            rationale=v['rationale'], approved_by=nutzer, firmen_id=firma_name)
        loesche_vorschlag(EVIDENCE_DB, vorschlag_id)
        try:
            from shared.audit import audit_event
            audit_event('evidence.mapping.approved', module='firmen', details={
                'user_id': nutzer, 'firma': firma_name,
                'requirement_id': v['requirement_id'], 'doc_id': v['doc_id'],
                'confidence': v['confidence'], 'provider': v.get('provider', ''),
                'neu': neu,
            })
        except Exception:  # noqa: BLE001
            pass
        # #1991: Die Freigabe darf die Prüffrage **abschließend** beantworten.
        # Das bricht #1526 nicht — dort darf der *Abgleich* nicht bewerten,
        # weil keine Maschine ein Mensch ist. Hier liest der Bearbeiter die
        # belegte Aussage, prüft sie gegen das Dokument und klickt; das **ist**
        # die fachliche Prüfung (die Linie aus #1773 und #1868).
        antwort = _antwort_aus_freigabe(firma_name, v, daten, nutzer)
        return {'ok': True, 'requirement_id': v['requirement_id'],
                'neu': neu, 'antwort': antwort}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@firmen_bp.delete('/<firma_name>/evidence/vorschlaege/<vorschlag_id>')
@jwt_required()
def evidence_vorschlag_verwerfen(firma_name: str, vorschlag_id: str):
    """Vorschlag verwerfen (#1861) — eine Entscheidung wie die Freigabe."""
    from evidence.db import get_vorschlag, loesche_vorschlag
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        v = get_vorschlag(EVIDENCE_DB, vorschlag_id)
        if not v or str(v.get('firmen_id') or '') != firma_name:
            return {'error': _md.nicht_gefunden('vorschlag')}, 404
        loesche_vorschlag(EVIDENCE_DB, vorschlag_id)
        return {'ok': True}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@firmen_bp.get('/<firma_name>/evidence/abschluss-optionen')
@jwt_required()
def evidence_abschluss_optionen(firma_name: str):
    """Was eine Freigabe je Modul abschließen kann (#1991).

    Die Liste stellt der **Server**: Welche Antworten ein Modul kennt (0–5 oder
    ja/nein/nicht relevant), welche Projekte der Firma dafür in Frage kommen
    und was vorgeschlagen wird. Im Frontend nachgebaut wäre das die zweite
    Wahrheit (#1703/S9) — und sie liefe bei der nächsten Skala auseinander.
    """
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        from shared.nachweis_abschluss import (MODULE, antworten,
                                               projekte_der_firma)
        from cra.requirements import BEWERTUNG_SKALA
        aus = {}
        for schluessel, eintrag in MODULE.items():
            werte = []
            for a in antworten(schluessel):
                if not a:
                    label = 'nur Beleg, nicht bewerten'
                elif eintrag.art == 'score':
                    label = f"{a} — {BEWERTUNG_SKALA.get(int(a), {}).get('label', a)}"
                else:
                    label = {'ja': 'Frage mit „ja" beantworten',
                             'nein': 'Frage mit „nein" beantworten',
                             'nicht_relevant': 'Frage als „nicht relevant"'}.get(a, a)
                werte.append({'wert': a, 'label': label})
            aus[schluessel] = {
                'art': eintrag.art, 'vorgabe': eintrag.vorgabe,
                'objekt': eintrag.objekt, 'antworten': werte,
                'projekte': projekte_der_firma(schluessel, firma_name),
            }
        return {'module': aus}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@firmen_bp.get('/<firma_name>/evidence/freigegeben')
@jwt_required()
def evidence_freigegeben(firma_name: str):
    """Die freigegebenen Zuordnungen der Firma (#1988).

    Es gab sie nirgends zu sehen. Eine Freigabe verschwand aus dem
    Erschließungs-Dialog und erschien in der ganzen Anwendung nicht wieder —
    `list_approved_mappings` fragt immer **eine** Anforderung ab, weil der
    Nachweis-Block (#1483) das so braucht. Wer 36 Belege freigibt, konnte seine
    Arbeit nicht nachsehen und hielt sie für verloren.
    """
    from evidence.db import freigegebene_zuordnungen, list_documents
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        zeilen = freigegebene_zuordnungen(EVIDENCE_DB, firmen_id=firma_name)
        # Der Beleg nennt nur `doc_id`; lesbar wird er mit dem Dateinamen.
        namen = {d.id: d.filename
                 for d in list_documents(EVIDENCE_DB, firmen_id=firma_name)}
        for z in zeilen:
            z['dokumente'] = sorted({
                namen.get(str(c.get('doc_id') or ''), '')
                for c in z.get('citations') or []} - {''})
        return {'items': zeilen, 'anzahl': len(zeilen)}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@firmen_bp.post('/<firma_name>/evidence/freigegeben/zurueckziehen')
@jwt_required()
def evidence_freigabe_zurueckziehen(firma_name: str):
    """Eine Freigabe zurückziehen (#1988).

    `delete_approved_mapping` lag seit #1483 ohne **jeden** Aufrufer im Baum:
    Eine versehentliche Freigabe war nicht rücknehmbar. Es ist ein hartes
    Löschen und kein Soft-Delete — die Aussage „diese Freigabe wurde
    zurückgezogen" trägt der Revisionspfad, und die Tabelle hat keinen
    Schlüssel, an dem ein markierter Eintrag hängen könnte (ihr
    Primärschlüssel ist Anforderung + Aussage, und ein zurückgezogener Eintrag
    würde die erneute Freigabe desselben Belegs blockieren).
    """
    from evidence.db import delete_approved_mapping
    try:
        if not load_firma(DB_PATH, firma_name):
            return {'error': _md.nicht_gefunden('firma')}, 404
        daten = request.json or {}
        rid = str(daten.get('requirement_id') or '').strip()
        claim = str(daten.get('claim') or '').strip()
        if not rid or not claim:
            return {'error': 'requirement_id und claim erforderlich'}, 400
        nutzer = str(get_jwt_identity() or '')
        delete_approved_mapping(EVIDENCE_DB, rid, claim)
        try:
            from shared.audit import audit_event
            audit_event('evidence.mapping.withdrawn', module='firmen', details={
                'user_id': nutzer, 'firma': firma_name,
                'requirement_id': rid, 'claim': claim[:200],
            })
        except Exception:  # noqa: BLE001
            pass
        return {'ok': True}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500


@firmen_bp.delete('/<firma_name>/evidence/<doc_id>')
@jwt_required()
def delete_evidence(firma_name: str, doc_id: str):
    """Evidence-Dokument löschen."""
    try:
        delete_document(EVIDENCE_DB, doc_id, delete_file=True)
        return {'deleted': True}, 200
    except Exception as e:
        current_app.logger.exception('%s %s — %s: %s', request.method, request.path, type(e).__name__, e)
        return {'error': 'Interner Serverfehler'}, 500  # Detail nur im Server-Log (#737)
