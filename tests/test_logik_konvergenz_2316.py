"""Die Logikprüfung kommt zur Ruhe (#2316).

Befund aus dem Betrieb: Auch nach vier Läufen kamen immer neue Vorschläge.
Festgehalten wird:

1. Nur **wesentliche** Hinweise halten die Prüfung offen; „schlüssig“ rechnet
   der Server aus dem Gewicht, nicht das Modell. Redaktionelles ist begrenzt.
2. Was übernommen oder bewusst so belassen ist, steht im nächsten Prompt **und**
   wird serverseitig herausgefiltert, auch wenn das Modell es erneut meldet.
3. Ein unveränderter Stand wird als solcher erkannt.
4. Ohne Entscheidungen ist der Prompt byte-identisch zu vorher.
"""
from __future__ import annotations

import json

from gutachten import beurteilung_ki as bki
from gutachten import logik_verlauf as lv
from tests.test_beurteilung_ki_2311 import gg  # noqa: F401 — Fixture


def _antwort(*hinweise, schluessig=None):
    o = {"gesamt": "…", "hinweise": list(hinweise)}
    if schluessig is not None:
        o["schluessig"] = schluessig
    return json.dumps(o)


H_SPRUNG = {"art": "sprung", "gewicht": "wesentlich", "stelle": "Beurteilung 5.1, Kausalität",
            "beschreibung": "Der Absturz wird ohne Befund auf die fehlende Fehlerbehandlung zurückgeführt."}
H_STIL = {"art": "formulierung", "gewicht": "redaktionell", "stelle": "Beurteilung 5.1, Ist",
          "beschreibung": "Der Satz zur Protokollierung ist umständlich formuliert."}


# ── 1. Gewicht ──────────────────────────────────────────

def test_schluessig_rechnet_der_server_aus_dem_gewicht():
    r = bki.parse_logik(_antwort(H_STIL, schluessig=False), set())
    assert r["schluessig"] is True                     # Modell sagt nein, es bleibt nur Redaktionelles
    r = bki.parse_logik(_antwort(H_STIL, H_SPRUNG, schluessig=True), set())
    assert r["schluessig"] is False
    assert [h["gewicht"] for h in r["hinweise"]] == ["wesentlich", "redaktionell"]   # Wesentliches zuerst


def test_ohne_gewicht_ist_eine_formulierung_redaktionell_und_ein_sprung_wesentlich():
    r = bki.parse_logik(_antwort({"art": "formulierung", "beschreibung": "a"},
                                 {"art": "widerspruch", "beschreibung": "b"}), set())
    assert {h["art"]: h["gewicht"] for h in r["hinweise"]} == {"formulierung": "redaktionell",
                                                               "widerspruch": "wesentlich"}


def test_redaktionelles_ist_begrenzt():
    viele = [{"art": "formulierung", "gewicht": "redaktionell", "beschreibung": f"Stil {i}"} for i in range(8)]
    r = bki.parse_logik(_antwort(*viele, H_SPRUNG), set())
    assert sum(h["gewicht"] == "redaktionell" for h in r["hinweise"]) == bki.MAX_REDAKTIONELL
    assert any(h["gewicht"] == "wesentlich" for h in r["hinweise"])     # Wesentliches fällt nie weg


def test_prompt_verlangt_gewicht_und_nennt_die_entscheidungen():
    p = bki.prompt_logik_beurteilung({"nr": "5.1", "soll": "s", "ist": "i"}, [], {"gutachten_art": "gericht"})
    assert "„gewicht“" in p and "Bereits entschieden" in p
    assert bki.mit_entscheidungen(p, "") == p                       # ohne Entscheidung byte-identisch
    m = bki.mit_entscheidungen(p, "- [bewusst so belassen] X: Y")
    assert m.startswith(p) and "bewusst so belassen" in m


# ── 2. Entschiedenes kommt nicht wieder ────────────────────

def test_aehnlichkeit_erkennt_umformulierungen_und_trennt_verschiedenes():
    umformuliert = {"stelle": "Beurteilung 5.1 – Kausalität",
                    "beschreibung": "Die Rückführung des Absturzes auf die fehlende Fehlerbehandlung ist ohne Befund."}
    assert lv.aehnlichkeit(H_SPRUNG, umformuliert) >= lv.AEHNLICH_AB
    assert lv.aehnlichkeit(H_SPRUNG, H_STIL) < lv.AEHNLICH_AB


def test_an_derselben_stelle_genuegt_weniger_aehnlichkeit():
    frei = {"art": "sprung", "gewicht": "wesentlich", "stelle": "Beurteilung 5.1, Kausalität",
            "beschreibung": "Ursachenzusammenhang zwischen Absturz und Code nicht hergeleitet."}
    assert lv.aehnlichkeit(H_SPRUNG, frei) < lv.AEHNLICH_AB
    assert lv.derselbe_punkt(frei, {**H_SPRUNG, "entscheidung": "verworfen"})
    assert not lv.derselbe_punkt({**frei, "stelle": "Beurteilung 5.2, Kausalität"}, H_SPRUNG)
    # Noch ein Stilpunkt an einer entschiedenen Stelle ist kein neuer Punkt — ein wesentlicher schon.
    stil2 = {**H_STIL, "beschreibung": "Fachbegriff „Logging“ eindeutschen."}
    assert lv.derselbe_punkt(stil2, H_STIL)
    assert not lv.derselbe_punkt({**stil2, "art": "luecke", "gewicht": "wesentlich"}, H_STIL)


