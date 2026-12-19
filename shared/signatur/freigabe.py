"""Egress-Bestätigung & Vier-Augen für Signaturvorgänge (S3, #2190).

**Egress ist fähigkeits-getrieben, nicht pauschal.** Ein Dokument an einen
externen TSP (DocuSign/D-Trust/Adobe) zu senden ist Datenausgang vertraulichen
Inhalts (es sind Gutachten darunter) → ausdrückliche, protokollierte Zustimmung.
Ein **lokaler** Vorgang (Stufe 1/2) verlässt das Haus nicht und braucht sie
nicht — die Pflicht hängt an der Fähigkeit ``extern`` des Anbieters (S2), nicht
an der Stufe.

Zwei Lehren sind hier eingebaut:

* **Der Riegel liest den zusammengeführten Stand, nicht den Request** (#1827):
  Der Anbieter wird vom Server aus dem Vorgang aufgelöst (``registry``), nicht
  vom Client mitgeschickt. So entscheidet über den Datenausgang der Zustand, der
  anschließend gilt, und nicht, was der Client zufällig sendet.
* **Die Zustimmung muss gelesen werden, nicht nur gesetzt** (#1840): Der
  Endpunkt ruft :func:`pruefe_egress` **vor** dem Versand; ohne ``confirmed``
  gibt es 428 und keinen Versand.
"""
from __future__ import annotations

from typing import Any, Optional

from shared import vier_augen
from shared.signatur.anbieter.basis import SignaturAnbieter


class EgressNichtBestaetigt(Exception):
    """Externer Versand ohne Zustimmung. Der Endpunkt liefert 428.

    Trägt den Anbieter-Anzeigenamen, damit die Meldung die **UI-Beschriftung**
    nennt und nicht einen Config-Schlüssel (Lehre #1805), und benennt den Preis
    der Zustimmung (Lehre #1827).
    """

    def __init__(self, anbieter: str, meldung: str) -> None:
        super().__init__(meldung)
        self.anbieter = anbieter
        self.code = "signatur-egress-bestaetigung"


def egress_noetig(anbieter: SignaturAnbieter) -> bool:
    """Verlässt das Dokument bei diesem Anbieter das Haus?"""
    return bool(anbieter.faehigkeiten().extern)


def pruefe_egress(anbieter: SignaturAnbieter, *, confirmed: bool,
                  user_id: str = "", dokument_id: Optional[int] = None) -> None:
    """Fail-closed: externer Versand nur mit ausdrücklicher Zustimmung.

    Bei einem lokalen Anbieter kehrt die Funktion wirkungslos zurück. Bei einem
    externen Anbieter ohne ``confirmed`` wirft sie :class:`EgressNichtBestaetigt`;
    mit ``confirmed`` schreibt sie den Revisionseintrag
    ``signatur.egress.confirmed`` **mit** ``user_id`` (#1784).
    """
    if not egress_noetig(anbieter):
        return
    anzeige = anbieter.faehigkeiten().anzeigename or anbieter.name
    if not confirmed:
        raise EgressNichtBestaetigt(
            anbieter.name,
            f"Das Dokument würde zur Signatur an den externen Anbieter "
            f"„{anzeige}“ gesendet. Vertraulicher Inhalt verlässt damit das "
            f"Haus. Bitte den Datenausgang ausdrücklich bestätigen.",
        )
    try:
        from shared.audit import audit_event

        audit_event("signatur.egress.confirmed", module="signatur",
                    details={"user_id": user_id, "anbieter": anbieter.name,
                             "dokument_id": dokument_id})
    except Exception:  # noqa: BLE001 — Audit ist additiv, nie blockierend
        pass


def pruefe_vier_augen(vorbereiter: Any, unterzeichner: Any, *,
                      aktiv: bool = True) -> None:
    """Wer vorbereitet, soll nicht zugleich der einzige Unterzeichner sein.

    Die Trennung sitzt an der **Handlung**, nicht an der Rechtevergabe (#1780):
    Verglichen wird die Benutzer-ID. Je Vorgang abschaltbar (``aktiv=False``) —
    beim Ein-Personen-Haus ist die Vier-Augen-Pflicht nicht immer sinnvoll, und
    eine erzwungene Regel, die niemand erfüllen kann, blockiert nur. Ist der
    Vorbereiter nicht zugeordnet (Altbestand), greift die Prüfung nicht
    (dieselbe bewusste Ausnahme wie in ``vier_augen``).
    """
    if not aktiv:
        return
    vier_augen.pruefe(vorbereiter, unterzeichner,
                      erste_handlung="den Vorgang vorbereitet",
                      zweite_handlung="ihn signiert")
