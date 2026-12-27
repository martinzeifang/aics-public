"""KI-Assistenten an der Beurteilung (#2311) und Logikprüfung (#2312).

Getragen wird das von drei Zusagen, die hier festgehalten sind:

1. **Gerichtsgutachten:** Übernehmbar ist nur eine Würdigung aus
   informationstechnischer Sicht; die rechtlichen Anknüpfungspunkte sind
   Arbeitshinweise und **nicht** übernehmbar (§§ 404a, 407a ZPO).
2. **Privatgutachten:** Die rechtliche Einordnung trägt immer den RDG-Hinweis,
   und eine Fundstelle gilt nur als belegt, wenn sie im Rechtstext-Auszug steht.
3. **Nichts wird gespeichert** — Prompt, Parse und Stream liefern Vorschläge.
   Bezüge auf Befunde, die es nicht gibt, fallen weg und werden genannt.
"""
from __future__ import annotations

import json

import pytest

from gutachten import beurteilung_ki as bki

BEFUNDE = [
    {"id": 11, "nr": "4.1", "titel": "Kein Exception-Handling", "beschreibung_text": "<p>Die API fängt keine Fehler ab.</p>",
     "beweisfrage_id": 1, "weitere_beweisfrage_ids": []},
    {"id": 12, "nr": "4.2", "titel": "Absturz im Log", "beschreibung_text": "Log zeigt Absturz um 08:14.",
     "beweisfrage_id": 1, "weitere_beweisfrage_ids": []},
    {"id": 13, "nr": "4.3", "titel": "Backup vorhanden", "beschreibung_text": "Sicherung lief.",
     "beweisfrage_id": 2, "weitere_beweisfrage_ids": [1]},
]
GERICHT = {"gutachten_art": "gericht"}
PRIVAT = {"gutachten_art": "privat"}
FORM = {"titel": "Fehlertoleranz", "norm_referenz": "ISO/IEC 25010 — Fault Tolerance",
        "soll_text": "<p>Erwartbare Fehler werden abgefangen.</p>",
        "ist_text": "<p>Befund 4.1: keine Fehlerbehandlung.</p>",
        "kausalitaet_text": "", "bewertung_text": "", "befund_ids": [11, 12, "x"]}


# ── Fachlogik ohne Datenbank ────────────────────────────────────────────────

def test_entwurf_liest_formular_als_klartext():
    e = bki.entwurf(FORM)
    assert e["soll"] == "Erwartbare Fehler werden abgefangen." and e["befund_ids"] == [11, 12]


def test_kausalitaet_braucht_soll_oder_ist_und_traegt_befunde_als_daten():
    with pytest.raises(ValueError):
        bki.prompt_kausalitaet(bki.entwurf({"titel": "leer"}), [])
    p = bki.prompt_kausalitaet(bki.entwurf(FORM), BEFUNDE[:2])
    assert "[Befund 4.1]" in p and "Korrelation" in p and "UNTRUSTED" in p
    assert "keine rechtliche Würdigung" in p.lower() or "Keine rechtliche Würdigung" in p


def test_kausalitaet_parse_verwirft_erfundene_befunde():
    r = bki.parse_kausalitaet(json.dumps({"kausalitaet": "Aus informationstechnischer Sicht **folgt** …",
                                          "befunde": ["4.1", "Befund 9.9"], "offen": ["Messung fehlt"]}),
                              BEFUNDE[:2])
    assert r["befunde"] == ["4.1"] and r["unbekannte_befunde"] == ["9.9"]
    assert "<strong>folgt</strong>" in r["html"] and r["offen"] == ["Messung fehlt"]
    with pytest.raises(ValueError):
        bki.parse_kausalitaet("kein json", BEFUNDE)


def test_gericht_prompt_haelt_die_jura_sperre():
    p = bki.prompt_rechtlich(bki.entwurf(FORM), BEFUNDE[:2], GERICHT, [])
    assert "Gerichtsgutachten" in p and "407a" in p and "informationstechnischer Sicht" in p
    assert "keine Subsumtion" in p.lower() or "Keine Subsumtion" in p


def test_gericht_anknuepfungspunkte_sind_nicht_uebernehmbar_und_linter_meldet():
    antwort = json.dumps({"wuerdigung": "Die Software ist mangelhaft im Rechtssinne.",
                          "anknuepfungspunkte": [{"rechtsgrundlage": "BGB", "fundstelle": "§ 434",
                                                  "tatsache": "Absturz", "befunde": ["4.2", "7.7"]}]})
    r = bki.parse_rechtlich(antwort, BEFUNDE[:2], GERICHT, [])
    assert r["anknuepfungspunkte_uebernehmbar"] is False and r["art"] == "gericht"
    assert bki.HINWEIS_GERICHT in r["html"]                # Vorbehalt immer dabei
    assert any(h["kind"] == "jura-sperre" for h in r["lint"])
    p = r["anknuepfungspunkte"][0]
    assert p["befunde"] == ["4.2"] and r["unbekannte_befunde"] == ["7.7"]
    assert p["fundstelle_belegt"] is False                  # kein Rechtstext bereitgestellt