def test_filtern_verworfen_nie_uebernommen_nur_wesentlich():
    verworfen = [{**H_STIL, "entscheidung": "verworfen"}]
    behalten, weg = lv.filtern([dict(H_STIL), dict(H_SPRUNG)], verworfen)
    assert behalten == [H_SPRUNG] and weg[0]["grund"] == "bewusst belassen"

    uebernommen = [{**H_SPRUNG, "entscheidung": "uebernommen"}, {**H_STIL, "entscheidung": "uebernommen"}]
    behalten, weg = lv.filtern([dict(H_STIL), dict(H_SPRUNG)], uebernommen)
    # Der übernommene Stilpunkt kommt nicht wieder; der wesentliche schon (die Korrektur trug nicht).
    assert behalten == [H_SPRUNG] and [w["grund"] for w in weg] == ["bereits korrigiert"]

    behalten, weg = lv.filtern([dict(H_SPRUNG), dict(H_SPRUNG)], [])
    assert len(behalten) == 1 and weg[0]["grund"] == "doppelt"


def test_rundlauf_die_pruefung_kommt_zur_ruhe(client, auth_headers, gg):  # noqa: F811
    """Lauf 1 meldet zwei Punkte, der SV entscheidet beide; Lauf 2 meldet dieselben
    Punkte umformuliert — sie erscheinen nicht wieder, und das Urteil ist schlüssig."""
    name, fid, bef = gg('gericht')
    G = f'/api/gutachten/gerichts/{name}'
    client.post(f'{G}/beurteilungen', headers=auth_headers, json={
        'titel': 'T', 'soll_text': 'Soll', 'ist_text': 'Ist', 'kausalitaet_text': 'A führt zu B',
        'befund_ids': [bef[0]['id']], 'beweisfrage_id': fid})
    uid = client.get(f'{G}/beurteilungen', headers=auth_headers).get_json()['beurteilungen'][0]['id']
    L = f'{G}/beurteilung-ki/logik'
    koerper = {'umfang': 'beurteilung', 'beurteilung_id': uid}

    vp = client.post(f'{L}/vorpruefung', headers=auth_headers, json=koerper).get_json()
    assert vp['verlauf'] is True and vp['letzter_lauf'] is None

    r1 = client.post(f'{L}/parse', headers=auth_headers,
                     json={**koerper, 'antwort': _antwort(H_SPRUNG, H_STIL)}).get_json()
    assert r1['schluessig'] is False and all(h.get('verlauf_id') for h in r1['hinweise'])
    ids = {h['art']: h['verlauf_id'] for h in r1['hinweise']}

    vp = client.post(f'{L}/vorpruefung', headers=auth_headers, json=koerper).get_json()
    assert vp['letzter_lauf']['unveraendert'] is True

    E = f'{L}/hinweise'
    assert client.put(f"{E}/{ids['sprung']}", headers=auth_headers,
                      json={'entscheidung': 'verworfen', 'begruendung': 'Log Zeile 12 belegt es'}).status_code == 200
    assert client.put(f"{E}/{ids['formulierung']}", headers=auth_headers,
                      json={'entscheidung': 'uebernommen'}).status_code == 200
    assert client.put(f"{E}/{ids['sprung']}", headers=auth_headers,
                      json={'entscheidung': 'unsinn'}).status_code == 400
    assert client.put(f"{E}/999999", headers=auth_headers, json={'entscheidung': 'verworfen'}).status_code == 404

    p = client.post(f'{L}/prompt', headers=auth_headers, json=koerper).get_json()['prompt']
    assert 'Bereits entschieden' in p and 'Log Zeile 12 belegt es' in p and '[Korrektur übernommen]' in p

    umformuliert = {**H_SPRUNG, "beschreibung": "Ohne Befund wird der Absturz der fehlenden Fehlerbehandlung zugeschrieben."}
    stil = {**H_STIL, "beschreibung": "Der Satz zur Protokollierung ist etwas umständlich formuliert."}
    r2 = client.post(f'{L}/parse', headers=auth_headers,
                     json={**koerper, 'antwort': _antwort(umformuliert, stil)}).get_json()
    assert r2['hinweise'] == [] and r2['schluessig'] is True
    assert sorted(u['grund'] for u in r2['unterdrueckt']) == ['bereits korrigiert', 'bewusst belassen']

    # Ein anderes Gutachten kann die Entscheidung nicht setzen.
    name2, _, _ = gg('privat')
    assert client.put(f"/api/gutachten/gerichts/{name2}/beurteilung-ki/logik/hinweise/{ids['sprung']}",
                      headers=auth_headers, json={'entscheidung': 'offen'}).status_code == 404


def test_neue_beurteilung_im_formular_hat_noch_keinen_verlauf(client, auth_headers, gg):  # noqa: F811
    name, _, bef = gg('gericht')
    r = client.post(f'/api/gutachten/gerichts/{name}/beurteilung-ki/logik/parse', headers=auth_headers,
                    json={'umfang': 'beurteilung', 'ist_text': 'x', 'befund_ids': [bef[0]['id']],
                          'antwort': _antwort(H_SPRUNG)}).get_json()
    assert r['verlauf'] is False and 'verlauf_id' not in r['hinweise'][0]


def test_beweisfrage_hat_einen_eigenen_verlauf(client, auth_headers, gg):  # noqa: F811
    name, fid, _ = gg('gericht')
    L = f'/api/gutachten/gerichts/{name}/beurteilung-ki/logik'
    k = {'umfang': 'beweisfrage', 'beweisfrage_id': fid}
    r = client.post(f'{L}/parse', headers=auth_headers, json={**k, 'antwort': _antwort(H_STIL)}).get_json()
    assert r['verlauf'] is True and r['schluessig'] is True
    vp = client.post(f'{L}/vorpruefung', headers=auth_headers, json=k).get_json()
    assert vp['letzter_lauf']['ergebnis']['hinweise'][0]['entscheidung'] == 'offen'
