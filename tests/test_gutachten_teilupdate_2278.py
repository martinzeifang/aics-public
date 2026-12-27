"""#2278 — Projekt speichern ist ein Teil-Update.

Ein PUT mit nur ``status`` leerte Gericht, Aktenzeichen, Thema und die Meta
(letzter Selbstcheck), ohne Fehlermeldung. Dieselbe Klasse wie #1805/#1771/#1540:
Der Schutz gehört in die Speicherfunktion, nicht in jeden Aufrufer.
"""
from pathlib import Path

import pytest

from gutachten import gerichts_db as gdb


@pytest.fixture
def db():
    p = Path(__file__).resolve().parent.parent / 'data' / 'db' / 'pytest_teilupdate_2278.sqlite'
    p.parent.mkdir(parents=True, exist_ok=True)
    gdb.ensure_db(p)
    yield p


def test_nicht_genannte_felder_bleiben(db):
    gdb.save_gerichts_projekt(db, name='TU1', gericht='LG Musterstadt', aktenzeichen='3 O 1/26',
                              thema='Datenverlust', meta={'last_selbstcheck': {'ok': True}})
    gdb.save_gerichts_projekt(db, name='TU1', status='finalisiert')
    p = gdb.load_gerichts_projekt(db, 'TU1')
    assert p['status'] == 'finalisiert'
    assert (p['gericht'], p['aktenzeichen'], p['thema']) == ('LG Musterstadt', '3 O 1/26', 'Datenverlust')
    assert p['meta'] == {'last_selbstcheck': {'ok': True}}


def test_ausdruecklich_leer_bleibt_leer(db):
    gdb.save_gerichts_projekt(db, name='TU2', kammer='3. Zivilkammer')
    gdb.save_gerichts_projekt(db, name='TU2', kammer='')
    assert gdb.load_gerichts_projekt(db, 'TU2')['kammer'] == ''


def test_neues_projekt_bekommt_vorgaben(db):
    gdb.save_gerichts_projekt(db, name='TU3')
    p = gdb.load_gerichts_projekt(db, 'TU3')
    assert p['gutachten_art'] == 'gericht' and p['gericht'] == ''
