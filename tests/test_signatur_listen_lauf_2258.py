"""#2258 — nur die Antwort der jüngsten Listenanfrage wird übernommen.

Das Verhalten prüft das E2E (``tools/e2e/unterschrift_liste_e2e.mjs`` verzögert
das Erstladen absichtlich). Dieser Wächter hält im Quelltext fest, dass die
Übernahme hinter der Laufnummer steht — geprüft wird der kommentarfreie Text.
"""
from __future__ import annotations

import re
from pathlib import Path

from tests.i18n_text import ohne_kommentare

STORE = Path(__file__).resolve().parents[1] / "frontend/src/stores/signatur.ts"


def _lade_vorgaenge() -> str:
    text = ohne_kommentare(STORE.read_text(encoding="utf-8"))
    start = text.index("async function ladeVorgaenge()")
    return text[start:text.index("async function ladeAnbieter()", start)]


def test_antwort_wird_nur_fuer_den_juengsten_lauf_uebernommen():
    f = _lade_vorgaenge()
    assert "++listenLauf" in f
    pruefung = f.index("lauf !== listenLauf")
    assert pruefung < f.index("vorgaenge.value = r.data.items"), \
        "Die Liste wird übernommen, bevor geprüft ist, ob die Anfrage noch die jüngste ist"


def test_laden_und_fehler_nur_vom_juengsten_lauf():
    f = _lade_vorgaenge()
    assert re.search(r"if \(lauf === listenLauf\) fehler\.value", f)
    assert re.search(r"if \(lauf === listenLauf\) laden\.value = false", f)
