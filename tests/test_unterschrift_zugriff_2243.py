"""Sprint #53 (#2243–#2248) — Sichtbarkeit, Filter, Archiv der Unterschriften.

**Mit echten Nutzern, nicht mit abgeleiteten Tokens.** Ein aus dem Admin-Login
abgeleitetes Token behielte dessen Identität — jeder vom Admin angelegte Vorgang
wäre dann ein „eigener“, und der Test bewiese nichts. Die Nutzer werden über
``POST /api/admin/users`` angelegt und melden sich an, wie in der Anwendung.
"""
from __future__ import annotations

import ast
import base64
import io
import uuid
from pathlib import Path

import pytest

PW = "Pytest-Kennwort-2243-sehr-lang!"


def _b64(d: bytes) -> str:
    return base64.b64encode(d).decode("ascii")


def _pdf(text: str = "Zugriffstest") -> bytes:
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(72, 700, text)
    c.save()
    return b.getvalue()


@pytest.fixture(autouse=True)
def _login_zaehler_leeren(app):
    """Je Test melden sich zwei echte Nutzer an — der Login-Zähler (20/min, #1597)
    würde im Lauf greifen. Wie in test_ratelimit_audit_739: vor jedem Test leeren;
    der Limiter selbst bleibt aktiv."""
    with app.app_context():
        app.login_attempts.clear()
    # Dazu das allgemeine Limit (100/min je IP, #1597): Im Gesamtlauf mit den
    # übrigen Signatur-Tests schickt dieser Prozess mehr Anfragen pro Minute,
    # als ein Mensch je könnte — gezählt wird hier nichts Fachliches.
    lims = app.extensions.get("limiter") or ()
    for lim in (lims if isinstance(lims, (set, list, tuple)) else [lims]):
        try:
            lim.reset()
        except Exception:  # noqa: BLE001 — ohne Limiter nichts zu tun
            pass
    yield


@pytest.fixture
def cfg_tmp(tmp_path, monkeypatch):
    from shared.signatur import konfig

    pfad = tmp_path / "signatur.config.json"
    orig_lade, orig_speichere = konfig.lade, konfig.speichere
    monkeypatch.setattr(konfig, "lade", lambda p=pfad: orig_lade(p))
    monkeypatch.setattr(konfig, "speichere", lambda cfg, p=pfad: orig_speichere(cfg, p))
    return pfad


@pytest.fixture
def welt(client, auth_headers, cfg_tmp, pg):
    """Zwei Firmen mit je einem CRA-Projekt, zwei eingeschränkte Nutzer."""
    from cra import db as cdb
    from firmen import db as fdb

    tag = uuid.uuid4().hex[:6]
    firmen = {}
    for k in ("A", "B"):
        name = f"Pytest Firma {k} {tag}"
        fdb.save_firma(fdb.DEFAULT_DB_PATH, name, unternehmen=name)
        firmen[k] = int(fdb.load_firma(fdb.DEFAULT_DB_PATH, name)["id"])
        cdb.ensure_db(Path("data/db/cra.sqlite"))
        cdb.save_projekt(Path("data/db/cra.sqlite"), f"CRA-{k}-{tag}", unternehmen=name,
                         produkt="P")

    def nutzer(rollen, **kw):
        email = f"u{uuid.uuid4().hex[:8]}@pytest.example"
        r = client.post("/api/admin/users", headers=auth_headers, json={
            "email": email, "password": PW, "roles": rollen, **kw})
        assert r.status_code in (200, 201), r.json
        r = client.post("/api/auth/login", json={"email": email, "password": PW})
        assert r.status_code == 200, r.json
        return {"email": email, "h": {"Authorization": f"Bearer {r.json['access_token']}"}}

    def anlegen(h, **body):
        r = client.post("/api/signatur/vorgaenge", headers=h, json={
            "dokument_b64": _b64(_pdf()), "titel": body.pop("titel", "Vorgang"), **body})
        return r

    a = nutzer(["cra_editor", "signatur_verantwortlicher"], allowed_firmen=[firmen["A"]])
    ohne_cra = nutzer(["signatur_verantwortlicher"])
    doks = {}
    for k in ("A", "B"):
        r = anlegen(auth_headers, titel=f"CRA {k}", herkunft_modul="cra",
                    projekt_name=f"CRA-{k}-{tag}")
        assert r.status_code == 201, r.json
        doks[k] = r.json
    r = anlegen(auth_headers, titel="Admin-Upload")
    doks["frei"] = r.json
    return {"firmen": firmen, "tag": tag, "a": a, "ohne_cra": ohne_cra, "doks": doks,
            "anlegen": anlegen}


