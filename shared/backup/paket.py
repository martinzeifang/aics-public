"""Das Archiv: schreiben, lesen, einspielen (#1785).

AUFBAU EINES ARCHIVS (Format 2)

``MANIFEST.json``
    Was drin ist, von wann, aus welcher Version — und die Zahlen, an denen man
    vor dem Einspielen erkennt, ob es das richtige Archiv ist.
``struktur.json``
    Das Gerüst der Datenbank (Schemata, Spalten, Constraints, Indizes,
    Sequenzstände).
``db/<schema>/<tabelle>.csv``
    Die Daten, je Tabelle eine Datei.
``dateien/<pfad>``
    Der Baum unter ``data/`` — Vorlagen, Gutachten, Nachweise, Zertifikate.
``config/<name>``
    Die Konfigurationsdateien, die außerhalb von ``data/`` liegen.

WARUM JE TABELLE EINE DATEI
Ein einziger großer Strom wäre kleiner, aber nicht lesbar: Hier kann man ein
Archiv öffnen und nachsehen, was drin ist, ohne es einzuspielen — und beim
Einspielen bleibt jede Tabelle ein eigener Schritt, dessen Fehlschlag man
benennen kann.

FORMAT 1 (bis v8.0.4)
Diese Archive enthielten ``data/db/*.sqlite`` und die Konfiguration. Sie werden
weiterhin **angenommen** und eingespielt (die Dateien landen zurück im
Datenverzeichnis), aber mit einem klaren Hinweis: Die Nutzdaten dieser
Installation liegen in PostgreSQL, und ein Format-1-Archiv enthält sie nicht.
Ohne diesen Hinweis sähe ein solcher Restore erfolgreich aus und wäre folgenlos
— genau der Befund, der zu diesem Modul geführt hat.
"""

from __future__ import annotations

import json
import os
import tempfile
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shared.backup import dateien as f_dateien
from shared.backup import datenbank as f_db

FORMAT_VERSION = 2

#: Wo die Nutzdateien liegen. Über die Umgebung überschreibbar, damit Tests und
#: abweichende Installationen nicht auf das Arbeitsverzeichnis angewiesen sind.
def daten_wurzel() -> Path:
    return Path(os.environ.get("AICS_DATA_DIR", "data"))


class BackupFehler(RuntimeError):
    """Die Sicherung oder Wiederherstellung konnte nicht vollständig laufen."""


# ── Erstellen ───────────────────────────────────────────────────────────────

def _roh_verbindung():
    """Eine Verbindung ohne Schema-Bindung.

    ``shared.db.connect`` setzt den ``search_path`` auf ein Modul-Schema; für
    einen Lauf über alle Schemata ist das die falsche Sicht.
    """
    from shared.db import get_pool

    pool = get_pool()
    return pool, pool.getconn()


def _app_version() -> str:
    return os.environ.get("APP_VERSION", "") or "unbekannt"


def _db_kennung(cur) -> dict[str, Any]:
    cur.execute("SELECT current_database(), version()")
    name, version = cur.fetchone()
    return {"name": name, "server": str(version).split(" on ")[0]}


