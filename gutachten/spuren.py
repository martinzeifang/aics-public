"""#2283 — Forensik: Spuren aus Untersuchungsberichten, Zeitleiste, Befund-Entwurf.

Die Kette nach ISO/IEC 27037/27042: **Asservat → Spur → Befund**. Eine Spur
ist eine einzelne, belegte Feststellung aus einem Untersuchungsbericht oder
aus eigener Untersuchung: was, wann, wo (Fundstelle), woraus (Artefakt,
Log), womit (Werkzeug + Version) und mit welchem Vorbehalt.

Eingänge (#2284), alle mit **Vorschau** — gespeichert wird erst, was der
Sachverständige geprüft und übernommen hat:

- **JSON** und **CSV** werden deterministisch gelesen (:func:`parse_json`,
  :func:`parse_csv`). Die Feldnamen variieren je Werkzeug; :data:`FELDER`
  nennt die Synonyme an **einer** Stelle.
- **PDF** liest die KI (:func:`prompt_pdf`), die Antwort geht durch denselben
  Leser wie JSON — zwei Leser wären zwei Regeln dafür, was eine Spur ist.

Die Vorbehalte eines Berichts („preliminary“, „insufficient evidence“) sind
Teil der Tatsache und gehen nicht verloren: Sie stehen an der Spur und im
Befund-Entwurf.

Die Zeitleiste (#2286) wird beim Lesen aus Spuren und MACB-Stempeln gerechnet,
nicht kopiert.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shared import db as _sdb
from shared.ki_json_liste import lies_liste, teile_text

ARTEN = ("ereignis", "feststellung", "artefakt", "luecke")
ART_LABEL = {"ereignis": "Ereignis", "feststellung": "Feststellung",
             "artefakt": "Artefakt/Beweisstück", "luecke": "Beweislücke"}
STATUS = ("offen", "verworfen")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS gerichtsgutachten_spuren (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    projekt_name     TEXT NOT NULL,
    dokument_id      INTEGER,
    asset_id         INTEGER,
    ref              TEXT NOT NULL DEFAULT '',
    art              TEXT NOT NULL DEFAULT 'feststellung',
    titel            TEXT NOT NULL DEFAULT '',
    beschreibung     TEXT NOT NULL DEFAULT '',
    zeitpunkt        TEXT NOT NULL DEFAULT '',
    zeitpunkt_roh    TEXT NOT NULL DEFAULT '',
    fundstelle       TEXT NOT NULL DEFAULT '',
    quelle           TEXT NOT NULL DEFAULT '',
    akteur           TEXT NOT NULL DEFAULT '',
    werkzeug_name    TEXT NOT NULL DEFAULT '',
    werkzeug_version TEXT NOT NULL DEFAULT '',
    konfidenz        TEXT NOT NULL DEFAULT '',
    vorbehalt        TEXT NOT NULL DEFAULT '',
    hash_wert        TEXT NOT NULL DEFAULT '',
    beweisfrage_id   INTEGER,
    befund_id        INTEGER,
    herkunft         TEXT NOT NULL DEFAULT 'manuell',
    status           TEXT NOT NULL DEFAULT 'offen',
    status_grund     TEXT NOT NULL DEFAULT '',
    erstellt_von     TEXT NOT NULL DEFAULT '',
    erstellt_am      TEXT NOT NULL DEFAULT (aics_now()),
    FOREIGN KEY (projekt_name) REFERENCES gerichtsgutachten(name) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_spuren_projekt ON gerichtsgutachten_spuren(projekt_name);
"""

