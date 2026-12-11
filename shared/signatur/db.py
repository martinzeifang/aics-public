"""Datenmodell & Revisionspfad der Dokumenten-Unterschrift (S1, #2188).

Schema ``signatur`` mit drei Tabellen:

* ``signatur_dokumente`` — das zu signierende/signierte Artefakt.
* ``signatur_unterzeichner`` — je Person ein Satz (Reihenfolge, Status).
* ``signatur_ereignisse`` — **append-only** Revisionspfad je Schritt.

**Der Status wird ausschließlich über** :func:`setze_status` **geändert** — die
Zustandsmaschine aus :mod:`shared.signatur.modell` ist die einzige Tür, und
jeder Übergang schreibt ein ``signatur_ereignisse``-Ereignis sowie einen
``shared.audit``-Eintrag. So kann es keinen Statuswechsel ohne Spur geben.

**Teil-Update-Schutz** (Lehre ``artefakt`` #1771, ``meta_json`` #1540,
``notizen`` #1805): :func:`aktualisiere_dokument` schreibt nur Felder, die der
Aufrufer **nennt** — kein Speichern leert ein ungenanntes Feld.

**Zur Mandantenfähigkeit:** ``firmen_id`` wird bei der Anlage vom erzeugenden
Modul gesetzt (es kennt die Firma seines Projekts über
``shared/firmen_link.projekt_firmen_id``). ``signatur`` steht bewusst **nicht**
in ``MODULE_PROJECT_TABLES`` — ``projekt_name`` zeigt auf das Projekt des
Herkunftsmoduls, nicht auf ein eigenes; der Backfill würde sonst gegen die
falsche Tabelle auflösen.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from shared import db as _sdb
from shared.signatur import modell

DB_PATH = Path("data/db/signatur.sqlite")


def _connect(db_path: Path = DB_PATH) -> Any:
    return _sdb.connect(db_path)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_db(db_path: Path = DB_PATH) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = _connect(db_path)
    try:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS signatur_dokumente (
                id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                herkunft_modul  TEXT NOT NULL,
                herkunft_id     TEXT NOT NULL DEFAULT '',
                projekt_name    TEXT NOT NULL DEFAULT '',
                firmen_id       INTEGER,
                titel           TEXT NOT NULL DEFAULT '',
                original_sha256 TEXT NOT NULL,
                signiert_sha256 TEXT,                     -- NULL bis signiert
                stufe           TEXT NOT NULL,            -- SES/AES/QES
                anbieter        TEXT NOT NULL DEFAULT '',
                status          TEXT NOT NULL DEFAULT 'entwurf',
                storage_pfad    TEXT NOT NULL DEFAULT '',
                signiert_pfad   TEXT NOT NULL DEFAULT '',
                anbieter_referenz TEXT NOT NULL DEFAULT '',  -- Envelope-/Transaktions-ID (Webhook-Zuordnung)
                grund           TEXT NOT NULL DEFAULT '',  -- Verwerfen/Ablehnen (#1876)
                grund_von       TEXT NOT NULL DEFAULT '',
                grund_am        TEXT,
                erstellt_von    TEXT NOT NULL DEFAULT '',
                erstellt_am     TEXT DEFAULT (aics_now()),
                aktualisiert_am TEXT DEFAULT (aics_now()),
                archiviert_am   TEXT,                      -- #2246: Ablage (NULL = aktiv)
                archiviert_von  TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_signatur_dok_herkunft
                ON signatur_dokumente(herkunft_modul, projekt_name);
            CREATE INDEX IF NOT EXISTS idx_signatur_dok_firma
                ON signatur_dokumente(firmen_id);

            CREATE TABLE IF NOT EXISTS signatur_unterzeichner (
                id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                dokument_id   BIGINT NOT NULL,
                reihenfolge   INTEGER NOT NULL DEFAULT 0,
                name          TEXT NOT NULL DEFAULT '',
                kennung       TEXT NOT NULL DEFAULT '',   -- E-Mail / Anbieter-Kennung
                rolle         TEXT NOT NULL DEFAULT '',
                status        TEXT NOT NULL DEFAULT 'offen',  -- offen/signiert/abgelehnt
                signiert_am   TEXT,
                anbieter_referenz TEXT NOT NULL DEFAULT '',
                ablehnungsgrund   TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_signatur_uz_dok
                ON signatur_unterzeichner(dokument_id);

            CREATE TABLE IF NOT EXISTS signatur_ereignisse (
                id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                dokument_id   BIGINT NOT NULL,
                ts            TEXT NOT NULL,
                ereignis      TEXT NOT NULL,
                von_status    TEXT NOT NULL DEFAULT '',
                nach_status   TEXT NOT NULL DEFAULT '',
                akteur        TEXT NOT NULL DEFAULT '',
                anbieter_referenz TEXT NOT NULL DEFAULT '',
                detail        TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_signatur_ereignis_dok
                ON signatur_ereignisse(dokument_id, id);

            CREATE TABLE IF NOT EXISTS signatur_zertifikate (
                id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                name          TEXT NOT NULL,
                typ           TEXT NOT NULL DEFAULT 'haus_ca',  -- haus_ca/import
                subjekt       TEXT NOT NULL DEFAULT '',
                aussteller    TEXT NOT NULL DEFAULT '',
                gueltig_bis   TEXT NOT NULL DEFAULT '',
                cert_pem      TEXT NOT NULL DEFAULT '',
                p12_pfad      TEXT NOT NULL DEFAULT '',
                passwort_enc  TEXT NOT NULL DEFAULT '',  -- at-rest verschlüsselt (#1174/#2001)
                firmen_id     INTEGER,
                aktiv         INTEGER NOT NULL DEFAULT 1,
                erstellt_von  TEXT NOT NULL DEFAULT '',
                erstellt_am   TEXT DEFAULT (aics_now())
            );

            -- #2229: Wo im Dokument unterschrieben wird. Relativ zur
            -- angezeigten Seite (0..1, Ursprung oben links) — unabhängig von
            -- der Auflösung der Vorschau.
            CREATE TABLE IF NOT EXISTS signatur_felder (
                id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                dokument_id   BIGINT NOT NULL,
                typ           TEXT NOT NULL DEFAULT 'unterschrift',  -- unterschrift/name/datum
                seite         INTEGER NOT NULL DEFAULT 1,             -- 1-basiert
                x             DOUBLE PRECISION NOT NULL,
                y             DOUBLE PRECISION NOT NULL,
                breite        DOUBLE PRECISION NOT NULL,
                hoehe         DOUBLE PRECISION NOT NULL,
                erstellt_von  TEXT NOT NULL DEFAULT '',
                erstellt_am   TEXT DEFAULT (aics_now())
            );
            CREATE INDEX IF NOT EXISTS idx_signatur_felder_dok
                ON signatur_felder(dokument_id, id);

            -- #2228: „Meine Unterschrift" je Benutzer (wie DocuSign „Adopt").
            -- Ein Bild je Person; nur die Person selbst liest/ändert es.
            CREATE TABLE IF NOT EXISTS signatur_bilder (
                user_id         TEXT PRIMARY KEY,
                art             TEXT NOT NULL DEFAULT 'generiert',  -- generiert/gezeichnet/hochgeladen
                name            TEXT NOT NULL DEFAULT '',
                stil            TEXT NOT NULL DEFAULT '',
                png_b64         TEXT NOT NULL,
                aktualisiert_am TEXT DEFAULT (aics_now())
            );
            """
        )
        _migrate_columns(con)
        con.commit()
    finally:
        con.close()


