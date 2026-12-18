"""#2218/#2220/#2217 — AES wird wirklich gebunden, externe Vorgänge sind bedienbar.

**Warum diese Tests über Registry und REST gehen:** Bis #2218 waren alle
Signatur-Tests grün, obwohl AES in der Anwendung **nie** signieren konnte. Der
S4-Test baute ``LokalAnbieter(zertifikat=signer)`` direkt — er umging die
Registry, also genau den Weg, den die Anwendung nimmt; dort entstand der Anbieter
immer **ohne** Zertifikat. Ein Test, der sein eigenes Setup prüft, statt den
echten Pfad, ist eine Behauptung (dieselbe Lehre wie #2208).

* #2218 — Zertifikat erzeugen → in der Config wählen → AES über REST signieren →
  die Verifikation findet eine **eingebettete** Signatur.
* #2220 — Status eines externen Vorgangs per Knopf abrufen; ohne Webhook bliebe
  er sonst dauerhaft „ausstehend". Anbieterfehler kommen als 502 mit Grund statt
  als nackter 500.
* #2217 — Die Config-Prüfung weist Unbekanntes ab; ein leeres Geheimnisfeld
  überschreibt keine gespeicherten Zugangsdaten.
"""
from __future__ import annotations

import base64
import io

import pytest


def _pdf() -> bytes:
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(100, 750, "Signatur-Test #2218")
    c.save()
    return b.getvalue()


def _b64(daten: bytes) -> str:
    return base64.b64encode(daten).decode("ascii")


@pytest.fixture
def cfg_tmp(tmp_path, monkeypatch):
    """Die Signatur-Config in eine tmp-Datei umleiten.

    ``konfig.CONFIG_PFAD`` zu patchen wirkt **nicht**: ``lade(pfad=CONFIG_PFAD)``
    bindet den Default beim Definieren. Die Modul-Funktionen werden dagegen zur
    Aufrufzeit aufgelöst — also werden sie umgeleitet. So schreibt kein Test die
    ``signatur.config.json`` im Arbeitsverzeichnis.
    """
    from shared.signatur import konfig

    pfad = tmp_path / "signatur.config.json"
    orig_lade, orig_speichere = konfig.lade, konfig.speichere
    monkeypatch.setattr(konfig, "lade", lambda p=pfad: orig_lade(p))
    monkeypatch.setattr(konfig, "speichere",
                        lambda cfg, p=pfad: orig_speichere(cfg, p))
    return pfad


def _lokal_im_katalog() -> dict:
    from shared.signatur import registry

    return next(a for a in registry.faehigkeiten_katalog() if a["name"] == "lokal")


def _waehle_aes_zertifikat(zid) -> None:
    from shared.signatur import konfig

    cfg = konfig.lade()
    cfg.setdefault("anbieter", {})["lokal"] = {"zertifikat_id": zid}
    konfig.speichere(cfg)


# ── #2221: die Spalte, ohne die kein externer Start ging ─────────────────────

def test_beta1_tabelle_bekommt_anbieter_referenz_nachgezogen(pg):
    """Den Upgrade-Pfad beta.1 → heute nachbauen.

    ``signatur_dokumente`` entstand in S1 **ohne** ``anbieter_referenz``; die
    Spalte kam später nur ins Inline-Schema. ``CREATE TABLE IF NOT EXISTS``
    ergänzt eine bestehende Tabelle nicht — auf Dev/Test fehlte sie, und jeder
    externe Signaturstart brach mit ``UndefinedColumn`` ab. Der Idempotenz-Wächter
    (#1771) findet das nicht: Der Stand ist bei jedem Lauf gleich falsch.
    """
    from shared import db as shared_db
    from shared.signatur import db as sdb

    sdb.ensure_db(sdb.DB_PATH)
    con = sdb._connect(sdb.DB_PATH)
    try:
        con.execute("ALTER TABLE signatur_dokumente DROP COLUMN IF EXISTS "
                    "anbieter_referenz")
        con.commit()
    finally:
        con.close()

    # Wie ein Prozessstart: ohne DDL-Cache, sonst prüfte der Test den Cache.
    shared_db._ensured_ddl.clear()
    shared_db._ensured_scripts.clear()
    sdb.ensure_db(sdb.DB_PATH)
    assert "anbieter_referenz" in _spalten_dokumente()


