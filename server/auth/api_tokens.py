"""API-Tokens mit Geltungsbereich, Ablauf und Zugriffsprotokoll (#2324–#2327).

Ein Assistent soll mitarbeiten wie ein Benutzer — aber mit einem Schlüssel, der
nur das öffnet, was jemand ausdrücklich ausgewählt hat.

ZWEI STUFEN
Das langlebige Token (``aics_…``) öffnet keine Fachroute. Es wird gegen ein
JWT von wenigen Minuten getauscht (:func:`tausche`), das den eingeschränkten
Bereich trägt. So greifen die vorhandenen Prüfungen (Modul-Guard,
``require_permission``, Firmen-ACL, Listen-Scoping) unverändert weiter.

OHNE ROLLEN
``require_permission`` rechnet aus ``roles`` + ``extra_permissions`` und liest
den Claim ``permissions`` nicht. Ein Token-JWT trägt deshalb **keine** Rollen —
sonst gälte das volle Konto. Umgekehrt fällt ``authz`` bei leeren
``permissions`` auf die Rollen zurück; eine leere Schnittmenge ergibt darum
gar kein JWT.

NIE MEHR ALS DAS KONTO
Bei jedem Tausch wird mit den **aktuellen** Rechten des Kontos geschnitten.

GESPEICHERT WIRD NUR DER HASH
SHA-256 genügt: Das Geheimnis hat 256 Bit Zufall, ein Wörterbuchangriff
scheidet aus. Ein langsamer Hash schützt nur schwache Kennwörter.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import secrets
import time
from pathlib import Path
from typing import Any

from shared import db as _sdb

log = logging.getLogger(__name__)

DB_PATH = Path('data/db/api_tokens.sqlite')
PRAEFIX = 'aics_'
MAX_TAGE = 90
JWT_MINUTEN = 10
PROTOKOLL_TAGE = 180
AKTIONEN = ('read', 'export')
KI_ZIELE = ('keine', 'lokal', 'cloud')
#: So viele Ablehnungen in zehn Minuten sind auffällig (Revisionseintrag).
AUFFAELLIG_AB = 20

#: Module, für die es Tokens gibt. ``signatur`` fehlt bewusst: Unterschriften
#: gehören Personen.
MODULE = ('firmen', 'risikobewertung', 'cra', 'nis2', 'aiact', 'dsgvo', 'wiba',
          'compliance_audit', 'gutachten')


class TokenFehler(ValueError):
    """Eingabe beim Anlegen unzulässig (→ 400)."""


class TokenAbgelehnt(Exception):
    """Token darf nicht benutzt werden. ``grund`` gehört ins Protokoll, nicht
    in die Antwort — sonst ließe sich abfragen, welche Tokens es gab."""

    def __init__(self, grund: str, token: dict[str, Any] | None = None):
        super().__init__(grund)
        self.grund = grund
        self.token = token


def ensure_db(db_path: Path = DB_PATH) -> None:
    con = _sdb.connect(db_path)
    try:
        con.executescript("""
            CREATE TABLE IF NOT EXISTS api_tokens (
                id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                name            TEXT NOT NULL,
                hash            TEXT NOT NULL UNIQUE,
                anfang          TEXT NOT NULL,
                user_id         TEXT NOT NULL,
                firmen_json     TEXT NOT NULL DEFAULT '[]',
                alle_firmen     INTEGER NOT NULL DEFAULT 0,
                module_json     TEXT NOT NULL DEFAULT '[]',
                projekte_json   TEXT NOT NULL DEFAULT '[]',
                aktionen_json   TEXT NOT NULL DEFAULT '["read"]',
                netze_json      TEXT NOT NULL DEFAULT '[]',
                ki_ziel         TEXT NOT NULL DEFAULT 'keine',
                erstellt_von    TEXT NOT NULL DEFAULT '',
                erstellt_am     BIGINT NOT NULL,
                laeuft_ab       BIGINT NOT NULL,
                widerrufen_am   BIGINT,
                widerrufen_von  TEXT NOT NULL DEFAULT '',
                widerruf_grund  TEXT NOT NULL DEFAULT '',
                zuletzt_am      BIGINT,
                zuletzt_ip      TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS api_token_zugriffe (
                id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                token_id    BIGINT,
                user_id     TEXT NOT NULL DEFAULT '',
                ts          BIGINT NOT NULL,
                ip          TEXT NOT NULL DEFAULT '',
                methode     TEXT NOT NULL DEFAULT '',
                pfad        TEXT NOT NULL DEFAULT '',
                modul       TEXT NOT NULL DEFAULT '',
                firmen_id   BIGINT,
                projekt     TEXT NOT NULL DEFAULT '',
                status      INTEGER NOT NULL,
                grund       TEXT NOT NULL DEFAULT '',
                datensaetze INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_api_token_zugriffe
                ON api_token_zugriffe(token_id, ts);
            CREATE INDEX IF NOT EXISTS idx_api_token_zugriffe_ts
                ON api_token_zugriffe(ts);
        """)
        con.commit()
    finally:
        con.close()


def _con(db_path: Path = DB_PATH) -> Any:
    ensure_db(db_path)
    return _sdb.connect(db_path)


def _hash(klartext: str) -> str:
    return hashlib.sha256(klartext.encode('utf-8')).hexdigest()


def _aus_zeile(z: Any) -> dict[str, Any]:
    """Ohne Hash — er verlässt dieses Modul nicht."""
    t = {k: z[k] for k in ('id', 'name', 'anfang', 'user_id', 'ki_ziel', 'erstellt_von',
                           'erstellt_am', 'laeuft_ab', 'widerrufen_am', 'widerrufen_von',
                           'widerruf_grund', 'zuletzt_am', 'zuletzt_ip')}
    t['alle_firmen'] = bool(z['alle_firmen'])
    for feld in ('firmen', 'module', 'projekte', 'aktionen', 'netze'):
        t[feld] = json.loads(z[f'{feld}_json'])
    t['status'] = ('widerrufen' if t['widerrufen_am']
                   else 'abgelaufen' if t['laeuft_ab'] <= time.time() else 'aktiv')
    return t


# ── Anlegen, lesen, widerrufen ───────────────────────────────────────────────

def _liste(wert: Any, feld: str) -> list[Any]:
    if wert is None:
        return []
    if not isinstance(wert, list) or len(wert) > 500:
        raise TokenFehler(f'„{feld}“ muss eine Liste sein (höchstens 500 Einträge)')
    return wert


def pruefe_eingabe(d: dict[str, Any]) -> dict[str, Any]:
    """Bereich prüfen und normalisieren. Unbekanntes wird abgelehnt, nicht
    weggelassen: Ein stillschweigend anderer Bereich wäre eine falsche Zusage."""
    name = str(d.get('name') or '').strip()
    if not 3 <= len(name) <= 100:
        raise TokenFehler('Name mit 3 bis 100 Zeichen angeben')
    module = sorted({str(m) for m in _liste(d.get('module'), 'module')})
    if not module or any(m not in MODULE for m in module):
        raise TokenFehler('Mindestens ein bekanntes Modul auswählen')
    aktionen = sorted({str(a) for a in _liste(d.get('aktionen') or ['read'], 'aktionen')})
    if 'read' not in aktionen or any(a not in AKTIONEN for a in aktionen):
        raise TokenFehler('Aktionen: „read“, zusätzlich möglich „export“')

    alle = d.get('alle_firmen') is True
    firmen_roh = _liste(d.get('firmen'), 'firmen')
    if any(isinstance(f, bool) or not isinstance(f, int) for f in firmen_roh):
        raise TokenFehler('Firmen als IDs angeben')
    firmen = sorted(set(firmen_roh))
    if alle == bool(firmen):
        raise TokenFehler('Entweder Firmen auswählen oder ausdrücklich „alle Firmen“')

    if 'gutachten' in module and not alle:
        raise TokenFehler('Gutachten sind keiner Firma zugeordnet — nur mit „alle Firmen“ möglich')

    projekte = []
    for p in _liste(d.get('projekte'), 'projekte'):
        modul, _, projekt = str(p).partition(':')
        if modul not in module or modul == 'firmen' or not projekt:
            raise TokenFehler('Projekte als „modul:Name“ aus den gewählten Modulen angeben')
        projekte.append(f'{modul}:{projekt}')

    netze = []
    for n in _liste(d.get('netze'), 'netze'):
        try:
            netze.append(str(ipaddress.ip_network(str(n).strip(), strict=False)))
        except ValueError:
            raise TokenFehler(f'Kein gültiges IP-Netz: {str(n)[:60]}') from None

    tage = d.get('tage')
    if isinstance(tage, bool) or not isinstance(tage, int) or not 1 <= tage <= MAX_TAGE:
        raise TokenFehler(f'Laufzeit zwischen 1 und {MAX_TAGE} Tagen angeben')
    ziel = str(d.get('ki_ziel') or 'keine')
    if ziel not in KI_ZIELE:
        raise TokenFehler('Unbekanntes KI-Ziel')
    return {'name': name, 'module': module, 'aktionen': aktionen, 'alle_firmen': alle,
            'firmen': firmen, 'projekte': sorted(set(projekte)), 'netze': netze,
            'tage': tage, 'ki_ziel': ziel}


def anlegen(daten: dict[str, Any], *, user_id: str, erstellt_von: str,
            db_path: Path = DB_PATH) -> tuple[dict[str, Any], str]:
    """Token anlegen. Liefert ``(token, klartext)`` — der Klartext existiert
    danach nirgends mehr."""
    d = pruefe_eingabe(daten)
    klartext = PRAEFIX + secrets.token_urlsafe(32)
    jetzt = int(time.time())
    con = _con(db_path)
    try:
        z = con.execute(
            """INSERT INTO api_tokens (name, hash, anfang, user_id, firmen_json, alle_firmen,
                   module_json, projekte_json, aktionen_json, netze_json, ki_ziel,
                   erstellt_von, erstellt_am, laeuft_ab)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING *""",
            (d['name'], _hash(klartext), klartext[:len(PRAEFIX) + 6], user_id,
             json.dumps(d['firmen']), int(d['alle_firmen']), json.dumps(d['module']),
             json.dumps(d['projekte'], ensure_ascii=False), json.dumps(d['aktionen']),
             json.dumps(d['netze']), d['ki_ziel'], erstellt_von, jetzt,
             jetzt + d['tage'] * 86400)).fetchone()
        con.commit()
        return _aus_zeile(z), klartext
    finally:
        con.close()


def liste(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    con = _con(db_path)
    try:
        return [_aus_zeile(z) for z in
                con.execute('SELECT * FROM api_tokens ORDER BY id DESC').fetchall()]
    finally:
        con.close()


def lade(token_id: int, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    con = _con(db_path)
    try:
        z = con.execute('SELECT * FROM api_tokens WHERE id=?', (int(token_id),)).fetchone()
        return _aus_zeile(z) if z else None
    finally:
        con.close()


def widerrufe(token_id: int | None, *, von: str, grund: str = '',
              db_path: Path = DB_PATH) -> int:
    """Ein Token oder (``None``) alle noch nicht widerrufenen sperren."""
    con = _con(db_path)
    try:
        wo, werte = ('', ()) if token_id is None else (' AND id=?', (int(token_id),))
        cur = con.execute(
            'UPDATE api_tokens SET widerrufen_am=?, widerrufen_von=?, widerruf_grund=? '
            'WHERE widerrufen_am IS NULL' + wo,  # nosec B608 — fester Text
            (int(time.time()), von, grund[:300], *werte))
        con.commit()
        return int(cur.rowcount or 0)
    finally:
        con.close()


# ── Benutzen ─────────────────────────────────────────────────────────────────

def _ip_erlaubt(token: dict[str, Any], ip: str) -> bool:
    if not token['netze']:
        return True
    try:
        adresse = ipaddress.ip_address(ip)
    except ValueError:
        return False
    adresse = getattr(adresse, 'ipv4_mapped', None) or adresse
    return any(adresse in ipaddress.ip_network(n) for n in token['netze'])


def pruefe_nutzbar(token: dict[str, Any] | None, ip: str) -> dict[str, Any]:
    if not token:
        raise TokenAbgelehnt('unbekannt')
    if token['status'] != 'aktiv':
        raise TokenAbgelehnt(token['status'], token)
    if not _ip_erlaubt(token, ip):
        raise TokenAbgelehnt('ip-nicht-erlaubt', token)
    return token


def claims_fuer(token: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    """Geltungsbereich ∩ aktuelle Kontorechte als JWT-Claims."""
    from server.auth.groups_db import effektiv
    from server.models.permission import allowed_modules_for, resolve_permissions

    user = effektiv(user)
    extra = user.get('extra_permissions') or []
    konto = set(resolve_permissions(user.get('roles') or [], extra))
    konto_module = set(allowed_modules_for(user.get('roles') or [], extra,
                                           user.get('allowed_modules')))
    module = [m for m in token['module'] if m in konto_module]
    rechte = sorted({f'{m}:{a}' for m in module for a in token['aktionen']} & konto)
    module = [m for m in module if f'{m}:read' in rechte]

    # None = alle Firmen; Administratoren sind nie eingeschränkt (#1185).
    ist_admin = 'admin' in (user.get('roles') or [])
    konto_firmen = None if ist_admin else user.get('allowed_firmen')
    if token['alle_firmen']:
        firmen = konto_firmen
    elif konto_firmen is None:
        firmen = token['firmen']
    else:
        firmen = [f for f in token['firmen'] if f in {int(x) for x in konto_firmen}]
    if not module or firmen == []:
        raise TokenAbgelehnt('konto-ohne-rechte', token)
    return {
        'email': user.get('email', ''),
        'display_name': user.get('display_name', ''),
        'roles': [],                      # siehe Dateikopf: niemals befüllen
        'permissions': rechte,
        'extra_permissions': rechte,
        'allowed_modules': module,
        'allowed_firmen': firmen,
        'tv': int(user.get('token_version', 0) or 0),
        'atk': token['id'],
        'atk_projekte': token['projekte'],
    }


def tausche(klartext: str, ip: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    """Token prüfen und die Claims für das kurzlebige JWT liefern."""
    from server.auth.users_db import get_user_by_id

    token = None
    if klartext.startswith(PRAEFIX) and len(klartext) < 200:
        con = _con(db_path)
        try:
            z = con.execute('SELECT * FROM api_tokens WHERE hash=?',
                            (_hash(klartext),)).fetchone()
            token = _aus_zeile(z) if z else None
        finally:
            con.close()
    pruefe_nutzbar(token, ip)
    assert token is not None
    user = get_user_by_id(token['user_id'])
    if not user or not user.get('active'):
        raise TokenAbgelehnt('konto-inaktiv', token)
    claims = claims_fuer(token, user)
    rest = int(token['laeuft_ab'] - time.time())
    return {'token': token, 'claims': claims, 'sekunden': max(1, min(JWT_MINUTEN * 60, rest))}


# ── Protokoll ────────────────────────────────────────────────────────────────

def protokolliere(*, token_id: int | None, user_id: str = '', ip: str, methode: str,
                  pfad: str, status: int, modul: str = '', firmen_id: int | None = None,
                  projekt: str = '', grund: str = '', datensaetze: int | None = None,
                  db_path: Path = DB_PATH) -> dict[str, bool]:
    """Einen Zugriff festhalten. Wirft bei Fehlern — der Aufrufer entscheidet.

    Rückgabe: ``neue_ip`` / ``auffaellig`` für den Revisionspfad.
    """
    jetzt = int(time.time())
    con = _con(db_path)
    try:
        neue_ip = auffaellig = False
        if token_id is not None and status < 400:
            vorher = con.execute(
                'SELECT COUNT(*) AS n, COUNT(*) FILTER (WHERE ip=?) AS gleich '
                'FROM api_token_zugriffe WHERE token_id=? AND status<400',
                (ip, token_id)).fetchone() if pfad == '/api/auth/token' else None
            neue_ip = bool(vorher and vorher['n'] and not vorher['gleich'])
            con.execute('UPDATE api_tokens SET zuletzt_am=?, zuletzt_ip=? WHERE id=?',
                        (jetzt, ip, token_id))
        con.execute(
            """INSERT INTO api_token_zugriffe (token_id, user_id, ts, ip, methode, pfad, modul,
                   firmen_id, projekt, status, grund, datensaetze)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (token_id, user_id, jetzt, ip[:64], methode[:10], pfad[:500], modul, firmen_id,
             projekt[:300], status, grund[:80], datensaetze))
        if token_id is not None and status in (401, 403):
            n = con.execute('SELECT COUNT(*) AS n FROM api_token_zugriffe WHERE token_id=? '
                            'AND ts>? AND status IN (401,403)',
                            (token_id, jetzt - 600)).fetchone()['n']
            auffaellig = n == AUFFAELLIG_AB
        if pfad == '/api/auth/token':
            con.execute('DELETE FROM api_token_zugriffe WHERE ts<?',
                        (jetzt - PROTOKOLL_TAGE * 86400,))
        con.commit()
        return {'neue_ip': neue_ip, 'auffaellig': auffaellig}
    finally:
        con.close()


def zugriffe(token_id: int, *, limit: int = 200, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    con = _con(db_path)
    try:
        return [dict(z) for z in con.execute(
            'SELECT * FROM api_token_zugriffe WHERE token_id=? ORDER BY id DESC LIMIT ?',
            (int(token_id), max(1, min(int(limit), 1000)))).fetchall()]
    finally:
        con.close()
