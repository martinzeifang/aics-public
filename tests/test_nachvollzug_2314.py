"""Nachvollziehbarkeit je Beweisfrage (#2314) — ersetzt den Drittgutachter-Simulator.

Der alte Simulator meldete „tauglich 4/4“, sobald die KI vier Felder gefüllt hatte,
und sein Aufruf endete seit dem Wechsel auf PostgreSQL immer mit HTTP 500. Hier
festgehalten:

1. Das Urteil der KI wird **herabgestuft**, wenn Pflichtangaben oder Belege fehlen.
2. Was die KI auslässt oder erfindet, wird genannt, nicht verschluckt.
3. Jeder Befund kommt in genau einen Schritt; ändert sich ein Text, gilt nur
   sein Schritt als überholt.
"""
from __future__ import annotations

import copy
import json

import pytest

from gutachten import beurteilung_ki as bki
from gutachten import korrektur as kor
from gutachten import nachvollzug as nv
from tests.test_beurteilung_ki_2311 import gg  # noqa: F401 — Fixture

BEF = [
    {"id": 1, "nr": "4.1", "titel": "Keine Fehlerbehandlung", "beschreibung_text": "<p>try/catch fehlt.</p>",
     "methode": "statisch", "werkzeug_name": "VS Code", "werkzeug_version": "", "asset_ids": [7]},
    {"id": 2, "nr": "4.2", "titel": "Protokoll fehlt", "beschreibung_text": "Vertrag Seite 3.",
     "methode": "dokumentenauswertung", "asset_ids": []},
    {"id": 3, "nr": "4.3", "titel": "Andere Frage", "beschreibung_text": "x", "methode": "db"},
]
BEURT = [{"id": 9, "nr": "5.1", "titel": "Fehlertoleranz", "befund_ids": [1], "norm_referenz": "ISO 25010",
          "soll_text": "Soll", "ist_text": "Ist", "kausalitaet_text": "A führt zu B", "bewertung_text": ""}]


@pytest.fixture
def g():
    return copy.deepcopy({
        "projekt": {"gutachten_art": "gericht"}, "befunde": BEF[:2], "befunde_alle": BEF, "beurteilungen": BEURT,
        "frage": {"id": 5, "nr": 1, "frage_text": "Fehlertolerant?", "antwort_kurz": "nein", "antwort_text": ""},
        "assets": [{"id": 7, "bezeichnung": "Quellcode", "sha256": ""}]})


def schritt(g, art):
    return next(s for s in nv.schritte(g, mit_beurteilung=True) if s["art"] == art)


def test_schritte_decken_den_ganzen_pfad_ab_und_lassen_sich_begrenzen(g):
    assert [s["art"] for s in nv.schritte(g, mit_beurteilung=True)] == ["befunde", "beurteilung", "antwort"]
    assert [s["art"] for s in nv.schritte(g, mit_beurteilung=False)] == ["befunde"]
    g["frage"]["antwort_kurz"] = ""                       # ohne Antwort gibt es nichts zu prüfen
    assert [s["art"] for s in nv.schritte(g, mit_beurteilung=True)] == ["befunde", "beurteilung"]


def test_viele_und_lange_befunde_werden_vollstaendig_aufgeteilt(g):
    g["befunde"] = [{**BEF[1], "id": i, "nr": f"4.{i}", "beschreibung_text": "x" * (8500 if i < 4 else 10)}
                    for i in range(1, 14)]
    s = nv.schritte(g, mit_beurteilung=False)
    ids = [i for x in s for i in x["ids"]]
    assert ids == list(range(1, 14)) and all(len(x["ids"]) <= nv.MAX_JE_SCHRITT for x in s)
    for x in s:
        assert len(nv.prompt(g, x)) < 25000


def test_stand_aendert_sich_nur_beim_betroffenen_schritt(g):
    vorher = {s["key"]: s["stand"] for s in nv.schritte(g, mit_beurteilung=True)}
    g["beurteilungen"][0]["kausalitaet_text"] = "C führt zu D"
    nachher = {s["key"]: s["stand"] for s in nv.schritte(g, mit_beurteilung=True)}
    assert vorher["befunde-1-2"] == nachher["befunde-1-2"]
    assert vorher["beurteilung-9"] != nachher["beurteilung-9"]


