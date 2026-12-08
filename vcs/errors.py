"""Fehlerarten der Issue-Anbindung (#1815).

Eine **fehlende Konfiguration** ist kein Serverfehler. Bis v8.0.11 schlug
``RuntimeError("Kein Issue-Backend verfügbar …")`` ungefangen bis zum
Flask-Handler durch: Der Anwender bekam HTTP 500 („etwas ist kaputt"), obwohl
nur etwas nicht eingerichtet war — und jeder Klick schrieb einen Traceback ins
Log, in dem echte Fehler untergehen.

Die Unterscheidung gehört an **eine** Stelle. Die Issue-Anlage steht in neun
Modulen (cra, nis2, aiact, dsgvo, soc …); sie alle einzeln zu reparieren wäre
die nächste Spiegel-Liste (#1731/#1735). Stattdessen wirft die VCS-Schicht
einen eigenen Typ, und ``server/app.py`` übersetzt ihn einmalig in 412.
"""
from __future__ import annotations


class IssueBackendFehlt(RuntimeError):
    """Kein Issue-Tracker erreichbar — Token/CLI fehlt oder ist unvollständig.

    Erbt bewusst von ``RuntimeError``: Aufrufer, die bisher ``RuntimeError``
    fangen, verhalten sich unverändert.
    """


class TokenUnlesbar(IssueBackendFehlt):
    """Ein gespeicherter Zugangstoken (``token_enc``) ist nicht entschlüsselbar
    (At-Rest-Schlüssel geändert/fehlt, #2153).

    Erbt von :class:`IssueBackendFehlt` und wird damit vom zentralen
    ``server/app.py``-Handler schon in **412** übersetzt — ohne neue Route.

    **Warum ein eigener Typ und nicht still ``None``:** Lieferte die Auflösung
    bei einem *vorhandenen* ``token_enc`` still ``None``, fiele die Issue-Anlage
    auf den Prozess-Env-Token (``GITLAB_TOKEN``/``GH_TOKEN``) zurück — ein
    **fremder** Zugang. Das Ergebnis war ein irreführendes 401 (fremder Token
    abgelehnt) bzw. 412 ohne Begründung, und zwar lautlos. Dieser Typ macht die
    Ursache sichtbar: „Token neu eingeben" statt „etwas ist kaputt".
    """
