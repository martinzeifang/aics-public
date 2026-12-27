"""#2308 — Teilgutachten (Fragenauswahl) und Kurzfassung.

Tragend sind vier Zusagen:
- Ein Auszug ist **immer** als „kein vollständiges Gutachten“ gekennzeichnet:
  Titel, Hinweiskasten, Kopfzeile jeder Seite, Dateiname. Das gilt auch, wenn
  eine Vorlage den Hinweis nicht trägt.
- Das Teilgutachten enthält die Befunde/Beurteilungen der gewählten Fragen
  (Haupt- oder weitere Frage), die allgemeinen Feststellungen und die Befunde,
  auf die eine Beurteilung verweist. Andere fehlen. Die Nummern bleiben.
- Die Kurzfassung enthält nur Fragen und Antworten.
- Ohne ``art`` bleibt das vollständige Gutachten unverändert.
"""
from io import BytesIO
from pathlib import Path

import pytest
from docx import Document

from gutachten import auszuege as az
from gutachten import gerichts_db as gdb
from gutachten import gerichtsgutachten_gen as gen
from gutachten import template_render as tr
from gutachten import vorlagen_standard as vs


@pytest.fixture
def db():
    p = Path(__file__).resolve().parent.parent / 'data' / 'db' / 'pytest_teil_kurz_2308.sqlite'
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
    """Drei Fragen. Befunde: je Frage einer, einer allgemein, einer mit Hauptfrage 3
    und weiterer Frage 1, einer zu Frage 2, auf den eine Beurteilung zu Frage 1 verweist."""
    gdb.save_gerichts_projekt(db, name=name, gutachten_art='gericht', gericht='LG Musterstadt',
                              aktenzeichen='1 O 1/26', sv_name='Dr. Muster',
                              vertraulichkeit='VERTRAULICH', thema='Testsystem')
    f1 = gdb.save_beweisfrage(db, projekt_name=name, nr=1, frage_text='Ist das System fehlerfrei?',
                              antwort_kurz='Nein', antwort_text='Es gibt zwei Mängel.')
    f2 = gdb.save_beweisfrage(db, projekt_name=name, nr=2, frage_text='Wurde protokolliert?',
                              antwort_kurz='Ja', antwort_text='Lückenlos.')
    f3 = gdb.save_beweisfrage(db, projekt_name=name, nr=3, frage_text='Gab es einen Zugriff?',
                              antwort_kurz='Unklar', antwort_text='Non liquet.')
    gdb.save_befund(db, projekt_name=name, titel='Allgemeines Setup')
    gdb.save_befund(db, projekt_name=name, titel='Fehlerbild', beweisfrage_id=f1)
    log = gdb.save_befund(db, projekt_name=name, titel='Logauszug', beweisfrage_id=f2)
    gdb.save_befund(db, projekt_name=name, titel='Nur Protokoll', beweisfrage_id=f2)
    gdb.save_befund(db, projekt_name=name, titel='Zugriffsspur', beweisfrage_id=f3,
                    weitere_beweisfrage_ids=[f1])
    gdb.save_befund(db, projekt_name=name, titel='Fremdzugriff', beweisfrage_id=f3)
    gdb.save_beurteilung(db, projekt_name=name, titel='Mangel bewertet', beweisfrage_id=f1,
                         befund_ids=[log], soll_text='Soll')
    gdb.save_beurteilung(db, projekt_name=name, titel='Protokoll bewertet', beweisfrage_id=f2,
                         soll_text='Soll')
    return f1, f2, f3


def _body(doc):
    teile = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows:
            for c in row.cells:
                teile.append(c.text)
    return "\n".join(teile)


def _kopf(doc):
    return "\n".join(p.text for s in doc.sections for p in s.header.paragraphs)


# ── Auswahl ─────────────────────────────────────────────────────────────────

def test_art_und_fragen_werden_streng_geprueft():
    assert az.normalisiere_art('') == 'vollstaendig'
    assert az.normalisiere_art('Teilgutachten') == 'teilgutachten'
    with pytest.raises(ValueError):
        az.normalisiere_art('teilgutachen')   # kein stilles Zurückfallen auf „vollständig“
    assert az.parse_fragen('3, 5,3') == [3, 5]
    with pytest.raises(ValueError):
        az.parse_fragen('3;5')