#: Spalten, die **nach** dem ersten Anlegen einer Tabelle dazukamen (#2221).
#:
#: ``CREATE TABLE IF NOT EXISTS`` fügt einer bestehenden Tabelle keine Spalte
#: hinzu. ``signatur_dokumente`` entstand in S1 (8.9.0-beta.1) **ohne**
#: ``anbieter_referenz``; die Spalte kam erst mit S5/S12 (beta.2) ins Schema —
#: ohne diese Liste. Auf jeder Datenbank, die beta.1 gesehen hat (Dev, Test),
#: fehlte sie, und **jeder** externe Signaturstart brach mit 500 ab
#: (``UndefinedColumn``), ebenso die Webhook-Zuordnung. Regel aus CLAUDE.md
#: (#1771/#1884): eine neue Spalte gehört ins Inline-Schema **und** hierher.
_COLUMN_MIGRATIONS: dict[str, list[tuple[str, str]]] = {
    "signatur_dokumente": [
        ("anbieter_referenz", "TEXT NOT NULL DEFAULT ''"),
        # #2246 (8.9.0-beta.12): Archiv als Ablage — Bestands-DBs bekommen sie hier.
        ("archiviert_am", "TEXT"),
        ("archiviert_von", "TEXT NOT NULL DEFAULT ''"),
    ],
}


