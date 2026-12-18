"""Unveränderliches Signatur-Archiv (S4, #2191).

Das signierte/versiegelte Dokument ist ein **neues, unveränderliches** Artefakt
mit SHA-256 (Muster ``gerichtsgutachten_final_export`` #969,
``cra_konformitaet_final`` #1611). Das Original bleibt unberührt. Ablage unter
``data/signatur/<projekt>/``; der Dateiname trägt die Prüfsumme, und eine
vorhandene Datei wird **nicht** überschrieben (die Prüfsumme bürgt für den
Inhalt — ein zweiter Schreibversuch mit anderem Inhalt hätte eine andere).
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

BASIS = Path("data/signatur")


def sha256(daten: bytes) -> str:
    return hashlib.sha256(daten).hexdigest()


def _sicherer_ordner(projekt: str) -> str:
    """Projektname → datei-sicherer Ordnername (wie in anderen Modulen)."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", projekt or "").strip("_")
    return name or "_ohne_projekt"


def speichere(projekt: str, dokument_id: int, daten: bytes, *,
              suffix: str = "pdf", basis: Path | str | None = None) -> tuple[str, str]:
    """Daten ablegen. Gibt ``(pfad, sha256)``.

    Der Dateiname ist ``<id>_<sha16>.<suffix>`` — die ID ordnet ihn dem Vorgang
    zu, die Prüfsumme bürgt für den Inhalt.
    """
    pruef = sha256(daten)
    wurzel = Path(basis) if basis else BASIS
    ordner = wurzel / _sicherer_ordner(projekt)
    ordner.mkdir(parents=True, exist_ok=True)
    pfad = ordner / f"{dokument_id}_{pruef[:16]}.{suffix}"
    if not pfad.exists():
        pfad.write_bytes(daten)
    return str(pfad), pruef


def lies(pfad: str | Path) -> bytes:
    return Path(pfad).read_bytes()


def vorhanden(pfad: str | Path) -> bool:
    return Path(pfad).is_file()