def _spalten_dokumente() -> set[str]:
    from shared.signatur import db as sdb

    con = sdb._connect(sdb.DB_PATH)
    try:
        return {str(r[0]) for r in con.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'signatur' AND table_name = 'signatur_dokumente'"
        ).fetchall()}
    finally:
        con.close()


def test_frische_datenbank_bekommt_die_spalte_aus_dem_create(pg, monkeypatch):
    """Die andere Hälfte der Regel (#1771): Eine **frische** Datenbank bekommt
    die Spalte aus dem ``CREATE`` — nicht erst aus der Migration.

    Als Verhaltenstest, nicht als Quelltextsuche: Eine Suche nach dem Namen in
    ``ensure_db`` bliebe grün, wenn nur ein Kommentar ihn nennt (#1834).
    """
    from shared import db as shared_db
    from shared.signatur import db as sdb

    sdb.ensure_db(sdb.DB_PATH)
    monkeypatch.setattr(sdb, "_COLUMN_MIGRATIONS", {})  # nur das CREATE wirkt
    con = sdb._connect(sdb.DB_PATH)
    try:
        con.execute("DROP TABLE IF EXISTS signatur_dokumente CASCADE")
        con.commit()
    finally:
        con.close()
    shared_db._ensured_ddl.clear()
    shared_db._ensured_scripts.clear()
    sdb.ensure_db(sdb.DB_PATH)
    assert "anbieter_referenz" in _spalten_dokumente()


# ── #2218: das AES-Zertifikat erreicht den Anbieter ──────────────────────────

def test_ohne_gewaehltes_zertifikat_nur_ses(cfg_tmp):
    lokal = _lokal_im_katalog()
    assert lokal["verfuegbar"] is True
    assert lokal["stufen"] == ["SES"]
    assert lokal["hinweis"] == ""


def test_gewaehltes_zertifikat_macht_aes_verfuegbar(cfg_tmp, pg):
    from shared.signatur import db as sdb, zertifikate

    zid = zertifikate.erzeuge_haus_ca(sdb.DB_PATH, name="pytest Haus",
                                      organisation="pytest")
    _waehle_aes_zertifikat(zid)
    lokal = _lokal_im_katalog()
    assert "AES" in lokal["stufen"], lokal
    assert lokal["hinweis"] == ""


def test_fehlendes_zertifikat_ses_bleibt_mit_hinweis(cfg_tmp, pg):
    """Ein kaputtes Zertifikat darf die Versiegelung (SES) nicht mitnehmen."""
    _waehle_aes_zertifikat(987654)
    lokal = _lokal_im_katalog()
    assert lokal["verfuegbar"] is True
    assert lokal["stufen"] == ["SES"]
    assert "AES nicht verfügbar" in lokal["hinweis"]


def test_deaktiviertes_zertifikat_signiert_nicht_und_ist_reversibel(cfg_tmp, pg):
    from shared.signatur import db as sdb, zertifikate

    db = sdb.DB_PATH
    zid = zertifikate.erzeuge_haus_ca(db, name="pytest Deaktiv")
    zertifikate.setze_aktiv(db, zid, False)
    with pytest.raises(ValueError, match="deaktiviert"):
        zertifikate.signer_fuer(db, zid)
    _waehle_aes_zertifikat(zid)
    assert "deaktiviert" in _lokal_im_katalog()["hinweis"]

    # Die Liste zeigt nur aktive; die Verwaltung sieht auch das deaktivierte.
    assert all(z["id"] != zid for z in zertifikate.liste(db))
    assert any(z["id"] == zid for z in zertifikate.liste(db, mit_inaktiven=True))
    assert zertifikate.hole(db, zid)["aktiv"] in (0, False)

    zertifikate.setze_aktiv(db, zid, True)
    assert zertifikate.signer_fuer(db, zid) is not None
    assert "AES" in _lokal_im_katalog()["stufen"]