def test_angaben_verlangen_werkzeug_nur_bei_technischer_methode(g):
    a = {x["feld"]: x for x in nv.angaben(BEF[0], g["assets"])}
    assert a["werkzeug_version"]["pflicht"] and not a["werkzeug_version"]["ok"]
    assert not a["asset_ids"]["ok"] and "ohne Hash" in a["asset_ids"]["wert"]
    assert "werkzeug_name" not in {x["feld"] for x in nv.angaben(BEF[1], [])}


def test_prompt_verbietet_ergaenzte_schritte_und_rahmt_daten(g):
    p = nv.prompt(g, schritt(g, "befunde"))
    assert "Ergänze keine" in p and "UNTRUSTED" in p and "[Befund 4.2]" in p and "Version: (nicht angegeben)" in p
    assert "Korrelation" in nv.prompt(g, schritt(g, "beurteilung"))
    with pytest.raises(ValueError):                       # fremder Befund lässt sich nicht einschleusen
        nv.prompt(g, {"art": "befunde", "ids": [3]})


def test_befund_urteil_wird_herabgestuft_und_auslassung_genannt(g):
    r = nv.lies(g, schritt(g, "befunde"), json.dumps({"befunde": [
        {"nr": "Befund 4.1", "nachstellbar": "ja", "dokumentiert": ["Code gelesen"], "fehlt": [{"was": "Commit"}]},
        {"nr": "9.9", "nachstellbar": "ja"}]}))
    b = r["befunde"][0]
    assert b["urteil"] == "teilweise" and "Version" in b["grund"] and b["fehlt"][0]["was"] == "Commit"
    assert r["ausgelassen"] == ["Befund 4.2"] and r["unbekannt"] == ["9.9"]
    assert r["stand"] == schritt(g, "befunde")["stand"]


def test_beurteilung_ohne_beleg_oder_mit_leerem_feld_traegt_nicht(g):
    r = nv.lies(g, schritt(g, "beurteilung"), json.dumps({"stufen": [
        {"stufe": "soll", "traegt": "ja"}, {"stufe": "ist", "traegt": "ja", "befunde": ["4.1"]},
        {"stufe": "Kausalität", "traegt": "ja", "befunde": ["4.2"]}, {"stufe": "wuerdigung", "traegt": "ja"}],
        "andere_ursachen": [{"ursache": "Netzausfall", "ausschliessen": "Log prüfen"}]}))
    u = {s["stufe"]: s["urteil"] for s in r["beurteilung"]["stufen"]}
    # 4.2 gehört zur Frage, aber nicht zu dieser Beurteilung → kein Beleg
    assert u == {"soll": "ja", "ist": "ja", "kausalitaet": "teilweise", "wuerdigung": "nein"}
    assert r["unbekannt"] == ["4.2"] and r["beurteilung"]["andere_ursachen"][0]["ursache"] == "Netzausfall"


def test_unbekanntes_urteil_wird_nie_zu_ja(g):
    r = nv.lies(g, schritt(g, "antwort"), json.dumps({"traegt": "wahrscheinlich", "begruendung": "…"}))
    assert r["antwort"]["urteil"] == "offen"
    for art in nv.ARTEN:
        with pytest.raises(ValueError):
            nv.lies(g, schritt(g, art), "{}")


# ── API ─────────────────────────────────────────────────────────────────────

def test_api_plan_prompt_parse_stream(client, auth_headers, gg, monkeypatch):  # noqa: F811
    name, fid, bef = gg('gericht')
    U = f'/api/gutachten/gerichts/{name}/nachvollzug'

    def post(p, **k):
        return client.post(f'{U}/{p}', headers=auth_headers, json={'beweisfrage_id': fid, **k})
    plan = post('plan').get_json()
    assert len(plan['befunde']) == 2 and plan['vorpruefung'] and [s['art'] for s in plan['schritte']] == ['befunde']
    s = plan['schritte'][0]
    assert f"[Befund {bef[0]['nr']}]" in post('prompt', schritt=s).get_json()['prompt']
    antwort = json.dumps({'befunde': [{'nr': b['nr'], 'nachstellbar': 'ja'} for b in bef]})
    assert post('parse', schritt=s, antwort=antwort).get_json()['befunde'][0]['urteil'] == 'teilweise'   # Methode fehlt
    assert post('parse', schritt=s, antwort='nein').status_code == 400
    assert post('stream', schritt=s).status_code == 428
    assert client.post(f'{U}/plan', headers=auth_headers, json={'beweisfrage_id': 999999}).status_code == 409

    def fake(system, prompt, **kw):
        yield {'kind': 'chunk', 'text': antwort}
        yield {'kind': 'done', 'provider': 'on_prem'}
    monkeypatch.setattr('server.services.prefill.is_ai_available', lambda: (True, ''))
    monkeypatch.setattr('ai_compliance_suite.ai.streaming.stream_generate', fake)
    roh = post('stream', schritt=s, confirmed=True).get_data(as_text=True)
    assert len(json.loads(roh.split('event: done\ndata: ')[1].split('\n')[0])['ergebnis']['befunde']) == 2


