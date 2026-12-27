"""#2188 (Signatur S1) — Datenmodell, Zustandsmaschine & Revisionspfad.

Akzeptanz:
- ``ensure_db`` idempotent, Rundlauf in leere Datenbank grün.
- Zustandsübergänge nur über die Zustandsmaschine; jeder Übergang schreibt ein
  ``signatur_ereignisse``-Ereignis.
- Verworfener/abgelehnter Vorgang trägt Begründung, Person, Zeitpunkt.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from shared.signatur import db as sdb
from shared.signatur import modell

DB = Path("data/db/signatur.sqlite")
SHA = "a" * 64


def test_ensure_db_idempotent(pg):
    sdb.ensure_db(DB)
    sdb.ensure_db(DB)  # zweiter Lauf darf nicht scheitern
    dok = sdb.erstelle_dokument(DB, herkunft_modul="cra", original_sha256=SHA,
                                stufe="SES", projekt_name="P")
    assert isinstance(dok, int)


def test_anlage_setzt_entwurf_und_schreibt_ereignis(pg):
    dok = sdb.erstelle_dokument(DB, herkunft_modul="gutachten",
                                original_sha256=SHA, stufe="QES",
                                projekt_name="GG-1", erstellt_von="u1")
    d = sdb.lade_dokument(DB, dok)
    assert d["status"] == "entwurf"
    assert d["stufe"] == "QES"
    ev = sdb.liste_ereignisse(DB, dok)
    assert len(ev) == 1 and ev[0]["ereignis"] == "erstellt"
    assert ev[0]["nach_status"] == "entwurf"


def test_unbekannte_stufe_wird_abgewiesen(pg):
    with pytest.raises(ValueError):
        sdb.erstelle_dokument(DB, herkunft_modul="cra", original_sha256=SHA,
                              stufe="XES")


def test_zustandsmaschine_erlaubt_nur_definierte_uebergaenge(pg):
    dok = sdb.erstelle_dokument(DB, herkunft_modul="cra", original_sha256=SHA,
                                stufe="SES")
    # entwurf → signiert ist unzulässig (Sprung)
    with pytest.raises(modell.UebergangUnzulaessig):
        sdb.setze_status(DB, dok, "signiert")
    # erlaubter Weg
    sdb.setze_status(DB, dok, "vorbereitet", akteur="u1")
    sdb.setze_status(DB, dok, "ausstehend", akteur="u1")
    sdb.setze_status(DB, dok, "signiert", akteur="u1")
    assert sdb.lade_dokument(DB, dok)["status"] == "signiert"


def test_jeder_uebergang_schreibt_ein_ereignis(pg):
    dok = sdb.erstelle_dokument(DB, herkunft_modul="cra", original_sha256=SHA,
                                stufe="AES")
    sdb.setze_status(DB, dok, "vorbereitet", akteur="u1")
    sdb.setze_status(DB, dok, "ausstehend", akteur="u1")
    ev = sdb.liste_ereignisse(DB, dok)
    # erstellt + 2 Statuswechsel
    assert [e["ereignis"] for e in ev] == [
        "erstellt", "status.vorbereitet", "status.ausstehend"]
    assert ev[1]["von_status"] == "entwurf" and ev[1]["nach_status"] == "vorbereitet"


def test_verwerfen_verlangt_begruendung_und_stempelt_person(pg):
    dok = sdb.erstelle_dokument(DB, herkunft_modul="cra", original_sha256=SHA,
                                stufe="SES")
    with pytest.raises(ValueError):
        sdb.setze_status(DB, dok, "verworfen", akteur="u1", grund="zu kurz")
    d = sdb.setze_status(DB, dok, "verworfen", akteur="u1",
                         grund="Produkt wird doch nicht ausgeliefert.")
    assert d["status"] == "verworfen"
    assert d["grund"].startswith("Produkt wird")
    assert d["grund_von"] == "u1"
    assert d["grund_am"]


def test_verworfen_ist_endgueltig(pg):
    dok = sdb.erstelle_dokument(DB, herkunft_modul="cra", original_sha256=SHA,
                                stufe="SES")
    sdb.setze_status(DB, dok, "verworfen", akteur="u1",
                     grund="Doch nicht benötigt, Vorgang beendet.")
    with pytest.raises(modell.UebergangUnzulaessig):
        sdb.setze_status(DB, dok, "entwurf")


def test_teil_update_leert_kein_ungenanntes_feld(pg):
    dok = sdb.erstelle_dokument(DB, herkunft_modul="cra", original_sha256=SHA,
                                stufe="SES", titel="Original-Titel",
                                anbieter="lokal")
    sdb.aktualisiere_dokument(DB, dok, {"anbieter": "pyhanko"})
    d = sdb.lade_dokument(DB, dok)
    assert d["anbieter"] == "pyhanko"
    assert d["titel"] == "Original-Titel"  # nicht geleert


def test_aktualisiere_dokument_fasst_status_nicht_an(pg):
    dok = sdb.erstelle_dokument(DB, herkunft_modul="cra", original_sha256=SHA,
                                stufe="SES")
    sdb.aktualisiere_dokument(DB, dok, {"status": "signiert", "titel": "X"})
    assert sdb.lade_dokument(DB, dok)["status"] == "entwurf"  # unverändert


def test_unterzeichner_hinzufuegen_und_ablehnen(pg):
    dok = sdb.erstelle_dokument(DB, herkunft_modul="gutachten",
                                original_sha256=SHA, stufe="QES")
    uz = sdb.fuege_unterzeichner_hinzu(DB, dok, name="Dr. A", rolle="Gutachter",
                                       reihenfolge=1)
    assert sdb.liste_unterzeichner(DB, dok)[0]["name"] == "Dr. A"
    with pytest.raises(ValueError):
        sdb.setze_unterzeichner_status(DB, uz, "abgelehnt", ablehnungsgrund="x")
    sdb.setze_unterzeichner_status(DB, uz, "abgelehnt",
                                   ablehnungsgrund="Interessenkonflikt festgestellt.")
    liste = sdb.liste_unterzeichner(DB, dok)
    assert liste[0]["status"] == "abgelehnt"
    assert "Interessenkonflikt" in liste[0]["ablehnungsgrund"]


def test_stufen_tragen_eidas_fundstelle(pg):
    # Keine DB nötig, aber als Teil der S1-Abnahme hier mitgeprüft.
    assert modell.EIDAS_ARTIKEL[modell.Stufe.QES].startswith("eIDAS Art. 25")
    assert set(modell.EIDAS_ARTIKEL) == set(modell.Stufe)