def test_aes_rundlauf_ueber_rest_bettet_signatur_ein(client, auth_headers, cfg_tmp, pg):
    """Der Weg, den ein Anwender nimmt — und der bis #2218 mit 400 endete."""
    r = client.post("/api/signatur/zertifikate/haus-ca", headers=auth_headers,
                    json={"name": "pytest REST", "organisation": "pytest"})
    assert r.status_code == 201, r.json
    zid = r.json["zertifikat_id"]

    r = client.put("/api/signatur/config", headers=auth_headers,
                   json={"anbieter": {"lokal": {"zertifikat_id": zid}}})
    assert r.status_code == 200, r.json
    assert r.json["anbieter"]["lokal"]["zertifikat_id"] == zid

    kat = client.get("/api/signatur/anbieter", headers=auth_headers).json["anbieter"]
    assert "AES" in next(a for a in kat if a["name"] == "lokal")["stufen"]

    r = client.post("/api/signatur/vorgaenge", headers=auth_headers, json={
        "dokument_b64": _b64(_pdf()), "stufe": "AES", "titel": "AES-REST",
        "projekt_name": "pytest-aes"})
    assert r.status_code == 201, r.json
    dok_id = r.json["id"]
    r = client.post(f"/api/signatur/vorgaenge/{dok_id}/signieren", headers=auth_headers)
    assert r.status_code == 200, r.json
    assert r.json["status"] == "signiert"

    signiert = client.get(f"/api/signatur/vorgaenge/{dok_id}/dokument",
                          headers=auth_headers).data
    assert signiert.startswith(b"%PDF")
    v = client.post("/api/signatur/verifizieren", headers=auth_headers,
                    json={"dokument_b64": _b64(signiert)}).json
    assert v["intakt"] is True, v
    assert v["stufe"] != "unbekannt", v
    assert "Keine eingebettete Signatur gefunden." not in v["hinweise"]

    # Abwählen → wieder nur SES (der Schlüssel verschwindet aus der Config).
    r = client.put("/api/signatur/config", headers=auth_headers,
                   json={"anbieter": {"lokal": {"zertifikat_id": None}}})
    assert r.status_code == 200
    assert "zertifikat_id" not in r.json["anbieter"].get("lokal", {})
    kat = client.get("/api/signatur/anbieter", headers=auth_headers).json["anbieter"]
    assert next(a for a in kat if a["name"] == "lokal")["stufen"] == ["SES"]


# ── #2217: Feld-Schema für die Verwaltungsoberfläche ─────────────────────────

def _gelesene_felder(cls) -> set[str]:
    """Felder, die ``aus_config`` (entlang der MRO) tatsächlich liest — per AST.

    Nicht per Textsuche: Ein Kommentar, der ``acfg.get("x")`` zitiert, soll den
    Wächter weder befriedigen noch brechen (#1834).
    """
    import ast
    import inspect
    import textwrap

    felder: set[str] = set()
    for klasse in cls.__mro__:
        fn = klasse.__dict__.get("aus_config")
        if fn is None:
            continue
        fn = getattr(fn, "__func__", fn)
        for knoten in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(fn)))):
            if not isinstance(knoten, ast.Call) or not isinstance(knoten.func, ast.Attribute):
                continue
            f = knoten.func
            if (f.attr == "get" and isinstance(f.value, ast.Name) and f.value.id == "acfg"
                    and knoten.args and isinstance(knoten.args[0], ast.Constant)):
                felder.add(knoten.args[0].value)
            if (f.attr == "geheimnis" and len(knoten.args) >= 2
                    and isinstance(knoten.args[1], ast.Constant)):
                felder.add(knoten.args[1].value)
    felder.discard("aktiv")  # der Schalter hat in der Oberfläche einen eigenen Platz
    return felder


