"""#2314 — Korrekturen aus der Logik- und Nachvollziehbarkeitsprüfung.

Eine Korrektur ändert **eine Textstelle** (``ersetzen``: wörtliches Zitat → neuer
Wortlaut) oder hängt Text an (``ergaenzen``). Nie wird ein ganzes Feld neu
geschrieben — Bilder, Tabellen und Formatierung bleiben dadurch erhalten.

**Direkt übernehmbar** ist eine Korrektur nur, wenn der Server das Zitat genau
einmal findet, der neue Text keine Angaben mit Ziffern enthält, die nicht in der
Akte stehen (Datum, Version, Befundnummer …), und im Gerichtsgutachten keine
Rechtsbegriffe einführt. Alles andere geht über „Korrektur formulieren“: Der
Sachverständige liefert die fehlende Angabe, ein eigener Prompt macht daraus
dieselbe Art von Korrektur.

Der Wortlaut der Beweisfrage ist **kein** korrigierbares Feld — er stammt aus dem
Beweisbeschluss. Reine Funktionen, Speichern macht der Aufrufer.
"""
from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from gutachten.linters import sprache as _sprache
from gutachten.vorschlaege import _daten, _s, html_zu_text, text_zu_html

#: Feldname im Prompt → Spalte. Nur diese Felder sind änderbar.
FELDER: dict[str, dict[str, str]] = {
    "befund": {"beschreibung": "beschreibung_text"},
    "beurteilung": {"soll": "soll_text", "ist": "ist_text", "kausalitaet": "kausalitaet_text",
                    "wuerdigung": "bewertung_text"},
    "frage": {"antwort": "antwort_text"},
}
LABEL = {"beschreibung": "Beschreibung", "soll": "Soll", "ist": "Ist", "kausalitaet": "Kausalität",
         "wuerdigung": "Würdigung", "antwort": "Antwort"}
#: Antworttext wird als reiner Text gepflegt, alle übrigen Felder als HTML.
NUR_TEXT = ("antwort_text",)

PLATZHALTER = "[Angabe fehlt:"

_BLOCK = {"p", "li", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "div", "pre", "figcaption"}
_ZEICHEN = str.maketrans({"„": '"', "“": '"', "”": '"', "‚": "'", "‘": "'", "’": "'", "–": "-", "—": "-"})
_ANGABE = re.compile(r"[A-Za-z§-]*\d[\w.,:/%-]*")


def spalte(ziel_art: str, feld: str) -> str:
    sp = FELDER.get(str(ziel_art), {}).get(str(feld))
    if not sp:
        raise ValueError("Dieses Feld lässt sich nicht über eine Korrektur ändern.")
    return sp


# ─────────────────────────────────────────────────────────
# Anwenden
# ─────────────────────────────────────────────────────────