def test_teilgutachten_ohne_auswahl_oder_mit_fremder_frage_wird_abgelehnt(db):
    f1, _, _ = _projekt(db, 'TK0')
    with pytest.raises(ValueError, match='mindestens eine'):
        gen.build_gerichtsgutachten_docx('TK0', db, art='teilgutachten')
    with pytest.raises(ValueError, match='nicht in diesem Gutachten'):
        gen.build_gerichtsgutachten_docx('TK0', db, art='teilgutachten', frage_ids=[999999])
    with pytest.raises(ValueError, match='nur für Teilgutachten'):
        gen.build_gerichtsgutachten_docx('TK0', db, art='vollstaendig', frage_ids=[f1])


def test_teilgutachten_filtert_befunde_und_beurteilungen(db):
    f1, _, _ = _projekt(db, 'TK1')
    txt = _body(gen.build_gerichtsgutachten_docx('TK1', db, art='teilgutachten', frage_ids=[f1]))
    assert '4.1.1 Fehlerbild' in txt                # Hauptfrage 1
    assert 'Zugriffsspur' in txt                     # Hauptfrage 3, weitere Frage 1
    assert 'Allgemeines Setup' in txt                # allgemeine Feststellung
    assert '4.2.1 Logauszug' in txt                  # Verweis aus Beurteilung zu Frage 1
    assert 'Bezug zu Befunden: 4.2.1' in txt         # Nummer des vollständigen Gutachtens
    assert 'Nur Protokoll' not in txt and 'Fremdzugriff' not in txt
    assert '5.1.1 Mangel bewertet' in txt and 'Protokoll bewertet' not in txt
    # Kap. VI nur die gewählte Frage
    vi = txt.split('VI. Beantwortung der Beweisfragen')[-1].split('VII. Schlussformel')[0]
    assert 'Frage 1' in vi and 'Frage 2' not in vi and 'Frage 3' not in vi


def test_teilgutachten_nennt_den_ganzen_auftrag_mit_vermerk(db):
    f1, _, _ = _projekt(db, 'TK2')
    txt = _body(gen.build_gerichtsgutachten_docx('TK2', db, art='teilgutachten', frage_ids=[f1]))
    ii = txt.split('II. Untersuchungsauftrag')[-1].split('III. Verfahrensgang')[0]  # nach dem Inhaltsverzeichnis
    assert '1. Ist das System fehlerfrei?  — Gegenstand dieses Teilgutachtens' in ii
    assert '2. Wurde protokolliert?  — nicht Gegenstand dieses Teilgutachtens' in ii


def test_warnung_wenn_nichts_zugeordnet(db):
    gdb.save_gerichts_projekt(db, name='TK3', gutachten_art='gericht', gericht='LG',
                              aktenzeichen='1', sv_name='SV')
    f = gdb.save_beweisfrage(db, projekt_name='TK3', nr=1, frage_text='F?')
    gdb.save_beweisfrage(db, projekt_name='TK3', nr=2, frage_text='G?')
    gdb.save_befund(db, projekt_name='TK3', nr='4.1', titel='Alt')
    aw = az.waehle('teilgutachten', gdb.load_gerichts_projekt(db, 'TK3'),
                   gdb.list_beweisfragen(db, 'TK3'), gdb.list_befunde(db, 'TK3'),
                   gdb.list_beurteilungen(db, 'TK3'), [f])
    assert aw['bericht']['warnungen'] and len(aw['befunde']) == 1


# ── Kennzeichnung ───────────────────────────────────────────────────────────

@pytest.mark.parametrize('art,titel', [('teilgutachten', 'TEILGUTACHTEN'),
                                       ('kurzfassung', 'KURZFASSUNG DES GUTACHTENS')])
def test_auszug_ist_ueberall_gekennzeichnet(db, art, titel):
    f1, f2, _ = _projekt(db, 'TK4' + art[:1])
    doc = gen.build_gerichtsgutachten_docx('TK4' + art[:1], db, art=art, frage_ids=[f1, f2])
    txt = _body(doc)
    assert titel in txt
    assert az.MARKER in txt                                   # Hinweiskasten
    assert 'maßgeblich ist allein das vollständige Gutachten' in txt
    assert 'nur die Beweisfragen 1 und 2 von insgesamt 3 Beweisfragen' in txt
    for s in doc.sections:                                    # jede Seite
        assert az.MARKER in "\n".join(p.text for p in s.header.paragraphs)
    assert az.MARKER in (doc.core_properties.subject or '')
    assert 'SACHVERSTÄNDIGENGUTACHTEN' not in txt