def test_konfig_schema_haelt_adapter_und_oberflaeche_zusammen():
    """Die Oberfläche baut ihre Eingabefelder aus dem Schema — fehlt dort ein
    Feld, das der Adapter liest, kann es niemand eingeben; steht ein Geheimnis
    nicht in ``SENSITIVE_FELDER``, läge es **im Klartext** in der Config."""
    import importlib

    from shared.signatur import konfig, registry

    schema = registry.konfig_schema()
    assert set(schema) == set(registry.STANDARD_LADER) - {"lokal"}
    for name, (modul, klasse) in registry._KONFIGURIERBAR.items():
        cls = getattr(importlib.import_module(modul), klasse)
        keys = {f["key"] for f in schema[name]["felder"]}
        fehlt = _gelesene_felder(cls) - keys
        assert not fehlt, f"{name}: aus_config liest {sorted(fehlt)}, die Maske kennt sie nicht"
        assert schema[name]["anzeigename"] and schema[name]["anzeigename"] != name
        for f in schema[name]["felder"]:
            if f["geheim"]:
                assert f["key"] in konfig.SENSITIVE_FELDER, \
                    f"{name}.{f['key']} ist geheim, würde aber unverschlüsselt gespeichert"
            if f["key"] in konfig.SENSITIVE_FELDER:
                assert f["geheim"], f"{name}.{f['key']} würde als Klartextfeld angezeigt"


def test_jedes_konfigfeld_hat_eine_beschriftung_in_beiden_sprachen():
    """Die Maske beschriftet Server-Felder über ``signatur.admin.extern.feld.<key>``.

    Ohne Übersetzung stünde dort der rohe Schlüssel (``connect_secret``). Kommt
    an einem Adapter ein Feld dazu, wird dieser Test rot, bis beide Kataloge es
    kennen — die zweite Hälfte der Kette Adapter → Schema → Oberfläche.
    """
    import json
    import pathlib

    from shared.signatur import registry

    keys = {f["key"] for s in registry.konfig_schema().values() for f in s["felder"]}
    for sprache in ("de", "en"):
        katalog = json.loads(pathlib.Path(
            f"frontend/src/i18n/{sprache}/signatur.json").read_text(encoding="utf-8"))
        fehlt = keys - set(katalog["admin"]["extern"]["feld"])
        assert not fehlt, f"{sprache}: keine Beschriftung für {sorted(fehlt)}"


def test_signiertes_dokument_nicht_als_nackter_link():
    """#2219: Ein ``<a href="/api/…/dokument">`` schickt keinen Bearer → 401.

    Geprüft am kommentarfreien Text — der Kommentar, der die Reparatur erklärt,
    darf den Wächter weder befriedigen noch brechen (#1834).
    """
    import pathlib
    import re

    from tests.i18n_text import ohne_kommentare

    ansicht = ohne_kommentare(pathlib.Path(
        "frontend/src/views/signatur/SignaturView.vue").read_text(encoding="utf-8"))
    assert not re.search(r':?href="[^"]*(dokument|/api/signatur)', ansicht)
    assert "store.ladeDokument(" in ansicht

    store = ohne_kommentare(pathlib.Path(
        "frontend/src/stores/signatur.ts").read_text(encoding="utf-8"))
    rumpf = store.split("async function ladeDokument", 1)[1].split("\n  }\n", 1)[0]
    assert "responseType: 'blob'" in rumpf and "blobSpeichern(" in rumpf


