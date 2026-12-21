"""#2311/#2312 — KI-Assistenten an der Beurteilung (Kap. V).

Drei Zwecke, ein Ablauf (Prompt → KI → Vorschlag → Sachverständiger übernimmt):

- ``kausalitaet`` — aus Soll, Ist und den verknüpften Befunden eine technische
  Ursache-Wirkungs-Kette **vorschlagen**. Was die Befunde nicht tragen, wird als
  offen benannt (Korrelation ≠ Kausalität, DIN EN 16775).
- ``rechtlich`` — rechtliche Einordnung, **abhängig von der Gutachtenart**:

  * Gerichtsgutachten: Rechtsfragen beantwortet das Gericht (§§ 404a, 407a ZPO,
    Jura-Sperre). Übernehmbar ist nur eine Würdigung *aus informations-
    technischer Sicht*; sie wird vorab durch den Sprach-Linter geprüft. Die
    rechtlichen **Anknüpfungspunkte** (welche technische Tatsache für welche
    Rechtsgrundlage erheblich sein kann) sieht nur der Sachverständige — sie
    sind nicht übernehmbar.
  * Privatgutachten: rechtliche Einordnung als übernehmbarer Vorschlag. Sie
    endet immer mit dem Hinweis, dass sie keine Rechtsdienstleistung ist
    (§ 5 RDG — Nebenleistung zur technischen Begutachtung).

  Fundstellen gelten nur als belegt, wenn sie in den bereitgestellten
  Rechtstext-Auszügen stehen (:func:`fundstelle_belegt`) — geprüft hier, nicht
  durch die KI.
- ``logik`` (#2312) — Gesamtlogik einer Beurteilung oder einer ganzen
  Beweisfrage prüfen: Lücken, Widersprüche, Sprünge, Rechtsbegriffe. Dazu
  gehört eine **deterministische Vorprüfung**, die ohne KI läuft.

Gespeichert wird hier nichts. Reine Funktionen; Datenbankzugriff macht der
Aufrufer.
"""
from __future__ import annotations

import re
from typing import Any

from gutachten import korrektur as _kor
from gutachten.linters import sprache as _sprache
from gutachten.vorschlaege import _daten, _s, html_zu_text, text_zu_html
from shared.ki_json_liste import json_kandidaten, lies_liste, liste_unter

ZWECKE = ("kausalitaet", "rechtlich", "logik")
UMFAENGE = ("beurteilung", "beweisfrage")

#: Obergrenzen für Text im Prompt (Zeichen)
MAX_FELD = 3000
MAX_BEFUND = 1500

HINWEIS_GERICHT = ("Die rechtliche Bewertung dieser Feststellungen bleibt dem Gericht "
                   "vorbehalten.")
HINWEIS_PRIVAT = ("Diese Einordnung ist eine technische Bewertung als Nebenleistung zur "
                  "Begutachtung und keine Rechtsdienstleistung im Sinne des RDG; eine "
                  "rechtliche Prüfung durch eine Rechtsanwältin oder einen Rechtsanwalt "
                  "wird empfohlen.")
FUNDSTELLE_OFFEN = "[Fundstelle durch den Sachverständigen zu prüfen]"

LOGIK_ARTEN = ("luecke", "widerspruch", "sprung", "rechtsbegriff", "formulierung")
LOGIK_GEWICHTE = ("wesentlich", "redaktionell")
MAX_REDAKTIONELL = 3     # #2316: an Prosa findet ein Modell immer etwas

SYSTEM = {
    "kausalitaet": (
        "Du unterstützt einen IT-Sachverständigen bei der technischen Beurteilung. Du leitest "
        "Ursache-Wirkungs-Zusammenhänge nur aus den vorgelegten Befunden ab, erfindest keine "
        "Tatsachen und triffst keine rechtliche Würdigung. Antworte ausschließlich mit gültigem JSON."),
    "rechtlich": (
        "Du unterstützt einen IT-Sachverständigen. Du ordnest technische Feststellungen ein, "
        "erfindest keine Tatsachen und keine Fundstellen und hältst die Grenzen der "
        "Sachverständigentätigkeit ein. Antworte ausschließlich mit gültigem JSON."),
    "logik": (
        "Du prüfst als kritischer Zweitleser die Schlüssigkeit eines IT-Gutachtens. Du "
        "benennst Lücken, Widersprüche und Begründungssprünge, nur bezogen auf den vorgelegten "
        "Text, und schlägst Korrekturen nur für einzelne Textstellen vor. Antworte ausschließlich mit gültigem JSON."),
}