#: Synonyme je Feld — Werkzeuge und Modelle benennen dasselbe verschieden.
FELDER: dict[str, tuple[str, ...]] = {
    "ref": ("ref", "id", "finding_id", "event_id", "nr", "nummer", "evidence_id"),
    "art": ("art", "typ", "type", "kind", "kategorie", "category"),
    "titel": ("titel", "title", "name", "summary", "zusammenfassung", "action", "aktion",
              "event", "ereignis", "finding", "headline"),
    "beschreibung": ("beschreibung", "description", "details", "detail", "text", "inhalt",
                     "message", "nachricht", "computation", "observation", "feststellung",
                     "excerpt", "auszug", "content"),
    "zeitpunkt": ("zeitpunkt", "timestamp", "time", "zeit", "datetime", "date", "datum",
                  "utc", "time_utc", "timestamp_utc", "occurred_at", "event_time", "@timestamp"),
    # „reference“ ist in FIA-Exporten die Fundstelle („auth.log:112“, „S. 3“), keine Kennung.
    "fundstelle": ("fundstelle", "reference", "location", "path", "pfad", "file", "datei", "page", "seite",
                   "fundort", "reference_location", "evidence_reference", "evidence_references"),
    "quelle": ("quelle", "source", "artifact", "artefakt", "log", "log_source", "datenquelle",
               "evidence", "beweismittel", "document", "dokument"),
    "akteur": ("akteur", "actor", "identity", "user", "benutzer", "account", "konto", "host",
               "hostname", "ip", "source_ip"),
    "werkzeug_name": ("werkzeug", "werkzeug_name", "tool", "tool_name", "software"),
    "werkzeug_version": ("werkzeug_version", "tool_version", "version"),
    "konfidenz": ("konfidenz", "confidence", "sicherheit", "certainty", "score"),
    "vorbehalt": ("vorbehalt", "caveat", "limitation", "einschraenkung", "einschränkung",
                  "constraint", "status", "note", "hinweis", "gap"),
    "hash_wert": ("hash", "sha256", "sha-256", "md5", "sha1", "hash_wert"),
}

#: Listen-Schlüssel eines Berichts → Art der Einträge darunter.
_LISTEN: dict[str, str] = {
    "spuren": "", "items": "", "eintraege": "", "einträge": "", "results": "",
    "findings": "feststellung", "befunde": "feststellung", "feststellungen": "feststellung",
    "technical_findings": "feststellung",
    "timeline": "ereignis", "events": "ereignis", "ereignisse": "ereignis",
    "zeitleiste": "ereignis", "activity": "ereignis", "observed_activity": "ereignis",
    "evidence": "artefakt", "artifacts": "artefakt", "artefakte": "artefakt",
    "evidence_inventory": "artefakt", "beweismittel": "artefakt",
    "gaps": "luecke", "evidence_gaps": "luecke", "limitations": "luecke",
    "luecken": "luecke", "lücken": "luecke",
}

_ART_SYNONYME = {
    "event": "ereignis", "timeline": "ereignis", "ereignis": "ereignis", "activity": "ereignis",
    "finding": "feststellung", "feststellung": "feststellung", "befund": "feststellung",
    "artifact": "artefakt", "artefakt": "artefakt", "evidence": "artefakt",
    "gap": "luecke", "luecke": "luecke", "lücke": "luecke", "limitation": "luecke",
}

MAX_FELD = 4000


def ensure(db_path: Path) -> None:
    from gutachten import gerichts_db as gdb
    gdb.ensure_db(db_path)
    con = _sdb.connect(db_path)
    try:
        con.executescript(_SCHEMA)
        con.commit()
    finally:
        con.close()


# ─────────────────────────────────────────────────────────
# Lesen: ein Eintrag → eine Spur
# ─────────────────────────────────────────────────────────

def _klein(r: dict[str, Any]) -> dict[str, Any]:
    return {str(k).strip().lower().replace(" ", "_"): v for k, v in r.items()}


def _text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return "; ".join(_text(x) for x in v if _text(x))
    if isinstance(v, dict):
        return "; ".join(f"{k}: {_text(x)}" for k, x in v.items() if _text(x))
    return str(v).strip()[:MAX_FELD]


def _wert(k: dict[str, Any], feld: str) -> str:
    for n in FELDER[feld]:
        if n in k and _text(k[n]):
            return _text(k[n])
    return ""


_FORMATE = ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z",
            "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M",
            "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y", "%Y-%m-%d")


