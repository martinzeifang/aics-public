"""Lokaler Signatur-Anbieter — ohne externen TSP, kein Datenausgang (S2/S4/S6).

**Stufe 1 (SES, #2191):** Versiegelung über einen kryptografisch verankerten
Hash plus den Revisionspfad (S1) — keine personengebundene Zertifikats­signatur,
aber ein Integritätsnachweis, der jede nachträgliche Änderung sichtbar macht
(Verifikation in S7).

**Stufe 2 (AES, #2193):** PAdES-Signatur mit einem Haus-/Org-Zertifikat, eindeutig
dem Unterzeichner zugeordnet — eingebettet über pyHanko. Die Einbettung lebt in
:mod:`shared.signatur.pades`; dieser Anbieter ruft sie, sobald das Zertifikat
konfiguriert ist (S6). Ohne pyHanko/Zertifikat bleibt die SES-Versiegelung.

Der Anbieter ist **synchron** und **extern=False** — er verlässt das Haus nicht
und braucht deshalb keine Egress-Bestätigung (S3).
"""
from __future__ import annotations

import hashlib
from typing import Any

from shared.signatur.anbieter.basis import (AnbieterAuftrag, AnbieterStatus,
                                            Faehigkeiten, SignaturAnbieter,
                                            Unterzeichner)
from shared.signatur.modell import Stufe


def sha256(daten: bytes) -> str:
    return hashlib.sha256(daten).hexdigest()


class LokalAnbieter(SignaturAnbieter):
    """Lokale Versiegelung/Signatur. Synchron: das Ergebnis liegt sofort vor."""

    name = "lokal"

    def __init__(self, *, zertifikat: Any = None, hinweis: str = "") -> None:
        # Das Org-Zertifikat für AES (S6). Ohne bleibt es bei SES.
        self._zertifikat = zertifikat
        # Warum AES gerade nicht geht (#2218) — z. B. gewähltes Zertifikat nicht
        # ladbar. SES bleibt davon unberührt.
        self._hinweis = hinweis

    def faehigkeiten(self) -> Faehigkeiten:
        stufen = {Stufe.SES}
        if self._zertifikat is not None:
            stufen.add(Stufe.AES)  # S6: cert-gebundene PAdES-Signatur
        return Faehigkeiten(
            stufen=frozenset(stufen),
            extern=False,
            asynchron=False,
            siegel=self._zertifikat is not None,
            personensignatur=self._zertifikat is not None,
            formate=frozenset({"pdf"}),
            anzeigename="Lokale Signatur (Haus)",
            beschreibung=("Versiegelung im Haus — SES über Integritäts-Hash, "
                          "AES über Haus-/Org-Zertifikat (PAdES)."),
            hinweis=self._hinweis,
        )

    def _versiegeln(self, dokument: bytes, *, stufe: Stufe,
                    unterzeichner: list[Unterzeichner], titel: str) -> bytes:
        """Die eigentliche Versiegelung.

        SES: Der Integritätsnachweis ist der Hash im Revisionspfad — das
        Dokument selbst bleibt unverändert (die Versiegelung ist die Aussage
        über seinen Zustand, nicht eine Veränderung daran).

        AES (ab S6): hier wird die PAdES-Signatur über
        :mod:`shared.signatur.pades` eingebettet. Bis dahin — oder ohne
        Zertifikat — ist nur SES möglich.
        """
        if stufe == Stufe.AES:
            if self._zertifikat is None:
                raise ValueError("AES verlangt ein konfiguriertes Org-Zertifikat")
            from shared.signatur import pades  # lazy: pyHanko erst hier nötig

            return pades.signiere(dokument, signer=self._zertifikat,
                                  grund=titel or "Signatur",
                                  name=unterzeichner[0].name if unterzeichner else "")
        if stufe != Stufe.SES:
            raise ValueError(f"Lokaler Anbieter kann {stufe.value} nicht")
        return dokument

    def auftrag_anlegen(self, dokument: bytes, unterzeichner: list[Unterzeichner],
                        *, stufe: Stufe, titel: str = "",
                        **optionen: Any) -> AnbieterAuftrag:
        versiegelt = self._versiegeln(dokument, stufe=stufe,
                                      unterzeichner=unterzeichner, titel=titel)
        # Synchron: die Referenz ist der Hash des Ergebnisses (lokal, kein TSP).
        ref = sha256(versiegelt)
        return AnbieterAuftrag(
            anbieter=self.name, referenz=ref, status="signiert",
            roh={"ergebnis": versiegelt, "original_sha256": sha256(dokument)},
        )

    def status(self, auftrag: AnbieterAuftrag) -> AnbieterStatus:
        return AnbieterStatus(status="signiert", fertig=True)

    def signiertes_dokument(self, auftrag: AnbieterAuftrag) -> bytes:
        erg = auftrag.roh.get("ergebnis")
        if not isinstance(erg, (bytes, bytearray)):
            raise ValueError("Kein versiegeltes Dokument im Auftrag")
        return bytes(erg)