def test_sicherungsprotokoll_liest_aus_der_datenbank(client, auth_headers, gg, monkeypatch):  # noqa: F811
    """Las die alte SQLite-Datei und endete deshalb immer mit HTTP 500."""
    name, _, _ = gg('gericht')
    client.post(f'/api/gutachten/gerichts/{name}/assets', headers=auth_headers,
                json={'bezeichnung': 'Quellcode', 'sha256': 'a' * 64})
    aid = client.get(f'/api/gutachten/gerichts/{name}/assets', headers=auth_headers).get_json()['assets'][0]['id']
    r = client.get(f'/api/gutachten/gerichts/assets/{aid}/sicherungsprotokoll.pdf', headers=auth_headers)
    assert r.status_code == 200 and r.data[:4] == b'%PDF'
    # Nicht eingetragener Gutachter (#2129): wie nicht vorhanden
    from server.api import gutachten as api
    monkeypatch.setattr(api, '_scope_benutzer', lambda: 'fremd')
    assert client.get(f'/api/gutachten/gerichts/assets/{aid}/sicherungsprotokoll.pdf',
                      headers=auth_headers).status_code == 404


# ── Korrekturen (gutachten/korrektur.py) ────────────────────────────────────

FELD = '<p>Die <strong>API</strong> fängt&nbsp;keine Fehler ab. Zweiter „Satz“.</p><p>Rest</p><img src="x">'


def _erset(alt, neu):
    return {"art": "ersetzen", "alt": alt, "neu": neu}


def test_korrektur_aendert_nur_die_stelle():
    neu = kor.anwenden(FELD, _erset("Die API fängt keine Fehler ab.", "A < B."), sp="ist_text")
    assert "A &lt; B." in neu and "Zweiter „Satz“." in neu and "<p>Rest</p>" in neu and "<img" in neu
    assert "Satz" not in kor.anwenden(FELD, _erset('Zweiter "Satz".', ""), sp="ist_text")
    assert kor.anwenden(FELD, {"art": "ergaenzen", "neu": "Neu."}, sp="ist_text").endswith("<p>Neu.</p>")
    for alt in ("gibt es nicht", '"Satz". Rest', "e"):     # fehlt, über Absätze, zu kurz
        with pytest.raises(ValueError):
            kor.anwenden(FELD, _erset(alt, "x"), sp="ist_text")
    with pytest.raises(ValueError, match="mehrfach"):
        kor.anwenden("<p>abc abc</p>", _erset("abc", "x"), sp="ist_text")


def test_korrektur_ist_nur_direkt_wenn_belegt():
    def grund(neu, privat=False):
        return kor.bedenken(_erset("x", neu), quelle="Befund 4.1 vom 12.12.2026, Version 1.95", privat=privat)
    assert grund("Geprüft am 12.12.2026 (Befund 4.1).") == ""
    assert "1.9" in grund("Version 1.9") and "4.1.2" in grund("Befund 4.1.2")
    assert "offene Angabe" in grund("Stand [Angabe fehlt: Commit]")
    assert "Rechtsbegriff" in grund("Das war fahrlässig.") and grund("Das war fahrlässig.", privat=True) == ""


def test_beweisfrage_ist_nicht_korrigierbar():
    with pytest.raises(ValueError):
        kor.spalte("frage", "frage_text")


def test_akte_zaehlt_keine_ids_und_zeitstempel():
    assert kor.akte([{"id": 77, "titel": "T", "created_at": "2026-12-20", "projekt_name": "P1"}]) == "T"


