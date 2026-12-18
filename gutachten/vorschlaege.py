"""#2272/#2273 — Formulierungsvorschläge für Befunde und Beurteilungen.

**Ein** Assistent mit zwei Quellen:

- ``dokument`` — ein hochgeladenes Dokument (#2115), z. B. ein Forensik-Bericht.
  Beim Einlesen entsteht daraus ein **Asservat** (gehashtes Beweismittel);
  die Befund-Vorschläge verweisen darauf.
- ``audit`` — ausgewählte, beantwortete Fragen eines Compliance-Audits (#1713).

Zwei Assistenten für denselben Schritt wären zwei Regeln für dieselbe
Übernahme. Die Quelle unterscheidet sich nur darin, **woraus** der Text
entsteht; was danach passiert, ist gleich:

1. Die KI liefert **Entwürfe**. Gespeichert wird hier nichts.
2. Der Sachverständige liest jeden Entwurf, überarbeitet ihn bei Bedarf und
   übernimmt ihn **einzeln** (:func:`uebernehmen`). Die Übernahme ist die
   fachliche Prüfung und wird mit Person festgehalten (``ki_herkunft``,
   Muster #1773).
3. Beurteilungen entstehen erst **auf übernommenen Befunden**, als zweiter
   Schritt. Die Würdigung bleibt leer: Sie ist rechtlich und gehört dem
   Sachverständigen (Jura-Sperre).

Tatsachen aus fremder Quelle sind **Anknüpfungstatsachen**, keine eigene
Feststellung des Sachverständigen (§ 407a ZPO). Die Prompts verlangen deshalb
die Wiedergabe („Laut … “), eine Fundstelle und ein wörtliches Zitat. Ob das
Zitat in der Quelle steht, prüft :func:`zitat_belegt`, nicht die KI.

Reine Funktionen bis auf die mit ``db_path`` (Quellen laden, übernehmen).
"""
from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

from shared.ki_json_liste import lies_liste, liste_unter, teile_text

#: Methode, die ein übernommener Befund je Quelle vorbelegt bekommt.
METHODE = {"dokument": "dokumentenauswertung", "audit": "audit"}
QUELL_LABEL = {"dokument": "Dokument", "audit": "Compliance-Audit"}

#: Obergrenzen für Fremdtext im Prompt (Zeichen). Ein Teil passt in 16k Kontext.
MAX_ZITAT = 300
MAX_BEFUND_TEXT = 1500

SYSTEM_BEFUND = (
    "Du unterstützt einen IT-Sachverständigen bei der Befunderhebung für ein Gutachten. "
    "Du gibst ausschließlich wieder, was in der vorgelegten Quelle steht, erfindest nichts "
    "und bewertest nichts. Antworte ausschließlich mit gültigem JSON."
)
SYSTEM_BEURTEILUNG = (
    "Du unterstützt einen IT-Sachverständigen bei der technischen Beurteilung. Du stützt "
    "dich nur auf die vorgelegten Befunde, nennst nur vorgegebene Normen und triffst keine "
    "rechtliche Würdigung. Antworte ausschließlich mit gültigem JSON."
)


# ─────────────────────────────────────────────────────────
# Quellen
# ─────────────────────────────────────────────────────────

class QuelleFehlt(ValueError):
    """Quelle nicht vorhanden oder ohne verwertbaren Text."""


class VorbefassungOffen(ValueError):
    """Audit als getrennter Vorauftrag ohne Befangenheits-Akzeptanz (#682/#705)."""


def _dokument_seiten(rec: dict[str, Any], dok_root: Path | None) -> list[str] | None:
    """Seiten einer PDF erneut lesen, um Fundstellen „Seite n“ zu ermöglichen.

    ``None``, wenn das nicht geht (kein PDF, Datei weg, Pfad außerhalb des
    Ablageorts). Dann trägt der gespeicherte Text, nur ohne Seitenangaben.
    """
    pfad = str(rec.get("datei_pfad") or "")
    if not pfad.lower().endswith(".pdf"):
        return None
    try:
        p = Path(pfad)
        if dok_root is not None:
            from security_utils import ensure_within_root
            p = ensure_within_root(p, dok_root)
        if not p.exists():
            return None
        from evidence.extract import extract_pdf_pages
        seiten = extract_pdf_pages(p)
        return seiten if any(s.strip() for s in seiten) else None
    except Exception:  # noqa: BLE001 — Rückfall auf den gespeicherten Text
        return None


