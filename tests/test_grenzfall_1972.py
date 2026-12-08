"""#1972: Schwankt das Modell zwischen zwei Stufen, soll es das sagen statt
sich heimlich zu entscheiden. Das Feld ``grenzfall`` wird eingelesen, sichtbar
in den gespeicherten Kommentar gefaltet (damit es in der Akte nie verloren
geht) und als eigenes Feld durchgereicht — für die Einzel- wie die
Sammel-Bewertung.

Reine Funktionen, keine Datenbank nötig.
"""
from __future__ import annotations

from server.services.anforderung_prompt import (
    EVAL_AUFTRAG_FORMAT,
    build_mass_anforderung_prompt,
    normalize_eval_parsed,
    parse_mass_response,
)


def test_grenzfall_wird_eingelesen_und_als_feld_geliefert():
    norm = normalize_eval_parsed({
        "score": 4,
        "kommentar": "Überwiegend umgesetzt.",
        "grenzfall": "3 oder 4 — die Lücken sind für eine Produktivumgebung materiell",
    })
    assert norm["grenzfall"].startswith("3 oder 4")


def test_grenzfall_landet_sichtbar_im_gespeicherten_kommentar():
    """Die Akte darf den Hinweis nicht verlieren — er wird in die Storage-Form
    des Kommentars gefaltet (wie der Normbezug)."""
    norm = normalize_eval_parsed({
        "score": 3,
        "kommentar": "Teilweise umgesetzt.",
        "grenzfall": "3 oder 4",
    })
    assert "⚖️ Grenzfall: 3 oder 4" in norm["kommentar"]
    # Die reine Begründung bleibt daneben erhalten.
    assert norm["kommentar_text"] == "Teilweise umgesetzt."


def test_normbezug_und_grenzfall_stehen_beide_im_kommentar():
    norm = normalize_eval_parsed({
        "score": 4,
        "kommentar": "Begründung.",
        "normbezug": "Art. 13 Abs. 2",
        "grenzfall": "4 oder 5",
    })
    assert "📚 Normbezug: Art. 13 Abs. 2" in norm["kommentar"]
    assert "⚖️ Grenzfall: 4 oder 5" in norm["kommentar"]


def test_leerer_oder_verneinender_grenzfall_fuellt_die_akte_nicht():
    """Ein sicheres Modell schreibt gern 'kein Grenzfall' — das ist keiner und
    soll die Akte nicht mit einer leeren Aussage belasten."""
    for wert in ("", "kein", "Kein Grenzfall", "nein", "n/a", "-", "keine."):
        norm = normalize_eval_parsed({"score": 5, "kommentar": "x", "grenzfall": wert})
        assert norm["grenzfall"] == "", wert
        assert "Grenzfall" not in norm["kommentar"]


def test_grenzfall_fliesst_durch_die_sammelbewertung():
    arr = (
        '[{"id": "CRA-01", "score": 3, "kommentar": "teilweise", '
        '"grenzfall": "3 oder 4"}]'
    )
    out = parse_mass_response(arr)
    assert len(out) == 1
    assert out[0]["id"] == "CRA-01"
    assert out[0]["grenzfall"] == "3 oder 4"
    assert "⚖️ Grenzfall: 3 oder 4" in out[0]["kommentar"]


def test_das_format_nennt_das_feld():
    """Der Prompt muss das Feld anfordern, sonst liefert es niemand."""
    assert "grenzfall" in EVAL_AUFTRAG_FORMAT
    mass = build_mass_anforderung_prompt(
        "CRA", "Cyber Resilience Act",
        [{"id": "CRA-01", "req": {"id": "CRA-01", "titel": "X"}, "current": {}}],
        {},
    )
    assert "grenzfall" in mass
