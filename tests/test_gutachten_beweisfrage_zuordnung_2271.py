"""#2271 — Befunde/Beurteilungen je Beweisfrage, automatisch nummeriert.

Tragend sind drei Zusagen:
- Die Nummer folgt der Hauptfrage (``4.<Frage>.<lfd>``) und wird beim Lesen
  gerechnet. Umsortieren der Fragen zieht sie nach, nichts bleibt stehen.
- Ein Speichern, das die Zuordnung nicht nennt, leert sie nicht (#1805).
- Bestandsgutachten ohne Zuordnung drucken unverändert.
"""
from pathlib import Path

import pytest

from gutachten import gerichts_db as gdb
from gutachten import gerichtsgutachten_gen as gen
from gutachten import nummerierung as num


@pytest.fixture
def db():
    p = Path(__file__).resolve().parent.parent / 'data' / 'db' / 'pytest_bf_zuordnung_2271.sqlite'
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        p.unlink()
    gdb.ensure_db(p)
    yield p
    if p.exists():
        p.unlink()


@pytest.fixture(autouse=True)
def _full_license():
    from server import license_state
    cur = license_state._current
    prev = (cur.state, list(cur.modules))
    cur.state, cur.modules = 'ok', ['gutachten']
    yield
    cur.state, cur.modules = prev[0], prev[1]


def _projekt(db, name):
    gdb.save_gerichts_projekt(db, name=name, gutachten_art='gericht', gericht='LG',
                              aktenzeichen='1/26', sv_name='Dr. SV',
                              vertraulichkeit='STRENG VERTRAULICH')
    f1 = gdb.save_beweisfrage(db, projekt_name=name, nr=1, frage_text='Ist das System fehlerfrei?')
    f2 = gdb.save_beweisfrage(db, projekt_name=name, nr=2, frage_text='Wurde protokolliert?')
    f3 = gdb.save_beweisfrage(db, projekt_name=name, nr=3, frage_text='Gab es einen Zugriff?')
    return f1, f2, f3


def _nr(liste, titel):
    return next(e['nr'] for e in liste if e['titel'] == titel)


# ── Reine Rechnung ──────────────────────────────────────────────────────────

def test_nummer_folgt_hauptfrage_und_lfd():
    fragen = [{'id': 10, 'nr': 1}, {'id': 20, 'nr': 2}]
    e = [{'id': 1, 'titel': 'a', 'beweisfrage_id': 20},
         {'id': 2, 'titel': 'b', 'beweisfrage_id': 10},
         {'id': 3, 'titel': 'c', 'beweisfrage_id': 20},
         {'id': 4, 'titel': 'd', 'beweisfrage_id': None, 'nr': ''},
         {'id': 5, 'titel': 'e', 'beweisfrage_id': None, 'nr': '4.9'}]
    out = num.nummeriere(e, fragen, 'befund')
    assert [x['titel'] for x in out] == ['d', 'e', 'b', 'a', 'c']   # allgemein vorweg
    assert _nr(out, 'a') == '4.2.1' and _nr(out, 'c') == '4.2.2' and _nr(out, 'b') == '4.1.1'
    assert _nr(out, 'd') == '4.0.1'            # allgemein ohne Hand-Nummer
    assert _nr(out, 'e') == '4.9'              # Hand-Nummer gilt ohne Frage weiter


def test_geloeschte_frage_und_weitere_werden_bereinigt():
    fragen = [{'id': 10, 'nr': 1}, {'id': 20, 'nr': 2}]
    e = [{'id': 1, 'titel': 'a', 'beweisfrage_id': 99,
          'weitere_beweisfrage_ids': [20, 99, 20, 10]}]
    out = num.nummeriere(e, fragen, 'beurteilung')
    assert out[0]['beweisfrage_id'] is None    # Frage weg → allgemein
    assert out[0]['nr'] == '5.0.1'
    assert out[0]['weitere_beweisfrage_ids'] == [20, 10]


