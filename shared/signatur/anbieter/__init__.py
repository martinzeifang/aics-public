"""Signatur-Anbieter — eine Schnittstelle, viele Anbieter (S2, #2189).

Jeder Anbieter (lokal oder externer TSP) ist ein Adapter hinter
:class:`shared.signatur.anbieter.basis.SignaturAnbieter`. Die Registry
(:mod:`shared.signatur.registry`) lädt sie über *guarded imports*: ein Anbieter,
dessen SDK oder Konfiguration fehlt, erscheint als „nicht verfügbar — Grund",
statt die Anwendung zu brechen (Muster ``shared/templates/schema.py`` #1731).
"""
from __future__ import annotations