def test_config_antwort_traegt_das_schema(client, auth_headers, cfg_tmp, pg):
    r = client.get("/api/signatur/config", headers=auth_headers)
    assert r.status_code == 200
    schema = r.json["schema"]
    assert {"dtrust_signme", "docusign", "adobe"} <= set(schema)
    geheim = {f["key"] for f in schema["docusign"]["felder"] if f["geheim"]}
    assert {"access_token", "integration_key", "connect_secret"} <= geheim
    # Auch die Antwort auf das Speichern trägt es (die Maske lädt daraus neu).
    r = client.put("/api/signatur/config", headers=auth_headers,
                   json={"default_anbieter": {"SES": "lokal"}})
    assert "schema" in r.json


@pytest.mark.parametrize("name, ohne, mit", [
    ("docusign", {"aktiv": True, "account_id": "acct"}, {"access_token": "tok"}),
    ("adobe", {"aktiv": True}, {"integration_key": "key"}),
    ("dtrust_signme", {"aktiv": True, "client_id": "cid"}, {"client_secret": "sec"}),
])
def test_aktiver_anbieter_ohne_zugangsdaten_ist_nicht_verfuegbar(cfg_tmp, name, ohne, mit):
    """„Verfügbar" heißt: kann einen Auftrag absetzen (#2217).

    Vorher galt ein aktivierter Anbieter auch ohne jede Zugangsdaten als
    verfügbar — die Verwaltung hätte „bereit" gezeigt, und der erste Start wäre
    am Anbieter gescheitert (die #1805-Klasse: grün, aber ohne Wirkung).
    """
    from shared.signatur import konfig, registry

    def eintrag():
        return next(a for a in registry.faehigkeiten_katalog() if a["name"] == name)

    cfg = konfig.lade()
    cfg["anbieter"][name].update(ohne)
    konfig.speichere(cfg)
    e = eintrag()
    assert e["verfuegbar"] is False
    assert "Zugangsdaten" in e["grund"]

    cfg = konfig.lade()
    cfg["anbieter"][name].update(mit)
    konfig.speichere(cfg)
    assert eintrag()["verfuegbar"] is True


# ── #2217: Config-Prüfung und Geheimnisse ────────────────────────────────────

@pytest.mark.parametrize("body, teil", [
    ({"default_anbieter": {"SES": "gibtsnicht"}}, "unbekannter Anbieter"),
    ({"default_anbieter": {"XES": "lokal"}}, "unbekannte Stufe"),
    ({"anbieter": {"fremd": {"aktiv": True}}}, "Unbekannter Anbieter"),
    ({"anbieter": {"lokal": {"zertifikat_id": 987654}}}, "existiert nicht"),
    ({"anbieter": {"lokal": {"zertifikat_id": "abc"}}}, "Nummer"),
    ({"firma_override": {"1": {"QES": "gibtsnicht"}}}, "unbekannter Anbieter"),
])
def test_config_pruefung_weist_unbekanntes_ab(client, auth_headers, cfg_tmp, pg,
                                              body, teil):
    r = client.put("/api/signatur/config", headers=auth_headers, json=body)
    assert r.status_code == 400, r.json
    assert teil in r.json["error"]


def test_leeres_geheimnis_ueberschreibt_keine_zugangsdaten(client, auth_headers,
                                                           cfg_tmp, pg):
    """Die Oberfläche zeigt Geheimnisse nie an — ein leeres Feld heißt „unverändert".

    Ohne diesen Schutz löschte das Speichern einer anderen Einstellung still die
    Zugangsdaten.
    """
    from shared.signatur import konfig

    r = client.put("/api/signatur/config", headers=auth_headers, json={
        "anbieter": {"dtrust_signme": {"client_id": "abc", "client_secret": "geheim-2217"}}})
    assert r.status_code == 200, r.json
    assert r.json["anbieter"]["dtrust_signme"]["client_secret_gesetzt"] is True

    for unveraendert in ("", "***", None):
        r = client.put("/api/signatur/config", headers=auth_headers, json={
            "anbieter": {"dtrust_signme": {"aktiv": False,
                                           "client_secret": unveraendert}}})
        assert r.status_code == 200, r.json
        assert r.json["anbieter"]["dtrust_signme"]["client_secret_gesetzt"] is True
        assert "geheim-2217" not in r.get_data(as_text=True)  # nie im Klartext
    assert konfig.geheimnis("dtrust_signme", "client_secret") == "geheim-2217"