def erstelle_backup(ziel: Path, *, erstellt_von: str = "",
                    mit_dateien: bool = True) -> dict[str, Any]:
    """Vollständige Sicherung nach ``ziel`` schreiben.

    Geschrieben wird zuerst in eine Datei neben dem Ziel und erst am Ende
    umbenannt: Ein abgebrochener Lauf hinterlässt sonst ein Archiv, das wie
    eine fertige Sicherung aussieht.
    """
    ziel = Path(ziel)
    # #2280-Nebenbefund: Ein Ziel unterhalb des gesicherten Datenbaums packt
    # das wachsende Archiv selbst mit ein — es wächst, bis die Platte voll ist
    # (auf Test: 9 GB für 100 MB Daten, bevor es abgebrochen wurde).
    try:
        ziel.resolve().relative_to(daten_wurzel().resolve())
    except ValueError:
        pass
    else:
        raise ValueError(f"Sicherungsziel {ziel} liegt im gesicherten Datenbaum "
                         f"{daten_wurzel()} — das Archiv würde sich selbst einpacken. "
                         "Sicherungen gehören nach out/backup.")
    ziel.parent.mkdir(parents=True, exist_ok=True)
    roh = ziel.with_suffix(ziel.suffix + ".unfertig")

    # #1916: Fehlt der Schlüssel, scheitert die Sicherung **hier** und nicht
    # nach fünf Minuten Arbeit. Und sie entsteht nicht still im Klartext: Ein
    # unverschlüsseltes Archiv, das für verschlüsselt gehalten wird, ist
    # schlimmer als ein offen unverschlüsseltes.
    verschluesseln = _verschluesselung_gewollt()
    # Der Abbruch gilt nur dem **erklärten** Weg (enabled + encrypt_backups):
    # Dort liegt die Zusage vor, dass verschlüsselt wird, und eine klare
    # Sicherung wäre ein stiller Bruch dieser Zusage. Im Schlüssel-Weg kann der
    # Fall nicht eintreten — dort IST der vorhandene Schlüssel die Bedingung.
    if _verschluesselung_erklaert():
        from shared.backup.verschluesselung import schluessel_vorhanden, SchluesselFehlt
        if not schluessel_vorhanden():
            raise SchluesselFehlt(
                "Die Verschlüsselung der Sicherungen ist eingeschaltet "
                "(security.at_rest_encryption.enabled + encrypt_backups), aber "
                "AICS_BACKUP_KEY ist nicht gesetzt. Abgebrochen, bevor etwas "
                "geschrieben wurde.")

    pool, conn = _roh_verbindung()
    hinweise: list[str] = []
    try:
        conn.rollback()
        cur = conn.cursor()
        struktur = f_db.struktur_lesen(cur)
        kennung = _db_kennung(cur)

        tabellen = zeilen = 0
        with zipfile.ZipFile(roh, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            zf.writestr("struktur.json", f_db.struktur_nach_json(struktur))

            for schema, inhalt in struktur["schemata"].items():
                for tabelle, bau in inhalt["tabellen"].items():
                    spalten = [s["name"] for s in bau["spalten"]]
                    if not spalten:
                        continue
                    stuecke = list(f_db.daten_als_csv(conn, schema, tabelle, spalten))
                    zf.writestr(f"db/{schema}/{tabelle}.csv", b"".join(stuecke))
                    tabellen += 1
                    zeilen += f_db.zeilen_zahl(cur, schema, tabelle)

            datei_anzahl = datei_bytes = 0
            if mit_dateien:
                wurzel = daten_wurzel()
                for pfad, rel in f_dateien.sammle(wurzel):
                    try:
                        zf.write(pfad, f"dateien/{rel}")
                        datei_anzahl += 1
                        datei_bytes += pfad.stat().st_size
                    except OSError as e:
                        hinweise.append(f"Datei übersprungen: {rel} ({e})")

            cfg_anzahl = 0
            for cfg in _konfig_dateien():
                try:
                    zf.write(cfg, f"config/{cfg.name}")
                    cfg_anzahl += 1
                except OSError as e:
                    hinweise.append(f"Konfiguration übersprungen: {cfg.name} ({e})")

            manifest = {
                "format": FORMAT_VERSION,
                "created_at": datetime.now(tz=timezone.utc).isoformat(),
                "created_by": erstellt_von or "unbekannt",
                "app_version": _app_version(),
                "datenbank": {
                    **kennung,
                    "schemata": len(struktur["schemata"]),
                    "tabellen": tabellen,
                    "zeilen": zeilen,
                },
                "dateien": {"anzahl": datei_anzahl, "bytes": datei_bytes},
                "konfiguration": {"anzahl": cfg_anzahl},
                "hinweise": hinweise,
            }
            zf.writestr("MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2))

        if verschluesseln:
            # #1916: blockweise, damit der Speicherbedarf nicht mit der
            # Archivgröße wächst (das vorhandene AICSENC1 lädt alles).
            from shared.backup.verschluesselung import beilege_text, verschluessele
            info = verschluessele(roh, ziel)
            roh.unlink(missing_ok=True)
            manifest["verschluesselt"] = True
            manifest["verschluesselung"] = {"format": "AICSBAK1", **info}
            # Die Beilege steht im KLARTEXT daneben und enthält kein Geheimnis,
            # sondern das Format — das Gegenstück zu Festlegung 4 in
            # docs/cra/aufbewahrung.md („prüfbar ohne die Anwendung"). Ohne sie
            # widerspräche die Verschlüsselung der Zehnjahresfrist.
            try:
                ziel.with_suffix(ziel.suffix + ".ENTSCHLUESSELN.md").write_text(
                    beilege_text(ziel.name), encoding="utf-8")
            except OSError as e:  # noqa: BLE001
                hinweise.append(f"Beilegedatei nicht geschrieben: {e}")
        else:
            os.replace(roh, ziel)
            manifest["verschluesselt"] = False
        manifest["groesse_bytes"] = ziel.stat().st_size
        return manifest
    except Exception:
        try:
            roh.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    finally:
        try:
            conn.rollback()
        finally:
            pool.putconn(conn)


def _at_rest_config() -> dict:
    try:
        from ai_compliance_suite.config import load_config
        return ((load_config() or {}).get("security", {}) or {}).get(
            "at_rest_encryption", {}) or {}
    except Exception:  # noqa: BLE001
        return {}


def _verschluesselung_erklaert() -> bool:
    """Hat die Installation die Verschlüsselung **ausdrücklich erklärt**?

    Das ist der Master-Schalter ``enabled`` zusammen mit ``encrypt_backups``.
    Liegt diese Erklärung vor und fehlt der Schlüssel, wird abgebrochen —
    wer erklärt, dass verschlüsselt wird, soll keine klare Sicherung bekommen.
    """
    at = _at_rest_config()
    return bool(at.get("enabled")) and bool(at.get("encrypt_backups", True))


def _verschluesselung_gewollt() -> bool:
    """Werden die Sicherungen verschlüsselt?

    **Zwei Wege, und der zweite ist der Grund für diese Änderung.**

    1. *Ausdrücklich erklärt* — ``enabled`` + ``encrypt_backups``
       (``_verschluesselung_erklaert``). So war es bis 8.3.2 der einzige Weg.
    2. *Der Schlüssel ist gesetzt* — ``AICS_BACKUP_KEY`` + ``encrypt_backups``.

    Warum der zweite Weg nötig war: ``enabled`` ist der Master-Schalter der
    **gesamten** At-Rest-Verschlüsselung. Ihn umzulegen zieht den Riegel aus
    #1189 nach sich (Produktivstart bricht ohne ``AICS_AT_REST_KEY`` ab), und
    sobald dieser Schlüssel gesetzt ist, wechselt ``shared/crypto_at_rest`` die
    Quelle der **Feldverschlüsselung** von ``JWT_SECRET_KEY`` auf ihn — alle
    bereits verschlüsselten Felder (gespeicherte Token, TOTP-Geheimnisse)
    werden damit unlesbar, ohne Fehlermeldung.

    Für Sicherungen ist diese Kopplung sachlich unnötig: ``AICS_BACKUP_KEY``
    hat **keinen Rückfall** (``verschluesselung.SCHLUESSEL_ENV``), die
    Begründung von #1189 — Signatur- und Verschlüsselungsschlüssel nicht
    koppeln — trifft hier also gar nicht zu. Wer auf Produktiv nur die
    Sicherungen verschlüsseln will, musste bis 8.3.2 trotzdem die
    Feldverschlüsselung umschlüsseln. Das ist der Grund, warum es auf keiner
    Installation eingeschaltet war.

    **Das Setzen des Schlüssels ist die Zustimmung.** Eine Variable mit diesem
    Namen setzt niemand versehentlich, und das Ergebnis ist nicht still: Neben
    jedem Archiv entsteht ``*.ENTSCHLUESSELN.md``. Wer den Schlüssel in der
    Umgebung haben will, ohne zu verschlüsseln, setzt ``encrypt_backups:
    false`` — das ist die eine Stelle, die dann noch nötig ist.

    Unverändert bleibt: Ohne Schlüssel und ohne Erklärung wird **nicht**
    verschlüsselt. Eine Installation, die heute klare Sicherungen schreibt,
    schreibt nach einem Update genau dieselben.
    """
    if _verschluesselung_erklaert():
        return True
    if not bool(_at_rest_config().get("encrypt_backups", True)):
        return False
    from shared.backup.verschluesselung import schluessel_vorhanden
    return schluessel_vorhanden()


@contextmanager
def archiv_oeffnen(archiv: Path):
    """Ein Archiv lesen, gleichgültig ob verschlüsselt — **die eine Stelle**.

    Acht Aufrufer öffneten ``zipfile.ZipFile(archiv, "r")`` direkt. Hätte jeder
    die Fallunterscheidung selbst bekommen, wäre beim achten die
    Entschlüsselung vergessen worden, und der Fehler hieße „Archiv beschädigt"
    (#1731/#1735).

    Entschlüsselt wird **neben das Archiv**, nicht nach ``/tmp``: Eine
    Sicherung kann mehrere Gigabyte haben, und das Dateisystem von ``/tmp`` ist
    im Container klein. Der Zwischenstand wird in jedem Fall aufgeräumt.
    """
    archiv = Path(archiv)
    from shared.backup.verschluesselung import entschluessele, ist_verschluesselt

    if not ist_verschluesselt(archiv):
        # Direkt — das ist die eine Stelle, an der das erlaubt ist. Beim
        # Umstellen der acht Aufrufer hat ein globales Ersetzen diesen Rumpf
        # mitgetroffen; die Funktion rief sich selbst, und 14 Bestandstests
        # endeten in `RecursionError`. Der Wächter in
        # tests/test_backup_verschluesselung_1916.py nimmt genau diesen Rumpf
        # aus, mit Begründung — nicht durch einen anderen Parameternamen, der
        # die Prüfung bloß umgeht.
        with zipfile.ZipFile(archiv, "r") as zf:  # noqa: SIM117
            yield zf
        return
    with tempfile.TemporaryDirectory(dir=str(archiv.parent),
                                     prefix=".entschluesselt_") as tmp:
        klar = Path(tmp) / "klartext.zip"
        entschluessele(archiv, klar)
        with zipfile.ZipFile(klar, "r") as zf:
            yield zf


def _konfig_dateien() -> list[Path]:
    """Konfiguration, die außerhalb des Datenverzeichnisses liegt.

    Im Container zeigt ``AICS_CONFIG_PATH`` nach ``data/`` — dann ist die Datei
    bereits über den Dateibaum gesichert und taucht hier nicht auf. In der
    Entwicklung liegt sie im Arbeitsverzeichnis.
    """
    raus: list[Path] = []
    wurzel = daten_wurzel().resolve()
    gesehen: set[str] = set()

    try:
        from ai_compliance_suite.config import DEFAULT_CONFIG_PATH
        kandidaten = [Path(DEFAULT_CONFIG_PATH)]
    except Exception:  # noqa: BLE001
        kandidaten = []
    kandidaten += sorted(Path(".").glob("*.config.json"))

    for pfad in kandidaten:
        if not pfad.exists() or not pfad.is_file():
            continue
        voll = pfad.resolve()
        if wurzel == voll or wurzel in voll.parents:
            continue  # steckt schon im Dateibaum
        if voll.name in gesehen:
            continue
        gesehen.add(voll.name)
        raus.append(pfad)
        sidecar = pfad.with_suffix(pfad.suffix + ".sha256")
        if sidecar.exists():
            raus.append(sidecar)
            gesehen.add(sidecar.name)
    return raus


# ── Lesen ───────────────────────────────────────────────────────────────────

def lies_manifest(archiv: Path) -> dict[str, Any]:
    """Das Manifest eines Archivs. Format 1 hat keins im heutigen Sinn."""
    with archiv_oeffnen(archiv) as zf:
        namen = zf.namelist()
        treffer = next((n for n in namen if n.lower() == "manifest.json"), None)
        if not treffer:
            raise BackupFehler("MANIFEST.json fehlt — das ist kein Suite-Backup")
        roh = json.loads(zf.read(treffer).decode("utf-8"))
    roh.setdefault("format", 1)
    return roh


def beschreibe(archiv: Path) -> dict[str, Any]:
    """Was in dem Archiv steckt — für die Anzeige **vor** dem Einspielen.

    Ein Restore überschreibt den Datenbestand. Wer ihn auslöst, soll vorher
    sehen, was er einspielt, statt sich auf einen Dateinamen zu verlassen.
    """
    manifest = lies_manifest(archiv)
    with archiv_oeffnen(archiv) as zf:
        namen = zf.namelist()
    tabellen = sum(1 for n in namen if n.startswith("db/") and n.endswith(".csv"))
    dateien = sum(1 for n in namen if n.startswith("dateien/") and not n.endswith("/"))
    alt_sqlite = sum(1 for n in namen if n.startswith("data/db/") and n.endswith(".sqlite"))

    info = {
        "format": manifest.get("format", 1),
        "created_at": manifest.get("created_at"),
        "app_version": manifest.get("app_version"),
        "tabellen": tabellen,
        "dateien": dateien,
        "zeilen": (manifest.get("datenbank") or {}).get("zeilen"),
        "warnungen": [],
    }
    if info["format"] < FORMAT_VERSION:
        info["warnungen"].append(
            "Archiv im alten Format: Es enthält die SQLite-Dateien "
            f"({alt_sqlite} Stück), nicht den Inhalt der PostgreSQL-Datenbank. "
            "Ein Einspielen stellt die Nutzdaten dieser Installation NICHT wieder her.")
    elif not tabellen:
        info["warnungen"].append("Das Archiv enthält keine Tabellendaten.")
    return info


# ── Einspielen ──────────────────────────────────────────────────────────────

#: Schemata, die zur **Installation** gehören und nicht zu den Fachdaten (#1813).
#:
#: Aus dem Betrieb: Ein Archiv der Testinstanz wurde auf der Produktivinstallation
#: eingespielt. Danach waren nicht nur Mandanten weg, sondern die Konten durch die
#: der Quelle **ersetzt** — samt deren Passkeys. Weil ein Passkey an die Domain
#: gebunden ist, verlangte das übernommene Konto einen zweiten Faktor, der unter
#: dem neuen Hostnamen nicht funktioniert: Der Betreiber war ausgesperrt.
#:
#: Konten, Audit-Trail und Zeitpläne gehören zu der Installation, auf der sie
#: laufen — nicht zu den Daten, die man hin- und herträgt.
INSTALLATIONS_SCHEMATA = frozenset({"users", "audit", "scheduler", "api_tokens"})

#: Wählbarer Umfang beim Einspielen.
UMFAENGE = ("fachdaten", "alles", "nur_benutzer")


def _schema_gewollt(schema: str, umfang: str) -> bool:
    """Gehört dieses Schema zum gewählten Umfang?

    ``fachdaten``  — alles außer Konten, Audit und Zeitplänen (Vorauswahl)
    ``alles``      — der bisherige Vollumfang, für den echten Wiederanlauf
    ``nur_benutzer`` — nur Konten, etwa um Zugänge aus einer Sicherung zu holen
    """
    ist_installation = schema in INSTALLATIONS_SCHEMATA
    if umfang == "alles":
        return True
    if umfang == "nur_benutzer":
        return schema == "users"
    return not ist_installation


#: Tabellen, deren Zeilenzahl in der Vorschau etwas aussagt. Die vollständige
#: Liste wäre unleserlich; diese Handvoll beantwortet die Frage „was verliere
#: ich?" für die Dinge, die ein Betreiber vermisst.
_VORSCHAU_TABELLEN = (
    ("firmen", "firmen", "Mandanten"),
    ("cra", "cra_projekte", "CRA-Projekte"),
    ("nis2", "nis2_projekte", "NIS2-Projekte"),
    ("dsgvo", "dsgvo_projekte", "DSGVO-Projekte"),
    ("ai_act", "ai_act_projekte", "AI-Act-Projekte"),
    ("risikobewertung", "rb_projekte", "Risikobewertungen"),
    ("gutachten", "gutachten_projects", "Audit-/Gutachten-Projekte"),
    ("evidence", "evidence_documents", "Nachweisdokumente"),
    ("users", "users", "Benutzerkonten"),
)


def vergleiche(archiv: Path, *, umfang: str = "alles") -> dict[str, Any]:
    """Was das Einspielen ändern würde — **vor** dem Klick (#1809).

    Der Dialog fragte bisher, ob man sicher sei, sagte aber nicht, **was**
    verloren geht. Dabei weiß die Anwendung alles, was für die Antwort nötig
    ist: Das Archiv nennt seine Zeilenzahlen, das Ziel die eigenen.

    Aus dem Betrieb: Ein Archiv mit **einer** Firma wurde auf eine Installation
    mit **zwölf** eingespielt. Elf Mandanten waren weg, darunter ein echter
    Kunde. Eine Rückfrage ohne Zahlen ist keine Warnung, sondern eine
    Formalie.

    Liefert je Position die Zahl im Archiv, die Zahl im Ziel und die Differenz.
    Tabellen, die der gewählte ``umfang`` ausspart, erscheinen als
    ``betroffen: False`` — dort ändert sich nichts.
    """
    info = beschreibe(archiv)
    zeilen: list[dict[str, Any]] = []
    with archiv_oeffnen(archiv) as zf:
        vorhanden = set(zf.namelist())
        for schema, tabelle, label in _VORSCHAU_TABELLEN:
            eintrag = f"db/{schema}/{tabelle}.csv"
            im_archiv: int | None = _zeilen_im_archiv(zf, eintrag) \
                if eintrag in vorhanden else None
            im_ziel = _zeilen_im_ziel(schema, tabelle)
            betroffen = (eintrag in vorhanden) and _schema_gewollt(schema, umfang)
            zeilen.append({
                "schema": schema, "tabelle": tabelle, "bezeichnung": label,
                "im_archiv": im_archiv, "im_ziel": im_ziel,
                "betroffen": betroffen,
                "verlust": (max(0, (im_ziel or 0) - (im_archiv or 0))
                            if betroffen and im_ziel is not None else 0),
            })
    return {
        "archiv": info,
        "umfang": umfang,
        "positionen": zeilen,
        "verlust_gesamt": sum(z["verlust"] for z in zeilen),
        "installation_unberuehrt": umfang == "fachdaten",
    }


def _zeilen_im_archiv(zf: zipfile.ZipFile, eintrag: str) -> int:
    """Datensätze in einer Archiv-Tabelle zählen.

    Nicht über ``count(b"\\n")``: Ein CSV-Feld darf Zeilenumbrüche enthalten,
    und genau die Felder, um die es hier geht, tun das — eine Projekt- oder
    Firmenbeschreibung ist oft mehrzeilig. Gezählte Zeilen statt Datensätze
    hätten die Zahl im Archiv überhöht und damit den gemeldeten Verlust
    kleingerechnet: Der Dialog hätte „kein Verlust" gezeigt, wo Mandanten
    verschwinden. Eine falsche Zahl in einer Warnung ist schlimmer als keine.

    ``csv.reader`` kennt die Regel und liest strömend — es wird nichts
    zwischengespeichert.
    """
    import csv
    import io

    with zf.open(eintrag) as fh:
        text = io.TextIOWrapper(fh, encoding="utf-8", errors="replace", newline="")
        return sum(1 for _ in csv.reader(text))


def _zeilen_im_ziel(schema: str, tabelle: str) -> int | None:
    """Zeilenzahl im Ziel — ``None``, wenn es die Tabelle dort nicht gibt."""
    try:
        pool, conn = _roh_verbindung()
    except Exception:  # noqa: BLE001 — ohne Datenbank gibt es keine Vorschau
        return None
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name=%s",
            (schema, tabelle))
        if not cur.fetchone():
            return None
        cur.execute(f'SELECT COUNT(*) FROM {f_db._q(schema, tabelle)}')  # nosec B608 — Bezeichner über _q
        return int((cur.fetchone() or [0])[0])
    except Exception:  # noqa: BLE001
        return None
    finally:
        # Die Verbindung zurückgeben, **nicht** den Pool schließen: Der Pool ist
        # der der ganzen Anwendung (`shared.db.get_pool`). Ihn hier zu schließen
        # nahm jedem folgenden Aufruf die Datenbank — in der laufenden
        # Installation unsichtbar, weil gunicorn den Prozess neu startet, im
        # Testlauf sofort als `PoolClosed`.
        try:
            conn.rollback()
            pool.putconn(conn)
        except Exception:  # noqa: BLE001
            pass


def stelle_wieder_her(archiv: Path, *, nur_datenbank: bool = False,
                      nur_dateien: bool = False,
                      umfang: str = "alles") -> dict[str, Any]:
    """Archiv einspielen. Liefert einen Bericht mit Zahlen und Warnungen.

    ``umfang`` steuert, **was** eingespielt wird (#1813):

    * ``alles`` — Vollumfang wie bisher; Vorgabe, damit vorhandene Aufrufer
      und gespeicherte Abläufe sich nicht ändern.
    * ``fachdaten`` — Firmen, Projekte, Bewertungen, Nachweise. Konten,
      Rollen, Gruppen, Passkeys, Audit-Trail und Zeitpläne der Zielinstallation
      bleiben unangetastet. Das ist der häufigere Fall; die Oberfläche wählt
      ihn vor.
    * ``nur_benutzer`` — nur das ``users``-Schema.

    Die Entscheidung gehört in die Hand dessen, der einspielt: Wer eine
    Sicherung einer **anderen** Installation übernimmt, will fast nie deren
    Zugänge — und merkt es erst, wenn er sich nicht mehr anmelden kann.
    """
    if umfang not in UMFAENGE:
        raise ValueError(f"Unbekannter Umfang: {umfang!r} (erlaubt: {', '.join(UMFAENGE)})")
    archiv = Path(archiv)
    manifest = lies_manifest(archiv)
    format_ = int(manifest.get("format", 1))

    if format_ < FORMAT_VERSION:
        return _wiederherstellen_format1(archiv, manifest)

    bericht: dict[str, Any] = {
        "format": format_, "tabellen": 0, "zeilen": 0, "dateien": 0,
        "konfiguration": 0, "warnungen": [],
    }

    with archiv_oeffnen(archiv) as zf:
        if not nur_dateien:
            _datenbank_einspielen(zf, bericht, umfang)
            _api_tokens_sperren(bericht)
        if not nur_datenbank:
            _dateien_einspielen(zf, bericht)
            _konfig_einspielen(zf, bericht)

    return bericht


def _api_tokens_sperren(bericht: dict[str, Any]) -> None:
    """Nach dem Einspielen gilt kein API-Token mehr (#2329).

    Die Sicherung kennt den Stand **vor** einem Widerruf: Ein seither gesperrtes
    Token wäre sonst wieder gültig. Scheitert das Sperren, muss es der
    Einspielende erfahren.
    """
    try:
        from server.auth.api_tokens import widerrufe
        n = widerrufe(None, von='system', grund='Wiederherstellung einer Sicherung')
        if n:
            bericht['warnungen'].append(
                f'{n} API-Token(s) gesperrt — nach einer Wiederherstellung neu ausstellen.')
    except Exception as e:  # noqa: BLE001 — Daten sind schon eingespielt
        bericht['warnungen'].append(
            f'ACHTUNG: API-Tokens konnten nicht gesperrt werden ({e}) — bitte von Hand widerrufen.')


def _datenbank_einspielen(zf: zipfile.ZipFile, bericht: dict[str, Any],
                          umfang: str = "alles") -> None:
    """Struktur ergänzen, Daten ersetzen — in **einer** Transaktion.

    Entweder die ganze Datenbank steht hinterher auf dem Stand des Archivs oder
    sie ist unverändert. Ein halb eingespielter Datenbestand wäre das schlechteste
    Ergebnis: Er sieht aus wie ein Bestand.
    """
    try:
        struktur = f_db.struktur_aus_json(zf.read("struktur.json"))
    except KeyError:
        raise BackupFehler("struktur.json fehlt — Archiv unvollständig") from None

    _schema_der_anwendung(bericht)

    pool, conn = _roh_verbindung()
    try:
        conn.rollback()
        cur = conn.cursor()
        try:
            cur.execute("SET session_replication_role = replica")
        except Exception:  # noqa: BLE001 — braucht erhöhte Rechte
            conn.rollback()
            bericht["warnungen"].append(
                "Fremdschlüssel konnten nicht ausgesetzt werden (fehlende Rechte); "
                "bei Verweisen zwischen Tabellen kann das Einspielen scheitern.")

        bericht["warnungen"] += f_db.struktur_herstellen(conn, struktur)

        for name in sorted(zf.namelist()):
            if not (name.startswith("db/") and name.endswith(".csv")):
                continue
            teile = name[len("db/"):-len(".csv")].split("/")
            if len(teile) != 2:
                bericht["warnungen"].append(f"Eintrag übergangen: {name}")
                continue
            schema, tabelle = teile
            if not _schema_gewollt(schema, umfang):
                bericht.setdefault("uebersprungen", []).append(f"{schema}.{tabelle}")
                continue
            bau = (struktur.get("schemata", {}).get(schema, {})
                   .get("tabellen", {}).get(tabelle))
            if not bau:
                bericht["warnungen"].append(
                    f"{schema}.{tabelle}: keine Strukturangabe im Archiv — übersprungen")
                continue
            spalten = [s["name"] for s in bau["spalten"]]
            zeilen = f_db.tabelle_einspielen(
                conn, schema, tabelle, spalten, zf.read(name), bericht["warnungen"])
            bericht["tabellen"] += 1
            bericht["zeilen"] += zeilen

        f_db.sequenzen_setzen(conn, struktur, bericht["warnungen"])

        try:
            cur.execute("SET session_replication_role = origin")
        except Exception:  # noqa: BLE001
            pass
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)