def zeitpunkt_normieren(roh: str) -> tuple[str, bool]:
    """``(ISO-Text, mit_zeitzone)``. Ohne Zeitzone wird **nicht** UTC angenommen.

    Eine Zeitangabe ohne Zone als UTC auszugeben, wäre eine Behauptung, die
    der Bericht nicht macht — in einer Zeitleiste verschiebt sie Ereignisse um
    Stunden. Sie bleibt als lokale Angabe stehen und wird so gekennzeichnet.
    Nicht lesbare Angaben geben ``("", False)``; der Rohtext bleibt an der Spur.
    """
    s = (roh or "").strip()
    if not s:
        return "", False
    if re.fullmatch(r"\d{10}(\.\d+)?|\d{13}", s):            # Unix-Zeit (s oder ms)
        t = float(s) / (1000 if len(s) == 13 else 1)
        return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), True
    s2 = re.sub(r"\s*(UTC|GMT|Z)$", "+0000", s, flags=re.I)
    s2 = re.sub(r"([+-]\d\d):(\d\d)$", r"\1\2", s2)
    for f in _FORMATE:
        try:
            d = datetime.strptime(s2, f)
        except ValueError:
            continue
        if d.tzinfo is not None:
            return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), True
        if f in ("%d.%m.%Y", "%Y-%m-%d"):
            return d.strftime("%Y-%m-%d"), False
        return d.strftime("%Y-%m-%dT%H:%M:%S"), False
    return "", False


def spur_aus(eintrag: Any, *, art: str = "", vorgaben: dict[str, str] | None = None
             ) -> dict[str, Any] | None:
    """Ein Eintrag (Objekt oder Text) → Spur-Entwurf; ``None`` wenn leer."""
    if isinstance(eintrag, str):
        eintrag = {"beschreibung": eintrag}
    if not isinstance(eintrag, dict):
        return None
    k = _klein(eintrag)
    sp = {f: _wert(k, f) for f in FELDER}
    for f, v in (vorgaben or {}).items():
        if f == "vorbehalt" and v and sp["vorbehalt"] and v.lower() not in sp["vorbehalt"].lower():
            # Ein Vorbehalt des ganzen Berichts gilt zusätzlich zum eigenen.
            sp["vorbehalt"] = f"{sp['vorbehalt']}; Bericht: {v}"
        elif not sp.get(f) and v:
            sp[f] = f"Bericht: {v}" if f == "vorbehalt" else v
    if not sp["titel"]:
        # Ein Beweismittel-Eintrag trägt oft nur Datei und Hash — das ist eine Spur.
        erster = re.split(r"(?<=[.!?])\s", sp["beschreibung"], maxsplit=1)[0][:160]
        sp["titel"] = erster or sp["quelle"][:160] or sp["fundstelle"][:160]
    if not (sp["titel"] or sp["beschreibung"]):
        return None
    a = _ART_SYNONYME.get(sp.pop("art").lower(), "") or art
    if not a:
        a = "ereignis" if sp["zeitpunkt"] else "feststellung"
    sp["art"] = a
    sp["zeitpunkt_roh"] = sp["zeitpunkt"]
    sp["zeitpunkt"], sp["mit_zeitzone"] = zeitpunkt_normieren(sp["zeitpunkt_roh"])
    return sp


def _sammeln(obj: Any, art: str, vorgaben: dict[str, str], out: list[dict[str, Any]],
             tiefe: int = 0) -> None:
    if tiefe > 4:
        return
    if isinstance(obj, list):
        for x in obj:
            if isinstance(x, dict) and any(_klein(x).get(n) and isinstance(_klein(x)[n], list)
                                           for n in _LISTEN):
                _sammeln(x, art, vorgaben, out, tiefe + 1)
                continue
            sp = spur_aus(x, art=art, vorgaben=vorgaben)
            if sp:
                out.append(sp)
        return
    if not isinstance(obj, dict):
        return
    k = _klein(obj)
    # Berichtsweite Angaben (Werkzeug, Version) gelten für jeden Eintrag darunter.
    v = dict(vorgaben)
    # … ebenso ein Vorbehalt des ganzen Berichts („preliminary“): Er gilt für
    # jede einzelne Feststellung und darf beim Zerlegen nicht verloren gehen.
    for f in ("werkzeug_name", "werkzeug_version", "vorbehalt"):
        if not v.get(f):
            w = _wert(k, f)
            if w and not isinstance(k.get(f), (list, dict)):
                v[f] = w
    listen = [(n, k[n]) for n in k if n in _LISTEN and isinstance(k[n], list)]
    if listen:
        for n, liste in listen:
            _sammeln(liste, _LISTEN[n] or art, v, out, tiefe + 1)
        return
    for n, x in k.items():               # z. B. {"report": {...}} oder {"case": {...}}
        if isinstance(x, (dict, list)):
            _sammeln(x, art, v, out, tiefe + 1)
    if not out and tiefe == 0:
        sp = spur_aus(obj, art=art, vorgaben=vorgaben)
        if sp:
            out.append(sp)