def test_zu_frage_beruecksichtigt_weitere_fragen():
    e = [{'id': 1, 'beweisfrage_id': 10, 'weitere_beweisfrage_ids': [20]},
         {'id': 2, 'beweisfrage_id': 20, 'weitere_beweisfrage_ids': []},
         {'id': 3, 'beweisfrage_id': None, 'weitere_beweisfrage_ids': []}]
    assert [x['id'] for x in num.zu_frage(e, 20)] == [1, 2]
    assert [x['id'] for x in num.zu_frage(e, None)] == [3]


# ── Datenbank ───────────────────────────────────────────────────────────────

def test_nummer_zieht_beim_umsortieren_der_fragen_nach(db):
    f1, f2, _ = _projekt(db, 'BZ1')
    gdb.save_befund(db, projekt_name='BZ1', titel='A', beweisfrage_id=f2)
    gdb.save_befund(db, projekt_name='BZ1', titel='B', beweisfrage_id=f2)
    gdb.save_befund(db, projekt_name='BZ1', titel='C', beweisfrage_id=f1)
    l = gdb.list_befunde(db, 'BZ1')
    assert (_nr(l, 'A'), _nr(l, 'B'), _nr(l, 'C')) == ('4.2.1', '4.2.2', '4.1.1')
    # Fragen 1 und 2 tauschen (so arbeitet ▲▼ im Reiter Beweisfragen, #2126)
    gdb.save_beweisfrage(db, id=f1, projekt_name='BZ1', nr=2, frage_text='Ist das System fehlerfrei?')
    gdb.save_beweisfrage(db, id=f2, projekt_name='BZ1', nr=1, frage_text='Wurde protokolliert?')
    l = gdb.list_befunde(db, 'BZ1')
    assert (_nr(l, 'A'), _nr(l, 'B'), _nr(l, 'C')) == ('4.1.1', '4.1.2', '4.2.1')


def test_anzeige_nummer_wird_nicht_als_hand_nummer_gespeichert(db):
    f1, _, _ = _projekt(db, 'BZ2')
    bid = gdb.save_befund(db, projekt_name='BZ2', titel='A', nr='4.1.1', beweisfrage_id=f1)
    roh = gdb._list_simple(db, 'gerichtsgutachten_befunde', 'BZ2')
    assert roh[0]['nr'] == ''
    # Frage lösen → allgemein, gerechnet 4.0.1 statt eines eingefrorenen „4.1.1"
    gdb.save_befund(db, id=bid, projekt_name='BZ2', titel='A', beweisfrage_id=None)
    assert gdb.list_befunde(db, 'BZ2')[0]['nr'] == '4.0.1'


def test_teil_update_erhaelt_zuordnung(db):
    f1, f2, _ = _projekt(db, 'BZ3')
    uid = gdb.save_beurteilung(db, projekt_name='BZ3', titel='U', beweisfrage_id=f1,
                               weitere_beweisfrage_ids=[f2])
    gdb.save_beurteilung(db, id=uid, projekt_name='BZ3', titel='U neu')   # nennt sie nicht
    u = gdb.list_beurteilungen(db, 'BZ3')[0]
    assert u['beweisfrage_id'] == f1 and u['weitere_beweisfrage_ids'] == [f2]
    assert u['nr'] == '5.1.1' and u['titel'] == 'U neu'


def test_frage_loeschen_macht_eintraege_allgemein(db):
    f1, _, _ = _projekt(db, 'BZ4')
    gdb.save_befund(db, projekt_name='BZ4', titel='A', beweisfrage_id=f1)
    gdb.delete_beweisfrage(db, f1)
    b = gdb.list_befunde(db, 'BZ4')[0]
    assert b['beweisfrage_id'] is None and b['nr'] == '4.0.1'


def test_reihenfolge_innerhalb_einer_frage(db):
    f1, _, _ = _projekt(db, 'BZ5')
    a = gdb.save_befund(db, projekt_name='BZ5', titel='A', beweisfrage_id=f1)
    b = gdb.save_befund(db, projekt_name='BZ5', titel='B', beweisfrage_id=f1)
    gdb.set_reihenfolge(db, 'befund', 'BZ5', [b, a])
    l = gdb.list_befunde(db, 'BZ5')
    assert (_nr(l, 'B'), _nr(l, 'A')) == ('4.1.1', '4.1.2')