# ── V1 Zugriff ──────────────────────────────────────────────────────────────

def test_firma_wird_beim_anlegen_serverseitig_aufgeloest(welt):
    """Vorher legte die EU-KE Vorgänge ohne firmen_id an."""
    assert welt["doks"]["A"]["firmen_id"] == welt["firmen"]["A"]
    assert welt["doks"]["B"]["firmen_id"] == welt["firmen"]["B"]
    assert welt["doks"]["frei"]["firmen_id"] is None


def test_mandant_sieht_nur_seine_firma(client, welt):
    ids = {v["id"] for v in client.get("/api/signatur/vorgaenge", headers=welt["a"]["h"]).json}
    assert welt["doks"]["A"]["id"] in ids
    assert welt["doks"]["B"]["id"] not in ids          # fremder Mandant
    assert welt["doks"]["frei"]["id"] not in ids       # ohne Firma, nicht eigen


@pytest.mark.parametrize("methode,pfad", [
    ("get", ""), ("get", "/dokument"), ("get", "/seiten"), ("get", "/seiten/1"),
    ("get", "/felder"), ("put", "/felder"), ("get", "/felder/vorschlag"),
    ("post", "/unterschreiben"), ("post", "/signieren"), ("post", "/verwerfen"),
    ("post", "/unterzeichner"), ("post", "/archiv"), ("post", "/status-abrufen"),
])
def test_jede_einzelroute_verweigert_fremde_vorgaenge(client, welt, methode, pfad):
    """404, nicht 403: ein 403 bestätigte, dass es den Vorgang gibt."""
    fremd = welt["doks"]["B"]["id"]
    r = getattr(client, methode)(f"/api/signatur/vorgaenge/{fremd}{pfad}",
                                 headers=welt["a"]["h"], json={})
    assert r.status_code == 404, (pfad, r.status_code, r.json)


def test_ohne_modulrecht_keine_cra_vorgaenge(client, welt):
    ids = {v["id"] for v in client.get("/api/signatur/vorgaenge",
                                       headers=welt["ohne_cra"]["h"]).json}
    assert welt["doks"]["A"]["id"] not in ids and welt["doks"]["B"]["id"] not in ids
    assert welt["doks"]["frei"]["id"] in ids            # ohne Whitelist, freie Herkunft
    assert client.get(f"/api/signatur/vorgaenge/{welt['doks']['A']['id']}",
                      headers=welt["ohne_cra"]["h"]).status_code == 404


def test_unterzeichner_sieht_den_vorgang(client, auth_headers, welt):
    """Wer unterschreiben soll, muss sehen, was — auch ohne Modulrecht."""
    dok = welt["doks"]["A"]["id"]
    r = client.post(f"/api/signatur/vorgaenge/{dok}/unterzeichner", headers=auth_headers,
                    json={"name": "Ohne CRA", "kennung": welt["ohne_cra"]["email"]})
    assert r.status_code == 201
    assert client.get(f"/api/signatur/vorgaenge/{dok}",
                      headers=welt["ohne_cra"]["h"]).status_code == 200


def test_eigener_vorgang_ohne_firma_bleibt_sichtbar(client, welt):
    r = welt["anlegen"](welt["a"]["h"], titel="Eigener Upload")
    assert r.status_code == 201, r.json
    ids = {v["id"] for v in client.get("/api/signatur/vorgaenge", headers=welt["a"]["h"]).json}
    assert r.json["id"] in ids


