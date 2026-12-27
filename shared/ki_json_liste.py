"""Lange Texte für die KI teilen und Listen aus KI-Antworten robust lesen.

Herausgelöst aus ``pentest/extract.py`` (#1583), als der Gutachten-Assistent
(#2272/#2273) dieselbe Mechanik brauchte. Eine Kopie wäre die nächste
Spiegel-Liste geworden (#1731): zwei Parser, die bei derselben abgeschnittenen
Antwort Verschiedenes retten.

Fachliches (welche Schlüssel eine Liste tragen, wie ein Eintrag normalisiert
wird) bleibt beim Aufrufer.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Iterable

#: Zeichen je Teil (~4–5k Token) — passt in einen 16k-Kontext inkl. Antwort.
TEIL_ZEICHEN = 16000


def teile_text(text: str, max_zeichen: int = TEIL_ZEICHEN) -> list[str]:
    """Text an Absatzgrenzen in Teile ≤ ``max_zeichen`` schneiden (überlange Absätze hart)."""
    text = (text or '').strip()
    if not text:
        return []
    if len(text) <= max_zeichen:
        return [text]
    teile: list[str] = []
    akt = ''
    for absatz in re.split(r'\n\s*\n', text):
        absatz = absatz.strip()
        if not absatz:
            continue
        while len(absatz) > max_zeichen:
            if akt:
                teile.append(akt)
                akt = ''
            teile.append(absatz[:max_zeichen])
            absatz = absatz[max_zeichen:]
        if len(akt) + len(absatz) + 2 > max_zeichen:
            teile.append(akt)
            akt = absatz
        else:
            akt = f'{akt}\n\n{absatz}' if akt else absatz
    if akt:
        teile.append(akt)
    return teile


def json_kandidaten(text: str) -> list[str]:
    """Mögliche JSON-Stellen: ```json-Fences, der ganze Text, ab ``{`` bzw. ``[``."""
    s = (text or '').strip()
    out: list[str] = []
    for m in re.finditer(r'```(?:json)?\s*(.*?)```', s, flags=re.S | re.I):
        out.append(m.group(1).strip())
    out.append(s)
    first_obj, first_arr = s.find('{'), s.find('[')
    if first_obj >= 0:
        out.append(s[first_obj:s.rfind('}') + 1] if s.rfind('}') > first_obj else s[first_obj:])
    if first_arr >= 0:
        out.append(s[first_arr:s.rfind(']') + 1] if s.rfind(']') > first_arr else s[first_arr:])
    return out


def abgeschnitten_retten(s: str) -> list[dict[str, Any]]:
    """Bei abgeschnittener Antwort: alle vollständigen ``{…}``-Objekte der Liste einsammeln."""
    start = s.find('[')
    if start < 0:
        return []
    out: list[dict[str, Any]] = []
    tiefe, obj_start, in_str, esc = 0, -1, False, False
    for i in range(start + 1, len(s)):
        c = s[i]
        if in_str:
            if esc:
                esc = False
            elif c == '\\':
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == '{':
            if tiefe == 0:
                obj_start = i
            tiefe += 1
        elif c == '}':
            tiefe -= 1
            if tiefe == 0 and obj_start >= 0:
                try:
                    o = json.loads(s[obj_start:i + 1])
                    if isinstance(o, dict):
                        out.append(o)
                except ValueError:
                    pass
                obj_start = -1
    return out


def lies_liste(text: str, liste_aus: Callable[[Any], list[dict[str, Any]] | None]
               ) -> list[dict[str, Any]]:
    """Liste aus einer KI-Antwort; ``liste_aus(obj)`` kennt die fachlichen Schlüssel.

    Wirft ``ValueError`` nur, wenn die Antwort gar kein JSON enthält. Eine leere
    Liste ist eine Antwort („nichts gefunden“), kein Fehler.
    """
    for kand in json_kandidaten(text):
        try:
            gefunden = liste_aus(json.loads(kand))
        except ValueError:
            continue
        if gefunden is not None:
            return gefunden
    gerettet = abgeschnitten_retten(text or '')
    if not gerettet and '{' not in (text or ''):
        raise ValueError('Die Antwort enthält kein JSON.')
    return gerettet


def liste_unter(schluessel: Iterable[str], *, einzel: Iterable[str] = ('titel', 'title')
                ) -> Callable[[Any], list[dict[str, Any]] | None]:
    """Standard für ``liste_aus``: Liste direkt, unter einem der Schlüssel, oder Einzelobjekt."""
    schluessel, einzel = tuple(schluessel), tuple(einzel)

    def _aus(obj: Any) -> list[dict[str, Any]] | None:
        if isinstance(obj, list):
            return [x for x in obj if isinstance(x, dict)]
        if isinstance(obj, dict):
            for k in schluessel:
                if isinstance(obj.get(k), list):
                    return [x for x in obj[k] if isinstance(x, dict)]
            if any(obj.get(k) for k in einzel):
                return [obj]
        return None
    return _aus
