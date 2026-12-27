"""#2314 — Nachvollziehbarkeit einer Beweisfrage prüfen (DIN EN 16775).

Ersetzt den Drittgutachter-Simulator (G6-2). Geprüft wird **nachträglich** der
gespeicherte Stand, entlang des ganzen Pfads:

    Frage → Befunde → Norm/Soll → Ist → Kausalität → Würdigung → Antwort

- **Befunde**: Was ist dokumentiert, was bräuchte ein Dritter noch, um die
  Feststellung zu wiederholen? Die KI ergänzt keine Schritte, sie benennt Lücken.
- **Beurteilung** (zuschaltbar): Trägt jede Stufe bis zur Kausalität?
- **Antwort** (zuschaltbar): Beantwortet sie die Frage, tragen die Beurteilungen?

Der Lauf ist in **Schritte** geteilt (:func:`schritte`), damit auch eine Frage mit
vielen Befunden vollständig geprüft wird. Jeder Schritt trägt einen ``stand`` —
den Fingerabdruck seines Prompts. Ändert der Sachverständige danach einen Befund,
weicht der Stand ab, und die Oberfläche weiß, welcher Schritt überholt ist.

Dem Urteil der KI wird nicht blind geglaubt: Fehlt eine Pflichtangabe oder ist ein
Feld leer, stuft der Server herab; ausgelassene Einträge werden genannt.
Gespeichert wird nichts. Reine Funktionen, Datenbankzugriff macht der Aufrufer.
"""
from __future__ import annotations

import hashlib
from typing import Any

from gutachten import beurteilung_ki as _bki
from gutachten import korrektur as _kor
from gutachten.beurteilung_ki import _beurteilung_block, _bezuege, _liste_str, _objekt, ist_privat
from gutachten.vorschlaege import _daten, _s, html_zu_text

ARTEN = ("befunde", "beurteilung", "antwort")
URTEILE = ("ja", "teilweise", "nein")
STUFEN = (("soll", "Norm und Soll"), ("ist", "Ist"), ("kausalitaet", "Kausalität"),
          ("wuerdigung", "Würdigung"))

#: Umfang eines Befund-Schritts: höchstens so viele Befunde bzw. Zeichen.
MAX_JE_SCHRITT = 5
MAX_ZEICHEN_SCHRITT = 18000
MAX_BEFUND = 9000
MAX_BEFUND_KURZ = 3000
#: Gesamtgrenze eines Datenblocks; was darüber liegt, wird dem Nutzer genannt.
MAX_BLOCK = 30000

#: Methoden, bei denen ohne Werkzeug samt Version niemand nachstellen kann.
TECHNISCH = ("statisch", "dynamisch", "db", "netzwerk", "live-forensik")

SYSTEM = (
    "Du bist ein unabhängiger zweiter IT-Sachverständiger und prüfst nachträglich, ob ein "
    "Gutachten nachvollziehbar ist. Du beurteilst nur, was im vorgelegten Text steht. Fehlendes "
    "benennst du als fehlend; du ergänzt keine Arbeitsschritte, Messwerte oder Tatsachen. "
    "Antworte ausschließlich mit gültigem JSON.")


# ─────────────────────────────────────────────────────────
# Formale Prüfung (ohne KI)
# ─────────────────────────────────────────────────────────