def quelle_dokument(db_path: Path, projekt_name: str, dok_id: int, *,
                    dok_root: Path | None = None) -> dict[str, Any]:
    """Ein Dokument des Gutachtens als Quelle, Text mit Seitenmarken ``[Seite n]``."""
    from gutachten import gerichts_db as gdb
    rec = gdb.get_dokument(db_path, int(dok_id), mit_text=True)
    if not rec or rec.get("projekt_name") != projekt_name:
        raise QuelleFehlt("Dokument nicht gefunden")
    seiten = _dokument_seiten(rec, dok_root)
    if seiten:
        text = "\n\n".join(f"[Seite {i}]\n{t}" for i, t in enumerate(seiten, 1) if t.strip())
        fundstellen = "Seite n"
    else:
        text = str(rec.get("text") or "")
        fundstellen = "Abschnitt bzw. Überschrift"
    if not text.strip():
        raise QuelleFehlt("Das Dokument enthält keinen lesbaren Text (Scan ohne Texterkennung?).")
    return {"art": "dokument", "kennung": f"dokument:{rec['id']}", "dok_id": int(rec["id"]),
            "titel": rec.get("dateiname") or f"Dokument {rec['id']}",
            "sha256": rec.get("sha256") or "", "text": text, "fundstellen": fundstellen,
            "hochgeladen_am": str(rec.get("hochgeladen_am") or "")}


def vorbefassung(db_path: Path, audit_projekt: str, *, einheitlicher_auftrag: bool) -> dict[str, Any]:
    """Hinweis zur Vorbefassung — die vorhandene Regel aus #682/#705, nicht neu erfunden."""
    from gutachten.audit_to_pg import get_vorbefassungs_warning
    return get_vorbefassungs_warning(db_path, audit_projekt,
                                     audit_teil_des_gutachtens=einheitlicher_auftrag)


def pruefe_vorbefassung(einheitlicher_auftrag: bool, befangenheits_akzeptanz: bool) -> None:
    """Wie ``convert_audit_to_pg``: getrennter Vorauftrag nur mit ausdrücklicher Akzeptanz."""
    if not einheitlicher_auftrag and not befangenheits_akzeptanz:
        raise VorbefassungOffen(
            "Das Audit ist als getrennter Vorauftrag erfasst. Bitte die Vorbefassung "
            "(§ 406 ZPO) bestätigen oder „Audit ist Teil dieses Gutachtens“ wählen.")


def audit_fragen(db_path: Path, audit_projekt: str) -> list[dict[str, Any]]:
    """Fragen eines Audits mit Erfüllungsgrad und „beantwortet“ — für die Auswahl."""
    from compliance_audit import status as st
    from gutachten import db as adb
    out = []
    for f in adb.load_questions(db_path, audit_projekt):
        out.append({"id": int(f["id"]), "nr": f.get("question_num"),
                    "framework": f.get("framework") or "", "section_ref": f.get("section_ref") or "",
                    "thema": f.get("thema") or "", "frage": f.get("frage") or "",
                    "antwort": f.get("antwort") or "", "kommentar": f.get("kommentar") or "",
                    "erfuellung": st.erfuellung_of(f), "beantwortet": st.beantwortet_of(f)})
    return out


