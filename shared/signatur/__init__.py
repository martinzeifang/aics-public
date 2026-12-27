"""Dokumenten-Unterschrift — eine Engine, viele Anbieter (Epic #2187).

Elektronische Unterschrift in drei eIDAS-Stufen (SES/AES/QES), Stufe 3
anbieter-offen. Dieses Paket trägt das **Fundament** (S1, #2188): das
gemeinsame Datenmodell, die Zustandsmaschine und den append-only Revisionspfad
— unabhängig von Stufe und Anbieter. Die Stufen- und Anbieter-Adapter sowie die
PAdES-/CSC-/Envelope-Wege kommen in den folgenden Schritten darüber.

* :mod:`shared.signatur.modell` — Stufen (eIDAS), Zustände und die
  Zustandsmaschine an **einer** Stelle.
* :mod:`shared.signatur.db` — Schema ``signatur`` (Dokument, Unterzeichner,
  Ereignisse), Speicherfunktionen mit Teil-Update-Schutz.
"""
from __future__ import annotations