def test_zugangsdaten_loeschen_ist_ein_eigener_ausdruecklicher_weg(
        client, auth_headers, cfg_tmp, pg, monkeypatch):
    """Weil „leer" nicht löschen heißt, ließ sich ein gespeichertes Geheimnis nie
    mehr entfernen — gefunden im zweiten Browser-Durchlauf (der Attrappen-Token
    des ersten lag noch da). Deaktivieren lässt es verschlüsselt liegen."""
    from shared import audit
    from shared.signatur import konfig, registry

    protokoll: list[dict] = []
    original = audit.audit_event

    def mitschreiben(aktion, **kw):
        protokoll.append({"aktion": aktion, **kw})
        return original(aktion, **kw)

    monkeypatch.setattr(audit, "audit_event", mitschreiben)

    r = client.put("/api/signatur/config", headers=auth_headers, json={"anbieter": {
        "docusign": {"aktiv": True, "account_id": "konto", "access_token": "geheim-x",
                     "connect_secret": "geheim-y"}}})
    assert r.status_code == 200, r.json
    assert next(a for a in registry.faehigkeiten_katalog()
                if a["name"] == "docusign")["verfuegbar"] is True

    r = client.put("/api/signatur/config", headers=auth_headers,
                   json={"anbieter": {"docusign": {"zugangsdaten_loeschen": True}}})
    assert r.status_code == 200, r.json
    ds = r.json["anbieter"]["docusign"]
    assert not ds.get("access_token_gesetzt") and not ds.get("connect_secret_gesetzt")
    assert "zugangsdaten_loeschen" not in ds          # Anweisung, keine Einstellung
    assert ds["account_id"] == "konto"                # Nicht-Geheimes bleibt
    assert konfig.geheimnis("docusign", "access_token") == ""
    eintrag = next(a for a in registry.faehigkeiten_katalog() if a["name"] == "docusign")
    assert eintrag["verfuegbar"] is False and "Zugangsdaten" in eintrag["grund"]

    # Revisionspfad: Feldnamen ja, Werte nie.
    cfg_ev = [p for p in protokoll if p["aktion"] == "signatur.config.geaendert"]
    assert cfg_ev, "Konfigurationsänderung ohne Revisionseintrag"
    assert cfg_ev[-1]["details"]["anbieter"]["docusign"]["zugangsdaten_geloescht"] == \
        ["access_token", "connect_secret"]
    assert "geheim-" not in repr(cfg_ev)


def test_leere_firmenzuordnung_wird_nicht_gespeichert(client, auth_headers, cfg_tmp, pg):
    r = client.put("/api/signatur/config", headers=auth_headers, json={
        "firma_override": {"7": {"QES": "", "AES": ""}, "8": {"QES": "dtrust_signme"}}})
    assert r.status_code == 200, r.json
    assert r.json["firma_override"] == {"8": {"QES": "dtrust_signme"}}


def test_zertifikat_deaktivieren_ueber_rest(client, auth_headers, cfg_tmp, pg):
    zid = client.post("/api/signatur/zertifikate/haus-ca", headers=auth_headers,
                      json={"name": "pytest REST deaktiv"}).json["zertifikat_id"]
    r = client.put(f"/api/signatur/zertifikate/{zid}/aktiv", headers=auth_headers,
                   json={"aktiv": False})
    assert r.status_code == 200, r.json
    ids = [z["id"] for z in client.get("/api/signatur/zertifikate",
                                       headers=auth_headers).json]
    assert zid not in ids
    ids_alle = [z["id"] for z in client.get("/api/signatur/zertifikate?alle=1",
                                            headers=auth_headers).json]
    assert zid in ids_alle
    assert client.put(f"/api/signatur/zertifikate/{zid}/aktiv", headers=auth_headers,
                      json={}).status_code == 400
    assert client.put("/api/signatur/zertifikate/987654/aktiv", headers=auth_headers,
                      json={"aktiv": True}).status_code == 400


