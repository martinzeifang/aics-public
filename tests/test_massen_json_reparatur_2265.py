"""#2265 — Eine Massen-Antwort geht nicht mehr an einem Anführungszeichen verloren.

Gemeldet: Risikobewertung, Sammel-Prompt über Risiko 44–47. Das Modell schrieb
``die Rolle „editor" über`` — typografisch geöffnet, gerade geschlossen. Das
gerade Zeichen beendet in JSON die Zeichenkette. #2006 hatte die Reparatur
gebaut, aber nur für **Objekte**; eine Massen-Antwort ist ein **Array**, und
die beiden Massen-Parser riefen die Reparatur gar nicht.
"""
from __future__ import annotations

import pytest

from shared.json_io import lade_mit_bericht

# Gekürzt aus der gemeldeten Antwort; die Fehlerstellen sind wörtlich erhalten.
GEMELDET_RB = '''[
  {
    "nr": 44,
    "felder": {"octave_actor": "Intern", "octave_prob": "Hoch"},
    "bewertung": "SSRF mit Abfluss des Bearer-Tokens.",
    "empfehlungen": ["Allowlist der basis_url"],
    "cra_referenz": "Anhang I Teil I Nr. 2"
  },
  {
    "nr": 45,
    "felder": {"octave_actor": "Intern", "octave_prob": "Mittel"},
    "bewertung": "Die Rolle „editor" erhält über _ALL_WRITE signatur:manage. Ein Konto mit der Rolle „editor" nutzt das aus.",
    "empfehlungen": ["Eine Rolle „signatur_admin" einführen"],
    "cra_referenz": "Anhang I Teil I Nr. 2"
  },
  {
    "nr": 47,
    "felder": {"octave_prob": "Niedrig"},
    "bewertung": "Rohe Fehlertexte.",
    "empfehlungen": ["Generische Meldung (z. B. 'Verbindung fehlgeschlagen')"],
    "cra_referenz": ""
  }
]'''


def test_rb_massen_parser_repariert_und_meldet_es():
    from risikobewertung.prompts import parse_mass_assessment_antwort
    berichte: list[str] = []
    erg = parse_mass_assessment_antwort(GEMELDET_RB, berichte)
    assert [e["nr"] for e in erg] == [44, 45, 47]
    nr45 = next(e for e in erg if e["nr"] == 45)
    # Inhalt vollständig, das Zeichen bleibt im Text stehen (escapt, nicht gelöscht).
    assert 'Die Rolle „editor" erhält' in nr45["bewertung"]
    assert nr45["empfehlungen"] == ['Eine Rolle „signatur_admin" einführen']
    assert berichte and "Anführungszeichen" in berichte[0]


def test_rb_massen_parser_ohne_schaden_meldet_nichts():
    from risikobewertung.prompts import parse_mass_assessment_antwort
    berichte: list[str] = []
    glatt = GEMELDET_RB.replace('„editor"', '„editor“').replace('„signatur_admin"', '„signatur_admin“')
    assert len(parse_mass_assessment_antwort(glatt, berichte)) == 3
    assert berichte == []


def test_gemeinsamer_massen_parser_der_anforderungsmodule():
    """NIS2/DSGVO/AI Act/CRA: vorher still `[]` — die Vorschau meldete „keine gültige Antwort“."""
    from server.services.anforderung_prompt import parse_mass_response
    roh = ('```json\n[{"id": "N1-01", "bewertung": 3, '
           '"kommentar": "Die Rolle „editor" darf zu viel."},'
           ' {"id": "N1-02", "bewertung": 4, "kommentar": "ok"}]\n```')
    berichte: list = []
    erg = parse_mass_response(roh, berichte)
    assert [e["id"] for e in erg] == ["N1-01", "N1-02"]
    assert "„editor\"" in erg[0]["kommentar"]
    assert berichte


@pytest.mark.parametrize("muell", ["[[[", "[1, 2, 3", '["x", "y'])
def test_array_reparatur_erfindet_keine_struktur(muell):
    """Die Schranke aus #2006 bleibt: Aus Müll wird kein gültiges Array.

    ``[[[`` würde der Klammerausgleich zu ``[[[]]]`` schließen — gültig und
    ohne Inhalt. Nur ein nicht leeres Array **aus Objekten** zählt.
    """
    with pytest.raises(ValueError):
        lade_mit_bericht(muell, context="test", liste=True)


def test_abgeschnittenes_objekt_array_wird_geschlossen():
    """Die Klammern werden in umgekehrter Öffnungsreihenfolge geschlossen.

    Vorher wurde ``[{"nr": 1, "bewertung": "Text`` zu ``…"]}`` — ungültig.
    """
    wert, rep = lade_mit_bericht('[{"nr": 1, "bewertung": "Text', context="test",
                                 liste=True)
    assert wert == [{"nr": 1, "bewertung": "Text"}] and rep


def test_ohne_liste_bleibt_es_bei_objekten():
    """Bestandsaufrufer (Einzelbewertung) bekommen weiter kein Array untergeschoben."""
    wert, _ = lade_mit_bericht('[{"a": "x„y" z"}]', context="test")
    assert not isinstance(wert, list)
    wert, rep = lade_mit_bericht('[{"a": "x„y" z"}]', context="test", liste=True)
    assert wert == [{"a": 'x„y" z'}] and rep


def test_klammern_in_zeichenketten_zaehlen_beim_schliessen_nicht():
    wert, _ = lade_mit_bericht('{"a": "Liste [1, 2] und {x}", "b": [{"c": "d',
                               context="test")
    assert wert == {"a": "Liste [1, 2] und {x}", "b": [{"c": "d"}]}
