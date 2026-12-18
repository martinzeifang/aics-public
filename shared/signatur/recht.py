"""Rechtskonformitäts-Katalog der Unterschrift (S17, #2204).

Eine Stelle für die rechtliche Einordnung — gelesen von der Oberfläche (welche
Stufe wofür) und von der Dokumentation. Die eIDAS-Artikel stehen in
:data:`shared.signatur.modell.EIDAS_ARTIKEL`; hier kommen Wirkung und typische
Einsatzfälle dazu. Belegt, nicht erfunden: Die Fundstellen sind eIDAS
(Verordnung (EU) Nr. 910/2014) und, für QES bei Gericht, § 130a ZPO.
"""
from __future__ import annotations

from typing import Any

from shared.signatur.modell import EIDAS_ARTIKEL, Stufe

#: Rechtliche Einordnung je Stufe.
KATALOG: dict[str, dict[str, Any]] = {
    Stufe.SES.value: {
        "eidas": EIDAS_ARTIKEL[Stufe.SES],
        "name": "Einfache elektronische Signatur",
        "wirkung": ("Nicht allein wegen der elektronischen Form unwirksam "
                    "(Art. 25 Abs. 1 eIDAS); Beweiswert im Einzelfall. Hier als "
                    "Integritäts-Versiegelung mit Revisionspfad geführt."),
        "einsatz": ["interne Nachweise", "Entwürfe", "Versiegelung"],
        "zertifikat": False,
    },
    Stufe.AES.value: {
        "eidas": EIDAS_ARTIKEL[Stufe.AES],
        "name": "Fortgeschrittene elektronische Signatur",
        "wirkung": ("Eindeutig dem Unterzeichner zugeordnet, unter seiner "
                    "alleinigen Kontrolle, nachträgliche Änderung erkennbar "
                    "(Art. 26 eIDAS). Höherer Beweiswert als SES."),
        "einsatz": ["Privatgutachten", "interne Compliance", "Berichte",
                    "EU-Konformitätserklärung"],
        "zertifikat": True,
    },
    Stufe.QES.value: {
        "eidas": EIDAS_ARTIKEL[Stufe.QES],
        "name": "Qualifizierte elektronische Signatur",
        "wirkung": ("Der handschriftlichen Unterschrift rechtlich gleichgestellt "
                    "(Art. 25 Abs. 2 eIDAS). Für Gerichtsgutachten formwahrend "
                    "nach § 130a ZPO."),
        "einsatz": ["Gerichtsgutachten (§130a ZPO)", "rechtsverbindliche Erklärungen"],
        "zertifikat": True,
        "qtsp": True,
    },
}


def einordnung(stufe: str) -> dict[str, Any]:
    return dict(KATALOG.get(stufe, {}))


def alle() -> list[dict[str, Any]]:
    return [{"stufe": s, **d} for s, d in KATALOG.items()]