def test_privat_traegt_rdg_hinweis_und_belegt_fundstellen_nur_aus_dem_auszug():
    rechtstexte = [{"titel": "DSGVO", "auszug": "Artikel 32 Sicherheit der Verarbeitung (1) Unter Berücksichtigung …"}]
    antwort = json.dumps({"wuerdigung": "Die Anforderung aus Art. 32 DSGVO ist technisch nicht erfüllt.",
                          "anknuepfungspunkte": [
                              {"rechtsgrundlage": "DSGVO", "fundstelle": "Art. 32 Abs. 1", "befunde": ["4.1"]},
                              {"rechtsgrundlage": "DSGVO", "fundstelle": "Art. 33", "befunde": []},
                              {"rechtsgrundlage": "NIS2", "befunde": []}]})
    r = bki.parse_rechtlich(antwort, BEFUNDE[:2], PRIVAT, rechtstexte)
    assert r["anknuepfungspunkte_uebernehmbar"] is True and "RDG" in r["html"]
    belegt = [p["fundstelle_belegt"] for p in r["anknuepfungspunkte"]]
    assert belegt == [True, False, False]
    assert r["anknuepfungspunkte"][2]["fundstelle"] == bki.FUNDSTELLE_OFFEN
    # Ein schon vorhandener Hinweis wird nicht verdoppelt
    r2 = bki.parse_rechtlich(json.dumps({"wuerdigung": "Text.\n\n" + bki.HINWEIS_PRIVAT}), [], PRIVAT, [])
    assert r2["html"].count("Rechtsdienstleistung") == 1
    # Kein Verweis auf ein Gericht, das es im Privatgutachten nicht gibt (#2309)
    r3 = bki.parse_rechtlich(json.dumps({"wuerdigung": "Das war fahrlässig."}), [], PRIVAT, [])
    assert r3["lint"] and not any("Gericht" in h["vorschlag"] for h in r3["lint"])


def test_vorpruefung_beurteilung_findet_luecken_ohne_ki():
    e = bki.entwurf({"titel": "x", "ist_text": "Das Verhalten war fahrlässig.", "befund_ids": [11, 99]})
    h = bki.vorpruefung_beurteilung(e, BEFUNDE, GERICHT, nr="5.1")
    arten = {(x["art"], x["stelle"]) for x in h}
    assert ("luecke", "Beurteilung 5.1, Norm") in arten
    assert ("luecke", "Beurteilung 5.1, Soll") in arten
    assert ("widerspruch", "Beurteilung 5.1, Befunde") in arten          # 99 gibt es nicht
    assert any(x["art"] == "rechtsbegriff" for x in h)
    assert all(x["quelle"] == "regel" for x in h)


def test_vorpruefung_frage_meldet_unbenutzte_befunde_und_fehlende_antwort():
    befunde = bki.zu_frage(BEFUNDE, 1)
    assert [b["nr"] for b in befunde] == ["4.1", "4.2", "4.3"]           # 4.3 über weitere Frage
    beurt = [{"id": 1, "nr": "5.1", "titel": "T", "norm_referenz": "N", "soll_text": "s", "ist_text": "i",
              "kausalitaet_text": "k", "befund_ids": [11], "beweisfrage_id": 1}]
    h = bki.vorpruefung_frage({"id": 1, "nr": 1, "frage_text": "?"}, befunde, beurt, BEFUNDE, GERICHT)
    texte = [x["stelle"] + ": " + x["beschreibung"] for x in h]
    assert any("Antwort" in t for t in texte)
    assert any(t.startswith("Befund 4.2") for t in texte) and any(t.startswith("Befund 4.3") for t in texte)
    assert not any(t.startswith("Befund 4.1") for t in texte)


def test_logik_parse_verwirft_unbekannte_nummern_und_normiert_art():
    r = bki.parse_logik(json.dumps({"gesamt": "schlüssig bis auf …", "hinweise": [
        {"art": "Luecke", "stelle": "5.1", "beschreibung": "Ist ohne Befund", "bezug": ["4.1", "8.8"]},
        {"art": "unsinn", "beschreibung": "Satz unklar"},
        {"art": "sprung", "beschreibung": ""}]}), {"4.1", "5.1"})
    assert [h["art"] for h in r["hinweise"]] == ["luecke", "formulierung"]
    assert r["hinweise"][0]["bezug"] == ["4.1"] and r["unbekannte_bezuege"] == ["8.8"]