# ── #2220: externer Ablauf — Signier-Link, Status abrufen, Fehler mit Grund ──

def _fake_anbieter(*, start_fehler=None, status_fehler=None, status="signiert"):
    from shared.signatur.anbieter.basis import (AnbieterAuftrag, AnbieterStatus,
                                                Faehigkeiten, SignaturAnbieter)
    from shared.signatur.modell import Stufe

    signiert = _pdf()

    class _Fake(SignaturAnbieter):
        name = "fake"

        def faehigkeiten(self):
            return Faehigkeiten(stufen=frozenset({Stufe.QES}), extern=True,
                                asynchron=True, anzeigename="Fake-TSP")

        def auftrag_anlegen(self, dokument, unterzeichner, *, stufe, titel="", **o):
            if start_fehler:
                raise start_fehler
            return AnbieterAuftrag(anbieter="fake", referenz="REF-2220",
                                   signier_url="https://fake.example/sign/REF-2220")

        def status(self, auftrag):
            if status_fehler:
                raise status_fehler
            return AnbieterStatus(status=status)

        def signiertes_dokument(self, auftrag):
            return signiert

    return _Fake


@pytest.fixture
def mit_fake(monkeypatch):
    """Registry um einen externen Fake-Anbieter erweitern (keine echten TSP-Zugänge)."""
    from shared.signatur import registry

    def setze(**kw):
        klasse = _fake_anbieter(**kw)
        monkeypatch.setattr(registry, "STANDARD_LADER",
                            {"lokal": registry._lade_lokal, "fake": klasse})
    return setze


def _externer_vorgang(client, auth_headers) -> int:
    r = client.post("/api/signatur/vorgaenge", headers=auth_headers, json={
        "dokument_b64": _b64(_pdf()), "stufe": "QES", "anbieter": "fake",
        "titel": "Extern #2220", "projekt_name": "pytest-extern"})
    assert r.status_code == 201, r.json
    return r.json["id"]


def test_extern_start_liefert_signier_link_und_status_abruf_schliesst_ab(
        client, auth_headers, cfg_tmp, pg, mit_fake):
    mit_fake()
    dok_id = _externer_vorgang(client, auth_headers)

    # Ohne Zustimmung kein Versand (unverändert fail-closed).
    assert client.post(f"/api/signatur/vorgaenge/{dok_id}/extern-starten",
                       headers=auth_headers, json={}).status_code == 428

    r = client.post(f"/api/signatur/vorgaenge/{dok_id}/extern-starten",
                    headers=auth_headers, json={"confirmed": True})
    assert r.status_code == 200, r.json
    assert r.json["signier_url"] == "https://fake.example/sign/REF-2220"
    assert r.json["status"] == "ausstehend"

    r = client.post(f"/api/signatur/vorgaenge/{dok_id}/status-abrufen",
                    headers=auth_headers)
    assert r.status_code == 200, r.json
    assert r.json["status"] == "signiert"
    assert r.json["geaendert"] is True

    d = client.get(f"/api/signatur/vorgaenge/{dok_id}", headers=auth_headers).json
    signiert_ev = [e for e in d["ereignisse"] if e["ereignis"] == "status.signiert"]
    # Den Übergang macht der Anbieter; ausgelöst hat ihn eine Person — beides lesbar.
    assert signiert_ev and signiert_ev[-1]["akteur"].startswith("poll")
    assert client.get(f"/api/signatur/vorgaenge/{dok_id}/dokument",
                      headers=auth_headers).data.startswith(b"%PDF")

    # Ein abgeschlossener Vorgang ändert sich nicht mehr.
    r = client.post(f"/api/signatur/vorgaenge/{dok_id}/status-abrufen",
                    headers=auth_headers)
    assert r.status_code == 200 and r.json["geaendert"] is False