def _lint(text: str, privat: bool) -> list[dict[str, Any]]:
    """Sprach-Linter; im Privatgutachten ohne Verweis auf ein Gericht (#2309)."""
    treffer = _sprache.lint(text, context="audit" if privat else "gerichts")
    if not privat:
        return treffer
    return [h | {"vorschlag": "rechtliche Wertung — der anwaltlichen Prüfung überlassen"}
            if h["kind"] == "jura-sperre" else h for h in treffer]


def ist_privat(projekt: dict[str, Any]) -> bool:
    return (projekt.get("gutachten_art") or "gericht") == "privat"


# ─────────────────────────────────────────────────────────
# Eingaben
# ─────────────────────────────────────────────────────────

def entwurf(body: dict[str, Any]) -> dict[str, Any]:
    """Beurteilung aus dem Formular (ungespeichert) → Klartext-Felder."""
    ids = []
    for x in body.get("befund_ids") or []:
        try:
            ids.append(int(x))
        except (TypeError, ValueError):
            continue
    return {
        "titel": _s(body.get("titel"), 300),
        "norm_referenz": _s(body.get("norm_referenz"), 300),
        "soll": html_zu_text(body.get("soll_text") or "")[:MAX_FELD],
        "ist": html_zu_text(body.get("ist_text") or "")[:MAX_FELD],
        "kausalitaet": html_zu_text(body.get("kausalitaet_text") or "")[:MAX_FELD],
        "wuerdigung": html_zu_text(body.get("bewertung_text") or "")[:MAX_FELD],
        "befund_ids": ids,
    }


def _befund_block(befunde: list[dict[str, Any]]) -> str:
    return "\n\n".join(
        f"[Befund {b.get('nr', '')}] {b.get('titel', '')}\n"
        f"{html_zu_text(b.get('beschreibung_text', ''))[:MAX_BEFUND]}" for b in befunde
    ) or "(keine Befunde verknüpft)"


def _beurteilung_block(e: dict[str, Any], *, nr: str = "") -> str:
    kopf = f"[Beurteilung {nr}] " if nr else ""
    return "\n".join([
        f"{kopf}Titel: {e.get('titel') or '(ohne Titel)'}",
        f"Norm / Stand der Technik: {e.get('norm_referenz') or '(keine)'}",
        f"Soll: {e.get('soll') or '(leer)'}",
        f"Ist: {e.get('ist') or '(leer)'}",
        f"Kausalität: {e.get('kausalitaet') or '(leer)'}",
        f"Würdigung: {e.get('wuerdigung') or '(leer)'}",
    ])


def gespeicherte_als_entwurf(u: dict[str, Any]) -> dict[str, Any]:
    """Gespeicherte Beurteilung (DB-Zeile) → gleiche Form wie :func:`entwurf`."""
    return entwurf(u) | {"nr": str(u.get("nr") or ""), "id": u.get("id")}


def zu_frage(eintraege: list[dict[str, Any]], frage_id: int) -> list[dict[str, Any]]:
    """Befunde/Beurteilungen, die der Beweisfrage zugeordnet sind (Haupt- oder weitere Frage)."""
    out = []
    for e in eintraege:
        weitere = e.get("weitere_beweisfrage_ids") or []
        if isinstance(weitere, str):
            import json
            try:
                weitere = json.loads(weitere)
            except ValueError:
                weitere = []
        if e.get("beweisfrage_id") == frage_id or frage_id in [int(w) for w in weitere if str(w).isdigit()]:
            out.append(e)
    return out


def rechtstext_suchtext(e: dict[str, Any]) -> str:
    return " ".join([e.get("titel", ""), e.get("norm_referenz", ""), e.get("soll", ""), e.get("ist", "")])


# ─────────────────────────────────────────────────────────
# Prompts
# ─────────────────────────────────────────────────────────