def test_nachvollzug_liefert_korrektur_fuer_das_gepruefte_feld(g):
    r = nv.lies(g, schritt(g, "befunde"), json.dumps({"befunde": [
        {"nr": "4.1", "nachstellbar": "teilweise", "fehlt": [
            {"was": "Beleg", "korrektur": {"feld": "egal", "alt": "try/catch fehlt.", "neu": "Ein try/catch fehlt."}},
            {"was": "Commit", "korrektur": {"alt": "", "neu": "Stand: [Angabe fehlt: Commit]"}}, {"was": "ohne"}]}]}))
    a, b, c = (f["korrektur"] for f in r["befunde"][0]["fehlt"])
    assert a["direkt"] and a["feld"] == "beschreibung" and a["ziel"] == {"art": "befund", "id": 1, "nr": "4.1"}
    assert not b["direkt"] and b["art"] == "ergaenzen" and not c["direkt"] and c["art"] == ""


def test_logik_ordnet_korrektur_dem_richtigen_eintrag_zu(g):
    k = {"eintraege": [(kor.ziel("befund", 1, "4.1"), BEF[0]), (kor.ziel("beurteilung", 9, "5.1"), BEURT[0]),
                       (kor.ziel("frage", 5, 1), g["frage"])], "quelle": "", "privat": False}
    r = bki.parse_logik(json.dumps({"hinweise": [
        {"beschreibung": "a", "stelle": "Beurteilung 5.1, Kausalität",
         "korrektur": {"ziel": "5.1", "feld": "kausalitaet", "alt": "A führt zu B", "neu": "A löst B aus"}},
        {"beschreibung": "b", "stelle": "Antwort"}, {"beschreibung": "c", "stelle": "irgendwo"}]}), {"4.1"}, k)
    a, b, c = (h["korrektur"] for h in r["hinweise"])
    assert a["direkt"] and a["ziel"]["id"] == 9 and a["label"] == "Beurteilung 5.1, Kausalität"
    assert b["ziel"]["art"] == "frage" and not b["direkt"]
    assert c["ziel"] is None and len(c["optionen"]) == 6


def test_api_korrektur_uebernehmen_aendert_genau_ein_feld(client, auth_headers, gg, monkeypatch):  # noqa: F811
    name, fid, bef = gg('gericht')
    G = f'/api/gutachten/gerichts/{name}'

    def post(p, **j):
        return client.post(f'{G}/{p}', headers=auth_headers, json=j)

    def lies():
        return client.get(f'{G}/beurteilungen', headers=auth_headers).get_json()['beurteilungen'][0]
    post('beurteilungen', titel='T', norm_referenz='N', soll_text='<p>Soll</p>', ist_text='<p>Die API stürzt ab.</p>',
         kausalitaet_text='<p>K</p>', befund_ids=[bef[0]['id']], beweisfrage_id=fid)
    u = lies()
    k = {'ziel': {'art': 'beurteilung', 'id': u['id']}, 'feld': 'ist', 'art': 'ersetzen', 'alt': 'stürzt ab'}

    assert post('korrektur/uebernehmen', **k, neu='stürzt 17 mal ab').status_code == 400      # unbelegte Zahl
    assert post('korrektur/uebernehmen', **k, neu='[Angabe fehlt: x]', bearbeitet=True).status_code == 400
    assert lies() == u
    r = post('korrektur/uebernehmen', **k, neu='bricht ab', befund_id=bef[1]['id'])
    assert r.status_code == 200 and r.get_json()['gespeichert']
    nach = lies()
    assert nach['ist_text'] == '<p>Die API bricht ab.</p>' and nach['befund_ids'] == [b['id'] for b in bef]
    assert {x: nach[x] for x in ('soll_text', 'kausalitaet_text', 'norm_referenz', 'titel', 'beweisfrage_id')} == \
        {x: u[x] for x in ('soll_text', 'kausalitaet_text', 'norm_referenz', 'titel', 'beweisfrage_id')}
    # Was der Sachverständige selbst festlegt, darf neue Angaben enthalten; HTML bleibt Text
    r = post('korrektur/uebernehmen', **{**k, 'alt': 'bricht ab'}, neu='bricht 17 mal ab <script>x</script>', bearbeitet=True)
    assert r.status_code == 200 and '<script' not in lies()['ist_text']
    # Fremdes Gutachten, unbekanntes Feld
    andere, _, _ = gg('privat')
    assert client.post(f'/api/gutachten/gerichts/{andere}/korrektur/uebernehmen', headers=auth_headers,
                       json={**k, 'neu': 'x'}).status_code == 409
    assert post('korrektur/uebernehmen', **{**k, 'feld': 'titel'}, neu='x').status_code == 400

    # Formularstand: nichts gespeichert, neuer Inhalt kommt zurück
    vorher = lies()
    d = post('korrektur/uebernehmen', ziel={'art': 'beurteilung'}, feld='soll', art='ergaenzen', neu='Mehr.',
             entwurf={'soll_text': '<p>S</p>'}).get_json()
    assert d['inhalt'] == '<p>S</p><p>Mehr.</p>' and not d['gespeichert'] and lies() == vorher

    # Korrektur formulieren: Angabe des Sachverständigen steht im Prompt und gilt als belegt
    f = {'ziel': k['ziel'], 'feld': 'kausalitaet', 'problem': 'Auslöser fehlt', 'angabe': 'Absturz nach 42 Minuten'}
    p = post('korrektur/prompt', **f).get_json()['prompt']
    assert 'Auslöser fehlt' in p and '42 Minuten' in p and f"[Befund {bef[0]['nr']}]" in p
    antwort = json.dumps({'korrektur': {'alt': '', 'neu': 'Der Absturz erfolgt nach 42 Minuten.'}})
    d = post('korrektur/parse', **f, antwort=antwort).get_json()
    assert d['direkt'] and d['art'] == 'ergaenzen'
    assert post('korrektur/uebernehmen', **{**f, **d}).status_code == 200
    assert post('korrektur/stream', **f).status_code == 428