def parse_json(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """JSON-Export eines Werkzeugs → Spur-Entwürfe. Wirft ``ValueError`` ohne JSON."""
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        # KI-Antworten (Fences, Vorrede) gehen über den gemeinsamen Leser.
        roh = lies_liste(text, lambda o: [o] if isinstance(o, dict) else o if isinstance(o, list) else None)
        obj = roh[0] if len(roh) == 1 else roh
    out: list[dict[str, Any]] = []
    _sammeln(obj, "", {}, out)
    return out, _warnungen(out)


def parse_csv(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """CSV mit Kopfzeile (``;`` ``,`` oder Tab) → Spur-Entwürfe."""
    text = (text or "").lstrip("\ufeff")
    if not text.strip():
        return [], ["Die Datei ist leer."]
    try:
        dialekt = csv.Sniffer().sniff(text[:4096], delimiters=";,\t")
    except csv.Error:
        dialekt = csv.excel
        dialekt.delimiter = ";" if text.count(";") > text.count(",") else ","
    leser = csv.DictReader(io.StringIO(text), dialect=dialekt)
    kopf = [str(h or "").strip().lower().replace(" ", "_") for h in (leser.fieldnames or [])]
    bekannt = {n for namen in FELDER.values() for n in namen}
    if not any(h in bekannt for h in kopf):
        raise ValueError("Keine bekannte Spalte in der Kopfzeile. Erwartet z. B. "
                         "titel/title, beschreibung/description, zeitpunkt/timestamp, "
                         "quelle/source.")
    out = [sp for r in leser if (sp := spur_aus({k: v for k, v in r.items() if k}))]
    w = _warnungen(out)
    unbekannt = [h for h in kopf if h and h not in bekannt]
    if unbekannt:
        w.append("Nicht zugeordnete Spalten (nicht übernommen): " + ", ".join(unbekannt[:12]))
    return out, w


def _warnungen(spuren: list[dict[str, Any]]) -> list[str]:
    w = []
    ohne_zone = sum(1 for s in spuren if s["zeitpunkt"] and not s["mit_zeitzone"]
                    and "T" in s["zeitpunkt"])
    unlesbar = sum(1 for s in spuren if s["zeitpunkt_roh"] and not s["zeitpunkt"])
    if ohne_zone:
        w.append(f"{ohne_zone} Zeitangabe(n) ohne Zeitzone — nicht als UTC angenommen; "
                 "bitte die Zeitzone der Quelle klären.")
    if unlesbar:
        w.append(f"{unlesbar} Zeitangabe(n) nicht lesbar — der Originaltext bleibt an der Spur.")
    return w


# ─────────────────────────────────────────────────────────
# PDF über die KI
# ─────────────────────────────────────────────────────────

SYSTEM_PDF = (
    "Du bist Assistent eines öffentlich bestellten IT-Sachverständigen. Du liest einen "
    "forensischen Untersuchungsbericht und gibst seine einzelnen Feststellungen "
    "strukturiert wieder. Du bewertest nicht, du ergänzt nichts, du schließt nicht. "
    "Antworte ausschließlich mit JSON."
)


def teile(text: str) -> list[str]:
    return teile_text(text) or [""]


def prompt_pdf(dateiname: str, teil: str, *, nr: int = 1, von: int = 1) -> str:
    from security_utils import add_untrusted_block
    zeilen = [
        f"Untersuchungsbericht „{dateiname}“ — Teil {nr} von {von}.",
        "",
        "Aufgabe: Gib JEDE einzelne Feststellung des Berichts als eigene Spur wieder:",
        "- Ereignisse der Zeitleiste (art \"ereignis\", mit Zeitpunkt wie im Bericht, inkl. Zeitzone)",
        "- technische Feststellungen/Berechnungen (art \"feststellung\")",
        "- ausgewertete Beweismittel/Artefakte mit Hash, falls genannt (art \"artefakt\")",
        "- benannte Beweislücken und Einschränkungen (art \"luecke\")",
        "",
        "Regeln:",
        "1. Nur was im Bericht steht. Nichts zusammenfassen, was verschiedene Zeitpunkte hat.",
        "2. Vorbehalte des Berichts (z. B. „preliminary“, „insufficient evidence“, "
        "Konfidenzangaben) gehören in \"vorbehalt\" bzw. \"konfidenz\" — nie weglassen.",
        "3. \"fundstelle\": Seite oder Abschnitt im Bericht (z. B. \"S. 3, Timeline preview\").",
        "4. Bezeichner, Hashes, IP-Adressen, Kontonamen und Zeitstempel wörtlich übernehmen.",
        "5. Sprache von titel/beschreibung: Deutsch; Fachbegriffe und Zitate im Original.",
        "6. Empfehlungen des Berichts sind KEINE Spuren und werden weggelassen.",
        "",
        "Format:",
        '{"spuren": [{"art": "ereignis|feststellung|artefakt|luecke", "ref": "", '
        '"titel": "", "beschreibung": "", "zeitpunkt": "", "fundstelle": "", '
        '"quelle": "", "akteur": "", "werkzeug": "", "werkzeug_version": "", '
        '"konfidenz": "", "vorbehalt": "", "hash": ""}]}',
        "",
    ]
    add_untrusted_block(zeilen, "Untersuchungsbericht", teil, max_len=20000)
    return "\n".join(zeilen)


def parse_ki(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    spuren, w = parse_json(text)
    return spuren, w


def zusammenfuehren(listen: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Mehrere Teile → eine Liste; exakte Wiederholungen an Teilgrenzen fallen weg."""
    gesehen, out = set(), []
    for liste in listen:
        for s in liste:
            k = (s.get("art"), s.get("zeitpunkt_roh"), re.sub(r"\W+", "", str(s.get("titel", "")).lower())[:80])
            if k in gesehen:
                continue
            gesehen.add(k)
            out.append(s)
    return out


# ─────────────────────────────────────────────────────────
# Speichern / Lesen
# ─────────────────────────────────────────────────────────

_SPALTEN = ("ref", "art", "titel", "beschreibung", "zeitpunkt", "zeitpunkt_roh", "fundstelle",
            "quelle", "akteur", "werkzeug_name", "werkzeug_version", "konfidenz", "vorbehalt",
            "hash_wert", "beweisfrage_id")


def _sauber(sp: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for f in _SPALTEN:
        if f == "beweisfrage_id":
            v = sp.get(f)
            out[f] = int(v) if str(v or "").strip().isdigit() else None
        else:
            out[f] = _text(sp.get(f))
    if out["art"] not in ARTEN:
        out["art"] = "feststellung"
    if out["zeitpunkt_roh"] and not out["zeitpunkt"]:
        out["zeitpunkt"] = zeitpunkt_normieren(out["zeitpunkt_roh"])[0]
    elif out["zeitpunkt"] and not out["zeitpunkt_roh"]:
        out["zeitpunkt_roh"] = out["zeitpunkt"]
        out["zeitpunkt"] = zeitpunkt_normieren(out["zeitpunkt"])[0] or out["zeitpunkt"]
    return out


def speichern_viele(db_path: Path, projekt_name: str, spuren: list[dict[str, Any]], *,
                    dokument_id: int | None, asset_id: int | None, herkunft: str,
                    erstellt_von: str) -> list[int]:
    ensure(db_path)
    con = _sdb.connect(db_path)
    ids: list[int] = []
    try:
        for sp in spuren:
            s = _sauber(sp)
            if not (s["titel"] or s["beschreibung"]):
                continue
            cur = con.execute(
                f"""INSERT INTO gerichtsgutachten_spuren
                    (projekt_name, dokument_id, asset_id, herkunft, erstellt_von, {", ".join(_SPALTEN)})
                    VALUES (?, ?, ?, ?, ?, {", ".join("?" * len(_SPALTEN))}) RETURNING id""",
                (projekt_name, dokument_id, asset_id, herkunft, erstellt_von,
                 *[s[f] for f in _SPALTEN]))
            ids.append(int(cur.lastrowid))   # die DB-Schicht nimmt RETURNING selbst ab
        con.commit()
        return ids
    finally:
        con.close()


def liste(db_path: Path, projekt_name: str) -> list[dict[str, Any]]:
    ensure(db_path)
    con = _sdb.connect(db_path)
    try:
        rows = con.execute(
            "SELECT * FROM gerichtsgutachten_spuren WHERE projekt_name=? "
            "ORDER BY CASE WHEN zeitpunkt='' THEN 1 ELSE 0 END, zeitpunkt, id",
            (projekt_name,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def hole(db_path: Path, sid: int) -> dict[str, Any] | None:
    ensure(db_path)
    con = _sdb.connect(db_path)
    try:
        r = con.execute("SELECT * FROM gerichtsgutachten_spuren WHERE id=?", (int(sid),)).fetchone()
        return dict(r) if r else None
    finally:
        con.close()


def aendern(db_path: Path, sid: int, daten: dict[str, Any]) -> None:
    """Teil-Update: nur genannte Felder (#1805/#2278)."""
    ensure(db_path)
    alt = hole(db_path, sid)
    if not alt:
        raise KeyError(sid)
    neu = {**{f: alt.get(f) for f in _SPALTEN}, **{f: daten[f] for f in _SPALTEN if f in daten}}
    if "zeitpunkt" in daten and "zeitpunkt_roh" not in daten:
        neu["zeitpunkt_roh"] = ""          # neu eingegeben: aus der Eingabe normieren
    s = _sauber(neu)
    setz = {f: s[f] for f in _SPALTEN}
    if "status" in daten:
        st = str(daten.get("status") or "offen")
        setz["status"] = st if st in STATUS else "offen"
        setz["status_grund"] = _text(daten.get("status_grund"))
    con = _sdb.connect(db_path)
    try:
        con.execute(f"UPDATE gerichtsgutachten_spuren SET {', '.join(f'{k}=?' for k in setz)} "
                    "WHERE id=?", (*setz.values(), int(sid)))
        con.commit()
    finally:
        con.close()


def loeschen(db_path: Path, sid: int) -> None:
    ensure(db_path)
    con = _sdb.connect(db_path)
    try:
        con.execute("DELETE FROM gerichtsgutachten_spuren WHERE id=?", (int(sid),))
        con.commit()
    finally:
        con.close()


def mit_befund_verknuepfen(db_path: Path, projekt_name: str, ids: list[int], befund_id: int) -> int:
    ensure(db_path)
    con = _sdb.connect(db_path)
    try:
        n = 0
        for i in ids:
            cur = con.execute("UPDATE gerichtsgutachten_spuren SET befund_id=? "
                              "WHERE id=? AND projekt_name=?", (int(befund_id), int(i), projekt_name))
            n += cur.rowcount or 0
        con.commit()
        return n
    finally:
        con.close()


# ─────────────────────────────────────────────────────────
# Befund-Entwurf (#2285) — deterministisch, ohne KI
# ─────────────────────────────────────────────────────────

def _esc(s: str) -> str:
    import html
    return html.escape(s or "")


def befund_entwurf(spuren: list[dict[str, Any]], *, quelle_titel: str = "") -> dict[str, Any]:
    """Ausgewählte Spuren → Entwurf für das Befund-Formular (wird dort bearbeitet).

    Die Spuren sind Anknüpfungstatsachen aus fremder Untersuchung (§ 407a ZPO):
    Der Entwurf gibt sie als Wiedergabe mit Fundstelle wieder, die Vorbehalte
    stehen ausdrücklich dabei.
    """
    if not spuren:
        raise ValueError("Keine Spuren ausgewählt.")
    sp = sorted(spuren, key=lambda s: (s.get("zeitpunkt") or "~", s.get("id") or 0))
    titel = sp[0]["titel"] if len(sp) == 1 else f"{sp[0]['titel']} (+{len(sp) - 1} weitere Spuren)"
    teile_html = []
    if quelle_titel:
        teile_html.append(f"<p>Laut Untersuchungsbericht „{_esc(quelle_titel)}“:</p>")
    teile_html.append("<ul>")
    for s in sp:
        kopf = " · ".join(x for x in (s.get("zeitpunkt_roh") or s.get("zeitpunkt"),
                                      s.get("akteur"), s.get("quelle")) if x)
        zeile = f"<strong>{_esc(s['titel'])}</strong>"
        if kopf:
            zeile += f" ({_esc(kopf)})"
        if s.get("beschreibung") and s["beschreibung"] != s["titel"]:
            zeile += f": {_esc(s['beschreibung'])}"
        if s.get("hash_wert"):
            zeile += f" — Hash <code>{_esc(s['hash_wert'])}</code>"
        if s.get("fundstelle"):
            zeile += f" [Fundstelle: {_esc(s['fundstelle'])}]"
        if s.get("vorbehalt") or s.get("konfidenz"):
            v = "; ".join(x for x in (s.get("vorbehalt"), s.get("konfidenz") and
                                      f"Konfidenz {s['konfidenz']}") if x)
            zeile += f" <em>Vorbehalt: {_esc(v)}</em>"
        teile_html.append(f"<li>{zeile}</li>")
    teile_html.append("</ul>")
    werkzeuge = [s for s in sp if s.get("werkzeug_name")]
    zeiten = sorted(s["zeitpunkt"][:10] for s in sp if s.get("zeitpunkt"))
    assets = sorted({int(s["asset_id"]) for s in sp if s.get("asset_id")})
    bf = [s.get("beweisfrage_id") for s in sp if s.get("beweisfrage_id")]
    return {
        "titel": titel[:200],
        "beschreibung_text": "".join(teile_html),
        "methode": "dokumentenauswertung",
        "werkzeug_name": werkzeuge[0]["werkzeug_name"] if werkzeuge else "",
        "werkzeug_version": werkzeuge[0].get("werkzeug_version", "") if werkzeuge else "",
        "erhebung_datum": zeiten[0] if zeiten else "",
        "asset_ids": assets,
        "beweisfrage_id": max(set(bf), key=bf.count) if bf else None,
        "spur_ids": [int(s["id"]) for s in sp if s.get("id")],
    }


# ─────────────────────────────────────────────────────────
# Zeitleiste (#2286) — beim Lesen gerechnet
# ─────────────────────────────────────────────────────────

_MACB = (("modified_at", "M", "geändert (Inhalt)"), ("accessed_at", "A", "zugegriffen"),
         ("changed_at", "C", "Metadaten geändert"), ("born_at", "B", "erzeugt"))


def zeitleiste(db_path: Path, projekt_name: str) -> dict[str, Any]:
    from gutachten import forensik
    eintraege: list[dict[str, Any]] = []
    ohne_zeit = 0
    for s in liste(db_path, projekt_name):
        if s["status"] == "verworfen":
            continue
        if not s["zeitpunkt"]:
            ohne_zeit += 1 if s["art"] == "ereignis" else 0
            continue
        eintraege.append({
            "zeitpunkt": s["zeitpunkt"], "zeitpunkt_roh": s["zeitpunkt_roh"],
            "mit_zeitzone": s["zeitpunkt"].endswith("Z"),
            "art": s["art"], "titel": s["titel"], "akteur": s["akteur"],
            "quelle": s["quelle"], "fundstelle": s["fundstelle"], "vorbehalt": s["vorbehalt"],
            "herkunft": "spur", "spur_id": s["id"], "befund_id": s["befund_id"],
        })
    for m in forensik.list_macb(db_path, projekt_name):
        for feld, kz, text in _MACB:
            roh = str(m.get(feld) or "").strip()
            if not roh:
                continue
            iso, zone = zeitpunkt_normieren(roh)
            eintraege.append({
                "zeitpunkt": iso or roh, "zeitpunkt_roh": roh, "mit_zeitzone": zone,
                "art": "macb", "titel": f"[{kz}] {m['datei_pfad']} — {text}", "akteur": "",
                "quelle": "Dateisystem-Zeitstempel", "fundstelle": m["datei_pfad"],
                "vorbehalt": "Timestomping-Verdacht: Zeitstempel identisch"
                             if m.get("timestomping_risk") else "",
                "herkunft": "macb", "macb_id": m["id"],
            })
    eintraege.sort(key=lambda e: (e["zeitpunkt"], e["titel"]))
    return {"eintraege": eintraege, "ereignisse_ohne_zeit": ohne_zeit,
            "ohne_zeitzone": sum(1 for e in eintraege if not e["mit_zeitzone"]
                                 and "T" in e["zeitpunkt"])}