def prompt_kausalitaet(e: dict[str, Any], befunde: list[dict[str, Any]]) -> str:
    if not (e.get("soll") or e.get("ist")):
        raise ValueError("Für die Kausalität bitte zuerst Soll und Ist ausfüllen.")
    return "\n".join([
        "Leite aus Soll und Ist der folgenden Beurteilung einen Vorschlag für die "
        "**technische Kausalität** ab. Regeln:",
        "1. Beschreibe die Ursache-Wirkungs-Kette Schritt für Schritt: Welche festgestellte "
        "Abweichung (Ist gegenüber Soll) führt über welchen technischen Mechanismus zu welcher Wirkung?",
        "2. Stütze jeden Schritt auf die Befunde und nenne deren Nummern in „befunde“. "
        "Erfinde keine Tatsachen und keine Befundnummern.",
        "3. Korrelation ist keine Kausalität. Wo die Befunde einen Schritt nicht tragen, "
        "schreibe das in den Text und führe es unter „offen“ auf (z. B. fehlende Messung, "
        "alternative Ursache nicht ausgeschlossen). Bei stochastischen Systemen keine 100-%-Aussagen.",
        "4. Formuliere „Aus informationstechnischer Sicht …“. Keine rechtliche Würdigung, "
        "keine Begriffe wie Mangel, Verschulden, Haftung, Fahrlässigkeit, Vertragswidrigkeit.",
        "5. Deutsch, sachlich, ohne Ich-Form, 3–8 Sätze.",
        "",
        "Antwortformat (nur JSON):",
        '{"kausalitaet": "…", "befunde": ["4.1"], "offen": ["…"]}',
        "",
        _daten("Beurteilung", _beurteilung_block(e), max_len=12000),
        "",
        _daten("Befunde", _befund_block(befunde), max_len=30000),
    ])


def prompt_rechtlich(e: dict[str, Any], befunde: list[dict[str, Any]], projekt: dict[str, Any],
                     rechtstexte: list[dict[str, Any]]) -> str:
    if not (e.get("soll") or e.get("ist")):
        raise ValueError("Für die Einordnung bitte zuerst Soll und Ist ausfüllen.")
    rt = "\n\n".join(f"[Rechtstext: {t.get('titel', '')}]\n{t.get('auszug', '')}" for t in rechtstexte) \
        or "(keine hinterlegten Rechtstext-Auszüge passend gefunden)"
    gemeinsam = [
        "Fundstellen (Artikel, Paragraf, Absatz) nur, wenn sie in den bereitgestellten "
        f"Rechtstext-Auszügen stehen. Sonst schreibe als Fundstelle „{FUNDSTELLE_OFFEN}“.",
        "Stütze dich nur auf die vorgelegten Befunde und nenne ihre Nummern; erfinde keine Tatsachen.",
        "Deutsch, sachlich, ohne Ich-Form.",
    ]
    if ist_privat(projekt):
        regeln = [
            "Es handelt sich um ein **Privatgutachten**. Erstelle einen Vorschlag für eine "
            "rechtliche Einordnung der technischen Feststellungen. Regeln:",
            "1. „wuerdigung“: Ordne die Feststellungen den einschlägigen Anforderungen zu (z. B. "
            "DSGVO, NIS2/BSIG, DORA, CRA, vertraglich vereinbarte Normen) und beurteile, ob diese "
            "Anforderungen aus technischer Sicht erfüllt sind. Keine Aussagen zu Verschulden, "
            "Schadensersatz, Haftungshöhe oder Prozessaussichten — das ist Rechtsberatung.",
            "2. „anknuepfungspunkte“: je Rechtsgrundlage die Anforderung, die betroffene technische "
            "Tatsache, die Befundnummern und die Fundstelle.",
            "3. „offen“: was für eine belastbare Einordnung fehlt.",
            *[f"{i}. {r}" for i, r in enumerate(gemeinsam, 4)],
        ]
    else:
        regeln = [
            "Es handelt sich um ein **Gerichtsgutachten**. Rechtsfragen beantwortet das Gericht "
            "(§§ 404a, 407a ZPO). Regeln:",
            "1. „wuerdigung“: eine Würdigung **aus informationstechnischer Sicht** (Abweichung vom "
            "Stand der Technik, Tragweite, Erkennbarkeit) — **ohne** rechtliche Begriffe oder "
            "Wertungen (nicht: Mangel im Rechtssinne, Verschulden, Fahrlässigkeit, Haftung, "
            "Vertragsbruch, rechtswidrig, unzulässig).",
            "2. „anknuepfungspunkte“: nur als Hinweis für den Sachverständigen, nicht für das "
            "Gutachten: welche technische Tatsache für welche Rechtsgrundlage erheblich sein "
            "kann, mit Befundnummern und Fundstelle. Keine Subsumtion, keine Ergebnisse.",
            "3. „offen“: was für die Würdigung fehlt.",
            *[f"{i}. {r}" for i, r in enumerate(gemeinsam, 4)],
        ]
    return "\n".join([
        *regeln,
        "",
        "Antwortformat (nur JSON):",
        '{"wuerdigung": "…", "anknuepfungspunkte": [{"rechtsgrundlage": "…", "fundstelle": "…", '
        '"anforderung": "…", "tatsache": "…", "befunde": ["4.1"]}], "offen": ["…"]}',
        "",
        _daten("Beurteilung", _beurteilung_block(e), max_len=12000),
        "",
        _daten("Befunde", _befund_block(befunde), max_len=25000),
        "",
        _daten("Rechtstexte", rt, max_len=12000),
    ])