def test_textfeld_wird_bei_zwischenzeitlicher_aenderung_nicht_ueberschrieben(client, auth_headers, gg):  # noqa: F811
    from gutachten import gerichts_db as gdb
    from server.api.gutachten import DB_PATH
    name, _, bef = gg('gericht')
    bid = bef[0]['id']
    assert not gdb.setze_textfeld(DB_PATH, name, 'befund', bid, 'beschreibung_text', alt='veraltet', neu='x')
    assert not gdb.setze_textfeld(DB_PATH, 'anderes', 'befund', bid, 'beschreibung_text',
                                  alt=bef[0]['beschreibung_text'], neu='x')
    assert gdb.list_befunde(DB_PATH, name)[0]['beschreibung_text'] == bef[0]['beschreibung_text']


def test_logik_der_gespeicherten_beurteilung_und_vorpruefung_mit_ziel(client, auth_headers, gg):  # noqa: F811
    name, fid, bef = gg('gericht')
    G = f'/api/gutachten/gerichts/{name}'
    client.post(f'{G}/beurteilungen', headers=auth_headers, json={
        'titel': 'T', 'ist_text': 'gespeichert', 'befund_ids': [bef[0]['id']], 'beweisfrage_id': fid})
    uid = client.get(f'{G}/beurteilungen', headers=auth_headers).get_json()['beurteilungen'][0]['id']
    r = client.post(f'{G}/beurteilung-ki/logik/prompt', headers=auth_headers,
                    json={'umfang': 'beurteilung', 'beurteilung_id': uid, 'ist_text': 'Formular'}).get_json()
    assert 'Ist: gespeichert' in r['prompt'] and '„korrektur“' in r['prompt']
    soll = next(h for h in r['vorpruefung'] if h['beschreibung'] == 'Soll ist leer.')
    assert soll['korrektur']['ziel']['id'] == uid and not soll['korrektur']['direkt']
    vp = client.post(f'{G}/beurteilung-ki/logik/vorpruefung', headers=auth_headers,
                     json={'umfang': 'beweisfrage', 'beweisfrage_id': fid}).get_json()['vorpruefung']
    ungenutzt = next(h for h in vp if h['ziel'] and h['ziel']['art'] == 'befund')
    assert ungenutzt['korrektur']['befund_id'] == bef[1]['id'] and ungenutzt['korrektur']['feld'] == 'ist'