def _schema_der_anwendung(bericht: dict[str, Any]) -> None:
    """Die Anwendung ihr eigenes Schema anlegen lassen — **vor** den Daten.

    Das ist der Kern der Bauweise: Nicht das Archiv bestimmt die Struktur,
    sondern die laufende Version. In einer frischen Installation existiert noch
    keine Tabelle; der Warmup legt sie mit allen Migrationen an, und erst was er
    nicht erfasst (Unter-Schemata, die sich sonst beim ersten Zugriff selbst
    anlegen), wird anschließend aus dem Archiv ergänzt.

    Läuft in eigenen Transaktionen und **vor** der großen Einspiel-Transaktion:
    Die Migrationen nehmen den globalen DDL-Lock (``shared/db``), der bis zum
    Ende seiner Transaktion gilt.
    """
    try:
        from shared.warmup import warm_schemas

        ergebnis = warm_schemas()
        if ergebnis.get("fail"):
            bericht["warnungen"].append(
                f"{ergebnis['fail']} Modul(e) konnten ihr Schema nicht vorab anlegen — "
                "fehlende Tabellen werden aus dem Archiv ergänzt.")
    except Exception as e:  # noqa: BLE001 — der Restore soll daran nicht scheitern
        bericht["warnungen"].append(f"Schema-Vorlauf übersprungen ({e}).")