def _migrate_columns(con: Any) -> None:
    """Fehlende Spalten nachziehen — idempotent (``ADD COLUMN IF NOT EXISTS``).

    Wirft nicht, wenn die Spalte schon steht; deshalb ist hier kein Savepoint
    nötig (anders als beim Nachziehen einer Eindeutigkeitsregel, #1884).
    """
    for table, cols in _COLUMN_MIGRATIONS.items():
        for name, decl in cols:
            con.execute(  # nosec B608 — Tabellen-/Spaltennamen aus der Konstante oben, kein Nutzereingang
                f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {decl}")


def _row(r: Any) -> dict[str, Any]:
    d = dict(r)
    if "firmen_id" in d and d["firmen_id"] is not None:
        d["firmen_id"] = int(d["firmen_id"])
    return d


# ── Ereignisse (append-only Revisionspfad) ──────────────────────────────────

def _ereignis(con: Any, dokument_id: int, ereignis: str, *, von: str = "",
              nach: str = "", akteur: str = "", anbieter_referenz: str = "",
              detail: str = "") -> None:
    con.execute(
        "INSERT INTO signatur_ereignisse "
        "(dokument_id, ts, ereignis, von_status, nach_status, akteur, "
        " anbieter_referenz, detail) VALUES (?,?,?,?,?,?,?,?)",
        (dokument_id, _now(), ereignis, von, nach, akteur or "",
         anbieter_referenz or "", detail or ""),
    )


def _audit(action: str, dokument_id: int, **details: Any) -> None:
    try:
        from shared.audit import audit_event

        audit_event(action, module="signatur",
                    details={"dokument_id": dokument_id, **details})
    except Exception:  # noqa: BLE001 — Audit ist additiv, nie blockierend
        pass


def liste_ereignisse(db_path: Path, dokument_id: int) -> list[dict[str, Any]]:
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        rows = con.execute(
            "SELECT * FROM signatur_ereignisse WHERE dokument_id=? ORDER BY id",
            (dokument_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


# ── Dokument ────────────────────────────────────────────────────────────────

def erstelle_dokument(db_path: Path, *, herkunft_modul: str,
                      original_sha256: str, stufe: str,
                      projekt_name: str = "", firmen_id: Optional[int] = None,
                      titel: str = "", herkunft_id: str = "",
                      storage_pfad: str = "", anbieter: str = "",
                      erstellt_von: str = "") -> int:
    """Einen Signaturvorgang anlegen — Status ``entwurf``, mit Anlage-Ereignis.

    ``stufe`` muss eine gültige eIDAS-Stufe sein (``SES``/``AES``/``QES``) —
    eine erfundene Stufe wäre eine falsche rechtliche Einordnung (die Lehre aus
    den Fundstellen-Fällen #1763/#1953).
    """
    if not modell.ist_stufe(stufe):
        raise ValueError(f"Unbekannte Stufe: {stufe!r} (erlaubt: SES/AES/QES)")
    if not str(original_sha256 or "").strip():
        raise ValueError("original_sha256 ist Pflicht — das Original ist der Anker")
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        cur = con.execute(
            "INSERT INTO signatur_dokumente "
            "(herkunft_modul, herkunft_id, projekt_name, firmen_id, titel, "
            " original_sha256, stufe, anbieter, status, storage_pfad, "
            " erstellt_von, erstellt_am, aktualisiert_am) "
            "VALUES (?,?,?,?,?,?,?,?, 'entwurf', ?,?,?,?)",
            (herkunft_modul, herkunft_id, projekt_name, firmen_id, titel,
             original_sha256, stufe, anbieter, storage_pfad, erstellt_von,
             _now(), _now()),
        )
        dok_id = int(cur.lastrowid)
        _ereignis(con, dok_id, "erstellt", nach="entwurf", akteur=erstellt_von,
                  detail=f"stufe={stufe}")
        con.commit()
    finally:
        con.close()
    _audit("signatur.erstellt", dok_id, user_id=erstellt_von,
           herkunft_modul=herkunft_modul, stufe=stufe, projekt=projekt_name)
    return dok_id


def lade_dokument(db_path: Path, dokument_id: int) -> Optional[dict[str, Any]]:
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        r = con.execute(
            "SELECT * FROM signatur_dokumente WHERE id=?", (dokument_id,),
        ).fetchone()
        return _row(r) if r else None
    finally:
        con.close()


def liste_dokumente(db_path: Path, *, herkunft_modul: Optional[str] = None,
                    projekt_name: Optional[str] = None,
                    firmen_id: Optional[int] = None) -> list[dict[str, Any]]:
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        sql = "SELECT * FROM signatur_dokumente WHERE 1=1"
        params: list[Any] = []
        if herkunft_modul is not None:
            sql += " AND herkunft_modul=?"
            params.append(herkunft_modul)
        if projekt_name is not None:
            sql += " AND projekt_name=?"
            params.append(projekt_name)
        if firmen_id is not None:
            sql += " AND firmen_id=?"
            params.append(firmen_id)
        sql += " ORDER BY id DESC"
        return [_row(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


#: Felder, die :func:`aktualisiere_dokument` schreiben darf. **Nicht** dabei:
#: ``status`` (nur über :func:`setze_status`) und die ``grund_*``/``erstellt_*``
#: Felder (die setzt die Zustandsmaschine bzw. die Anlage).
AKTUALISIERBAR: tuple[str, ...] = (
    "titel", "anbieter", "storage_pfad", "signiert_pfad",
    "signiert_sha256", "firmen_id", "projekt_name", "herkunft_id",
    "anbieter_referenz",
)


def finde_nach_referenz(db_path: Path, anbieter: str,
                        referenz: str) -> Optional[dict[str, Any]]:
    """Vorgang über die Anbieter-Referenz finden (Webhook-Zuordnung, S12)."""
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        r = con.execute(
            "SELECT * FROM signatur_dokumente WHERE anbieter=? AND "
            "anbieter_referenz=? ORDER BY id DESC LIMIT 1",
            (anbieter, referenz)).fetchone()
        return _row(r) if r else None
    finally:
        con.close()


def aktualisiere_dokument(db_path: Path, dokument_id: int,
                          data: dict[str, Any]) -> dict[str, Any]:
    """Teil-Update: nur genannte Felder, nie ``status`` (Lehre #1805/#1771/#1540)."""
    ensure_db(db_path)
    felder = [f for f in AKTUALISIERBAR if f in data]
    if not felder:
        return lade_dokument(db_path, dokument_id) or {}
    con = _connect(db_path)
    try:
        sets = ", ".join(f"{f}=?" for f in felder) + ", aktualisiert_am=?"
        params = [data[f] for f in felder] + [_now(), dokument_id]
        con.execute(
            f"UPDATE signatur_dokumente SET {sets} WHERE id=?",  # nosec B608 — Feldnamen aus Positivliste AKTUALISIERBAR, kein Nutzereingang
            params,
        )
        con.commit()
    finally:
        con.close()
    return lade_dokument(db_path, dokument_id) or {}


def setze_status(db_path: Path, dokument_id: int, nach_status: str, *,
                 akteur: str = "", grund: str = "",
                 anbieter_referenz: str = "", detail: str = "") -> dict[str, Any]:
    """Statuswechsel — die **einzige** Tür, über die Zustandsmaschine geprüft.

    Schreibt den Übergang in den Revisionspfad und einen Audit-Eintrag. Verlangt
    bei ``abgelehnt``/``verworfen`` eine Begründung (Person + Zeit stempelt der
    Server, Muster ``set_release_art`` #1793 — eine Entscheidung, deren Urheber
    der Browser mitschickt, ist keine).
    """
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        r = con.execute(
            "SELECT status FROM signatur_dokumente WHERE id=?", (dokument_id,),
        ).fetchone()
        if not r:
            raise ValueError(f"Signaturvorgang {dokument_id} nicht gefunden")
        von = dict(r)["status"]
        # Wirft UebergangUnzulaessig bzw. ValueError (Begründungspflicht).
        modell.pruefe_uebergang(von, nach_status, grund=grund)
        if nach_status in modell.BEGRUENDUNG_PFLICHT:
            con.execute(
                "UPDATE signatur_dokumente SET status=?, grund=?, grund_von=?, "
                "grund_am=?, aktualisiert_am=? WHERE id=?",
                (nach_status, grund.strip(), akteur or "", _now(), _now(),
                 dokument_id),
            )
        else:
            con.execute(
                "UPDATE signatur_dokumente SET status=?, aktualisiert_am=? "
                "WHERE id=?",
                (nach_status, _now(), dokument_id),
            )
        _ereignis(con, dokument_id, f"status.{nach_status}", von=von,
                  nach=nach_status, akteur=akteur,
                  anbieter_referenz=anbieter_referenz,
                  detail=detail or (grund.strip() if grund else ""))
        con.commit()
    finally:
        con.close()
    _audit(f"signatur.status.{nach_status}", dokument_id, user_id=akteur,
           von=von, nach=nach_status)
    return lade_dokument(db_path, dokument_id) or {}


# ── Unterzeichner ────────────────────────────────────────────────────────────

def fuege_unterzeichner_hinzu(db_path: Path, dokument_id: int, *, name: str,
                              kennung: str = "", rolle: str = "",
                              reihenfolge: int = 0, akteur: str = "") -> int:
    """Unterzeichner anlegen; ``akteur`` steht im Revisionspfad (#2220).

    Bis hierhin fehlte er: Wer einen Unterzeichner eingetragen hat, stand
    nirgends — im Revisionspfad eines Nachweiswerkzeugs genau die Frage, die ein
    Prüfer stellt (#1784).
    """
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        cur = con.execute(
            "INSERT INTO signatur_unterzeichner "
            "(dokument_id, reihenfolge, name, kennung, rolle, status) "
            "VALUES (?,?,?,?,?, 'offen')",
            (dokument_id, int(reihenfolge or 0), name, kennung, rolle),
        )
        uz_id = int(cur.lastrowid)
        _ereignis(con, dokument_id, "unterzeichner.hinzugefuegt", akteur=akteur,
                  detail=f"{name} ({rolle or 'ohne Rolle'})")
        con.commit()
    finally:
        con.close()
    return uz_id


def liste_unterzeichner(db_path: Path, dokument_id: int) -> list[dict[str, Any]]:
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        rows = con.execute(
            "SELECT * FROM signatur_unterzeichner WHERE dokument_id=? "
            "ORDER BY reihenfolge, id", (dokument_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


#: Status eines Unterzeichners.
UZ_STATUS: tuple[str, ...] = ("offen", "signiert", "abgelehnt")


def setze_unterzeichner_status(db_path: Path, unterzeichner_id: int,
                               status: str, *, anbieter_referenz: str = "",
                               ablehnungsgrund: str = "") -> dict[str, Any]:
    """Status eines Unterzeichners setzen (signiert/abgelehnt), mit Ereignis.

    Ablehnen verlangt einen Grund (#1876); Signieren stempelt den Zeitpunkt.
    """
    if status not in UZ_STATUS:
        raise ValueError(f"Unbekannter Unterzeichner-Status: {status!r}")
    if status == "abgelehnt" and len(ablehnungsgrund.strip()) < modell.MIN_GRUND:
        raise ValueError(
            f"Ablehnen verlangt einen Grund (≥ {modell.MIN_GRUND} Zeichen)")
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        r = con.execute(
            "SELECT dokument_id, name FROM signatur_unterzeichner WHERE id=?",
            (unterzeichner_id,),
        ).fetchone()
        if not r:
            raise ValueError(f"Unterzeichner {unterzeichner_id} nicht gefunden")
        dok_id = int(dict(r)["dokument_id"])
        name = dict(r)["name"]
        con.execute(
            "UPDATE signatur_unterzeichner SET status=?, signiert_am=?, "
            "anbieter_referenz=?, ablehnungsgrund=? WHERE id=?",
            (status, _now() if status == "signiert" else None,
             anbieter_referenz or "", ablehnungsgrund.strip(), unterzeichner_id),
        )
        _ereignis(con, dok_id, f"unterzeichner.{status}",
                  anbieter_referenz=anbieter_referenz,
                  detail=f"{name}" + (f": {ablehnungsgrund.strip()}"
                                      if ablehnungsgrund else ""))
        con.commit()
    finally:
        con.close()
    return lade_dokument(db_path, dok_id) or {}


# ── Signaturfelder (#2229) ──────────────────────────────────────────────────

#: Feldarten. ``unterschrift`` trägt das Unterschriftsbild, ``name`` den Namen
#: der unterschreibenden Person, ``datum`` das Datum des Unterschreibens.
FELD_TYPEN: tuple[str, ...] = ("unterschrift", "name", "datum")

#: Obergrenze je Vorgang — ein Dokument mit mehr Feldern ist kein Bedienfall,
#: sondern ein Versuch, den Stempelweg zu überlasten.
MAX_FELDER = 50

#: Kleinste Feldkante (relativ). Ein Feld, das niemand sieht, ist keins.
MIN_KANTE = 0.01


def pruefe_felder(felder: list[dict[str, Any]], *,
                  seitenzahl: Optional[int] = None) -> list[dict[str, Any]]:
    """Felder prüfen und normalisieren. Wirft ``ValueError`` mit Grund.

    Geprüft wird **serverseitig**, nicht im Browser: Ein Feld außerhalb der
    Seite würde beim Stempeln abgeschnitten oder landete auf einer Seite, die es
    nicht gibt — beides sähe im Ergebnis aus wie eine fertige Unterschrift.
    """
    if not isinstance(felder, list):
        raise ValueError("felder muss eine Liste sein")
    if len(felder) > MAX_FELDER:
        raise ValueError(f"Höchstens {MAX_FELDER} Felder je Vorgang")
    sauber: list[dict[str, Any]] = []
    for i, f in enumerate(felder, start=1):
        if not isinstance(f, dict):
            raise ValueError(f"Feld {i}: ungültig")
        typ = str(f.get("typ") or "")
        if typ not in FELD_TYPEN:
            raise ValueError(f"Feld {i}: unbekannter Typ {typ!r}")
        try:
            seite = int(f.get("seite") or 0)
            x, y = float(f.get("x")), float(f.get("y"))
            b, h = float(f.get("breite")), float(f.get("hoehe"))
        except (TypeError, ValueError):
            raise ValueError(f"Feld {i}: Position/Größe nicht lesbar") from None
        if seite < 1 or (seitenzahl is not None and seite > seitenzahl):
            raise ValueError(f"Feld {i}: Seite {seite} gibt es nicht")
        werte = (x, y, b, h)
        if any(w != w for w in werte):  # NaN
            raise ValueError(f"Feld {i}: Position/Größe nicht lesbar")
        if b < MIN_KANTE or h < MIN_KANTE:
            raise ValueError(f"Feld {i}: zu klein")
        # Eine Toleranz für Rundung im Browser; darüber liegt das Feld neben der Seite.
        eps = 1e-6
        if x < -eps or y < -eps or x + b > 1 + eps or y + h > 1 + eps:
            raise ValueError(f"Feld {i}: liegt außerhalb der Seite")
        sauber.append({"typ": typ, "seite": seite,
                       "x": max(0.0, x), "y": max(0.0, y),
                       "breite": min(b, 1.0), "hoehe": min(h, 1.0)})
    return sauber


def liste_felder(db_path: Path, dokument_id: int) -> list[dict[str, Any]]:
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        rows = con.execute(
            "SELECT id, dokument_id, typ, seite, x, y, breite, hoehe, erstellt_von "
            "FROM signatur_felder WHERE dokument_id=? ORDER BY seite, id",
            (dokument_id,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            for k in ("x", "y", "breite", "hoehe"):
                d[k] = float(d[k])
            d["seite"] = int(d["seite"])
            out.append(d)
        return out
    finally:
        con.close()


def ersetze_felder(db_path: Path, dokument_id: int, felder: list[dict[str, Any]],
                   *, akteur: str = "", seitenzahl: Optional[int] = None,
                   ) -> list[dict[str, Any]]:
    """Alle Felder eines Vorgangs ersetzen (die Platzierung ist **ein** Stand).

    Nur, solange der Vorgang noch nicht signiert ist: Ein nachträglich
    verschobenes Feld würde den Revisionspfad über etwas sprechen lassen, das
    im signierten Dokument anders steht.
    """
    sauber = pruefe_felder(felder, seitenzahl=seitenzahl)
    v = lade_dokument(db_path, dokument_id)
    if not v:
        raise ValueError(f"Signaturvorgang {dokument_id} nicht gefunden")
    if v.get("status") not in ("entwurf", "vorbereitet", "ausstehend"):
        raise ValueError(
            f"Felder sind im Zustand {v.get('status')!r} nicht mehr änderbar")
    con = _connect(db_path)
    try:
        con.execute("DELETE FROM signatur_felder WHERE dokument_id=?", (dokument_id,))
        for f in sauber:
            con.execute(
                "INSERT INTO signatur_felder "
                "(dokument_id, typ, seite, x, y, breite, hoehe, erstellt_von) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (dokument_id, f["typ"], f["seite"], f["x"], f["y"],
                 f["breite"], f["hoehe"], akteur or ""),
            )
        con.commit()
    finally:
        con.close()
    return liste_felder(db_path, dokument_id)


# ── „Meine Unterschrift" (#2228) ────────────────────────────────────────────

BILD_ARTEN: tuple[str, ...] = ("generiert", "gezeichnet", "hochgeladen")


def lade_bild(db_path: Path, user_id: str) -> Optional[dict[str, Any]]:
    if not user_id:
        return None
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        r = con.execute("SELECT * FROM signatur_bilder WHERE user_id=?",
                        (str(user_id),)).fetchone()
        return dict(r) if r else None
    finally:
        con.close()


def speichere_bild(db_path: Path, user_id: str, *, art: str, png_b64: str,
                   name: str = "", stil: str = "") -> dict[str, Any]:
    if not user_id:
        raise ValueError("Ohne angemeldete Person keine gespeicherte Unterschrift")
    if art not in BILD_ARTEN:
        raise ValueError(f"Unbekannte Art {art!r}")
    if not png_b64:
        raise ValueError("Kein Bild")
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        con.execute(
            "INSERT INTO signatur_bilder (user_id, art, name, stil, png_b64, "
            "aktualisiert_am) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET art=excluded.art, "
            "name=excluded.name, stil=excluded.stil, png_b64=excluded.png_b64, "
            "aktualisiert_am=excluded.aktualisiert_am",
            (str(user_id), art, name or "", stil or "", png_b64, _now()),
        )
        con.commit()
    finally:
        con.close()
    return lade_bild(db_path, user_id) or {}


def loesche_bild(db_path: Path, user_id: str) -> bool:
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        cur = con.execute("DELETE FROM signatur_bilder WHERE user_id=?",
                          (str(user_id),))
        con.commit()
        return bool(getattr(cur, "rowcount", 0))
    finally:
        con.close()


def protokolliere(db_path: Path, dokument_id: int, ereignis: str, *,
                  akteur: str = "", detail: str = "") -> None:
    """Ein Ereignis in den Revisionspfad schreiben (ohne Statuswechsel)."""
    ensure_db(db_path)
    con = _connect(db_path)
    try:
        _ereignis(con, dokument_id, ereignis, akteur=akteur, detail=detail)
        con.commit()
    finally:
        con.close()



# ── Suche mit Filtern, Sortierung, Seiten (V2, #2245) ──────────────────────

#: Sortierbare Spalten — **Positivliste**. Der Spaltenname kommt aus der Anfrage;
#: alles außerhalb der Liste fällt auf ``erstellt_am`` zurück (kein SQL aus Eingaben).
SORTIERBAR: dict[str, str] = {
    "erstellt_am": "d.erstellt_am",
    "aktualisiert_am": "d.aktualisiert_am",
    "titel": "LOWER(d.titel)",
    "status": "d.status",
    "stufe": "d.stufe",
    "anbieter": "d.anbieter",
    "herkunft_modul": "d.herkunft_modul",
    "archiviert_am": "d.archiviert_am",
}

#: Archiv-Ansichten: aktive Vorgänge (Vorgabe), nur das Archiv, alle.
ARCHIV_ANSICHTEN: tuple[str, ...] = ("aktiv", "archiv", "alle")


def _liste(wert: Any) -> list[str]:
    if wert is None or wert == "":
        return []
    if isinstance(wert, (list, tuple)):
        roh = wert
    else:
        roh = str(wert).split(",")
    return [str(x).strip() for x in roh if str(x).strip()]


def suche_dokumente(db_path: Path, *, zugriff: tuple[str, list[Any]] | None = None,
                    suche: str = "", status: Any = None, stufe: Any = None,
                    projekt: str = "",
                    anbieter: Any = None, herkunft: Any = None, firmen: Any = None,
                    von: str = "", bis: str = "", meine_uid: str = "",
                    meine_email: str = "", archiv: str = "aktiv",
                    sortierung: str = "erstellt_am", richtung: str = "desc",
                    limit: Optional[int] = None, offset: int = 0) -> dict[str, Any]:
    """Vorgänge suchen. Gibt ``{items, total, zaehler, optionen, archiv_anzahl}``.

    ``zugriff`` ist die Bedingung aus :func:`shared.signatur.zugriff.sql_bedingung`
    — sie steckt in **jeder** Teilabfrage (Seite, Gesamtzahl, Zähler, Optionen),
    sonst verrieten Zähler und Filteroptionen fremde Vorgänge.
    """
    ensure_db(db_path)
    basis: list[str] = []
    bparams: list[Any] = []
    if zugriff:
        basis.append(zugriff[0])
        bparams.extend(zugriff[1])

    # Archiv-Ansicht gehört zur Basis: Zähler und Optionen beziehen sich auf
    # die gewählte Ansicht (aktive bzw. archivierte Vorgänge).
    archiv = archiv if archiv in ARCHIV_ANSICHTEN else "aktiv"
    ansicht: list[str] = []
    if archiv == "aktiv":
        ansicht.append("d.archiviert_am IS NULL")
    elif archiv == "archiv":
        ansicht.append("d.archiviert_am IS NOT NULL")

    filt: list[str] = []
    fparams: list[Any] = []
    if projekt:
        filt.append("d.projekt_name = ?")
        fparams.append(str(projekt))
    if str(suche or "").strip():
        muster = "%" + str(suche).strip().lower().replace("%", "").replace("_", "") + "%"
        filt.append("(LOWER(d.titel) LIKE ? OR LOWER(d.projekt_name) LIKE ?)")
        fparams.extend([muster, muster])
    for spalte, wert in (("d.stufe", stufe), ("d.anbieter", anbieter),
                         ("d.herkunft_modul", herkunft)):
        werte = _liste(wert)
        if werte:
            filt.append(f"{spalte} IN ({','.join('?' * len(werte))})")  # nosec B608 — Spalten aus Konstante
            fparams.extend(werte)
    fids: list[int] = []
    for x in _liste(firmen):
        try:
            fids.append(int(x))
        except ValueError:
            continue
    if fids:
        filt.append(f"d.firmen_id IN ({','.join('?' * len(fids))})")
        fparams.extend(fids)
    if von:
        filt.append("d.erstellt_am >= ?")
        fparams.append(str(von))
    if bis:
        filt.append("d.erstellt_am < ?")
        # „bis" ist ein Kalendertag einschließlich — also bis vor den Folgetag.
        fparams.append(str(bis) + "T99")
    if meine_uid or meine_email:
        filt.append("(d.erstellt_von = ? OR d.id IN (SELECT dokument_id FROM "
                    "signatur_unterzeichner WHERE LOWER(kennung) = ?))")
        fparams.extend([meine_uid or "\x00", (meine_email or "\x00").lower()])
    statusse = _liste(status)

    def wo(*teile: list[str]) -> str:
        alle = [t for teil in teile for t in teil]
        return (" WHERE " + " AND ".join(alle)) if alle else ""

    con = _connect(db_path)
    try:
        # Zähler je Status: Basis + Ansicht + übrige Filter, aber OHNE den
        # Statusfilter — sonst zeigten die Status-Chips nur den gewählten.
        zaehler = {str(r[0]): int(r[1]) for r in con.execute(
            "SELECT d.status, COUNT(*) FROM signatur_dokumente d"  # nosec B608 — Bedingungen aus Positivlisten
            + wo(basis, ansicht, filt) + " GROUP BY d.status",
            bparams + fparams).fetchall()}
        stat_bed: list[str] = []
        sparams: list[Any] = []
        if statusse:
            stat_bed.append(f"d.status IN ({','.join('?' * len(statusse))})")
            sparams.extend(statusse)
        alle_params = bparams + fparams + sparams
        where = wo(basis, ansicht, filt, stat_bed)
        total = int(con.execute(
            "SELECT COUNT(*) FROM signatur_dokumente d" + where,  # nosec B608
            alle_params).fetchone()[0])
        spalte = SORTIERBAR.get(sortierung, SORTIERBAR["erstellt_am"])
        rtg = "ASC" if str(richtung).lower() == "asc" else "DESC"
        sql = ("SELECT d.* FROM signatur_dokumente d" + where  # nosec B608 — Spalte aus SORTIERBAR
               + f" ORDER BY {spalte} {rtg}, d.id {rtg}")
        params = list(alle_params)
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            params.extend([max(1, min(int(limit), 200)), max(0, int(offset or 0))])
        items = [_row(r) for r in con.execute(sql, params).fetchall()]
        # Filteroptionen aus den SICHTBAREN Vorgängen (Basis), nicht aus allen.
        optionen: dict[str, list[Any]] = {}
        for schluessel, spalte_o in (("herkunft", "herkunft_modul"), ("anbieter", "anbieter"),
                                     ("stufe", "stufe"), ("firmen", "firmen_id")):
            optionen[schluessel] = [r[0] for r in con.execute(
                f"SELECT DISTINCT d.{spalte_o} FROM signatur_dokumente d"  # nosec B608 — Spalten aus Konstante
                + wo(basis) + f" ORDER BY d.{spalte_o}", bparams).fetchall()
                if r[0] is not None and r[0] != ""]
        archiv_anzahl = int(con.execute(
            "SELECT COUNT(*) FROM signatur_dokumente d"  # nosec B608
            + wo(basis, ["d.archiviert_am IS NOT NULL"]), bparams).fetchone()[0])
    finally:
        con.close()
    return {"items": items, "total": total, "zaehler": zaehler,
            "optionen": optionen, "archiv_anzahl": archiv_anzahl,
            "limit": limit, "offset": offset}


# ── Archiv (V3, #2246) ──────────────────────────────────────────────────────

#: Nur **abgeschlossene** Vorgänge gehen ins Archiv. Ein laufender würde dort
#: unbemerkt liegen bleiben — wer ihn loswerden will, verwirft ihn (#1876).
ARCHIVIERBAR: frozenset[str] = frozenset({
    "signiert", "archiviert", "verworfen", "abgelehnt", "abgelaufen", "fehlgeschlagen",
})


def setze_archiv(db_path: Path, dokument_id: int, archivieren: bool, *,
                 akteur: str = "") -> dict[str, Any]:
    """Vorgang ins Archiv legen bzw. zurückholen. Ändert den Status **nicht**.

    Die Ablage ist eine Frage der Übersicht, keine Aussage über die Gültigkeit
    der Unterschrift — ein signierter Vorgang bleibt signiert, auch im Archiv.
    Beides schreibt ein Ereignis (wer hat wann abgelegt), und beides ist
    umkehrbar: Ein Archiv, aus dem nichts zurückkommt, wäre eine Löschung.
    """
    v = lade_dokument(db_path, dokument_id)
    if not v:
        raise ValueError(f"Signaturvorgang {dokument_id} nicht gefunden")
    if archivieren:
        if v.get("archiviert_am"):
            return v
        if v.get("status") not in ARCHIVIERBAR:
            raise ValueError(
                f"Nur abgeschlossene Vorgänge kommen ins Archiv — dieser ist "
                f"„{v.get('status')}“. Laufende Vorgänge erst abschließen oder verwerfen.")
    elif not v.get("archiviert_am"):
        return v
    con = _connect(db_path)
    try:
        if archivieren:
            con.execute("UPDATE signatur_dokumente SET archiviert_am=?, archiviert_von=? "
                        "WHERE id=?", (_now(), akteur or "", dokument_id))
        else:
            con.execute("UPDATE signatur_dokumente SET archiviert_am=NULL, archiviert_von='' "
                        "WHERE id=?", (dokument_id,))
        _ereignis(con, dokument_id, "archiv.abgelegt" if archivieren else "archiv.zurueckgeholt",
                  akteur=akteur)
        con.commit()
    finally:
        con.close()
    _audit("signatur.archiv." + ("abgelegt" if archivieren else "zurueckgeholt"),
           dokument_id, user_id=akteur)
    return lade_dokument(db_path, dokument_id) or {}
