"""#2189 (Signatur S2) — Anbieter-Abstraktion, Registry & Fähigkeits-Modell."""
from __future__ import annotations

from pathlib import Path

import pytest

from shared.signatur.anbieter.basis import (AnbieterAuftrag, AnbieterStatus,
                                            Faehigkeiten, SignaturAnbieter,
                                            Unterzeichner)
from shared.signatur import registry
from shared.signatur.modell import Stufe


class DummyAnbieter(SignaturAnbieter):
    """Durchläuft die volle Schnittstelle — ohne SDK, ohne Datenausgang."""

    name = "dummy"

    def faehigkeiten(self) -> Faehigkeiten:
        return Faehigkeiten(stufen=frozenset({Stufe.SES}), extern=False)

    def auftrag_anlegen(self, dokument, unterzeichner, *, stufe, titel="", **o):
        return AnbieterAuftrag(anbieter=self.name, referenz="X1",
                               status="signiert", roh={"ergebnis": dokument})

    def status(self, auftrag):
        return AnbieterStatus(status="signiert", fertig=True)

    def signiertes_dokument(self, auftrag):
        return bytes(auftrag.roh["ergebnis"])


def test_dummy_durchlaeuft_die_volle_schnittstelle():
    a = DummyAnbieter()
    auftrag = a.auftrag_anlegen(b"PDF", [Unterzeichner(name="A")], stufe=Stufe.SES)
    assert auftrag.referenz == "X1"
    assert a.status(auftrag).fertig is True
    assert a.signiertes_dokument(auftrag) == b"PDF"
    assert a.abbrechen(auftrag) is None
    assert a.webhook_pruefen(b"", {}) is None  # synchron → kein Webhook


def test_registry_listet_verfuegbar_und_nicht_verfuegbar_je_grund():
    def _ok() -> SignaturAnbieter:
        return DummyAnbieter()

    def _fehlt() -> SignaturAnbieter:
        raise ModuleNotFoundError("No module named 'docusign_esign'")

    verfuegbar, nicht = registry.lade_anbieter({"dummy": _ok, "docusign": _fehlt})
    assert "dummy" in verfuegbar
    assert "docusign" in nicht
    assert "docusign_esign" in nicht["docusign"]


def test_registry_standard_lokal_verfuegbar_tsp_nicht_ohne_sdk():
    # lokal braucht kein SDK → verfügbar; csc/docusign/adobe ohne SDK → nicht.
    verfuegbar, nicht = registry.lade_anbieter()
    assert "lokal" in verfuegbar
    assert verfuegbar["lokal"].faehigkeiten().kann_stufe("SES")
    # Die externen TSP sind (ohne aktive Config) nicht verfügbar, mit Grund.
    for name in ("dtrust_signme", "docusign", "adobe"):
        assert name in nicht and nicht[name]


def test_faehigkeiten_katalog_fuer_ui():
    kat = registry.faehigkeiten_katalog()
    namen = {e["name"] for e in kat}
    assert "lokal" in namen
    lokal = next(e for e in kat if e["name"] == "lokal")
    assert lokal["verfuegbar"] is True
    assert "SES" in lokal["stufen"]
    assert lokal["extern"] is False


def test_lokal_ses_signiert_synchron():
    a = registry.anbieter_fuer("lokal")
    auftrag = a.auftrag_anlegen(b"%PDF-1.7 ...", [Unterzeichner(name="Haus")],
                                stufe=Stufe.SES, titel="Test")
    assert a.status(auftrag).fertig
    assert a.signiertes_dokument(auftrag) == b"%PDF-1.7 ..."


def test_anbieter_fuer_stufe_filtert():
    namen = registry.anbieter_fuer_stufe("SES")
    assert "lokal" in namen


def test_basis_ist_envelope_neutral():
    """Keine anbieter-spezifischen Begriffe in basis.py (Akzeptanzkriterium)."""
    quelle = Path("shared/signatur/anbieter/basis.py").read_text(encoding="utf-8")
    # Kommentare/Docstrings dürfen Anbieter nennen (zur Erklärung); der
    # Programmtext nicht. Wir prüfen den kommentarfreien Code (Lehre #1834).
    import ast
    baum = ast.parse(quelle)
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.Constant) and isinstance(knoten.value, str):
            knoten.value = ""  # Docstrings/Strings leeren
    code = ast.unparse(baum).lower()
    for begriff in ("docusign", "adobe", "acrobat", "envelope", "agreement",
                    "sign_me", "namirial"):
        assert begriff not in code, f"{begriff!r} gehört nicht in basis.py"
