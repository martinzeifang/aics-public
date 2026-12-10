"""Die Anbieter-Schnittstelle — envelope-/ceremony-neutral (S2, #2189).

**Der Kern von „so offen wie möglich".** Diese Schnittstelle kennt „Auftrag +
Unterzeichner + Status + Ergebnis", **nicht** die Begriffe eines einzelnen
Anbieters. So passen die lokale Signatur (S4/S6), ein generischer CSC-Adapter
(S8), DocuSign (S9) und Adobe Acrobat Sign (S10) gleichermaßen dahinter — ihre
Envelope-/Ceremony-Modelle bleiben in ihren Adaptern, nicht hier.

Antwortformen sind bewusst eine **Obermenge** (Muster #1846): fehlende optionale
Felder sind ``None``/leer, kein Fehler. Ein Anbieter, der etwas nicht liefert,
lässt das Feld leer — der Aufrufer prüft auf Vorhandensein, nicht auf einen
Anbieter-Namen.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional

from shared.signatur.modell import Stufe


@dataclass(frozen=True)
class Faehigkeiten:
    """Was ein Anbieter kann — treibt die UI-Auswahl in S13 (die Oberfläche
    fragt die Registry, hartkodiert nichts)."""

    stufen: frozenset[Stufe]           #: unterstützte eIDAS-Stufen
    extern: bool                       #: verlässt das Dokument das Haus? → Egress (S3)
    asynchron: bool = False            #: Ergebnis per Webhook/Polling (S12)
    siegel: bool = False               #: Organisations-/Behörden-Siegel möglich
    personensignatur: bool = True      #: an eine Person gebundene Signatur
    laender: frozenset[str] = frozenset()        #: Trust-List-Länder (QES), ISO-3166
    trust_listen: frozenset[str] = frozenset()   #: z. B. "EUTL", "AATL"
    formate: frozenset[str] = frozenset({"pdf"})  #: unterstützte Dateiformate
    anzeigename: str = ""
    beschreibung: str = ""
    #: Warum eine Stufe gerade **nicht** geht, obwohl der Anbieter sie könnte
    #: (z. B. AES ohne ladbares Zertifikat, #2218). Leer = nichts einzuschränken.
    #: Die Oberfläche zeigt ihn an, statt die Stufe kommentarlos wegzulassen.
    hinweis: str = ""

    def kann_stufe(self, stufe: Stufe | str) -> bool:
        s = stufe if isinstance(stufe, Stufe) else Stufe(str(stufe))
        return s in self.stufen

    def as_dict(self) -> dict[str, Any]:
        """Für die REST-/UI-Schicht (S13/S16) — JSON-fähig, keine Enums."""
        return {
            "stufen": sorted(s.value for s in self.stufen),
            "extern": self.extern,
            "asynchron": self.asynchron,
            "siegel": self.siegel,
            "personensignatur": self.personensignatur,
            "laender": sorted(self.laender),
            "trust_listen": sorted(self.trust_listen),
            "formate": sorted(self.formate),
            "anzeigename": self.anzeigename,
            "beschreibung": self.beschreibung,
            "hinweis": self.hinweis,
        }


@dataclass
class Unterzeichner:
    """Ein Unterzeichner, wie der Anbieter ihn braucht (anbieter-neutral)."""

    name: str
    kennung: str = ""          #: E-Mail / Anbieter-Kennung
    rolle: str = ""
    reihenfolge: int = 0


@dataclass
class AnbieterAuftrag:
    """Was ein Anbieter nach dem Anlegen zurückgibt.

    ``referenz`` ist die anbieter-seitige Kennung (Envelope-ID bei DocuSign,
    Agreement-ID bei Adobe, Credential-/Transaktions-ID bei CSC). Der Aufrufer
    behandelt sie als undurchsichtig und reicht sie bei ``status`` wieder ein.
    """

    anbieter: str
    referenz: str
    status: str = "ausstehend"
    signier_url: Optional[str] = None   #: Redirect-URL (Fernsignatur), falls vorhanden
    roh: dict[str, Any] = field(default_factory=dict)


@dataclass
class AnbieterStatus:
    status: str                                   #: auf die Modell-Zustände abgebildet
    unterzeichner: list[dict[str, Any]] = field(default_factory=list)
    fertig: bool = False
    roh: dict[str, Any] = field(default_factory=dict)


@dataclass
class Ereignis:
    """Ein aus einem Webhook/Poll gewonnenes Ereignis (S12)."""

    art: str
    referenz: str
    status: Optional[str] = None
    roh: dict[str, Any] = field(default_factory=dict)


class SignaturAnbieter(ABC):
    """Abstrakte Basis — jeder lokale oder externe Anbieter erfüllt sie.

    Unterklassen setzen :attr:`name` (der Registry-Schlüssel) und implementieren
    mindestens :meth:`faehigkeiten`, :meth:`auftrag_anlegen`, :meth:`status` und
    :meth:`signiertes_dokument`. ``abbrechen`` und ``webhook_pruefen`` haben
    sinnvolle Vorgaben (ein synchroner lokaler Anbieter braucht kein Webhook).
    """

    name: str = ""

    @abstractmethod
    def faehigkeiten(self) -> Faehigkeiten:
        ...

    @abstractmethod
    def auftrag_anlegen(self, dokument: bytes, unterzeichner: list[Unterzeichner],
                        *, stufe: Stufe, titel: str = "",
                        **optionen: Any) -> AnbieterAuftrag:
        ...

    @abstractmethod
    def status(self, auftrag: AnbieterAuftrag) -> AnbieterStatus:
        ...

    @abstractmethod
    def signiertes_dokument(self, auftrag: AnbieterAuftrag) -> bytes:
        ...

    def abbrechen(self, auftrag: AnbieterAuftrag) -> None:
        """Vorgang beim Anbieter abbrechen. Vorgabe: nichts zu tun (lokal)."""
        return None

    def webhook_pruefen(self, payload: bytes,
                        headers: dict[str, str]) -> Optional[Ereignis]:
        """Signatur/Nutzlast eines eingehenden Webhooks prüfen (nur async).

        Vorgabe ``None`` — ein synchroner Anbieter empfängt keine Webhooks. Die
        async-Anbieter (S9/S10/S12) überschreiben dies **inklusive der
        Signaturprüfung des Webhooks**; ein ungeprüfter Webhook darf keinen
        Status fortschreiben.
        """
        return None
