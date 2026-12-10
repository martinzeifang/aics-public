"""Stufen, Zustände und Zustandsmaschine der Dokumenten-Unterschrift (S1, #2188).

**Eine Stelle für die rechtliche Einordnung und die erlaubten Übergänge.** Die
Stufen bilden eIDAS ab (von S17 gelesen); die Zustandsmaschine ist der einzige
Weg, den Status eines Vorgangs zu ändern — jeder Übergang schreibt ein Ereignis
in den Revisionspfad (siehe :mod:`shared.signatur.db`).

Die Trennung in **Hauptzustände** (der lineare Weg bis zum Archiv) und
**Querzustände** (Abbruch/Fehlschlag/Verwerfen) folgt dem Muster aus #1876: Ein
Vorgang, der doch nicht zu Ende geführt wird, wird nicht gelöscht, sondern trägt
seinen Querzustand mit Begründung — dass er erwogen und verworfen wurde, ist in
einem Nachweiswerkzeug selbst eine Aussage.
"""
from __future__ import annotations

from enum import Enum


class Stufe(str, Enum):
    """eIDAS-Vertrauensstufe der Unterschrift. Eine Quelle (S17 liest sie)."""

    SES = "SES"  # einfache elektronische Signatur — eIDAS Art. 3 Nr. 10
    AES = "AES"  # fortgeschrittene — eIDAS Art. 26
    QES = "QES"  # qualifizierte — eIDAS Art. 25 i.V.m. Art. 3 Nr. 12


#: Rechtliche Einordnung je Stufe — die eine Fundstelle für S17 und die Anzeige.
EIDAS_ARTIKEL: dict[Stufe, str] = {
    Stufe.SES: "eIDAS Art. 3 Nr. 10",
    Stufe.AES: "eIDAS Art. 26",
    Stufe.QES: "eIDAS Art. 25 i.V.m. Art. 3 Nr. 12",
}


def ist_stufe(wert: str) -> bool:
    return wert in {s.value for s in Stufe}


#: Der lineare Weg eines Vorgangs. ``teil_signiert`` nur bei mehreren
#: Unterzeichnern (#2192); ``archiviert`` ist das unveränderliche Endartefakt
#: (Muster ``cra_konformitaet_final`` #1611, ``gerichtsgutachten_final`` #969).
STATUS_HAUPT: tuple[str, ...] = (
    "entwurf", "vorbereitet", "ausstehend",
    "teil_signiert", "signiert", "archiviert",
)

#: Querzustände — ein Vorgang, der nicht zu Ende geführt wird.
STATUS_QUER: tuple[str, ...] = (
    "abgelehnt", "abgelaufen", "fehlgeschlagen", "verworfen",
)

ALLE_STATUS: tuple[str, ...] = STATUS_HAUPT + STATUS_QUER

#: Erlaubte Übergänge — **die** Stelle. Alles, was hier nicht steht, ist
#: unzulässig (fail-closed). Aus einem offenen Zustand ist der Weg in einen
#: Querzustand immer möglich; aus ``signiert`` nur noch das Archiv; ``archiviert``
#: und ``verworfen`` sind endgültig. Abgelehnt/abgelaufen/fehlgeschlagen lassen
#: eine Wiederaufnahme zu — ein abgelaufener Vorgang ist kein verworfener.
UEBERGAENGE: dict[str, frozenset[str]] = {
    "entwurf": frozenset({"vorbereitet", "verworfen"}),
    "vorbereitet": frozenset({"ausstehend", "entwurf", "verworfen"}),
    "ausstehend": frozenset({
        "teil_signiert", "signiert",
        "abgelehnt", "abgelaufen", "fehlgeschlagen", "verworfen",
    }),
    "teil_signiert": frozenset({
        "signiert", "abgelehnt", "abgelaufen", "fehlgeschlagen", "verworfen",
    }),
    "signiert": frozenset({"archiviert"}),
    "archiviert": frozenset(),
    "abgelehnt": frozenset({"entwurf", "verworfen"}),
    "abgelaufen": frozenset({"entwurf", "verworfen"}),
    "fehlgeschlagen": frozenset({"ausstehend", "entwurf", "verworfen"}),
    "verworfen": frozenset(),
}

#: Querzustände mit Begründungspflicht (Muster #1876): Verwerfen und Ablehnen
#: sind Entscheidungen, die in der Akte einen Grund tragen müssen.
BEGRUENDUNG_PFLICHT: frozenset[str] = frozenset({"abgelehnt", "verworfen"})

#: Endzustände — von hier führt kein Weg mehr heraus.
ENDZUSTAENDE: frozenset[str] = frozenset({"archiviert", "verworfen"})

#: Mindestlänge einer Begründung — wie ``konformitaet_db.MIN_GRUND`` (#1876).
MIN_GRUND = 10


class UebergangUnzulaessig(ValueError):
    """Ein nicht in :data:`UEBERGAENGE` erlaubter Statuswechsel.

    Erbt von ``ValueError``, damit die Endpunkte den Fachfehler wie gewohnt als
    409 ausliefern (Muster ``vier_augen.VierAugenVerletzt`` #1780).
    """


def darf_uebergang(von: str, nach: str) -> bool:
    return nach in UEBERGAENGE.get(von, frozenset())


def pruefe_uebergang(von: str, nach: str, *, grund: str | None = None) -> None:
    """Wirft, wenn der Übergang unzulässig ist oder die Begründung fehlt.

    Die Begründungspflicht gehört hierher, nicht in jeden Aufrufer — sonst
    verlässt sich der Schutz darauf, dass jede Stelle daran denkt (die Lehre aus
    den Teil-Update-Fällen #1540/#1771/#1805).
    """
    if nach not in ALLE_STATUS:
        raise UebergangUnzulaessig(f"Unbekannter Zielzustand: {nach!r}")
    if not darf_uebergang(von, nach):
        raise UebergangUnzulaessig(f"Übergang {von!r} → {nach!r} ist unzulässig")
    if nach in BEGRUENDUNG_PFLICHT and len((grund or "").strip()) < MIN_GRUND:
        raise ValueError(
            f"Zustand {nach!r} verlangt eine Begründung (≥ {MIN_GRUND} Zeichen)")