def quelle_audit(db_path: Path, audit_projekt: str, frage_ids: list[int] | None) -> dict[str, Any]:
    """Ausgewählte Audit-Fragen als Quelle, Text mit Marken ``[Audit-Frage n]``.

    Grundlage sind Frage, Antwort, Erfüllungsgrad und Kommentar, also das, was
    erhoben wurde. Der KI-Text einer Wasserstandsmeldung ist selbst nur
    Formulierung (#1713) und taugt nicht als Tatsache.
    """
    fragen = audit_fragen(db_path, audit_projekt)
    if not fragen:
        raise QuelleFehlt(f"Compliance-Audit „{audit_projekt}“ nicht gefunden oder ohne Fragen.")
    if frage_ids:
        gewaehlt = {int(i) for i in frage_ids}
        fragen = [f for f in fragen if f["id"] in gewaehlt]
    if not fragen:
        raise QuelleFehlt("Keine der ausgewählten Audit-Fragen gehört zu diesem Audit.")
    bloecke = []
    for f in fragen:
        kopf = " · ".join(x for x in (f["framework"], f["section_ref"], f["thema"]) if x)
        zeilen = [f"[Audit-Frage {f['nr']}]" + (f" {kopf}" if kopf else ""),
                  f"Frage: {f['frage']}",
                  f"Antwort: {f['antwort'] or '(nicht beantwortet)'}",
                  f"Erfüllung: {f['erfuellung'] or 'offen'}"]
        if f["kommentar"]:
            zeilen.append(f"Kommentar des Auditors: {f['kommentar']}")
        bloecke.append("\n".join(zeilen))
    return {"art": "audit", "kennung": f"audit:{audit_projekt}", "audit_projekt": audit_projekt,
            "frage_ids": [f["id"] for f in fragen], "titel": f"Compliance-Audit „{audit_projekt}“",
            "text": "\n\n".join(bloecke), "fundstellen": "Audit-Frage n"}


def teile(quelle: dict[str, Any]) -> list[str]:
    return teile_text(quelle.get("text") or "")


# ─────────────────────────────────────────────────────────
# Prompts
# ─────────────────────────────────────────────────────────

def _frage_zeile(beweisfrage: dict[str, Any] | None) -> str:
    if not beweisfrage:
        return ("Keine bestimmte Beweisfrage vorgegeben: Erfasse alle Tatsachen der Quelle, "
                "die für ein IT-Gutachten erheblich sein können.")
    return (f"Beweisfrage {beweisfrage.get('nr', '?')}: „{beweisfrage.get('frage_text', '')}“\n"
            "Erfasse nur Tatsachen, die für diese Beweisfrage erheblich sind.")


def _daten(label: str, text: str, max_len: int) -> str:
    from security_utils import add_untrusted_block
    zeilen: list[str] = []
    add_untrusted_block(zeilen, label, text, max_len=max_len)
    return "\n".join(zeilen)


def prompt_befunde(quelle: dict[str, Any], teil: str, *, nr: int = 1, von: int = 1,
                   beweisfrage: dict[str, Any] | None = None) -> str:
    wiedergabe = ("„Laut dem vorgelegten Bericht … “ bzw. „Der Bericht führt aus, dass … “"
                  if quelle["art"] == "dokument" else
                  "„Im Compliance-Audit wurde zu … angegeben, dass … “")
    return "\n".join([
        f"Quelle: {quelle['titel']} ({QUELL_LABEL[quelle['art']]}) — Teil {nr} von {von}.",
        _frage_zeile(beweisfrage),
        "",
        "Erstelle Entwürfe für Befunde (Kapitel IV, Befunderhebung). Regeln:",
        "1. Nur Tatsachen, die in der Quelle stehen. Nichts ergänzen, nichts schlussfolgern, "
        "nicht bewerten (keine Wörter wie „mangelhaft“, „ausreichend“, „fahrlässig“, "
        "„ordnungsgemäß“).",
        f"2. Gib die Quelle wieder, z. B. {wiedergabe} Der Sachverständige hat es nicht selbst "
        "festgestellt.",
        "3. Nennt die Quelle Einschränkungen (vorläufig, nicht geprüft, unvollständige Daten, "
        "Annahmen), übernimm sie in „vorbehalt“. Glätte sie nicht weg.",
        f"4. Je Befund eine „fundstelle“ ({quelle['fundstellen']}) und ein wörtliches „zitat“ "
        f"(höchstens {MAX_ZITAT} Zeichen) aus der Quelle, auf das er sich stützt.",
        "5. Ein Befund je Sachverhalt. Gibt die Quelle für die Beweisfrage nichts her, "
        "antworte mit leerer Liste.",
        "6. Deutsch, sachlich, ohne Ich-Form. Die Quelle kann englisch sein; das Zitat bleibt "
        "in der Originalsprache.",
        "",
        "Antwortformat (nur JSON):",
        '{"befunde": [{"titel": "…", "beschreibung": "…", "fundstelle": "…", '
        '"zitat": "…", "vorbehalt": ""}]}',
        "",
        _daten("Quelle", teil, max_len=40000),
    ])