def _logik_regeln(umfang: str) -> list[str]:
    kette = ("Norm → Soll → Ist → Kausalität → Würdigung, gestützt auf die Befunde"
             if umfang == "beurteilung" else
             "Beweisfrage → Befunde → Beurteilungen → Antwort (kurz und ausführlich)")
    return [
        f"Prüfe die Gesamtlogik ({kette}). Melde je Problem einen Hinweis mit „art“:",
        "- „luecke“: etwas fehlt (z. B. Befund ohne Beurteilung, Ist ohne Befundbezug, Antwort "
        "ohne tragende Beurteilung, Teil der Frage unbeantwortet)",
        "- „widerspruch“: Aussagen passen nicht zusammen (Ist ↔ Befund, Antwort ↔ Beurteilung)",
        "- „sprung“: Schluss, den die Befunde nicht tragen (Kausalität, Verallgemeinerung)",
        "- „rechtsbegriff“: rechtliche Wertung im Gutachtentext (Gerichtsgutachten: Jura-Sperre)",
        "- „formulierung“: unklare oder angreifbare Formulierung",
        "„stelle“ nennt das Feld bzw. die Nummer (z. B. „Beurteilung 5.2, Kausalität“), "
        "„bezug“ die betroffenen Befund-/Beurteilungsnummern, „vorschlag“ eine konkrete "
        "Verbesserung. Erfinde keine Nummern.",
        "„gewicht“ (#2316): „wesentlich“ nur, wenn der Schluss ohne die Korrektur nicht trägt — "
        "ein Gericht oder ein Gegengutachter würde ihn mit Erfolg angreifen. Alles andere ist "
        "„redaktionell“; davon höchstens drei, nur die wichtigsten. Melde nichts, was nur anders, "
        "aber nicht besser wäre: Eine sachliche, verständliche Formulierung ist kein Mangel.",
        "„schluessig“: true, wenn kein wesentlicher Hinweis bleibt. Ist die Logik schlüssig, gib "
        "keine oder nur redaktionelle Hinweise.",
        "Unter „Bereits entschieden“ stehen Punkte, die der Sachverständige übernommen oder bewusst "
        "so belassen hat. Melde sie nicht erneut, auch nicht anders formuliert. Einen übernommenen "
        "Punkt meldest du nur wieder, wenn er weiterhin wesentlich ist.",
        _kor.REGEL,
        ("Zu „korrektur“ gehört „feld“: soll, ist, kausalitaet oder wuerdigung." if umfang == "beurteilung" else
         "Zu „korrektur“ gehören „ziel“ (Nummer des Befunds oder der Beurteilung, oder „Antwort“) und „feld“ "
         "(Befund: beschreibung; Beurteilung: soll, ist, kausalitaet, wuerdigung; Antwort: antwort). Den Wortlaut "
         "der Beweisfrage änderst du nie."),
        "„gesamt“: 1–3 Sätze Gesamteindruck.",
        "",
        "Antwortformat (nur JSON):",
        '{"gesamt": "…", "schluessig": false, "hinweise": [{"art": "luecke", "gewicht": "wesentlich", "stelle": "…", "beschreibung": "…", '
        '"vorschlag": "…", "bezug": ["4.1"], "korrektur": {'
        + ("" if umfang == "beurteilung" else '"ziel": "5.2", ') + '"feld": "kausalitaet", "alt": "…", "neu": "…"}}]}',
    ]


def prompt_logik_beurteilung(e: dict[str, Any], befunde: list[dict[str, Any]],
                             projekt: dict[str, Any]) -> str:
    art = "Privatgutachten" if ist_privat(projekt) else "Gerichtsgutachten"
    return "\n".join([
        f"Gutachtenart: {art}.",
        *_logik_regeln("beurteilung"),
        "",
        _daten("Beurteilung", _beurteilung_block(e, nr=e.get("nr", "")), max_len=15000),
        "",
        _daten("Befunde", _befund_block(befunde), max_len=25000),
    ])


