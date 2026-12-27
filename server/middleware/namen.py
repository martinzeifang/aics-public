"""Namen, die später Pfadsegment werden, dürfen keinen Schrägstrich tragen (#2266).

Projekt- und Firmennamen stehen in der URL (``/api/<modul>/projekte/<name>/…``).
Ein ``/`` — auch als ``%2F``, das nginx und werkzeug dekodieren — teilt das
Segment, keine Route passt mehr, und das Projekt ist angelegt, aber nicht
benutzbar: jede Ansicht meldet „Not Found“. Gefunden an einem Pentest-PoC
``=HYPERLINK("http://x",…)`` auf Dev.

**Eine Stelle statt je Modul** (die Spiegel-Liste aus #1731/#1735): Die Prüfung
hängt an jedem ``POST /api/<modul>/projekte`` und ``POST /api/firmen``. Geprüft
werden auch ``unternehmen`` und ``organisation``, weil daraus über die
Auto-Anlage (#430) ein Firmenname wird — und aus dem Firmennamen wiederum
Modulprojekte. Bestehende Datensätze werden nicht angefasst.
"""
from __future__ import annotations

import re

from flask import request

#: Anlage-Routen. Bewusst ein Muster und keine Liste der Module.
ANLAGE_PFAD = re.compile(r"^/api/(?:[a-z0-9_-]+/projekte|firmen)/?$")
#: Felder, aus denen ein Name in der URL wird (direkt oder über #430).
NAMENSFELDER = ("name", "unternehmen", "organisation")
VERBOTEN = ("/", "\\")


def unzulaessiges_feld(daten) -> str | None:
    """Das erste Namensfeld mit Schrägstrich, sonst ``None``."""
    if not isinstance(daten, dict):
        return None
    for feld in NAMENSFELDER:
        wert = daten.get(feld)
        if isinstance(wert, str) and any(z in wert for z in VERBOTEN):
            return feld
    return None


def register_namen(app) -> None:
    @app.before_request
    def namen_ohne_schraegstrich():  # noqa: ANN202 — Flask-Hook
        if request.method != "POST" or not ANLAGE_PFAD.match(request.path or ""):
            return None
        feld = unzulaessiges_feld(request.get_json(silent=True))
        if feld is None:
            return None
        from shared import meldungen as _md
        return {"error": _md.m("nameOhneSchraegstrich", feld=feld),
                "code": "name-schraegstrich", "feld": feld}, 400