def _netzfehler():
    import requests

    return requests.exceptions.ConnectionError("Verbindung abgelehnt")


@pytest.mark.parametrize("fehler, teil", [
    (RuntimeError("DocuSign-Envelope ohne envelopeId: HTTP 401"), "meldet einen Fehler"),
    ("netz", "nicht erreichbar"),
])
def test_anbieterfehler_beim_start_ist_502_mit_grund(client, auth_headers, cfg_tmp,
                                                    pg, mit_fake, fehler, teil):
    """Vorher ein nackter 500 „Interner Serverfehler" — der Admin las nie, was falsch war."""
    mit_fake(start_fehler=_netzfehler() if fehler == "netz" else fehler)
    dok_id = _externer_vorgang(client, auth_headers)
    r = client.post(f"/api/signatur/vorgaenge/{dok_id}/extern-starten",
                    headers=auth_headers, json={"confirmed": True})
    assert r.status_code == 502, r.json
    assert teil in r.json["error"]
    assert r.json["code"] == "signatur-anbieter-fehler"


def test_anbieterfehler_beim_status_abruf_ist_502(client, auth_headers, cfg_tmp, pg,
                                                  mit_fake):
    mit_fake(status_fehler=RuntimeError("HTTP 503"))
    dok_id = _externer_vorgang(client, auth_headers)
    assert client.post(f"/api/signatur/vorgaenge/{dok_id}/extern-starten",
                       headers=auth_headers, json={"confirmed": True}).status_code == 200
    r = client.post(f"/api/signatur/vorgaenge/{dok_id}/status-abrufen",
                    headers=auth_headers)
    assert r.status_code == 502, r.json
    assert "HTTP 503" in r.json["error"]


def test_unterzeichner_anlegen_traegt_den_akteur_in_den_revisionspfad(
        client, auth_headers, cfg_tmp, pg, mit_fake):
    """Wer einen Unterzeichner einträgt, steht im Revisionspfad (#1784).

    Im ersten Browser-Durchlauf war die Akteur-Spalte bei
    ``unterzeichner.hinzugefuegt`` leer — gefunden am Screenshot, nicht am Test.
    """
    mit_fake()
    dok_id = _externer_vorgang(client, auth_headers)
    r = client.post(f"/api/signatur/vorgaenge/{dok_id}/unterzeichner", headers=auth_headers,
                    json={"name": "Prüferin", "kennung": "p@example.invalid"})
    assert r.status_code == 201, r.json
    ev = [e for e in client.get(f"/api/signatur/vorgaenge/{dok_id}",
                                headers=auth_headers).json["ereignisse"]
          if e["ereignis"] == "unterzeichner.hinzugefuegt"]
    assert ev and ev[-1]["akteur"], "Akteur fehlt im Revisionspfad"


def test_status_abruf_fuer_lokalen_vorgang_ist_400(client, auth_headers, cfg_tmp, pg):
    r = client.post("/api/signatur/vorgaenge", headers=auth_headers, json={
        "dokument_b64": _b64(_pdf()), "stufe": "SES", "titel": "lokal"})
    dok_id = r.json["id"]
    r = client.post(f"/api/signatur/vorgaenge/{dok_id}/status-abrufen",
                    headers=auth_headers)
    assert r.status_code == 400
    assert "lokal" in r.json["error"]


def test_interner_runtimeerror_bleibt_500_ausserhalb_externer_routen():
    """Die 502-Übersetzung gilt nur, wo ein TSP spricht — sonst wäre ein echter
    Defekt als „Anbieterfehler" getarnt."""
    from server.api import signatur as api

    with pytest.raises(RuntimeError):
        api._fehler(RuntimeError("echter Defekt"))