def prompt_logik_frage(frage: dict[str, Any], befunde: list[dict[str, Any]],
                       beurteilungen: list[dict[str, Any]], projekt: dict[str, Any]) -> str:
    art = "Privatgutachten" if ist_privat(projekt) else "Gerichtsgutachten"
    fb = "\n".join([
        f"Beweisfrage {frage.get('nr', '')}: {frage.get('frage_text', '')}",
        f"Antwort (kurz): {frage.get('antwort_kurz') or '(leer)'}",
        f"Antwort: {html_zu_text(frage.get('antwort_text') or '')[:MAX_FELD] or '(leer)'}",
    ])
    bb = "\n\n".join(_beurteilung_block(gespeicherte_als_entwurf(u), nr=str(u.get("nr") or ""))
                     + f"\nBefunde: {', '.join(_nrn(u.get('befund_ids'), befunde)) or '(keine)'}"
                     for u in beurteilungen) or "(keine Beurteilungen)"
    return "\n".join([
        f"Gutachtenart: {art}.",
        *_logik_regeln("beweisfrage"),
        "",
        _daten("Beweisfrage", fb, max_len=8000),
        "",
        _daten("Befunde", _befund_block(befunde), max_len=25000),
        "",
        _daten("Beurteilungen", bb, max_len=25000),
    ])


def mit_entscheidungen(prompt: str, block: str) -> str:
    """#2316: Entscheidungen des Sachverständigen anhängen. Ohne Entscheidung byte-identisch."""
    if not block.strip():
        return prompt
    return "\n".join([prompt, "", _daten("Bereits entschieden", block, max_len=8000)])


def _nrn(ids: Any, befunde: list[dict[str, Any]]) -> list[str]:
    nr = {int(b["id"]): str(b.get("nr") or "") for b in befunde if b.get("id") is not None}
    return [nr[int(i)] for i in (ids or []) if str(i).isdigit() and int(i) in nr]


# ─────────────────────────────────────────────────────────
# Antworten lesen
# ─────────────────────────────────────────────────────────

def _objekt(text: str) -> dict[str, Any]:
    import json
    for kand in json_kandidaten(text):
        try:
            o = json.loads(kand)
        except ValueError:
            continue
        if isinstance(o, dict):
            return o
    if "{" not in (text or ""):
        raise ValueError("Die Antwort enthält kein JSON.")
    raise ValueError("Die Antwort ist kein lesbares JSON-Objekt.")


def _liste_str(v: Any, n: int = 20) -> list[str]:
    if isinstance(v, str):
        v = [v]
    return [_s(x, 600) for x in (v or []) if isinstance(x, (str, int, float)) and str(x).strip()][:n]


def _bezuege(refs: Any, gueltig: set[str]) -> tuple[list[str], list[str]]:
    refs = refs if isinstance(refs, list) else ([refs] if refs else [])
    ok, weg = [], []
    for x in refs:
        k = str(x).strip()
        for p in ("Befund", "Beurteilung"):
            k = k.removeprefix(p).strip()
        if not k:
            continue
        (ok if k in gueltig else weg).append(k)
    return list(dict.fromkeys(ok)), list(dict.fromkeys(weg))


def parse_kausalitaet(text: str, befunde: list[dict[str, Any]]) -> dict[str, Any]:
    o = _objekt(text)
    roh = _s(o.get("kausalitaet") or o.get("text"), 6000)
    if not roh:
        raise ValueError("Die KI hat keine Kausalität vorgeschlagen.")
    ok, weg = _bezuege(o.get("befunde"), {str(b.get("nr")) for b in befunde})
    return {"html": text_zu_html(roh), "befunde": ok, "unbekannte_befunde": weg,
            "offen": _liste_str(o.get("offen")),
            "lint": _sprache.lint_beurteilung(roh)}


_FUND = re.compile(r"(Art\.?|Artikel|§+|Abs\.?|Absatz|Nr\.?|Anhang|Erwägungsgrund)\s*([\dIVX]+[a-z]?)\b", re.I)


def _fund_muster(art: str, wert: str) -> str:
    """Regex für einen Bestandteil; Zahlen enden an einer Grenze (Art. 3 ≠ Art. 32)."""
    w = re.escape(wert.lower()) + r"(?![0-9a-z])"
    a = art.lower().rstrip(".")
    if a in ("abs", "absatz"):
        return rf"(?:abs\.?|absatz)\s*{w}|\(\s*{w}\s*\)"   # im Gesetzestext steht „(1)“
    if a in ("art", "artikel"):
        return rf"(?:art\.?|artikel)\s*{w}"
    if a.startswith("§"):
        return rf"§+\s*{w}"
    return rf"{re.escape(a)}\.?\s*{w}"


