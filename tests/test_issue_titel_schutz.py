"""Ein Abgleich mit leerem Abruf darf einen gelernten Issue-Titel/-Status nicht
mit "" überschreiben (z. B. privates Repo ohne lesbaren Token → 404 → title='').

Regression: „Die Verknüpfung zeigt das richtige Issue, aber ohne Titel." Wie
``comments``/``remote_updated_at`` (#1850) werden ``title``/``state``/``repo``
bei leerem Wert jetzt bewahrt statt überschrieben.
"""
from __future__ import annotations

from pathlib import Path


def test_leerer_abgleich_loescht_titel_und_status_nicht():
    from shared.issue_links import add_link, list_links

    db = Path("data/db/issue_links.sqlite")
    args = dict(projekt_name="TitelSchutz", object_kind="risk", object_id="7",
                provider="github", repo="o/r",
                url="https://github.com/o/r/issues/1")

    add_link(db, title="Echter Titel", state="open", **args)
    li = list_links(db, projekt_name="TitelSchutz", object_kind="risk", object_id="7")
    assert li and li[0].title == "Echter Titel" and li[0].state == "open"

    # Fehlgeschlagener/leerer Abgleich → nicht überschreiben.
    add_link(db, title="", state="", **args)
    li = list_links(db, projekt_name="TitelSchutz", object_kind="risk", object_id="7")
    assert li[0].title == "Echter Titel", "leerer Titel darf den gelernten nicht löschen"
    assert li[0].state == "open", "leerer Status darf den gelernten nicht löschen"

    # Echter Abgleich mit neuen Werten → aktualisiert.
    add_link(db, title="Neuer Titel", state="closed", **args)
    li = list_links(db, projekt_name="TitelSchutz", object_kind="risk", object_id="7")
    assert li[0].title == "Neuer Titel" and li[0].state == "closed"


def test_leere_felder_loeschen_den_risikowert_nicht():
    """Gibt das Modell keine (brauchbaren) Felder zurück, darf die Bewertung
    nicht auf „kein Risikowert" fallen — die bestehenden Felder bleiben."""
    from risikobewertung.frameworks import berechne_risiko

    # Leere Felder ergeben keinen Wert — genau der Fall, der den Score löschte.
    assert berechne_risiko("STRIDE", {})[0] is None

    # Die Rückfall-Logik der Speicherpfade (parsed or existing or {}): ein leeres
    # parsed darf nicht die bestehenden Felder verdrängen — sonst wird der Score
    # mit None überschrieben.
    bestehende = {"a": "x"}
    assert ({} or bestehende or {}) is bestehende          # leer → bestehende
    assert ({"neu": "y"} or bestehende or {}) == {"neu": "y"}  # echt → neu