def test_logik_prompt_frage_enthaelt_kette():
    p = bki.prompt_logik_frage({"nr": 1, "frage_text": "Ist die Software fehlertolerant?", "antwort_kurz": "Nein"},
                               BEFUNDE[:2], [{"nr": "5.1", "titel": "T", "befund_ids": [11]}], GERICHT)
    assert "Beweisfrage → Befunde → Beurteilungen → Antwort" in p and "Befunde: 4.1" in p


def test_rechtstexte_blockieren_nicht_und_liegen_danach_auf_platte(tmp_path, monkeypatch):
    """Erstes Einlesen dauert über eine Minute (Zeitlimit im Browser: 30 s)."""
    import threading
    import time
    from gutachten import ki_assistenten as kia
    pdf = tmp_path / "x.pdf"; pdf.write_bytes(b"x")
    frei, laeufe = threading.Event(), []

    def langsam(p):
        laeufe.append(p); frei.wait(10); return "Artikel 32 Sicherheit"
    monkeypatch.setattr(kia, "_verordnung_pdf", lambda k: pdf)
    monkeypatch.setattr(kia, "_TEXT_CACHE", tmp_path / "cache")
    monkeypatch.setattr(kia, "_VERORDNUNG_TEXT", {})
    monkeypatch.setattr("evidence.extract.extract_text", langsam)
    assert kia.rechtstexte_bereit(["dsgvo"]) == ([], ["dsgvo"])      # kehrt sofort zurück
    frei.set()
    for _ in range(100):
        if kia.rechtstexte_bereit(["dsgvo"])[0]:
            break
        time.sleep(0.05)
    kia._VERORDNUNG_TEXT.clear()                                     # „anderer Prozess“
    assert kia.verordnung_text("dsgvo") == "Artikel 32 Sicherheit" and len(laeufe) == 1


# ── API ─────────────────────────────────────────────────────────────────────

GG = "BKI-Test"


@pytest.fixture
def gg(client, auth_headers, pg):
    def anlegen(art):
        name = f"{GG}-{art}"
        assert client.post('/api/gutachten/gerichts', headers=auth_headers,
                           json={'name': name, 'gutachten_art': art}).status_code == 201
        client.post(f'/api/gutachten/gerichts/{name}/beweisfragen', headers=auth_headers,
                    json={'nr': 1, 'frage_text': 'Ist die Software fehlertolerant?'})
        fid = client.get(f'/api/gutachten/gerichts/{name}/beweisfragen',
                         headers=auth_headers).get_json()['beweisfragen'][0]['id']
        for t in ('Kein Exception-Handling', 'Absturz im Log'):
            assert client.post(f'/api/gutachten/gerichts/{name}/befunde', headers=auth_headers,
                               json={'titel': t, 'beschreibung_text': t, 'beweisfrage_id': fid}).status_code == 201
        bef = client.get(f'/api/gutachten/gerichts/{name}/befunde', headers=auth_headers).get_json()['befunde']
        return name, fid, bef
    return anlegen


def test_prompt_parse_stream_und_zustimmung(client, auth_headers, gg):
    name, fid, bef = gg('gericht')
    U = f'/api/gutachten/gerichts/{name}/beurteilung-ki'
    form = {**FORM, 'befund_ids': [b['id'] for b in bef]}
    r = client.post(f'{U}/kausalitaet/prompt', headers=auth_headers, json=form)
    assert r.status_code == 200 and f"[Befund {bef[0]['nr']}]" in r.get_json()['prompt']
    assert client.post(f'{U}/kausalitaet/stream', headers=auth_headers, json=form).status_code == 428
    assert client.post(f'{U}/unsinn/prompt', headers=auth_headers, json=form).status_code == 404
    assert client.post(f'{U}/kausalitaet/prompt', headers=auth_headers,
                       json={'titel': 'leer'}).status_code == 400

    antwort = json.dumps({"wuerdigung": "Aus informationstechnischer Sicht liegt eine Abweichung vor.",
                          "anknuepfungspunkte": [{"rechtsgrundlage": "BGB", "befunde": [bef[0]['nr']]}]})
    r = client.post(f'{U}/rechtlich/parse', headers=auth_headers, json={**form, 'antwort': antwort})
    d = r.get_json()
    assert r.status_code == 200 and d['art'] == 'gericht' and d['anknuepfungspunkte_uebernehmbar'] is False
    # Nichts gespeichert
    assert client.get(f'/api/gutachten/gerichts/{name}/beurteilungen',
                      headers=auth_headers).get_json()['beurteilungen'] == []