def fundstelle_belegt(fundstelle: str, rechtstexte: list[dict[str, Any]]) -> bool:
    """Steht die Fundstelle (z. B. „Art. 32 Abs. 1“) in den bereitgestellten Auszügen?

    Jeder Bestandteil (Art. 32, Abs. 1 …) muss in **demselben** Auszug stehen;
    „Abs. 1“ gilt auch als „(1)“, so wie Gesetzestexte Absätze nummerieren.
    Eine Fundstelle ohne solchen Bestandteil gilt nicht als belegt.
    """
    teile = [(m.group(1), m.group(2)) for m in _FUND.finditer(fundstelle or "")]
    if not teile:
        return False
    for t in rechtstexte:
        text = (t.get("auszug") or "").lower()
        if all(re.search(_fund_muster(a, w), text) for a, w in teile):
            return True
    return False


def parse_rechtlich(text: str, befunde: list[dict[str, Any]], projekt: dict[str, Any],
                    rechtstexte: list[dict[str, Any]]) -> dict[str, Any]:
    o = _objekt(text)
    roh = _s(o.get("wuerdigung") or o.get("würdigung") or o.get("einordnung"), 8000)
    if not roh:
        raise ValueError("Die KI hat keine Würdigung vorgeschlagen.")
    privat = ist_privat(projekt)
    hinweis = HINWEIS_PRIVAT if privat else HINWEIS_GERICHT
    if hinweis.split(";")[0][:40].lower() not in roh.lower():
        roh = roh.rstrip() + "\n\n" + hinweis
    gueltig = {str(b.get("nr")) for b in befunde}
    punkte, weg_alle = [], []
    roh_liste = []
    try:
        roh_liste = lies_liste(text, liste_unter(("anknuepfungspunkte", "anknüpfungspunkte",
                                                  "rechtsgrundlagen"), einzel=("rechtsgrundlage",)))
    except ValueError:
        roh_liste = []
    for p in roh_liste[:15]:
        fund = _s(p.get("fundstelle"), 200) or FUNDSTELLE_OFFEN
        ok, weg = _bezuege(p.get("befunde"), gueltig)
        weg_alle += weg
        punkte.append({
            "rechtsgrundlage": _s(p.get("rechtsgrundlage"), 200),
            "fundstelle": fund,
            "fundstelle_belegt": fund != FUNDSTELLE_OFFEN and fundstelle_belegt(fund, rechtstexte),
            "anforderung": _s(p.get("anforderung"), 800),
            "tatsache": _s(p.get("tatsache"), 800),
            "befunde": ok,
        })
    return {
        "html": text_zu_html(roh),
        "art": "privat" if privat else "gericht",
        # Gericht: Anknüpfungspunkte sind Arbeitshinweise, nicht Gutachtentext.
        "anknuepfungspunkte_uebernehmbar": privat,
        "anknuepfungspunkte": punkte,
        "unbekannte_befunde": list(dict.fromkeys(weg_alle)),
        "offen": _liste_str(o.get("offen")),
        "lint": _lint(roh, privat),
        "hinweis": hinweis,
    }


def _korrektur_zu(h: dict[str, Any], stelle: str, k: dict[str, Any]) -> dict[str, Any] | None:
    """Korrektur eines KI-Hinweises. Ohne erkennbares Ziel wählt der Sachverständige das Feld."""
    eintraege: list[tuple[dict[str, Any], dict[str, Any]]] = k["eintraege"]
    roh = h.get("korrektur") if isinstance(h.get("korrektur"), dict) else {}
    gefunden = eintraege[0] if len(eintraege) == 1 else None
    for angabe in (_s(roh.get("ziel"), 100), stelle):
        if gefunden or not angabe:
            continue
        treffer = [e for e in eintraege if e[0]["art"] != "frage" and e[0]["nr"]
                   and re.search(rf"(?<![\w.]){re.escape(e[0]['nr'])}(?!\w|\.\d)", angabe)]
        if not treffer and "antwort" in angabe.lower():
            treffer = [e for e in eintraege if e[0]["art"] == "frage"]
        gefunden = treffer[0] if len(treffer) == 1 else None
    if not gefunden:
        return _kor.offen(None, "", "Es ist nicht erkennbar, welches Feld zu ändern ist.",
                          optionen=_kor.optionen([z for z, _ in eintraege]))
    z, eintrag = gefunden
    felder = _kor.FELDER[z["art"]]
    feld = next((f for f in felder if _kor.LABEL[f].lower() in stelle.lower()), next(iter(felder)))
    return _kor.aus_ki(roh, z, feld, eintrag, quelle=k["quelle"], privat=k["privat"])