def test_anlage_fuer_fremde_firma_oder_fremdes_modul_403(client, welt):
    a, tag = welt["a"], welt["tag"]
    assert welt["anlegen"](a["h"], firmen_id=welt["firmen"]["B"]).status_code == 403
    # Projekt der Firma B → Firma wird aufgelöst → 403, auch ohne firmen_id im Körper
    assert welt["anlegen"](a["h"], herkunft_modul="cra",
                           projekt_name=f"CRA-B-{tag}").status_code == 403
    assert welt["anlegen"](welt["ohne_cra"]["h"], herkunft_modul="cra").status_code == 403
    assert welt["anlegen"](a["h"], herkunft_modul="erfunden").status_code == 403


def test_fremder_unterzeichner_ueber_eigene_vorgangs_id(client, auth_headers, welt):
    """Vorher ließ sich ein Unterzeichner eines fremden Vorgangs als signiert markieren."""
    fremd = welt["doks"]["B"]["id"]
    uz = client.post(f"/api/signatur/vorgaenge/{fremd}/unterzeichner", headers=auth_headers,
                     json={"name": "Fremd"}).json["unterzeichner_id"]
    eigen = welt["doks"]["A"]["id"]
    r = client.post(f"/api/signatur/vorgaenge/{eigen}/unterzeichner/{uz}/signiert",
                    headers=welt["a"]["h"])
    assert r.status_code == 404


def test_jede_route_mit_dok_id_traegt_den_sichtbar_decorator():
    """Wächter: Eine neue Route ohne Zugriffsprüfung wird rot (#2244)."""
    quelle = Path("server/api/signatur.py").read_text(encoding="utf-8")
    fehlend = []
    for fn in ast.walk(ast.parse(quelle)):
        if not isinstance(fn, ast.FunctionDef):
            continue
        routen = [d for d in fn.decorator_list if isinstance(d, ast.Call)
                  and getattr(d.func, "attr", "") == "route"]
        if not any("dok_id" in ast.unparse(r.args[0]) for r in routen):
            continue
        if not any(isinstance(d, ast.Name) and d.id == "_sichtbar" for d in fn.decorator_list):
            fehlend.append(fn.name)
    assert not fehlend, f"Routen ohne @_sichtbar: {fehlend}"


# ── V2 Filter, Sortierung, Seiten ───────────────────────────────────────────

def test_filter_sortierung_seiten(client, auth_headers, welt):
    for i in range(3):
        welt["anlegen"](auth_headers, titel=f"Zeta {i} {welt['tag']}")
    basis = f"/api/signatur/vorgaenge?suche={welt['tag']}&limit=2"
    r = client.get(basis + "&sort=titel&richtung=asc", headers=auth_headers).json
    assert r["total"] >= 3 and len(r["items"]) == 2
    titel = [v["titel"] for v in r["items"]]
    assert titel == sorted(titel, key=str.lower)
    r2 = client.get(basis + "&sort=titel&richtung=asc&offset=2", headers=auth_headers).json
    assert not {v["id"] for v in r["items"]} & {v["id"] for v in r2["items"]}
    # Statusfilter grenzt ein, die Zähler aber NICHT (sonst zeigten die Chips nur einen)
    r3 = client.get(basis + "&status=signiert", headers=auth_headers).json
    assert r3["total"] == 0 and r3["zaehler"].get("entwurf", 0) >= 3
    # Herkunft/Firma als Filter, Optionen nur aus Sichtbarem
    r4 = client.get(f"/api/signatur/vorgaenge?limit=50&herkunft=cra&firma={welt['firmen']['A']}",
                    headers=auth_headers).json
    assert {v["id"] for v in r4["items"]} == {welt["doks"]["A"]["id"]}
    ra = client.get("/api/signatur/vorgaenge?limit=50", headers=welt["a"]["h"]).json
    assert welt["firmen"]["B"] not in ra["optionen"]["firmen"]
    assert str(welt["firmen"]["B"]) not in ra["firmen_namen"]
    # Unbekannte Sortierspalte → keine Ausnahme, Rückfall auf erstellt_am
    assert client.get(basis + "&sort=1;DROP", headers=auth_headers).status_code == 200


def test_nur_meine(client, auth_headers, welt):
    welt["anlegen"](welt["a"]["h"], titel=f"Mein {welt['tag']}")
    r = client.get("/api/signatur/vorgaenge?limit=50&meine=1", headers=welt["a"]["h"]).json
    assert r["items"] and all(v["titel"].startswith("Mein") for v in r["items"])


