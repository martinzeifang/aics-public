"""Anbieter-Registry über guarded imports (S2, #2189).

Ein Anbieter, dessen SDK oder Konfiguration fehlt, erscheint als „nicht
verfügbar — Grund", statt die Anwendung zu brechen (Muster
``shared/templates/schema.py`` #1731). Die Oberfläche (S13/S16) fragt
:func:`faehigkeiten_katalog` und hartkodiert **nichts** — welche Stufen/Länder
wählbar sind, bestimmt der Anbieter über seine :class:`Faehigkeiten`.

Jeder Lader steht in **seinem eigenen** ``try``: ein kaputter Anbieter nimmt die
anderen nicht mit (die Lehre aus dem Scheduler-Start #1787).
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from shared.signatur.anbieter.basis import SignaturAnbieter

#: Typ eines Anbieter-Laders: baut eine Instanz oder wirft (SDK/Config fehlt).
Lader = Callable[[], SignaturAnbieter]


def _lade_lokal() -> SignaturAnbieter:
    from shared.signatur.anbieter.lokal import LokalAnbieter

    return LokalAnbieter()


def _lade_dtrust() -> SignaturAnbieter:
    from shared.signatur.anbieter.dtrust_signme import DTrustSignMe

    return DTrustSignMe.aus_config()


def _lade_docusign() -> SignaturAnbieter:
    from shared.signatur.anbieter.docusign import DocuSignAnbieter

    return DocuSignAnbieter.aus_config()


def _lade_adobe() -> SignaturAnbieter:
    from shared.signatur.anbieter.adobe_sign import AdobeSignAnbieter

    return AdobeSignAnbieter.aus_config()


#: Standard-Lader. Reihenfolge = Anzeige-Reihenfolge; ``lokal`` zuerst, weil es
#: ohne externe Abhängigkeit und ohne Datenausgang läuft. Weitere QTSP (Namirial,
#: InfoCert …) kommen als zusätzliche CSC-Konfigurationen dazu — je ein Lader.
STANDARD_LADER: dict[str, Lader] = {
    "lokal": _lade_lokal,
    "dtrust_signme": _lade_dtrust,
    "docusign": _lade_docusign,
    "adobe": _lade_adobe,
}


def _grund(exc: Exception) -> str:
    text = str(exc).strip()
    if not text:
        return type(exc).__name__
    # „No module named 'docusign_esign'" → verständlicher für den Admin.
    if isinstance(exc, ModuleNotFoundError):
        return f"SDK/Modul fehlt: {text}"
    return text


def lade_anbieter(
    lader: Optional[dict[str, Lader]] = None,
) -> tuple[dict[str, SignaturAnbieter], dict[str, str]]:
    """``(verfügbar, nicht_verfügbar)`` — letzteres Name → Grund."""
    lader = STANDARD_LADER if lader is None else lader
    verfuegbar: dict[str, SignaturAnbieter] = {}
    nicht: dict[str, str] = {}
    for name, fn in lader.items():
        try:
            verfuegbar[name] = fn()
        except Exception as exc:  # noqa: BLE001 — genau der Zweck: Grund festhalten
            nicht[name] = _grund(exc)
    return verfuegbar, nicht


def verfuegbare(lader: Optional[dict[str, Lader]] = None) -> dict[str, SignaturAnbieter]:
    return lade_anbieter(lader)[0]


def anbieter_fuer(name: str,
                  lader: Optional[dict[str, Lader]] = None) -> SignaturAnbieter:
    """Eine Instanz des benannten Anbieters — oder ``ValueError`` mit Grund."""
    verfuegbar, nicht = lade_anbieter(lader)
    if name in verfuegbar:
        return verfuegbar[name]
    if name in nicht:
        raise ValueError(f"Anbieter {name!r} nicht verfügbar: {nicht[name]}")
    raise ValueError(f"Unbekannter Anbieter: {name!r}")


def faehigkeiten_katalog(
    lader: Optional[dict[str, Lader]] = None,
) -> list[dict[str, Any]]:
    """Für S13/S16: je Anbieter ein Eintrag, verfügbar + nicht verfügbar.

    Fähigkeits-getrieben — die Oberfläche zeigt nur, was ein verfügbarer
    Anbieter laut :class:`Faehigkeiten` wirklich kann.
    """
    verfuegbar, nicht = lade_anbieter(lader)
    out: list[dict[str, Any]] = []
    for name, anbieter in verfuegbar.items():
        eintrag = {"name": name, "verfuegbar": True}
        eintrag.update(anbieter.faehigkeiten().as_dict())
        out.append(eintrag)
    for name, grund in nicht.items():
        out.append({"name": name, "verfuegbar": False, "grund": grund})
    return out


def anbieter_fuer_stufe(stufe: str,
                        lader: Optional[dict[str, Lader]] = None,
                        ) -> list[str]:
    """Namen der verfügbaren Anbieter, die eine Stufe können (S13-Auswahl)."""
    return [n for n, a in verfuegbare(lader).items()
            if a.faehigkeiten().kann_stufe(stufe)]
