"""KI-Hypothesenvorschläge aus den Spuren (#2289) — mit fehlenden Beweisen (#2290).

Die Spuren eines Gutachtens (Ereignisse, Feststellungen, Artefakte, Lücken)
sind Tatsachen aus Untersuchungsberichten. Ein Sachverständiger fragt danach:
**Welche Abläufe erklären diese Spuren — und welcher nicht?** Die KI schlägt
konkurrierende Hypothesen vor (Analysis of Competing Hypotheses, Heuer): je
Hypothese einen möglichen **Pfad** (Abfolge von Schritten, jeder an Spuren
gebunden), die Spuren dafür und dagegen und die **Beweise, die fehlen**, um sie
zu stützen oder zu widerlegen.

Drei Grenzen tragen die Funktion:

- **Nur Entwurf.** Gespeichert wird erst, was der Sachverständige überarbeitet
  und einzeln übernimmt — als Hypothese mit Status „offen“ und Herkunftsvermerk.
- **Nur vorhandene Spuren.** Die KI darf Spuren nur über ihre Nummer zitieren;
  unbekannte Nummern werden verworfen und gemeldet. Eine erfundene Spur in
  einem Gutachten sähe aus wie eine Tatsache.
- **Immer eine Alternative.** Ein Vorschlag mit nur einer Erklärung bestätigt,
  was man ohnehin vermutet (Bestätigungsfehler) — der Prompt verlangt
  mindestens eine konkurrierende, auch eine unverfängliche Erklärung, und der
  Leser meldet, wenn sie fehlt. Rechtsfragen (Schuld, Vorsatz, Haftung) sind
  dem Gericht vorbehalten und werden nicht beantwortet.
"""
from __future__ import annotations

import re
from typing import Any

from shared.ki_json_liste import lies_liste

MAX_SPUREN = 250          # mehr passt nicht sinnvoll in einen Prompt
MAX_ZEICHEN = 60000       # Spurenblock im Prompt
MAX_VORSCHLAEGE = 8
TYPEN = ("hauptannahme", "alternative", "unverfaenglich")
TYP_LABEL = {"hauptannahme": "Hauptannahme", "alternative": "Alternative",
             "unverfaenglich": "Unverfängliche Erklärung"}
PRIORITAETEN = ("hoch", "mittel", "niedrig")
WIRKUNGEN = ("stuetzen", "widerlegen", "beides")

SYSTEM = (
    "Du bist Assistent eines öffentlich bestellten IT-Sachverständigen. Du entwickelst aus "
    "forensischen Spuren konkurrierende Hypothesen über den Ablauf (Analysis of Competing "
    "Hypotheses). Du stützt dich ausschließlich auf die gegebenen Spuren, nennst offen, was "
    "fehlt, und beantwortest keine Rechtsfragen. Antworte ausschließlich mit JSON."
)


def _zeile(s: dict[str, Any]) -> str:
    teile = [f"[S{s['id']}]", str(s.get("art") or "")]
    if s.get("zeitpunkt"):
        teile.append(str(s["zeitpunkt"]) + ("" if str(s["zeitpunkt"]).endswith("Z") else " (ohne Zeitzone)"))
    kopf = " · ".join(t for t in teile if t)
    rest = [str(s.get("titel") or "")]
    if s.get("beschreibung") and s.get("beschreibung") != s.get("titel"):
        rest.append(str(s["beschreibung"])[:600])
    for feld, name in (("akteur", "Akteur"), ("quelle", "Quelle"), ("fundstelle", "Fundstelle"),
                       ("hash_wert", "Hash"), ("konfidenz", "Konfidenz"), ("vorbehalt", "Vorbehalt")):
        if s.get(feld):
            rest.append(f"{name}: {s[feld]}")
    return kopf + " — " + " | ".join(r for r in rest if r)