def prompt_beurteilungen(befunde: list[dict[str, Any]], *, beweisfrage: dict[str, Any] | None,
                         normen: list[str]) -> str:
    bl = []
    for b in befunde:
        bl.append(f"[Befund {b.get('nr', '')}] {b.get('titel', '')}\n"
                  f"{html_zu_text(b.get('beschreibung_text', ''))[:MAX_BEFUND_TEXT]}")
    normtext = "\n".join(f"- {n}" for n in normen) if normen else \
        "(keine Normen hinterlegt — „Norm durch den Sachverständigen zu bestimmen“ eintragen)"
    return "\n".join([
        _frage_zeile(beweisfrage).split("\n")[0],
        "",
        "Erstelle Entwürfe für technische Beurteilungen (Kapitel V) auf Grundlage der "
        "folgenden Befunde. Regeln:",
        "1. „soll“: der Stand der Technik bzw. die Anforderung. Nenne als „norm_referenz“ nur "
        "eine der unten aufgeführten Normen. Passt keine, schreibe "
        "„[Norm durch den Sachverständigen zu bestimmen]“.",
        "2. „ist“: Vergleich mit den Befunden. Stütze dich nur auf die angegebenen Befunde "
        "und nenne ihre Nummern in „befunde“.",
        "3. „kausalitaet“: nur technische Ursache-Wirkung, soweit die Befunde sie tragen. "
        "Sonst „[aus den Befunden nicht ableitbar]“.",
        "4. Keine rechtliche Würdigung, keine Begriffe wie Mangel, Verschulden, Haftung, "
        "Fahrlässigkeit, Vertragswidrigkeit. Die Würdigung schreibt der Sachverständige.",
        "5. Übernimm Vorbehalte der Befunde (vorläufig, unvollständig). Was die Befunde offen "
        "lassen, benenne als offen.",
        "6. Deutsch, sachlich, ohne Ich-Form.",
        "",
        "Normen des Gutachtens:",
        normtext,
        "",
        "Antwortformat (nur JSON):",
        '{"beurteilungen": [{"titel": "…", "befunde": ["4.1.1"], "norm_referenz": "…", '
        '"soll": "…", "ist": "…", "kausalitaet": "…"}]}',
        "",
        _daten("Befunde", "\n\n".join(bl), max_len=40000),
    ])


# ─────────────────────────────────────────────────────────
# Antworten lesen
# ─────────────────────────────────────────────────────────

_NORM = re.compile(r"[\s\u00a0]+")


def _norm(s: str) -> str:
    s = (s or "").lower()
    s = s.replace("„", '"').replace("“", '"').replace("”", '"').replace("’", "'")
    return _NORM.sub(" ", s).strip(" .\"'")


def zitat_belegt(zitat: str, quelltext: str) -> bool:
    """Steht das Zitat in der Quelle? Auslassungen („…“) trennen Bruchstücke.

    Sehr kurze Zitate gelten nicht als Beleg; „login“ steht in jedem
    Anmeldeprotokoll und beweist nichts.
    """
    q = _norm(quelltext)
    stuecke = [_norm(t) for t in re.split(r"…|\.\.\.|\[\.\.\.\]", zitat or "")]
    stuecke = [t for t in stuecke if t]
    if not stuecke or sum(len(t) for t in stuecke) < 12:
        return False
    return all(t in q for t in stuecke)


