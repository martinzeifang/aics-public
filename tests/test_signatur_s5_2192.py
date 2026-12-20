"""#2192 (Signatur S5) — Workflow: mehrere Unterzeichner, Reihenfolge, Ablehnung."""
from __future__ import annotations

import uuid
from pathlib import Path

from shared.signatur import db as sdb, engine

DB = Path("data/db/signatur.sqlite")
SHA = "b" * 64


def _vorgang():
    proj = f"pytest-s5-{uuid.uuid4().hex[:8]}"
    return sdb.erstelle_dokument(DB, herkunft_modul="gutachten",
                                 original_sha256=SHA, stufe="SES",
                                 projekt_name=proj)


def test_zwei_unterzeichner_sequenziell(pg):
    dok = _vorgang()
    a = sdb.fuege_unterzeichner_hinzu(DB, dok, name="A", reihenfolge=1)
    b = sdb.fuege_unterzeichner_hinzu(DB, dok, name="B", reihenfolge=2)
    engine.starte(DB, dok, akteur="u1")
    assert sdb.lade_dokument(DB, dok)["status"] == "ausstehend"

    r1 = engine.unterzeichner_signiert(DB, dok, a, akteur="A")
    assert r1["status"] == "teil_signiert"

    r2 = engine.unterzeichner_signiert(DB, dok, b, akteur="B")
    assert r2["status"] == "signiert"
    assert sdb.lade_dokument(DB, dok)["status"] == "signiert"


def test_ablehnung_stoppt_vorgang_mit_begruendung(pg):
    dok = _vorgang()
    sdb.fuege_unterzeichner_hinzu(DB, dok, name="A", reihenfolge=1)
    b = sdb.fuege_unterzeichner_hinzu(DB, dok, name="B", reihenfolge=2)
    engine.starte(DB, dok, akteur="u1")

    engine.unterzeichner_lehnt_ab(DB, dok, b, akteur="B",
                                  grund="Inhaltliche Beanstandung, nicht tragbar.")
    d = sdb.lade_dokument(DB, dok)
    assert d["status"] == "abgelehnt"
    assert "Beanstandung" in d["grund"]
    # Im Revisionspfad steht die Ablehnung.
    ev = [e["ereignis"] for e in sdb.liste_ereignisse(DB, dok)]
    assert "status.abgelehnt" in ev
    assert "unterzeichner.abgelehnt" in ev


def test_frist_ueberschritten_gibt_wiedervorlage(pg):
    dok = _vorgang()
    sdb.fuege_unterzeichner_hinzu(DB, dok, name="A")
    engine.starte(DB, dok, akteur="u1")
    # Frist 0 Tage → sofort überfällig, solange offen.
    f = engine.frist_status(DB, dok, frist_tage=0)
    assert f["ueberfaellig"] is True
    assert f["wiedervorlage"] is True
    assert f["ampel"] == "rot"


def test_frist_gruen_bei_viel_zeit(pg):
    dok = _vorgang()
    sdb.fuege_unterzeichner_hinzu(DB, dok, name="A")
    engine.starte(DB, dok, akteur="u1")
    f = engine.frist_status(DB, dok, frist_tage=30)
    assert f["ampel"] == "gruen"
    assert f["ueberfaellig"] is False