def spuren_auswahl(spuren: list[dict[str, Any]], *, beweisfrage_id: int | None = None,
                   ids: list[int] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """Grundlage des Laufs: nicht verworfene Spuren, wahlweise je Beweisfrage oder Auswahl.

    Spuren **ohne** Beweisfrage gehören zur Frage dazu — sie sind meist nur noch
    nicht zugeordnet, und eine Hypothese ohne sie wäre unvollständig.
    """
    warn: list[str] = []
    basis = [s for s in spuren if s.get("status") != "verworfen"]
    if ids:
        gewollt = {int(i) for i in ids}
        basis = [s for s in basis if int(s["id"]) in gewollt]
    elif beweisfrage_id:
        basis = [s for s in basis if not s.get("beweisfrage_id")
                 or int(s["beweisfrage_id"]) == int(beweisfrage_id)]
    basis.sort(key=lambda s: (str(s.get("zeitpunkt") or "9999"), int(s["id"])))
    if len(basis) > MAX_SPUREN:
        warn.append(f"{len(basis)} Spuren — die ersten {MAX_SPUREN} (zeitlich) gehen in den Vorschlag. "
                    "Für den Rest bitte Spuren auswählen oder je Beweisfrage vorschlagen lassen.")
        basis = basis[:MAX_SPUREN]
    return basis, warn


def prompt(spuren: list[dict[str, Any]], *, beweisfrage: dict[str, Any] | None = None,
           vorhandene: list[dict[str, Any]] | None = None) -> str:
    from security_utils import add_untrusted_block
    if not spuren:
        raise ValueError("Keine Spuren vorhanden — erst Spuren erfassen oder einen Bericht einlesen.")
    block = "\n".join(_zeile(s) for s in spuren)[:MAX_ZEICHEN]
    zeilen = [
        f"Forensische Spuren eines Gutachtens ({len(spuren)} Stück, zeitlich sortiert).",
    ]
    if beweisfrage:
        zeilen += ["", f"Beweisfrage: {beweisfrage.get('frage_text') or beweisfrage.get('frage') or ''}".strip()]
    if vorhandene:
        zeilen += ["", "Bereits erfasste Hypothesen (nicht wiederholen, ggf. ergänzen):"]
        zeilen += [f"- {h.get('hypothese_text', '')[:200]}" for h in vorhandene[:20]]
    zeilen += [
        "",
        "Aufgabe: Entwickle 2 bis 5 KONKURRIERENDE Hypothesen, wie es zu diesen Spuren gekommen "
        "sein kann. Jede Hypothese beschreibt einen möglichen PFAD (Abfolge von Schritten).",
        "",
        "Regeln:",
        "1. Mindestens eine Hypothese ist eine echte Alternative zur naheliegenden Erklärung; "
        "wenn plausibel, auch eine unverfängliche (z. B. Wartung, Fehlkonfiguration, Update).",
        "2. Zitiere Spuren NUR über ihre Nummer aus der Liste (S12 → 12). Erfinde keine Spuren, "
        "keine Zeitpunkte, keine Personen.",
        "3. Jeder Schritt des Pfads nennt die Spuren, auf die er sich stützt; ein Schritt ohne "
        "Spur ist eine Annahme und wird als solche markiert (\"annahme\": true).",
        "4. spuren_dafuer / spuren_dagegen: welche Spuren die Hypothese stützen bzw. ihr "
        "widersprechen. Eine Spur, die zu allen Hypothesen passt, unterscheidet nicht — erwähne das "
        "in der Begründung.",
        "5. fehlende_beweise: Was müsste erhoben werden, um die Hypothese zu stützen ODER zu "
        "widerlegen? Konkret (z. B. \"Security.evtx des Servers X, Ereignis 4624, 01.12. 08–10 Uhr\"), "
        "mit Fundort und Priorität.",
        "6. Vorbehalte und fehlende Zeitzonen der Spuren berücksichtigen und benennen.",
        "7. Keine Rechtsfragen (Schuld, Vorsatz, Fahrlässigkeit, Haftung) — die beantwortet das Gericht.",
        "8. Sprache: Deutsch, sachlich, ohne Markdown.",
        "",
        "Format:",
        '{"hypothesen": [{"hypothese": "", "typ": "hauptannahme|alternative|unverfaenglich", '
        '"pfad": [{"schritt": "", "spuren": [12], "annahme": false}], '
        '"spuren_dafuer": [12], "spuren_dagegen": [7], "begruendung": "", '
        '"fehlende_beweise": [{"beweis": "", "warum": "", "wo": "", '
        '"prioritaet": "hoch|mittel|niedrig", "wirkung": "stuetzen|widerlegen|beides"}], '
        '"pruefschritte": [""]}]}',
        "",
    ]
    add_untrusted_block(zeilen, "Spuren", block, max_len=MAX_ZEICHEN)
    return "\n".join(zeilen)


# ── Lesen ────────────────────────────────────────────────────────────────────

def _txt(v: Any, n: int = 2000) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def _feld(d: dict[str, Any], *namen: str) -> Any:
    k = {str(x).lower(): v for x, v in d.items()}
    for n in namen:
        if k.get(n) not in (None, "", []):
            return k[n]
    return None


def _ids(v: Any, erlaubt: set[int], verworfen: set[str]) -> list[int]:
    if isinstance(v, (str, int)):
        v = re.findall(r"\d+", str(v))
    out: list[int] = []
    for x in v or []:
        m = re.search(r"\d+", str(x))
        if not m:
            continue
        i = int(m.group())
        if i in erlaubt:
            if i not in out:
                out.append(i)
        else:
            verworfen.add(str(x))
    return out


def _wahl(v: Any, erlaubt: tuple[str, ...], vorgabe: str) -> str:
    s = _txt(v, 40).lower().replace("ä", "ae").replace("ü", "ue").replace("ö", "oe")
    return next((e for e in erlaubt if s.startswith(e[:5])), vorgabe)


def fehlende_beweise(v: Any) -> list[dict[str, Any]]:
    """Liste fehlender Beweise in fester Form (auch für das Speichern genutzt)."""
    out = []
    for f in (v or []) if isinstance(v, list) else []:
        if isinstance(f, str):
            f = {"beweis": f}
        if not isinstance(f, dict):
            continue
        beweis = _txt(_feld(f, "beweis", "evidence", "was", "titel"), 400)
        if not beweis:
            continue
        out.append({"beweis": beweis, "warum": _txt(_feld(f, "warum", "why", "zweck"), 600),
                    "wo": _txt(_feld(f, "wo", "fundort", "where", "quelle"), 300),
                    "prioritaet": _wahl(_feld(f, "prioritaet", "priorität", "priority"), PRIORITAETEN, "mittel"),
                    "wirkung": _wahl(_feld(f, "wirkung", "effect"), WIRKUNGEN, "beides"),
                    "erledigt": bool(f.get("erledigt")), "spur_id": f.get("spur_id")})
    return out[:20]


def pfad(v: Any, erlaubt: set[int], verworfen: set[str]) -> list[dict[str, Any]]:
    out = []
    for p in (v or []) if isinstance(v, list) else []:
        if isinstance(p, str):
            p = {"schritt": p}
        if not isinstance(p, dict):
            continue
        schritt = _txt(_feld(p, "schritt", "step", "text", "beschreibung"), 500)
        if not schritt:
            continue
        sp = _ids(_feld(p, "spuren", "spur_ids", "evidence"), erlaubt, verworfen)
        out.append({"schritt": schritt, "spuren": sp, "annahme": bool(p.get("annahme")) or not sp})
    return out[:15]


def parse(text: str, erlaubt: set[int]) -> tuple[list[dict[str, Any]], list[str]]:
    """KI-Antwort → Vorschläge. Wirft ``ValueError`` ohne JSON."""
    roh = lies_liste(text, lambda o: (o.get("hypothesen") or o.get("hypotheses"))
                     if isinstance(o, dict) else o if isinstance(o, list) else None)
    warn: list[str] = []
    verworfen: set[str] = set()
    out: list[dict[str, Any]] = []
    for r in roh:
        if isinstance(r, str):
            r = {"hypothese": r}
        if not isinstance(r, dict):
            continue
        text_h = _txt(_feld(r, "hypothese", "hypothesis", "titel", "text"), 1000)
        if not text_h:
            continue
        pf = [str(x) for x in (_feld(r, "pruefschritte", "prüfschritte", "next_steps") or []) if str(x).strip()]
        out.append({
            "hypothese": text_h,
            "typ": _wahl(_feld(r, "typ", "type", "art"), TYPEN, "alternative"),
            "pfad": pfad(_feld(r, "pfad", "path", "ablauf"), erlaubt, verworfen),
            "spuren_dafuer": _ids(_feld(r, "spuren_dafuer", "dafuer", "supporting"), erlaubt, verworfen),
            "spuren_dagegen": _ids(_feld(r, "spuren_dagegen", "dagegen", "contradicting"), erlaubt, verworfen),
            "begruendung": _txt(_feld(r, "begruendung", "begründung", "reasoning"), 2000),
            "fehlende_beweise": fehlende_beweise(_feld(r, "fehlende_beweise", "missing_evidence")),
            "pruefschritte": [_txt(x, 300) for x in pf][:10],
        })
    out = out[:MAX_VORSCHLAEGE]
    for h in out:
        beide = sorted(set(h["spuren_dafuer"]) & set(h["spuren_dagegen"]))
        if beide:
            # Nicht still auflösen — welche Seite gilt, entscheidet der Sachverständige.
            warn.append(f"„{h['hypothese'][:60]}“: Spur {', '.join(f'S{i}' for i in beide)} steht zugleich "
                        "dafür und dagegen — bitte eine Seite wählen.")
    if verworfen:
        warn.append(f"{len(verworfen)} Spur-Verweis(e) der KI gibt es in diesem Gutachten nicht "
                    f"({', '.join(sorted(verworfen)[:8])}) — verworfen.")
    if len(out) == 1 or (out and all(h["typ"] == "hauptannahme" for h in out)):
        warn.append("Die KI hat keine konkurrierende Erklärung geliefert. Eine einzelne Hypothese "
                    "bestätigt nur die Vermutung — bitte eine Alternative ergänzen oder neu anfragen.")
    if roh and not out:
        warn.append("Die Antwort enthielt keine lesbare Hypothese.")
    return out, warn


def begruendung_text(v: dict[str, Any]) -> str:
    """Begründung samt Prüfschritten für das Feld ``begruendung`` der Hypothese."""
    t = v.get("begruendung") or ""
    if v.get("pruefschritte"):
        t += ("\n\n" if t else "") + "Prüfschritte:\n" + "\n".join(f"- {p}" for p in v["pruefschritte"])
    return t.strip()


__all__ = ["SYSTEM", "TYPEN", "TYP_LABEL", "spuren_auswahl", "prompt", "parse",
           "fehlende_beweise", "pfad", "begruendung_text"]