def test_bestand_ohne_zuordnung_behaelt_hand_nummer(db):
    _projekt(db, 'BZ6')
    gdb.save_befund(db, projekt_name='BZ6', nr='4.1', titel='Alt')
    gdb.save_beurteilung(db, projekt_name='BZ6', nr='5.1', titel='Alt U')
    assert gdb.list_befunde(db, 'BZ6')[0]['nr'] == '4.1'
    assert gdb.list_beurteilungen(db, 'BZ6')[0]['nr'] == '5.1'


# ── Export ──────────────────────────────────────────────────────────────────

def _text(doc):
    return "\n".join(p.text for p in doc.paragraphs)


def test_export_gruppiert_und_druckt_befundnummern(db):
    f1, f2, _ = _projekt(db, 'BZ7')
    b1 = gdb.save_befund(db, projekt_name='BZ7', titel='Logauszug', beweisfrage_id=f2,
                         weitere_beweisfrage_ids=[f1], beschreibung_text='x')
    gdb.save_beurteilung(db, projekt_name='BZ7', titel='Protokollierung', beweisfrage_id=f2,
                         befund_ids=[b1], soll_text='s')
    txt = _text(gen.build_gerichtsgutachten_docx('BZ7', db))
    assert 'Zu Beweisfrage 2: Wurde protokolliert?' in txt
    assert '4.2.1 Logauszug' in txt and '5.2.1 Protokollierung' in txt
    assert 'Bezug zu Befunden: 4.2.1' in txt          # Nummer, nicht DB-ID
    assert 'Auch relevant für Beweisfrage: 1' in txt
    assert txt.count('4.2.1 Logauszug') == 1          # einmal gedruckt, nicht je Frage


def test_export_bestand_ohne_zwischenzeilen(db):
    _projekt(db, 'BZ8')
    gdb.save_befund(db, projekt_name='BZ8', nr='4.1', titel='Alt', beschreibung_text='x')
    txt = _text(gen.build_gerichtsgutachten_docx('BZ8', db))
    assert '4.1 Alt' in txt
    assert 'Zu Beweisfrage' not in txt and 'Allgemeine Feststellungen' not in txt


def test_vorlagen_pfad_gruppiert_wie_standard(db):
    from gutachten import template_render as tr
    f1, _, _ = _projekt(db, 'BZ9')
    gdb.save_befund(db, projekt_name='BZ9', titel='A', beweisfrage_id=f1)
    gdb.save_befund(db, projekt_name='BZ9', titel='Allg')
    ctx = tr.build_template_context(db, 'BZ9')
    blocks = tr._build_blocks('befunde', ctx)
    labels = [b[2] for b in blocks if len(b) > 2 and isinstance(b[2], str)]
    titel = [b[0] for b in blocks]
    assert 'Allgemeine Feststellungen' in labels
    assert 'Zu Beweisfrage 1: ' in labels
    assert '4.1.1 A' in titel and '4.0.1 Allg' in titel


# ── API ─────────────────────────────────────────────────────────────────────

def test_api_reihenfolge_und_felder(client, auth_headers, db, monkeypatch):
    from server.api import gutachten as api
    monkeypatch.setattr(api, 'DB_PATH', db)
    f1, _, _ = _projekt(db, 'BZ10')
    r = client.post('/api/gutachten/gerichts/BZ10/befunde', headers=auth_headers,
                    json={'titel': 'A', 'beweisfrage_id': f1})
    assert r.status_code == 201
    a = r.get_json()['id']
    b = client.post('/api/gutachten/gerichts/BZ10/befunde', headers=auth_headers,
                    json={'titel': 'B', 'beweisfrage_id': f1}).get_json()['id']
    r = client.post('/api/gutachten/gerichts/BZ10/befunde/reihenfolge', headers=auth_headers,
                    json={'ids': [b, a]})
    assert r.status_code == 200
    l = client.get('/api/gutachten/gerichts/BZ10/befunde', headers=auth_headers).get_json()['befunde']
    assert [(x['titel'], x['nr']) for x in l] == [('B', '4.1.1'), ('A', '4.1.2')]
    r = client.post('/api/gutachten/gerichts/BZ10/befunde/reihenfolge', headers=auth_headers,
                    json={'ids': ['x']})
    assert r.status_code == 400