# ── V3 Archiv ───────────────────────────────────────────────────────────────

def test_archiv_nur_abgeschlossene_und_umkehrbar(client, auth_headers, welt):
    dok = welt["doks"]["frei"]["id"]
    r = client.post(f"/api/signatur/vorgaenge/{dok}/archiv", headers=auth_headers, json={})
    assert r.status_code == 400 and "abgeschlossene" in r.json["error"]   # Entwurf
    client.post(f"/api/signatur/vorgaenge/{dok}/verwerfen", headers=auth_headers,
                json={"grund": "Für den Archivtest verworfen"})
    r = client.post(f"/api/signatur/vorgaenge/{dok}/archiv", headers=auth_headers, json={})
    assert r.status_code == 200 and r.json["archiviert_am"] and r.json["status"] == "verworfen"
    aktiv = {v["id"] for v in client.get("/api/signatur/vorgaenge", headers=auth_headers).json}
    assert dok not in aktiv
    nur = client.get("/api/signatur/vorgaenge?limit=50&archiv=archiv", headers=auth_headers).json
    assert dok in {v["id"] for v in nur["items"]} and nur["archiv_anzahl"] >= 1
    r = client.post(f"/api/signatur/vorgaenge/{dok}/archiv", headers=auth_headers,
                    json={"archivieren": False})
    assert r.status_code == 200 and r.json["archiviert_am"] is None
    ereignisse = [e["ereignis"] for e in client.get(f"/api/signatur/vorgaenge/{dok}",
                                                    headers=auth_headers).json["ereignisse"]]
    assert "archiv.abgelegt" in ereignisse and "archiv.zurueckgeholt" in ereignisse


def test_archiv_auswahl_prueft_jeden_einzeln(client, auth_headers, welt):
    eigen = welt["doks"]["A"]["id"]
    client.post(f"/api/signatur/vorgaenge/{eigen}/verwerfen", headers=auth_headers,
                json={"grund": "Für den Sammeltest verworfen"})
    fremd = welt["doks"]["B"]["id"]
    r = client.post("/api/signatur/vorgaenge/archiv", headers=welt["a"]["h"],
                    json={"ids": [eigen, fremd, "x"]})
    assert r.status_code == 200
    erg = {str(e["id"]): e for e in r.json["ergebnisse"]}
    assert erg[str(eigen)]["ok"] is True
    assert erg[str(fremd)] == {"id": fremd, "ok": False, "fehler": "nicht gefunden"}
    assert erg["x"]["ok"] is False


def test_archivspalten_stehen_in_der_migration():
    """Lehre #2221: neue Spalte ins Inline-Schema UND in _COLUMN_MIGRATIONS."""
    from shared.signatur import db as sdb

    namen = {n for n, _ in sdb._COLUMN_MIGRATIONS["signatur_dokumente"]}
    assert {"archiviert_am", "archiviert_von"} <= namen


def test_liste_liefert_archivierbar_und_statusreihe_aus_dem_server(client, auth_headers, welt):
    """Eine Quelle: Die Oberfläche trägt diese Listen nicht selbst (#1731)."""
    from shared.signatur import db as sdb, modell

    r = client.get("/api/signatur/vorgaenge?limit=5", headers=auth_headers).json
    assert set(r["archivierbar"]) == set(sdb.ARCHIVIERBAR)
    assert r["status_reihe"] == list(modell.ALLE_STATUS)


def test_sicht_wird_nicht_ueber_requests_gemerkt(app, client, auth_headers, welt):
    """#2250: In EINEM langlebigen App-Kontext (wie Testclient/Zeitplan) darf die
    Sicht des ersten Requests nicht für den nächsten gelten."""
    with app.app_context():
        alle = {v["id"] for v in client.get("/api/signatur/vorgaenge", headers=auth_headers).json}
        assert welt["doks"]["B"]["id"] in alle                      # Admin sieht B
        eng = {v["id"] for v in client.get("/api/signatur/vorgaenge", headers=welt["a"]["h"]).json}
        assert welt["doks"]["B"]["id"] not in eng                   # Mandant A danach nicht
