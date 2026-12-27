"""#2309 — Privatgutachten aus dem Audit: keine §§ 406/407a ZPO für sich selbst.

§§ 406, 407a ZPO gelten für den gerichtlich bestellten Sachverständigen. Aus dem
Compliance-Audit entsteht immer ein Privatgutachten. Dessen Text darf sich nicht
auf diese Normen berufen. Der Hinweis auf § 406 ZPO für ein **späteres**
Gerichtsverfahren bleibt (dort greift die Norm).
"""
from pathlib import Path

import pytest

from gutachten import audit_to_pg as atp
from gutachten import gerichts_db as gdb
from gutachten import gerichtsgutachten_gen as gen
from gutachten import template_render as tr

ZPO = ("§ 406", "§ 407a")


@pytest.fixture
def db():
    p = Path(__file__).resolve().parent.parent / 'data' / 'db' / 'pytest_pg_norm_2309.sqlite'
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        p.unlink()
    gdb.ensure_db(p)
    yield p
    if p.exists():
        p.unlink()


@pytest.fixture
def fake_audit(monkeypatch):
    monkeypatch.setattr(atp, 'get_audit_summary', lambda db, name: {
        'name': name, 'firma': 'Muster GmbH', 'created_at': '2026-12-01',
        'frameworks': ['ISO/IEC 27001'], 'anzahl_assessments': 3,
        'min_score': 40, 'avg_score': 60, 'top_3_lows': []})
    monkeypatch.setattr(atp, 'save_konvertierung', lambda *a, **k: 1)


def _text(doc):
    teile = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows:
            for c in row.cells:
                teile.append(c.text)
    return "\n".join(teile)


def test_texte_ohne_zpo_fuer_das_privatgutachten():
    for text in (atp.EINHEITLICHER_AUFTRAG_DOKU, atp.PG_BEFUND_DISCLAIMER):
        assert not any(n in text for n in ZPO), text
    # Der Hinweis im Dialog nennt § 406 ZPO nur für ein späteres Gerichtsverfahren.
    h = atp.EINHEITLICHER_AUFTRAG_HINWEIS
    assert '§ 407a' not in h
    assert h.count('§ 406') == 1 and 'späteren Gerichtsverfahren' in h


def test_einheitlicher_auftrag_druckt_keine_zpo_norm(db, fake_audit):
    atp.convert_audit_to_pg(db, 'Audit X', 'PG X', 'Dr. Muster',
                            audit_teil_des_gutachtens=True)
    gdb.save_beweisfrage(db, projekt_name='PG X', nr=1, frage_text='Ist ISMS wirksam?')
    txt = _text(gen.build_gerichtsgutachten_docx('PG X', db))
    assert 'Bestandteil dieser Begutachtung' in txt
    assert not any(n in txt for n in ZPO), [z for z in txt.splitlines() if any(n in z for n in ZPO)]


def test_vorlagen_pfad_privat_ohne_zpo_ueberschriften(db):
    gdb.save_gerichts_projekt(db, name='PG Y', gutachten_art='privat', auftraggeber='A',
                              auftrags_art='Prüfung', sv_name='SV')
    gdb.save_verfahrensereignis(db, projekt_name='PG Y', ereignis_typ='selbstcheck',
                                titel='Selbstcheck', beschreibung='ok', empfaenger=[])
    ctx = tr.build_template_context(db, 'PG Y')
    ctx['hilfspersonen'] = [{'name': 'Helfer', 'rolle': 'Forensik'}]
    titel = [b[0] for b in tr._build_blocks('gutachten_volltext', ctx) if isinstance(b[0], str)]
    assert 'Unabhängigkeit und Neutralität' in titel and 'Hinzugezogene Hilfspersonen' in titel
    assert not any(n in t for t in titel for n in ZPO)
    # Gerichtsgutachten unverändert
    ctx['projekt'] = {**ctx['projekt'], 'gutachten_art': 'gericht'}
    titel = [b[0] for b in tr._build_blocks('gutachten_volltext', ctx) if isinstance(b[0], str)]
    assert 'Befangenheitsprüfung (§ 406 ZPO)' in titel
    assert 'Hinzugezogene Hilfspersonen (§ 407a Abs. 2 ZPO)' in titel