def test_kurzfassung_nur_fragen_und_antworten(db):
    _projekt(db, 'TK5')
    doc = gen.build_gerichtsgutachten_docx('TK5', db, art='kurzfassung')
    txt = _body(doc)
    for f in ('Ist das System fehlerfrei?', 'Wurde protokolliert?', 'Gab es einen Zugriff?',
              'Antwort (kurz): Nein', 'Lückenlos.'):
        assert f in txt
    for nicht in ('IV. Befunderhebung', 'V. Technische Beurteilung', 'Fehlerbild',
                  'Mangel bewertet', 'VII. Schlussformel'):
        assert nicht not in txt
    assert 'Dr. Muster' in txt                                # Unterschrift bleibt
    assert 'Es gibt nur die Beweisfragen und die Antworten' in txt


def test_vollstaendig_bleibt_unveraendert(db):
    _projekt(db, 'TK6')
    doc = gen.build_gerichtsgutachten_docx('TK6', db)
    txt = _body(doc)
    assert 'SACHVERSTÄNDIGENGUTACHTEN' in txt
    assert az.MARKER not in txt and az.MARKER not in _kopf(doc)
    assert 'Nur Protokoll' in txt and 'Fremdzugriff' in txt


# ── Vorlagen ────────────────────────────────────────────────────────────────

def _vorlage_ohne_hinweis(tmp_path):
    d = Document()
    d.add_paragraph('SACHVERSTÄNDIGENGUTACHTEN [projekt.aktenzeichen]')
    d.add_paragraph('[gutachten_volltext]')
    pfad = tmp_path / 'alt.docx'
    d.save(pfad)
    return pfad


def test_vorlage_ohne_hinweis_bekommt_ihn_beim_export(db, tmp_path):
    f1, _, _ = _projekt(db, 'TK7')
    pfad = _vorlage_ohne_hinweis(tmp_path)
    ctx = tr.build_template_context(db, 'TK7', art='teilgutachten', frage_ids=[f1])
    out = tmp_path / 'out.docx'
    mapping = tr.suggest_mapping(tr.detect_bracket_placeholders(pfad))
    tr.render_with_bracket_mapping(pfad, mapping, ctx, out)
    az.stelle_hinweis_sicher(out, ctx['bericht'])
    doc = Document(str(out))
    assert az.MARKER in _body(doc) and az.MARKER in _kopf(doc)
    assert 'Fehlerbild' in _body(doc) and 'Fremdzugriff' not in _body(doc)


def test_hinweis_wird_nicht_verdoppelt_und_vollstaendig_bleibt_unberuehrt(tmp_path):
    d = Document()
    d.add_paragraph(f'Teilgutachten – {az.MARKER}')
    d.sections[0].header.paragraphs[0].text = f'TEILGUTACHTEN – {az.MARKER}'
    pfad = tmp_path / 'x.docx'
    d.save(pfad)
    b = {'ist_auszug': True, 'hinweis': f'… {az.MARKER} …', 'kopfzeile': az.MARKER}
    assert az.stelle_hinweis_sicher(pfad, b) == {'textkoerper': False, 'kopfzeilen': False}
    assert az.stelle_hinweis_sicher(pfad, {'ist_auszug': False}) == {'textkoerper': False,
                                                                     'kopfzeilen': False}


def test_volltext_block_der_kurzfassung(db):
    _projekt(db, 'TK8')
    ctx = tr.build_template_context(db, 'TK8', art='kurzfassung')
    texte = [b[0] for b in tr._build_blocks('gutachten_volltext', ctx) if isinstance(b[0], str)]
    joined = "\n".join(texte)
    assert az.MARKER in joined and 'Beweisfragen und Antworten' in joined
    assert 'IV. Befunderhebung' not in joined and 'VII. Schlussformel' not in joined