def parse_logik(text: str, gueltige_nummern: set[str], korrektur: dict[str, Any] | None = None) -> dict[str, Any]:
    """``korrektur`` = {eintraege: [(ziel, Zeile)], quelle, privat} — was geändert werden darf."""
    o = _objekt(text)
    roh = o.get("hinweise") if isinstance(o.get("hinweise"), list) else []
    hinweise, verworfen, redaktionell = [], [], 0
    for h in roh[:40]:
        if not isinstance(h, dict):
            continue
        beschr = _s(h.get("beschreibung"), 1500)
        if not beschr:
            continue
        art = str(h.get("art") or "").strip().lower()
        art = art if art in LOGIK_ARTEN else "formulierung"
        gewicht = str(h.get("gewicht") or "").strip().lower()
        if gewicht not in LOGIK_GEWICHTE:      # ohne Angabe: Formulierungen sind redaktionell
            gewicht = "redaktionell" if art == "formulierung" else "wesentlich"
        if gewicht == "redaktionell":
            redaktionell += 1
            if redaktionell > MAX_REDAKTIONELL:
                continue
        ok, weg = _bezuege(h.get("bezug"), gueltige_nummern)
        verworfen += weg
        hinweise.append({"art": art, "gewicht": gewicht,
                         "stelle": _s(h.get("stelle"), 200), "beschreibung": beschr,
                         "vorschlag": _s(h.get("vorschlag"), 1500), "bezug": ok,
                         "korrektur": _korrektur_zu(h, _s(h.get("stelle"), 200), korrektur) if korrektur else None,
                         "quelle": "ki"})
    # Wesentliche zuerst. „schluessig“ rechnet der Server aus dem Gewicht, nicht das Modell.
    hinweise.sort(key=lambda h: h["gewicht"] != "wesentlich")
    return {"gesamt": _s(o.get("gesamt"), 1500), "hinweise": hinweise,
            "schluessig": not any(h["gewicht"] == "wesentlich" for h in hinweise),
            "unbekannte_bezuege": list(dict.fromkeys(verworfen))}


# ─────────────────────────────────────────────────────────
# Deterministische Vorprüfung (#2312) — läuft immer, ohne KI
# ─────────────────────────────────────────────────────────

def _h(art: str, stelle: str, beschreibung: str, vorschlag: str = "", bezug: list[str] | None = None,
       *, ziel: dict[str, Any] | None = None, korrektur: dict[str, Any] | None = None) -> dict[str, Any]:
    """``korrektur`` = Textkorrektur möglich; nur ``ziel`` = Auswahl im Formular zu ändern."""
    return {"art": art, "stelle": stelle, "beschreibung": beschreibung, "vorschlag": vorschlag,
            "bezug": bezug or [], "ziel": ziel, "korrektur": korrektur, "quelle": "regel"}


def vorpruefung_beurteilung(e: dict[str, Any], befunde_alle: list[dict[str, Any]],
                            projekt: dict[str, Any], *, nr: str = "") -> list[dict[str, Any]]:
    """Formale Prüfung einer Beurteilung (Klartext-Felder wie aus :func:`entwurf`)."""
    stelle = f"Beurteilung {nr}".strip() if nr else "Beurteilung"
    z = _kor.ziel("beurteilung", e.get("id"), nr)
    out: list[dict[str, Any]] = []
    vorhanden = {int(b["id"]) for b in befunde_alle if b.get("id") is not None}
    if not e.get("norm_referenz"):
        out.append(_h("luecke", f"{stelle}, Norm", "Keine Norm bzw. kein Stand der Technik angegeben.",
                      "Norm mit Sub-Merkmal eintragen — ohne Maßstab ist der Soll-Ist-Vergleich nicht überprüfbar.",
                      ziel=z))
    for feld, label in (("soll", "Soll"), ("ist", "Ist"), ("kausalitaet", "Kausalität")):
        if not e.get(feld):
            out.append(_h("luecke", f"{stelle}, {label}", f"{label} ist leer.", ziel=z, korrektur=_kor.offen(z, feld)))
    ids = e.get("befund_ids") or []
    if not ids:
        out.append(_h("luecke", f"{stelle}, Befunde", "Die Beurteilung stützt sich auf keinen Befund.",
                      "Befunde aus Kap. IV verknüpfen, auf denen das Ist beruht.", ziel=z))
    fehlend = [str(i) for i in ids if int(i) not in vorhanden]
    if fehlend:
        out.append(_h("widerspruch", f"{stelle}, Befunde",
                      f"Verweis auf {len(fehlend)} Befund(e), die es nicht mehr gibt.",
                      "Bezüge prüfen und neu auswählen.", ziel=z))
    for feld, label in (("ist", "Ist"), ("kausalitaet", "Kausalität"), ("wuerdigung", "Würdigung")):
        treffer = [h for h in _lint(e.get(feld) or "", ist_privat(projekt)) if h["kind"] == "jura-sperre"]
        for t in treffer[:5]:
            out.append(_h("rechtsbegriff", f"{stelle}, {label}", f"Rechtsbegriff „{t['term']}“.",
                          f"Vorschlag: {t['vorschlag']}", ziel=z, korrektur=_kor.offen(z, feld)))
    return out