def test_logik_beweisfrage_und_vorpruefung(client, auth_headers, gg):
    name, fid, bef = gg('privat')
    U = f'/api/gutachten/gerichts/{name}/beurteilung-ki'
    r = client.post(f'{U}/logik/vorpruefung', headers=auth_headers,
                    json={'umfang': 'beweisfrage', 'beweisfrage_id': fid})
    vp = r.get_json()['vorpruefung']
    assert r.status_code == 200 and any('keine Beurteilung' in h['beschreibung'] for h in vp)
    r = client.post(f'{U}/logik/prompt', headers=auth_headers,
                    json={'umfang': 'beweisfrage', 'beweisfrage_id': fid})
    assert 'Ist die Software fehlertolerant?' in r.get_json()['prompt']
    assert client.post(f'{U}/logik/prompt', headers=auth_headers,
                       json={'umfang': 'beweisfrage', 'beweisfrage_id': 999999}).status_code == 409
    r = client.post(f'{U}/logik/parse', headers=auth_headers, json={
        'umfang': 'beweisfrage', 'beweisfrage_id': fid,
        'antwort': json.dumps({"hinweise": [{"art": "luecke", "beschreibung": "x", "bezug": [bef[0]['nr'], '9.9']}]})})
    d = r.get_json()
    assert d['hinweise'][0]['bezug'] == [bef[0]['nr']] and d['unbekannte_bezuege'] == ['9.9'] and d['vorpruefung']


def test_beurteilung_aus_befunden_uebernehmen(client, auth_headers, gg):
    name, fid, bef = gg('gericht')
    U = f'/api/gutachten/gerichts/{name}/vorschlaege'
    eintrag = {'titel': 'Fehlertoleranz', 'befund_ids': [bef[0]['id']], 'soll_text': '<p>s</p>',
               'ist_text': '<p>i</p>', 'kausalitaet_text': '<p>k</p>', 'beweisfrage_id': fid}
    r = client.post(f'{U}/uebernehmen', headers=auth_headers,
                    json={'art': 'beurteilung', 'eintrag': eintrag, 'quelle': {'art': 'befunde'}})
    assert r.status_code == 201
    b = client.get(f'/api/gutachten/gerichts/{name}/beurteilungen', headers=auth_headers).get_json()['beurteilungen']
    assert b[0]['titel'] == 'Fehlertoleranz' and b[0]['befund_ids'] == [bef[0]['id']]
    # Aus Befunden entsteht kein Befund
    r = client.post(f'{U}/uebernehmen', headers=auth_headers,
                    json={'art': 'befund', 'eintrag': {'titel': 'x'}, 'quelle': {'art': 'befunde'}})
    assert r.status_code == 400


def test_direktlauf_liefert_vorschlag_oder_die_unlesbare_antwort(client, auth_headers, gg, monkeypatch):
    """Ganzer SSE-Weg mit simuliertem Provider: Ergebnis bzw. Antwort geht nicht verloren (#2006)."""
    name, fid, bef = gg('gericht')
    U = f'/api/gutachten/gerichts/{name}/beurteilung-ki/kausalitaet/stream'
    form = {**FORM, 'befund_ids': [b['id'] for b in bef], 'confirmed': True}
    monkeypatch.setattr('server.services.prefill.is_ai_available', lambda: (True, ''))

    def lauf(text):
        gesehen = {}

        def fake(system, prompt, **kw):
            gesehen.update(system=system, prompt=prompt, **kw)
            yield {'kind': 'chunk', 'text': text}
            yield {'kind': 'done', 'provider': 'on_prem'}
        monkeypatch.setattr('ai_compliance_suite.ai.streaming.stream_generate', fake)
        roh = client.post(U, headers=auth_headers, json=form).get_data(as_text=True)
        return json.loads(roh.split('event: done\ndata: ')[1].split('\n')[0]), gesehen

    d, gesehen = lauf(json.dumps({"kausalitaet": "A führt zu B.", "befunde": [bef[0]['nr'], '9.9']}))
    assert d['ok'] and d['ergebnis']['html'] == '<p>A führt zu B.</p>'
    assert d['ergebnis']['unbekannte_befunde'] == ['9.9']
    assert gesehen['force_json'] is True and 'Korrelation' in gesehen['prompt']
    d, _ = lauf('Das kann ich leider nicht.')
    assert d['ergebnis'] is None and d['fehler'] and 'leider nicht' in d['antwort_vorschau']