def _dateien_einspielen(zf: zipfile.ZipFile, bericht: dict[str, Any]) -> None:
    wurzel = daten_wurzel()
    wurzel.mkdir(parents=True, exist_ok=True)
    for name in zf.namelist():
        if not name.startswith("dateien/") or name.endswith("/"):
            continue
        rel = name[len("dateien/"):]
        ziel = f_dateien.ziel_pruefen(rel, wurzel)
        if ziel is None:
            bericht["warnungen"].append(f"Unsicherer Pfad im Archiv übergangen: {rel}")
            continue
        ziel.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(name) as quelle, open(ziel, "wb") as senke:
            while True:
                block = quelle.read(1024 * 256)
                if not block:
                    break
                senke.write(block)
        bericht["dateien"] += 1


def _konfig_einspielen(zf: zipfile.ZipFile, bericht: dict[str, Any]) -> None:
    """Konfiguration zurückschreiben — und das Sidecar **neu** berechnen.

    Zu jeder Konfiguration gehört ein ``.sha256``-Sidecar; passt es nicht zur
    Datei, startet die Suite nicht (fail-closed, ``shared/config_io``). Das
    Sidecar ist aber seit der Härtung ein **HMAC** über einen Schlüssel aus der
    Umgebung (``JWT_SECRET_KEY`` & Co., ``_integrity_key``) — der steht
    absichtlich in keinem Backup. Übernähme man das Sidecar aus dem Archiv,
    stünde auf der Zielinstallation eine gültige Konfiguration neben einer
    Prüfsumme, die dort niemand nachrechnen kann: Die Wiederherstellung meldete
    Erfolg und die Suite käme nicht mehr hoch. Deshalb wird es hier mit den
    Mitteln der Zielinstallation erzeugt.
    """
    ziel_ordner = Path(".")
    try:
        from ai_compliance_suite.config import DEFAULT_CONFIG_PATH
        ziel_ordner = Path(DEFAULT_CONFIG_PATH).parent
    except Exception:  # noqa: BLE001
        pass
    ziel_ordner.mkdir(parents=True, exist_ok=True)

    geschrieben: list[Path] = []
    for name in zf.namelist():
        if not name.startswith("config/") or name.endswith("/"):
            continue
        datei = Path(name).name
        # Sidecars aus dem Archiv werden absichtlich verworfen (siehe oben).
        if not datei or "/" in datei or ".." in datei or datei.endswith(".sha256"):
            continue
        ziel = ziel_ordner / datei
        ziel.write_bytes(zf.read(name))
        geschrieben.append(ziel)
        bericht["konfiguration"] += 1

    for pfad in geschrieben:
        sidecar_erneuern(pfad, bericht["warnungen"])