def angaben(b: dict[str, Any], assets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Dokumentierte Angaben eines Befunds, die man zum Nachstellen braucht."""
    ids = {int(i) for i in (b.get("asset_ids") or []) if str(i).isdigit()}
    eigene = [a for a in assets if int(a["id"]) in ids]
    ohne_hash = [a.get("bezeichnung") or "?" for a in eigene if not str(a.get("sha256") or "").strip()]
    technisch = b.get("methode") in TECHNISCH
    asset_wert = ", ".join(str(a.get("bezeichnung") or "?") for a in eigene)
    if ohne_hash:
        asset_wert += f" (ohne Hash: {', '.join(ohne_hash)})"

    def zeile(feld: str, label: str, wert: Any, pflicht: bool, ok: bool | None = None) -> dict[str, Any]:
        wert = str(wert or "").strip()
        return {"feld": feld, "label": label, "wert": wert[:200], "pflicht": pflicht,
                "ok": bool(wert) if ok is None else ok}

    text = html_zu_text(b.get("beschreibung_text") or "")
    out = [
        zeile("beschreibung_text", "Beschreibung", f"{len(text)} Zeichen" if text.strip() else "", True),
        zeile("methode", "Methode", b.get("methode"), True),
    ]
    if technisch or b.get("werkzeug_name"):
        out += [zeile("werkzeug_name", "Werkzeug", b.get("werkzeug_name"), technisch),
                zeile("werkzeug_version", "Version", b.get("werkzeug_version"), technisch)]
    return out + [
        zeile("erhebung_datum", "Datum der Erhebung", b.get("erhebung_datum"), False),
        zeile("asset_ids", "Asservat mit Hash", asset_wert, False, bool(eigene) and not ohne_hash),
    ]


def _pflicht_fehlt(b: dict[str, Any], assets: list[dict[str, Any]]) -> list[str]:
    return [a["label"] for a in angaben(b, assets) if a["pflicht"] and not a["ok"]]


# ─────────────────────────────────────────────────────────
# Schritte
# ─────────────────────────────────────────────────────────

def _befund_text(b: dict[str, Any], assets: list[dict[str, Any]], grenze: int) -> str:
    text = html_zu_text(b.get("beschreibung_text") or "").strip()
    if len(text) > grenze:
        text = text[:grenze] + " [gekürzt]"
    kopf = [f"{a['label']}: {a['wert'] or '(nicht angegeben)'}" for a in angaben(b, assets)
            if a["feld"] != "beschreibung_text"]
    if b.get("erhebung_ort"):
        kopf.append(f"Ort: {b['erhebung_ort']}")
    if b.get("non_liquet"):
        kopf.append(f"Als nicht feststellbar (non liquet) gekennzeichnet: {b.get('non_liquet_grund') or ''}")
    return "\n".join([f"[Befund {b.get('nr', '')}] {b.get('titel', '')}", *kopf,
                      f"Beschreibung: {text or '(leer)'}"])


def _pakete(befunde: list[dict[str, Any]], assets: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    out: list[list[dict[str, Any]]] = []
    laenge = 0
    for b in befunde:
        n = len(_befund_text(b, assets, MAX_BEFUND))
        if not out or len(out[-1]) >= MAX_JE_SCHRITT or laenge + n > MAX_ZEICHEN_SCHRITT:
            out.append([])
            laenge = 0
        out[-1].append(b)
        laenge += n
    return out


def schritte(g: dict[str, Any], *, mit_beurteilung: bool) -> list[dict[str, Any]]:
    """Teilschritte des Laufs; ``g`` = Grundlage (frage, befunde, beurteilungen, …)."""
    out = [{"art": "befunde", "ids": [int(b["id"]) for b in p],
            "titel": "Befunde " + ", ".join(str(b.get("nr") or "?") for b in p)}
           for p in _pakete(g["befunde"], g["assets"])]
    if mit_beurteilung:
        out += [{"art": "beurteilung", "ids": [int(u["id"])],
                 "titel": f"Beurteilung {u.get('nr') or '?'} bis zur Kausalität"} for u in g["beurteilungen"]]
        if antwort_text(g["frage"]):
            out.append({"art": "antwort", "ids": [int(g["frage"]["id"])], "titel": "Antwort auf die Beweisfrage"})
    for s in out:
        s["key"] = f"{s['art']}-{'-'.join(map(str, s['ids']))}"
        s["stand"] = hashlib.sha256(prompt(g, s).encode("utf-8")).hexdigest()[:16]
    return out


def antwort_text(frage: dict[str, Any]) -> str:
    return "\n".join(x for x in (
        f"Kurz: {frage['antwort_kurz']}" if str(frage.get("antwort_kurz") or "").strip() else "",
        html_zu_text(frage.get("antwort_text") or "").strip()) if x)


def _auswahl(g: dict[str, Any], schritt: dict[str, Any]) -> list[dict[str, Any]]:
    """Einträge des Schritts — nur solche, die zu dieser Beweisfrage gehören."""
    art = schritt.get("art")
    if art not in ARTEN:
        raise ValueError("Unbekannter Prüfschritt.")
    ids = {int(i) for i in (schritt.get("ids") or []) if str(i).isdigit()}
    quelle = {"befunde": g["befunde"], "beurteilung": g["beurteilungen"], "antwort": [g["frage"]]}[art]
    treffer = [e for e in quelle if int(e["id"]) in ids]
    if not treffer or len(treffer) != len(ids) or (art != "befunde" and len(treffer) != 1):
        raise ValueError("Die Einträge dieses Prüfschritts haben sich geändert. Bitte die Prüfung neu starten.")
    return treffer


def _befunde_zu(u: dict[str, Any], g: dict[str, Any]) -> list[dict[str, Any]]:
    ids = {int(i) for i in (u.get("befund_ids") or []) if str(i).isdigit()}
    return [b for b in g["befunde_alle"] if int(b["id"]) in ids]


def _befund_block(befunde: list[dict[str, Any]], g: dict[str, Any]) -> str:
    return "\n\n".join(_befund_text(b, g["assets"], MAX_BEFUND_KURZ) for b in befunde)


def _beurteilungen_block(g: dict[str, Any]) -> str:
    return "\n\n".join(_beurteilung_block(_bki.gespeicherte_als_entwurf(u), nr=str(u.get("nr") or ""))
                       for u in g["beurteilungen"])


def gekuerzt(g: dict[str, Any], schritt: dict[str, Any]) -> list[str]:
    """Was die KI nur gekürzt sieht — der Sachverständige soll es wissen."""
    out = []
    eintraege = _auswahl(g, schritt)
    if schritt["art"] == "antwort":
        return ["Beurteilungen zur Antwort"] if len(_beurteilungen_block(g)) > MAX_BLOCK else []
    befunde = eintraege if schritt["art"] == "befunde" else _befunde_zu(eintraege[0], g)
    grenze = MAX_BEFUND if schritt["art"] == "befunde" else MAX_BEFUND_KURZ
    out += [f"Befund {b.get('nr')}" for b in befunde
            if len(html_zu_text(b.get("beschreibung_text") or "").strip()) > grenze]
    if schritt["art"] == "beurteilung":
        u = eintraege[0]
        if len(_befund_block(befunde, g)) > MAX_BLOCK:
            out.append(f"Befunde zur Beurteilung {u.get('nr')}")
        out += [f"Beurteilung {u.get('nr')}, {label}" for feld, label in
                (("soll_text", "Soll"), ("ist_text", "Ist"), ("kausalitaet_text", "Kausalität"),
                 ("bewertung_text", "Würdigung")) if len(html_zu_text(u.get(feld) or "")) > _bki.MAX_FELD]
    return out


# ─────────────────────────────────────────────────────────
# Prompts
# ─────────────────────────────────────────────────────────

def _kopf(g: dict[str, Any]) -> str:
    return "Gutachtenart: " + ("Privatgutachten." if ist_privat(g["projekt"]) else
                               "Gerichtsgutachten. Rechtsfragen beantwortet das Gericht; "
                               "mache keine rechtlichen Wertungen.")


def _prompt_befunde(g: dict[str, Any], befunde: list[dict[str, Any]]) -> str:
    return "\n".join([
        _kopf(g),
        "Prüfe **jeden** der folgenden Befunde: Könnte ein anderer Sachverständiger die Feststellung "
        "allein anhand dieser Dokumentation wiederholen und zum gleichen Ergebnis kommen? Regeln:",
        "1. „dokumentiert“: die Arbeitsschritte, die im Text wirklich stehen, kurz. Ergänze keine.",
        "2. „fehlt“: was zum Nachstellen fehlt (z. B. geprüfte Datei oder Version, Aufruf und Parameter, "
        "Testdaten, Umgebung, Uhrzeit, Fundstelle im Dokument). Nenne, warum es gebraucht wird, und "
        "schlage vor, was nachzutragen ist. Erfinde keine Werte.",
        "3. „abweichung“: wodurch ein anderes Ergebnis entstehen könnte (z. B. anderer Softwarestand).",
        "4. „nachstellbar“: ja, teilweise oder nein. Beim Auswerten von Dokumenten genügt, dass die "
        "Quelle eindeutig und die Stelle auffindbar ist.",
        "5. Enthält ein Befund eine Wertung statt einer Tatsache, nenne das unter „fehlt“.",
        "6. Je Eintrag unter „fehlt“ eine „korrektur“ der Beschreibung. " + _kor.REGEL,
        "",
        "Antwortformat (nur JSON, ein Eintrag je Befund):",
        '{"befunde": [{"nr": "4.1", "nachstellbar": "teilweise", "dokumentiert": ["…"], '
        '"fehlt": [{"was": "…", "warum": "…", "vorschlag": "…", '
        '"korrektur": {"alt": "…", "neu": "…"}}], "abweichung": ["…"]}]}',
        "",
        _daten("Befunde", "\n\n".join(_befund_text(b, g["assets"], MAX_BEFUND) for b in befunde), max_len=60000),
    ])


def _prompt_beurteilung(g: dict[str, Any], u: dict[str, Any]) -> str:
    befunde = _befunde_zu(u, g)
    e = _bki.gespeicherte_als_entwurf(u)
    return "\n".join([
        _kopf(g),
        "Prüfe den Begründungsweg der folgenden Beurteilung Stufe für Stufe. Regeln:",
        "1. „soll“: Ist der Maßstab benannt, überprüfbar und passend zum Sachverhalt?",
        "2. „ist“: Folgt das Ist aus den Befunden? Nenne jede Aussage ohne Befund.",
        "3. „kausalitaet“: Gehe die Ursache-Wirkungs-Kette Glied für Glied durch. Ist jedes Glied durch "
        "einen Befund belegt? Wird ein zeitlicher Zusammenhang als Ursache ausgegeben (Korrelation)?",
        "4. „wuerdigung“: Folgt sie aus Soll, Ist und Kausalität, oder geht sie darüber hinaus?",
        "5. Je Stufe „traegt“: ja, teilweise oder nein, mit Begründung, den Nummern der Befunde, auf die "
        "sich die Stufe stützen kann, und einem konkreten Verbesserungsvorschlag. Erfinde keine Nummern "
        "und keine Tatsachen.",
        "6. „andere_ursachen“: technisch mögliche andere Ursachen, die nach den Befunden nicht "
        "ausgeschlossen sind, und womit man sie ausschließen könnte.",
        "7. Trägt eine Stufe nicht voll, gib eine „korrektur“ für das Feld dieser Stufe. " + _kor.REGEL,
        "",
        "Antwortformat (nur JSON):",
        '{"stufen": [{"stufe": "soll", "traegt": "ja", "begruendung": "…", "befunde": ["4.1"], '
        '"vorschlag": "…", "korrektur": {"alt": "…", "neu": "…"}}, {"stufe": "ist", …}, {"stufe": "kausalitaet", …}, {"stufe": "wuerdigung", …}], '
        '"andere_ursachen": [{"ursache": "…", "ausschliessen": "…"}]}',
        "",
        _daten("Beweisfrage", str(g["frage"].get("frage_text") or ""), max_len=4000),
        "",
        _daten("Beurteilung", _beurteilung_block(e, nr=e["nr"]), max_len=15000),
        "",
        _daten("Befunde", _befund_block(befunde, g) or "(keine Befunde verknüpft)", max_len=MAX_BLOCK),
    ])


def _prompt_antwort(g: dict[str, Any]) -> str:
    bb = _beurteilungen_block(g) or "(keine Beurteilungen)"
    bef = "\n".join(f"[Befund {b.get('nr', '')}] {b.get('titel', '')}" for b in g["befunde"]) or "(keine)"
    return "\n".join([
        _kopf(g),
        "Prüfe die Antwort auf die Beweisfrage. Regeln:",
        "1. „traegt“: Tragen die Beurteilungen die Antwort (ja, teilweise, nein)? Mit Begründung.",
        "2. „unbeantwortet“: Teile der Frage, auf die die Antwort nicht eingeht.",
        "3. „widersprueche“: Aussagen der Antwort, die einer Beurteilung oder einem Befund widersprechen, "
        "auch Widersprüche zwischen den Beurteilungen.",
        "4. „vorschlag“: was an der Antwort zu ändern ist. „bezug“: betroffene Nummern. Erfinde nichts.",
        "5. Ist etwas zu ändern, gib eine „korrektur“ der ausführlichen Antwort. " + _kor.REGEL,
        "",
        "Antwortformat (nur JSON):",
        '{"traegt": "teilweise", "begruendung": "…", "unbeantwortet": ["…"], "widersprueche": ["…"], '
        '"vorschlag": "…", "bezug": ["5.1"], "korrektur": {"alt": "…", "neu": "…"}}',
        "",
        _daten("Beweisfrage", str(g["frage"].get("frage_text") or ""), max_len=4000),
        "",
        _daten("Antwort", antwort_text(g["frage"]), max_len=10000),
        "",
        _daten("Beurteilungen", bb, max_len=MAX_BLOCK),
        "",
        _daten("Befunde", bef, max_len=8000),
    ])


def prompt(g: dict[str, Any], schritt: dict[str, Any]) -> str:
    e = _auswahl(g, schritt)
    if schritt["art"] == "befunde":
        return _prompt_befunde(g, e)
    return _prompt_beurteilung(g, e[0]) if schritt["art"] == "beurteilung" else _prompt_antwort(g)


# ─────────────────────────────────────────────────────────
# Antworten lesen
# ─────────────────────────────────────────────────────────

def _urteil(v: Any) -> str:
    """Unbekanntes Urteil → ``offen``, nie stillschweigend ``ja``."""
    v = str(v if not isinstance(v, bool) else ("ja" if v else "nein")).strip().lower()
    return v if v in URTEILE else "offen"


def _dicts(v: Any, n: int = 30) -> list[dict[str, Any]]:
    return [x for x in v if isinstance(x, dict)][:n] if isinstance(v, list) else []


def _korrektur(roh: Any, g: dict[str, Any], art: str, eintrag: dict[str, Any], feld: str) -> dict[str, Any]:
    """Korrektur für genau das geprüfte Feld; ein von der KI genanntes anderes Feld zählt nicht."""
    roh = {**roh, "feld": feld} if isinstance(roh, dict) else None
    return _kor.aus_ki(roh, _kor.ziel(art, eintrag["id"], eintrag.get("nr")), feld, eintrag,
                       quelle=g.get("quelle") or _kor.akte(g["befunde_alle"], g["beurteilungen"], [g["frage"]],
                                                           g["assets"]),
                       privat=ist_privat(g["projekt"]))


def _lies_befunde(o: dict[str, Any], g: dict[str, Any], befunde: list[dict[str, Any]]) -> dict[str, Any]:
    je_nr = {str(b.get("nr")): b for b in befunde}
    out, weg = {}, []
    for x in _dicts(o.get("befunde"), 60):
        ok, fremd = _bezuege(x.get("nr"), set(je_nr))
        weg += fremd
        if not ok or ok[0] in out:
            continue
        b = je_nr[ok[0]]
        urteil, grund = _urteil(x.get("nachstellbar")), ""
        fehlt = _pflicht_fehlt(b, g["assets"])
        if urteil == "ja" and fehlt:
            urteil, grund = "teilweise", "Herabgestuft: Pflichtangabe fehlt (" + ", ".join(fehlt) + ")."
        out[ok[0]] = {
            "id": int(b["id"]), "nr": ok[0], "titel": b.get("titel") or "", "urteil": urteil, "grund": grund,
            "dokumentiert": _liste_str(x.get("dokumentiert")),
            "fehlt": [{"was": _s(f.get("was"), 400), "warum": _s(f.get("warum"), 600),
                       "vorschlag": _s(f.get("vorschlag"), 800),
                       "korrektur": _korrektur(f.get("korrektur"), g, "befund", b, "beschreibung")}
                      for f in _dicts(x.get("fehlt")) if _s(f.get("was"), 400)],
            "abweichung": _liste_str(x.get("abweichung")),
        }
    if not out:
        raise ValueError("Die Antwort enthält keinen der geprüften Befunde.")
    return {"befunde": [out[n] for n in je_nr if n in out],
            "ausgelassen": [f"Befund {n}" for n in je_nr if n not in out], "unbekannt": weg}


def _lies_beurteilung(o: dict[str, Any], g: dict[str, Any], u: dict[str, Any]) -> dict[str, Any]:
    e = _bki.gespeicherte_als_entwurf(u)
    gueltig = {str(b.get("nr")) for b in _befunde_zu(u, g)}
    je_stufe, weg = {}, []
    for x in _dicts(o.get("stufen")):
        name = str(x.get("stufe") or "").strip().lower().replace("ä", "ae").replace("ü", "ue")
        je_stufe.setdefault(name, x)
    if not any(s in je_stufe for s, _ in STUFEN):
        raise ValueError("Die Antwort enthält keine der geprüften Stufen.")
    stufen, aus = [], []
    for s, label in STUFEN:
        x = je_stufe.get(s)
        leer = not e.get(s)
        if x is None and not leer:
            aus.append(f"Beurteilung {e['nr']}, {label}")
        x = x or {}
        ok, fremd = _bezuege(x.get("befunde"), gueltig)
        weg += fremd
        urteil, grund = _urteil(x.get("traegt")), ""
        if leer:
            urteil, grund = "nein", "Das Feld ist leer."
        elif s in ("ist", "kausalitaet") and urteil == "ja" and not ok:
            urteil, grund = "teilweise", "Herabgestuft: kein verknüpfter Befund als Beleg genannt."
        stufen.append({"stufe": s, "label": label, "urteil": urteil, "grund": grund, "befunde": ok,
                       "begruendung": _s(x.get("begruendung"), 2000), "vorschlag": _s(x.get("vorschlag"), 2000),
                       "korrektur": _korrektur(x.get("korrektur"), g, "beurteilung", u, s)
                       if urteil != "ja" or x.get("vorschlag") else None})
    return {"beurteilung": {
        "id": int(u["id"]), "nr": e["nr"], "titel": e["titel"], "stufen": stufen,
        "andere_ursachen": [{"ursache": _s(a.get("ursache"), 600), "ausschliessen": _s(a.get("ausschliessen"), 800)}
                            for a in _dicts(o.get("andere_ursachen")) if _s(a.get("ursache"), 600)]},
        "ausgelassen": aus, "unbekannt": weg}


def _lies_antwort(o: dict[str, Any], g: dict[str, Any]) -> dict[str, Any]:
    begr = _s(o.get("begruendung"), 2500)
    if _urteil(o.get("traegt")) == "offen" and not begr:
        raise ValueError("Die Antwort enthält kein Urteil zur Beweisfrage.")
    nummern = {str(x.get("nr")) for x in [*g["befunde"], *g["beurteilungen"]]}
    ok, weg = _bezuege(o.get("bezug"), nummern)
    urteil, grund = _urteil(o.get("traegt")), ""
    if not g["beurteilungen"] and urteil == "ja":
        urteil, grund = "teilweise", "Herabgestuft: Der Frage ist keine Beurteilung zugeordnet."
    return {"antwort": {"id": int(g["frage"]["id"]), "urteil": urteil, "grund": grund, "begruendung": begr,
                        "unbeantwortet": _liste_str(o.get("unbeantwortet")),
                        "widersprueche": _liste_str(o.get("widersprueche")),
                        "vorschlag": _s(o.get("vorschlag"), 2000), "bezug": ok,
                        "korrektur": _korrektur(o.get("korrektur"), g, "frage", g["frage"], "antwort")
                        if urteil != "ja" or o.get("vorschlag") else None},
            "ausgelassen": [], "unbekannt": weg}


def lies(g: dict[str, Any], schritt: dict[str, Any], text: str) -> dict[str, Any]:
    """KI-Antwort eines Schritts → Ergebnis (gleiche Form für Direktlauf und Copy/Paste)."""
    e = _auswahl(g, schritt)
    o = _objekt(text)
    if schritt["art"] == "befunde":
        r = _lies_befunde(o, g, e)
    elif schritt["art"] == "beurteilung":
        r = _lies_beurteilung(o, g, e[0])
    else:
        r = _lies_antwort(o, g)
    r["unbekannt"] = list(dict.fromkeys(r["unbekannt"]))
    r["gekuerzt"] = gekuerzt(g, schritt)
    r["stand"] = hashlib.sha256(prompt(g, schritt).encode("utf-8")).hexdigest()[:16]
    return r


__all__ = ["ARTEN", "STUFEN", "SYSTEM", "TECHNISCH", "angaben", "antwort_text", "gekuerzt", "lies", "prompt",
           "schritte"]