@pytest.mark.parametrize('art', ['teilgutachten', 'kurzfassung'])
def test_standardvorlagen_nutzen_nur_kanonische_platzhalter_und_rendern(db, tmp_path, art):
    from gutachten.template_schema import CANONICAL_KEYS
    f1, _, _ = _projekt(db, 'TK9' + art[:1])
    pfad = tmp_path / f'{art}.docx'
    pfad.write_bytes(vs.erzeuge(art))
    tokens = tr.detect_bracket_placeholders(pfad)
    assert tokens and all(t[1:-1] in CANONICAL_KEYS for t in tokens), tokens
    ctx = tr.build_template_context(db, 'TK9' + art[:1], art=art,
                                    frage_ids=[f1] if art == 'teilgutachten' else None)
    out = tmp_path / 'r.docx'
    tr.render_with_bracket_mapping(pfad, tr.suggest_mapping(tokens), ctx, out)
    doc = Document(str(out))
    txt = _body(doc)
    assert '[' not in txt.replace('[VERTRAULICH]', '')       # nichts unaufgelöst
    assert az.MARKER in txt and az.MARKER in _kopf(doc)
    assert az.stelle_hinweis_sicher(out, ctx['bericht']) == {'textkoerper': False,
                                                             'kopfzeilen': False}


def test_vorlage_teilupdate_behaelt_berichtsart_und_notizen(db):
    tid = gdb.save_template(db, name='T', datei_pfad='x', bericht_art='kurzfassung',
                            notizen='bleibt', hochgeladen_von='ich')
    gdb.save_template(db, id=tid, name='T', datei_pfad='x', mapping_json='{"a":"b"}')
    t = gdb.get_template(db, tid)
    assert (t['bericht_art'], t['notizen'], t['hochgeladen_von']) == ('kurzfassung', 'bleibt', 'ich')
    with pytest.raises(ValueError):
        gdb.save_template(db, name='U', datei_pfad='x', bericht_art='quatsch')


def test_standardvorlage_je_berichtsart(db):
    a = gdb.save_template(db, name='Voll', datei_pfad='x')
    b = gdb.save_template(db, name='Kurz', datei_pfad='y', bericht_art='kurzfassung')
    gdb.set_default_template(db, a, 'beide')
    gdb.set_default_template(db, b, 'beide')
    assert gdb.get_template(db, a)['ist_default'] == 1        # nicht weggenommen
    assert gdb.get_template(db, b)['ist_default'] == 1


# ── API ─────────────────────────────────────────────────────────────────────

def test_api_export_vorschau_und_standardvorlagen(client, auth_headers, db, monkeypatch, tmp_path):
    from server.api import gutachten as api
    monkeypatch.setattr(api, 'DB_PATH', db)
    monkeypatch.setattr(api, '_TEMPLATE_DIR', tmp_path / 'tpl')
    f1, f2, _ = _projekt(db, 'TKA')
    base = '/api/gutachten/gerichts/TKA'

    r = client.get(f'{base}/docx?art=teilgutachten&fragen={f1},{f2}', headers=auth_headers)
    assert r.status_code == 200
    assert '_Teilgutachten_F1-2.docx' in r.headers['Content-Disposition']
    assert az.MARKER in _kopf(Document(BytesIO(r.data)))

    r = client.get(f'{base}/docx?art=kurzfassung', headers=auth_headers)
    assert r.status_code == 200 and '_Kurzfassung.docx' in r.headers['Content-Disposition']

    for q in ('art=quatsch', 'art=teilgutachten', 'art=teilgutachten&fragen=x'):
        assert client.get(f'{base}/docx?{q}', headers=auth_headers).status_code == 400

    v = client.get(f'{base}/auszug?art=teilgutachten&fragen={f1}', headers=auth_headers).get_json()
    assert v['bericht']['art'] == 'teilgutachten' and '4.1.1' in v['befunde']
    assert '4.2.2' not in v['befunde']

    r = client.post('/api/gutachten/templates/standard', headers=auth_headers)
    assert r.status_code == 200
    assert {x['status'] for x in r.get_json()['vorlagen']} == {'angelegt'}
    r2 = client.post('/api/gutachten/templates/standard', headers=auth_headers).get_json()
    assert {x['status'] for x in r2['vorlagen']} == {'vorhanden'}     # idempotent
    tid = next(x['id'] for x in r.get_json()['vorlagen'] if x['bericht_art'] == 'kurzfassung')

    r = client.get(f'{base}/docx?art=kurzfassung&template_id={tid}', headers=auth_headers)
    assert r.status_code == 200 and '_Kurzfassung_vorlage.docx' in r.headers['Content-Disposition']
    doc = Document(BytesIO(r.data))
    assert az.MARKER in _body(doc) and 'Lückenlos.' in _body(doc)

    d = client.get(f'/api/gutachten/templates/{tid}/download', headers=auth_headers)
    assert d.status_code == 200 and d.data[:2] == b'PK'