def sidecar_erneuern(pfad: Path, warnungen: list[str]) -> None:
    """Prüfsumme einer Konfigurationsdatei für **diese** Installation schreiben."""
    try:
        from shared.config_io import _compute_sidecar_value, _sidecar_path

        ziel = _sidecar_path(pfad)
        ziel.write_text(_compute_sidecar_value(pfad.read_bytes()) + "\n", encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        warnungen.append(
            f"Integritätsprüfsumme für {pfad.name} nicht erneuert ({e}) — falls die "
            "Suite nicht startet, die zugehörige .sha256-Datei löschen.")


def _wiederherstellen_format1(archiv: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """Altes Archiv (bis v8.0.4): SQLite-Dateien und Konfiguration zurückschreiben.

    Bewusst weiterhin möglich — es gibt solche Archive, und sie enthalten für
    Installationen aus der SQLite-Zeit echte Daten. Der Bericht sagt aber klar,
    dass der heutige Datenbestand davon unberührt bleibt.
    """
    bericht: dict[str, Any] = {
        "format": 1, "tabellen": 0, "zeilen": 0, "dateien": 0, "konfiguration": 0,
        "warnungen": [
            "Archiv im alten Format: Die PostgreSQL-Datenbank wurde NICHT "
            "verändert. Zurückgeschrieben wurden nur die SQLite-Dateien und die "
            "Konfiguration.",
        ],
    }
    wurzel = daten_wurzel()
    with archiv_oeffnen(archiv) as zf:
        for name in zf.namelist():
            if name.endswith("/"):
                continue
            if name.startswith("data/db/") and name.endswith((".sqlite", ".sqlite-wal", ".sqlite-shm")):
                ziel = f_dateien.ziel_pruefen(name[len("data/"):], wurzel)
                if ziel is None:
                    continue
                ziel.parent.mkdir(parents=True, exist_ok=True)
                ziel.write_bytes(zf.read(name))
                bericht["dateien"] += 1
            elif name.endswith(".config.json") and "/" not in name:
                _konfig_einzeln(zf, name, bericht)
    return bericht


def _konfig_einzeln(zf: zipfile.ZipFile, name: str, bericht: dict[str, Any]) -> None:
    """Eine Konfigurationsdatei aus einem Format-1-Archiv.

    Das mitgelieferte ``.sha256`` bleibt auch hier liegen — es gehört zur
    Umgebung der Quellinstallation, nicht zu dieser (siehe
    :func:`_konfig_einspielen`).
    """
    ziel_ordner = Path(".")
    try:
        from ai_compliance_suite.config import DEFAULT_CONFIG_PATH
        ziel_ordner = Path(DEFAULT_CONFIG_PATH).parent
    except Exception:  # noqa: BLE001
        pass
    ziel_ordner.mkdir(parents=True, exist_ok=True)
    ziel = ziel_ordner / Path(name).name
    ziel.write_bytes(zf.read(name))
    bericht["konfiguration"] += 1
    sidecar_erneuern(ziel, bericht["warnungen"])