def _normiert(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").translate(_ZEICHEN)).strip()


def _karte(stuecke: list[tuple[int | None, str]]) -> tuple[str, list[tuple[int, int] | None]]:
    """Normierter Text + je Zeichen die Herkunft (Knoten, Position); Trenner → ``None``."""
    out: list[str] = []
    wo: list[tuple[int, int] | None] = []
    for k, text in stuecke:
        for i, z in enumerate(text):
            herkunft = None if k is None else (k, i)
            if z.isspace():
                if out and out[-1] == " ":
                    continue
                z = " "
            out.append(z.translate(_ZEICHEN))
            wo.append(herkunft)
    return "".join(out), wo


def _finde(stuecke: list[tuple[int | None, str]], alt: str) -> list[tuple[int, int]]:
    gesucht = _normiert(alt)
    if len(gesucht) < 3:
        raise ValueError("Die Textstelle ist zu kurz, um sie eindeutig zu finden.")
    text, wo = _karte(stuecke)
    n = text.count(gesucht)
    if n != 1:
        raise ValueError("Die Textstelle wurde im Feld nicht gefunden." if n == 0
                         else "Die Textstelle kommt mehrfach vor.")
    a = text.index(gesucht)
    return [w for w in wo[a:a + len(gesucht)] if w is not None]


def anwenden(inhalt: str, korrektur: dict[str, Any], *, sp: str) -> str:
    """Feldinhalt mit angewandter Korrektur. ``ValueError``, wenn sie nicht passt."""
    inhalt = str(inhalt or "")
    neu = str(korrektur.get("neu") or "").strip()
    als_text = sp in NUR_TEXT
    if korrektur.get("art") == "ergaenzen":
        if not neu:
            raise ValueError("Der Text zum Ergänzen ist leer.")
        if als_text:
            return f"{inhalt.rstrip()}\n\n{neu}" if inhalt.strip() else neu
        leer = not html_zu_text(inhalt) and "<img" not in inhalt and "<table" not in inhalt
        return ("" if leer else inhalt) + text_zu_html(neu)
    if korrektur.get("art") != "ersetzen":
        raise ValueError("Unbekannte Art der Korrektur.")
    neu = re.sub(r"\s+", " ", neu)
    if als_text:
        treffer = _finde([(0, inhalt)], korrektur.get("alt") or "")
        a, b = treffer[0][1], treffer[-1][1] + 1
        return _glatt(inhalt[:a], neu, inhalt[b:])
    suppe = BeautifulSoup(inhalt, "html.parser")
    knoten: list[NavigableString] = []
    bloecke: list[Any] = []
    stuecke: list[tuple[int | None, str]] = []
    for e in suppe.descendants:
        if isinstance(e, Tag) and e.name == "br":
            stuecke.append((None, " "))
        elif isinstance(e, NavigableString) and not isinstance(e, Comment):
            block = next((p for p in e.parents if p.name in _BLOCK), suppe)
            if bloecke and bloecke[-1] is not block:
                stuecke.append((None, " "))
            stuecke.append((len(knoten), str(e)))
            knoten.append(e)
            bloecke.append(block)
    treffer = _finde(stuecke, korrektur.get("alt") or "")
    betroffen = sorted({k for k, _ in treffer})
    if any(bloecke[k] is not bloecke[betroffen[0]] for k in betroffen):
        raise ValueError("Die Textstelle reicht über mehrere Absätze.")
    for k in reversed(betroffen):
        pos = [i for kk, i in treffer if kk == k]
        text = str(knoten[k])
        vor, nach = text[:pos[0]], text[pos[-1] + 1:]
        knoten[k].replace_with(NavigableString(
            _glatt(vor, neu, nach) if k == betroffen[0] else vor + nach))
    for b in {id(bloecke[k]): bloecke[k] for k in betroffen}.values():
        if b is not suppe and not b.get_text(strip=True) and not b.find(["img", "table"]):
            b.decompose()            # ganz gestrichener Absatz hinterlässt keine Leerzeile
    return str(suppe)


def _glatt(vor: str, neu: str, nach: str) -> str:
    """Beim Streichen kein doppeltes Leerzeichen stehen lassen."""
    if not neu and vor.endswith(" ") and (nach.startswith(" ") or not nach):
        vor = vor[:-1]
    return vor + neu + nach


# ─────────────────────────────────────────────────────────
# Prüfen
# ─────────────────────────────────────────────────────────

def ungedeckte_angaben(neu: str, quelle: str) -> list[str]:
    """Angaben mit Ziffern im neuen Text, die in der Quelle nicht vorkommen."""
    q = _normiert(quelle).lower()
    out = []
    for m in _ANGABE.finditer(_normiert(neu)):
        a = m.group(0).strip(".,:/-").lower()
        if a and not re.search(rf"(?<![\w.]){re.escape(a)}(?!\w|\.\d)", q):
            out.append(m.group(0).strip(".,:/-"))
    return list(dict.fromkeys(out))


def lies(roh: Any, *, ziel_art: str, standardfeld: str) -> tuple[str, dict[str, Any]] | None:
    """KI-Angabe → ``(feld, korrektur)`` oder ``None``, wenn keine brauchbare dabei ist."""
    if not isinstance(roh, dict):
        return None
    neu = roh.get("neu")
    if not isinstance(neu, str):
        return None
    feld = str(roh.get("feld") or "").strip().lower().replace("ä", "ae").replace("ü", "ue")
    if feld not in FELDER[ziel_art]:
        feld = standardfeld
    alt = _s(roh.get("alt"), 3000)
    neu = _s(neu.replace("**", ""), 4000)
    if _normiert(alt) == _normiert(neu):
        return None
    return feld, {"art": "ersetzen" if alt else "ergaenzen", "alt": alt, "neu": neu}


def hindernis(korrektur: dict[str, Any], inhalt: str, *, sp: str, quelle: str, privat: bool) -> str:
    """Warum die Korrektur nicht ohne Weiteres übernommen werden kann; leer = direkt möglich."""
    try:
        anwenden(inhalt, korrektur, sp=sp)
    except ValueError as e:
        return str(e)
    return bedenken(korrektur, quelle=quelle, privat=privat)


def bedenken(korrektur: dict[str, Any], *, quelle: str, privat: bool) -> str:
    neu = korrektur["neu"]
    if PLATZHALTER.lower() in neu.lower():
        return "Der Text enthält noch eine offene Angabe."
    if (u := ungedeckte_angaben(neu, quelle)):
        return "Nicht in der Akte belegt: " + ", ".join(u[:5]) + "."
    if not privat:
        rechts = [h["term"] for h in _sprache.lint(neu, context="gerichts") if h["kind"] == "jura-sperre"]
        if rechts:
            return "Enthält einen Rechtsbegriff: " + ", ".join(dict.fromkeys(rechts)) + "."
    return ""


# ─────────────────────────────────────────────────────────
# Form für die Oberfläche (beide Prüfungen und „Korrektur formulieren“)
# ─────────────────────────────────────────────────────────

#: Baustein für alle Prompts, die eine Korrektur verlangen.
REGEL = (
    "„korrektur“: fertiger Wortlaut für genau eine Textstelle. „alt“: die zu ändernde Stelle, wörtlich aus dem "
    "Feld zitiert, so kurz wie möglich, innerhalb eines Absatzes; leer, wenn Text angefügt werden soll. „neu“: "
    "der neue Wortlaut; leer, wenn die Stelle zu streichen ist. Verwende nur Angaben aus dem vorgelegten Text. "
    f"Fehlt eine Angabe, schreibe an ihre Stelle „{PLATZHALTER} was fehlt]“. Erfinde nichts.")

SYSTEM = (
    "Du formulierst für einen IT-Sachverständigen eine einzelne Korrektur in einem Gutachten. Du verwendest nur "
    "die vorgelegten Texte und die Angabe des Sachverständigen, erfindest keine Tatsachen und triffst keine "
    "rechtliche Wertung. Antworte ausschließlich mit gültigem JSON.")


def ziel(art: str, eintrag_id: Any, nr: Any = "") -> dict[str, Any]:
    """``id`` = ``None`` heißt: Entwurf im Formular, noch nicht gespeichert."""
    return {"art": art, "id": int(eintrag_id) if eintrag_id else None, "nr": str(nr or "")}


def bezeichnung(z: dict[str, Any], feld: str) -> str:
    kopf = {"befund": "Befund", "beurteilung": "Beurteilung", "frage": "Beweisfrage"}[z["art"]]
    return f"{kopf} {z['nr']}".strip() + f", {LABEL[feld]}"


def offen(z: dict[str, Any] | None, feld: str, grund: str = "", **mehr: Any) -> dict[str, Any]:
    """Noch kein Wortlaut — die Oberfläche bietet „Korrektur formulieren“ an."""
    return {"ziel": z, "feld": feld, "label": bezeichnung(z, feld) if z else "", "art": "", "alt": "", "neu": "",
            "direkt": False, "hindernis": grund, **mehr}


def optionen(ziele: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Auswahl, wenn nicht feststeht, welches Feld zu ändern ist."""
    return [{"ziel": z, "feld": f, "label": bezeichnung(z, f)} for z in ziele for f in FELDER[z["art"]]]


def aus_ki(roh: Any, z: dict[str, Any], feld: str, eintrag: dict[str, Any], *, quelle: str,
           privat: bool) -> dict[str, Any]:
    """KI-Angabe → Korrektur mit geprüfter Aussage, ob sie direkt übernehmbar ist."""
    gelesen = lies(roh, ziel_art=z["art"], standardfeld=feld)
    if gelesen is None:
        return offen(z, feld, "Die KI hat keinen fertigen Wortlaut geliefert.")
    feld, k = gelesen
    sp = spalte(z["art"], feld)
    grund = hindernis(k, str(eintrag.get(sp) or ""), sp=sp, quelle=quelle, privat=privat)
    return {**offen(z, feld, grund), **k, "direkt": not grund}


def akte(*listen: list[dict[str, Any]]) -> str:
    """Alle Texte des Gutachtens — Maßstab dafür, ob eine Angabe belegt ist.

    Nur Zeichenketten: Datenbank-IDs und Zeitstempel belegen nichts.
    """
    return "\n".join(html_zu_text(v) for liste in listen for e in liste for k, v in e.items()
                     if isinstance(v, str) and v and k != "projekt_name" and not k.endswith(("_at", "_json")))


def prompt(*, label: str, problem: str, vorschlag: str, angabe: str, inhalt: str, kontext: str,
           privat: bool) -> str:
    """„Korrektur formulieren“: Hinweis + Angabe des Sachverständigen → eine Korrektur."""
    return "\n".join([
        "Gutachtenart: " + ("Privatgutachten." if privat else
                            "Gerichtsgutachten. Rechtsfragen beantwortet das Gericht; keine rechtlichen Wertungen."),
        f"Formuliere eine Korrektur für das Feld „{label}“, die den genannten Mangel behebt. Sachlich, in ganzen "
        "Sätzen, ohne Markdown.",
        REGEL,
        "Die Angabe des Sachverständigen ist eine Tatsachenangabe und darf verwendet werden." if angabe else
        "Der Sachverständige hat keine zusätzliche Angabe gemacht.",
        "",
        "Antwortformat (nur JSON):",
        '{"korrektur": {"alt": "…", "neu": "…"}}',
        "",
        _daten("Mangel", "\n".join(x for x in (problem, vorschlag and f"Vorschlag: {vorschlag}") if x), max_len=4000),
        "",
        *([_daten("Angabe des Sachverständigen", angabe, max_len=4000), ""] if angabe else []),
        _daten(f"Feld {label}", inhalt or "(leer)", max_len=12000),
        "",
        _daten("Zusammenhang", kontext, max_len=25000),
    ])


__all__ = ["FELDER", "LABEL", "NUR_TEXT", "PLATZHALTER", "REGEL", "SYSTEM", "akte", "anwenden", "aus_ki", "bedenken",
           "bezeichnung", "hindernis", "lies", "offen", "optionen", "prompt", "spalte", "ungedeckte_angaben", "ziel"]