def vorpruefung_frage(frage: dict[str, Any], befunde: list[dict[str, Any]],
                      beurteilungen: list[dict[str, Any]], befunde_alle: list[dict[str, Any]],
                      projekt: dict[str, Any]) -> list[dict[str, Any]]:
    """Formale Prüfung einer Beweisfrage samt ihrer Befunde und Beurteilungen."""
    stelle = f"Beweisfrage {frage.get('nr', '')}".strip()
    zf = _kor.ziel("frage", frage.get("id"), frage.get("nr"))
    zu = [_kor.ziel("beurteilung", u.get("id"), u.get("nr")) for u in beurteilungen]
    out: list[dict[str, Any]] = []
    if not str(frage.get("antwort_kurz") or "").strip() and not html_zu_text(frage.get("antwort_text") or ""):
        out.append(_h("luecke", f"{stelle}, Antwort", "Die Beweisfrage ist noch nicht beantwortet.",
                      ziel=zf, korrektur=_kor.offen(zf, "antwort") if beurteilungen else None))
    if not befunde:
        out.append(_h("luecke", stelle, "Der Beweisfrage ist kein Befund zugeordnet.",
                      "Befunde erheben oder der Frage zuordnen."))
    if not beurteilungen:
        out.append(_h("luecke", stelle, "Der Beweisfrage ist keine Beurteilung zugeordnet.",
                      "Antwort auf eine Beurteilung (Kap. V) stützen."))
    genutzt = {int(i) for u in beurteilungen for i in (u.get("befund_ids") or []) if str(i).isdigit()}
    for b in befunde:
        if int(b["id"]) not in genutzt:
            # Übernahme verknüpft den Befund zugleich mit der Beurteilung.
            k = None
            if len(zu) == 1:
                k = _kor.offen(zu[0], "ist", befund_id=int(b["id"]))
            elif zu:
                k = _kor.offen(None, "", befund_id=int(b["id"]),
                               optionen=[o for o in _kor.optionen(zu) if o["feld"] == "ist"])
            out.append(_h("luecke", f"Befund {b.get('nr', '')}",
                          "Befund wird in keiner Beurteilung dieser Frage verwendet.",
                          "In eine Beurteilung einbeziehen oder begründen, warum er unerheblich ist.",
                          [str(b.get("nr") or "")], ziel=_kor.ziel("befund", b["id"], b.get("nr")), korrektur=k))
    for u in beurteilungen:
        out += vorpruefung_beurteilung(gespeicherte_als_entwurf(u), befunde_alle, projekt,
                                       nr=str(u.get("nr") or ""))
    return out


__all__ = ["ZWECKE", "UMFAENGE", "SYSTEM", "HINWEIS_GERICHT", "HINWEIS_PRIVAT", "FUNDSTELLE_OFFEN",
           "LOGIK_ARTEN", "LOGIK_GEWICHTE", "ist_privat", "entwurf", "gespeicherte_als_entwurf", "zu_frage",
           "rechtstext_suchtext", "prompt_kausalitaet", "prompt_rechtlich", "prompt_logik_beurteilung",
           "prompt_logik_frage", "mit_entscheidungen", "parse_kausalitaet", "parse_rechtlich", "parse_logik",
           "fundstelle_belegt", "vorpruefung_beurteilung", "vorpruefung_frage"]