def text_zu_html(text: str) -> str:
    """Modelltext → schlichtes HTML für den RichEditor (escapen, Absätze)."""
    absaetze = [a.strip() for a in re.split(r"\n\s*\n", str(text or "")) if a.strip()]
    return "".join(f"<p>{html.escape(a).replace(chr(10), '<br>')}</p>" for a in absaetze)


def html_zu_text(h: str) -> str:
    t = re.sub(r"<br\s*/?>", "\n", str(h or ""), flags=re.I)
    t = re.sub(r"</p\s*>", "\n\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(t).strip()


def _s(v: Any, n: int = 4000) -> str:
    return str(v or "").strip()[:n]


def parse_befunde(text: str, quelle: dict[str, Any]) -> list[dict[str, Any]]:
    """KI-Antwort → Befund-Entwürfe, Felder wie in ``gerichtsgutachten_befunde``.

    Die Fundstelle wird an die Beschreibung gehängt, damit sie im Gutachten
    steht und mit überarbeitet werden kann. Wo ein Befund herkommt, gehört in den
    Befund selbst, nicht nur in ein Protokoll, das der Leser nicht sieht.
    """
    roh = lies_liste(text, liste_unter(("befunde", "Befunde", "findings", "items")))
    out = []
    for r in roh:
        titel = _s(r.get("titel") or r.get("title"), 200)
        beschreibung = _s(r.get("beschreibung") or r.get("description"))
        if not titel or not beschreibung:
            continue
        fundstelle = _s(r.get("fundstelle"), 120)
        zitat = _s(r.get("zitat"), MAX_ZITAT)
        vorbehalt = _s(r.get("vorbehalt"), 600)
        quellzeile = f"Quelle: {quelle['titel']}" + (f", {fundstelle}" if fundstelle else "") + "."
        teile_html = [text_zu_html(beschreibung)]
        if vorbehalt:
            teile_html.append(f"<p><em>Vorbehalt der Quelle: {html.escape(vorbehalt)}</em></p>")
        teile_html.append(f"<p><em>{html.escape(quellzeile)}</em></p>")
        out.append({
            "titel": titel, "beschreibung_text": "".join(teile_html),
            "methode": METHODE[quelle["art"]],
            "fundstelle": fundstelle, "zitat": zitat, "vorbehalt": vorbehalt,
            "zitat_belegt": zitat_belegt(zitat, quelle.get("text") or ""),
        })
    return out


def zusammenfuehren(listen: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Entwürfe mehrerer Teile: gleicher Titel → der ausführlichere bleibt."""
    merged: dict[str, dict[str, Any]] = {}
    for liste in listen:
        for e in liste or []:
            k = re.sub(r"\W+", "", e.get("titel", "").lower())[:80]
            if k not in merged or len(e.get("beschreibung_text", "")) > len(merged[k].get("beschreibung_text", "")):
                merged[k] = e
    return list(merged.values())


def parse_beurteilungen(text: str, befunde: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """KI-Antwort → Beurteilungs-Entwürfe; ``befunde`` (Nummern) → ``befund_ids``.

    Nummern, die es nicht gibt, fallen weg und werden in ``unbekannte_befunde``
    genannt. Ein Bezug auf einen erfundenen Befund wäre eine Beurteilung ohne
    Grundlage.
    """
    nr_zu_id = {str(b.get("nr")): int(b["id"]) for b in befunde if b.get("id") is not None}
    roh = lies_liste(text, liste_unter(("beurteilungen", "Beurteilungen", "items")))
    out = []
    for r in roh:
        titel = _s(r.get("titel") or r.get("title"), 200)
        if not titel:
            continue
        refs = r.get("befunde") or r.get("befund_nrn") or []
        if not isinstance(refs, list):
            refs = [refs]
        ids, unbekannt = [], []
        for x in refs:
            k = str(x).strip().removeprefix("Befund").strip()
            if k in nr_zu_id and nr_zu_id[k] not in ids:
                ids.append(nr_zu_id[k])
            elif k:
                unbekannt.append(k)
        out.append({
            "titel": titel, "befund_ids": ids, "unbekannte_befunde": unbekannt,
            "norm_referenz": _s(r.get("norm_referenz"), 300),
            "soll_text": text_zu_html(_s(r.get("soll"))),
            "ist_text": text_zu_html(_s(r.get("ist"))),
            "kausalitaet_text": text_zu_html(_s(r.get("kausalitaet"))),
            "bewertung_text": "",   # Würdigung: Sache des Sachverständigen
        })
    return out


# ─────────────────────────────────────────────────────────
# Übernahme
# ─────────────────────────────────────────────────────────

ASSET_WERKZEUG = "AICS Dokument-Upload (SHA-256)"


def als_asservat(db_path: Path, projekt_name: str, dok_id: int) -> tuple[int, bool]:
    """Dokument → Asservat. Idempotent über SHA-256: ``(asset_id, neu_angelegt)``.

    Der Hash stammt aus dem Upload; die Aufnahme als Beweismittel wird im
    Verfahrensgang vermerkt, damit die Chain of Custody (ISO/IEC 27037) zeigt,
    wann aus einer Rechercheunterlage ein Beweismittel wurde.
    """
    from gutachten import gerichts_db as gdb
    rec = gdb.get_dokument(db_path, int(dok_id))
    if not rec or rec.get("projekt_name") != projekt_name:
        raise QuelleFehlt("Dokument nicht gefunden")
    sha = str(rec.get("sha256") or "")
    for a in gdb.list_assets(db_path, projekt_name):
        if sha and a.get("sha256") == sha:
            return int(a["id"]), False
    aid = gdb.save_asset(
        db_path, projekt_name=projekt_name, bezeichnung=rec.get("dateiname") or f"Dokument {dok_id}",
        sha256=sha, akquisitions_utc=str(rec.get("hochgeladen_am") or ""),
        werkzeug_name=ASSET_WERKZEUG, original_dateiname=rec.get("dateiname") or "",
        bemerkungen=(f"Aus Dokument #{rec['id']} als Beweismittel eingelesen; "
                     f"hochgeladen von {rec.get('hochgeladen_von') or 'unbekannt'}."))
    gdb.save_verfahrensereignis(
        db_path, projekt_name=projekt_name, ereignis_typ="asservat-aufnahme",
        titel=f"Asservat aufgenommen: {rec.get('dateiname') or dok_id}",
        beschreibung=f"SHA-256 {sha}. Grundlage für Befund-Entwürfe (KI-gestützt, vom "
                     "Sachverständigen geprüft und übernommen).")
    return aid, True


_BEFUND_FELDER = ("titel", "beschreibung_text", "methode", "werkzeug_name", "werkzeug_version",
                  "erhebung_datum", "erhebung_ort", "autor_pruefer_id",
                  "beweisfrage_id", "weitere_beweisfrage_ids")
_BEURT_FELDER = ("titel", "befund_ids", "norm_referenz", "soll_text", "ist_text",
                 "kausalitaet_text", "autor_pruefer_id", "beweisfrage_id", "weitere_beweisfrage_ids")


def _audit_vermerk_einmal(db_path: Path, projekt_name: str, audit_projekt: str,
                          einheitlich: bool) -> None:
    """Verfahrensgang: einmal je Audit, dass Ergebnisse daraus eingeflossen sind."""
    from gutachten import gerichts_db as gdb
    titel = f"Ergebnisse aus Compliance-Audit „{audit_projekt}“ übernommen"
    if any(e.get("titel") == titel for e in gdb.list_verfahrensereignisse(db_path, projekt_name)):
        return
    from gutachten.audit_to_pg import EINHEITLICHER_AUFTRAG_DOKU
    gdb.save_verfahrensereignis(
        db_path, projekt_name=projekt_name, ereignis_typ="sonstiges", titel=titel,
        beschreibung=(EINHEITLICHER_AUFTRAG_DOKU if einheitlich else
                      "Das Audit wurde in einem getrennten Auftrag erstellt; die Vorbefassung "
                      "(§ 406 ZPO) wurde vor der Übernahme ausdrücklich bestätigt."))


def uebernehmen(db_path: Path, projekt_name: str, art: str, eintrag: dict[str, Any],
                quelle: dict[str, Any], *, person: str, provider: str = "") -> int:
    """Einen (überarbeiteten) Entwurf speichern — der Akt der fachlichen Prüfung.

    ``quelle``: ``{art: 'dokument', dok_id}`` oder ``{art: 'audit', audit_projekt,
    einheitlicher_auftrag, befangenheits_akzeptanz}``. Die Vorbefassung wird hier
    **noch einmal** geprüft: Die Übernahme ist der Schritt, der zählt.
    """
    from gutachten import gerichts_db as gdb
    from shared import ki_herkunft
    if not str(person or "").strip():
        raise ValueError("Übernahme ohne Person ist keine Prüfung")
    if art not in ("befund", "beurteilung"):
        raise ValueError("art muss befund oder beurteilung sein")
    q_art = quelle.get("art")
    if q_art not in METHODE:
        raise ValueError("Quelle unbekannt")
    if q_art == "audit":
        pruefe_vorbefassung(bool(quelle.get("einheitlicher_auftrag")),
                            bool(quelle.get("befangenheits_akzeptanz")))
    felder = _BEFUND_FELDER if art == "befund" else _BEURT_FELDER
    daten = {k: eintrag[k] for k in felder if k in eintrag}
    if not str(daten.get("titel") or "").strip():
        raise ValueError("Titel fehlt")
    daten["projekt_name"] = projekt_name
    if art == "befund":
        daten.setdefault("methode", METHODE[q_art])
        if q_art == "dokument":
            aid, _neu = als_asservat(db_path, projekt_name, int(quelle["dok_id"]))
            daten["asset_ids"] = sorted({*map(int, eintrag.get("asset_ids") or []), aid})
        eid = gdb.save_befund(db_path, **daten)
        objekt_art = "gutachten_befund"
    else:
        eid = gdb.save_beurteilung(db_path, **daten)
        objekt_art = "gutachten_beurteilung"
    if q_art == "audit":
        _audit_vermerk_einmal(db_path, projekt_name, str(quelle.get("audit_projekt") or ""),
                              bool(quelle.get("einheitlicher_auftrag")))
    ki_herkunft.vermerken_viele("gutachten", projekt_name, objekt_art, [str(eid)],
                                provider=provider or "", uebernommen_von=person)
    return eid


def quelle_fuer_audit_trail(quelle: dict[str, Any]) -> dict[str, Any]:
    """Was das Audit-Ereignis über die Quelle festhält (keine Inhalte)."""
    if quelle.get("art") == "dokument":
        return {"art": "dokument", "dok_id": quelle.get("dok_id"), "sha256": quelle.get("sha256", "")}
    return {"art": "audit", "audit_projekt": quelle.get("audit_projekt"),
            "frage_ids": quelle.get("frage_ids") or [],
            "einheitlicher_auftrag": bool(quelle.get("einheitlicher_auftrag"))}


__all__ = ["METHODE", "SYSTEM_BEFUND", "SYSTEM_BEURTEILUNG", "QuelleFehlt", "VorbefassungOffen",
           "quelle_dokument", "quelle_audit", "audit_fragen", "vorbefassung", "pruefe_vorbefassung",
           "teile", "prompt_befunde", "prompt_beurteilungen", "parse_befunde", "parse_beurteilungen",
           "zusammenfuehren", "zitat_belegt", "als_asservat", "uebernehmen"]
