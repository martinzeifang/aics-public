"""CRA-Konformitäts-Gate je Release (#1612/#1613) + Release-Pflichten (#1745).

Entscheidet maschinell, ob ein Produkt-Release als CRA-konform ausgewiesen werden darf.
Grundsatz (CRA): essenzielle Anforderungen (Annex I) sind verpflichtend. Eine Abweichung
gilt nur dann als konform, wenn sie **risikobasiert begründet** ist — das verknüpfte
Nichterfüllungs-Risiko ist als Restrisiko **akzeptiert** (Kategorie nicht_anwendbar /
restrisiko / kompensierend, #1613). Eine offene Nicht-Konformität einer anwendbaren
Anforderung verhindert die grüne Ampel.

**Zwei Phasen (#1742/#1745).** CRA zerfällt für den Anwender in zwei Fragen, und die
muss das Ergebnis auseinanderhalten — sonst weiß er nicht, ob sein *Produkt* oder sein
*Release* das Problem ist:

- ``phase='produkt'`` — ``evaluate(projekt)`` ohne Version: der Produktzustand
  (Anforderungen, offene kritische Schwachstellen, Annex VII, DoC). Unverändert
  gegenüber dem Bestand; die Release-Prüfungen laufen hier **gar nicht**.
- ``phase='release'`` — ``evaluate(projekt, version='…')``: zusätzlich die Pflichten,
  die sich bei *jedem* Release stellen (Advisory zu behobenen Schwachstellen, SBOM zur
  Version, Support-Zeitraum, Meldefristen, dokumentierte Schwachstellenbehandlung).

Die offenen Punkte liegen getrennt als ``produkt_punkte`` / ``release_punkte`` vor;
``offene_punkte`` bleibt deren Vereinigung, damit Panel und ``release-check`` unverändert
weiterlaufen. Jeder Punkt behält die Form ``{typ, titel, hinweis, link}`` — daraus baut
das Frontend „→ hier pflegen". Die gerechneten Zahlen dahinter stehen in
``release_befunde`` und zusätzlich flach unter den Namen, die der Release-Katalog
(#1744) als ``quelle`` nennt (``behobene_ohne_advisory``, ``sbom_version_fehlt``,
``support_ueberschritten``, ``ueberfaellige_meldungen``,
``bewertungsweg_unzulaessig``, ``fremdkomponenten_unbewertet``,
``upstream_meldung_offen``).

``bewertungsweg_unzulaessig`` (#1759) ist der einzige davon, der **in beiden
Phasen** gerechnet wird: Ob der gewählte Konformitätsbewertungsweg für die
Produktklasse zulässig ist (Art. 32), ist eine Frage an das Produkt und an jedes
Release. Er wirkt ``rot``.

Dazugekommen (#1762): ``update_zusagen_fehlen`` und ``kaufhinweis_fehlt`` (die
Zusagen zu Sicherheitsupdates und die Sichtbarkeit des Support-Endes beim Kauf,
beide ``bedingt``), ``aufbewahrungsfristen_unbestimmbar`` (``bedingt``) und
``marktaufsicht_versaeumt`` (eine versäumte Behördenfrist, ``rot`` — dieselbe
Kategorie wie die versäumte Meldefrist). Diese vier stehen **nicht** im
Release-Katalog (#1744): Die Datei gehört in diesem Sprint einem anderen Zweig;
der Eintrag ist nachzuziehen.

Dazugekommen (#1824): ``sicherheitstests_mangel`` — Anhang I Teil II Nr. 3
(„regelmäßig und wirksam testen"). Die Liste nennt die Mangel-IDs aus
``cra/sicherheitstests.py``; alle wirken ``bedingt`` außer einem schweren
offenen Befund aus einem Testbericht, den das Schwachstellenregister nicht
kennt (``rot``).

Ampel:
- ``gruen``   — alle anwendbaren Anforderungen erfüllt oder begründet, keine offenen
               kritischen/hohen Schwachstellen, Annex VII vollständig, DoC ausgestellt,
               und (Phase 2) kein offener Release-Punkt.
- ``bedingt`` — nur noch begründete Abweichungen mit Auflagen / kleinere offene Punkte.
- ``rot``     — offene Nicht-Konformitäten / offene kritische Schwachstellen /
               überfällige Meldefrist / Release außerhalb des Support-Zeitraums.
"""
from __future__ import annotations

from cra import gate_cache as _gc  # #2084

from datetime import date
from pathlib import Path
from typing import Any

CRA_DB = Path("data/db/cra.sqlite")
RB_DB = Path("data/db/risikobewertung.sqlite")

# Bewertung >= 4 (überwiegend/vollständig umgesetzt) gilt als erfüllt.
_ERFUELLT_AB = 4


def _accepted_gap_for(rb_name: str, requirement_id: str,
                      risks_by_src: dict[str, list[dict]]) -> dict | None:
    """Liefert ein akzeptiertes Nichterfüllungs-Risiko für die Anforderung, falls vorhanden.

    **Ein Freitext-Kommentar an der Anforderung ist hier bewusst nichts.** Eine
    Abweichung gilt nach CRA nur risikobasiert begründet als konform
    (Art. 13 Abs. 2 und 3, #1608/#1613) — eine Beschreibung ist keine
    Abwägung. Zählte der Kommentar mit, wäre jede Anforderung mit einer Notiz
    „begründet", und der Unterschied zwischen Kategorie A/B und Kategorie C in
    ``docs/cra/abweichungen.md`` wäre dahin (#1965).

    Dass der Kommentar nicht gelesen wird, ist richtig; dass es niemand sagte,
    war der Mangel. Den Hinweis dazu rechnet :func:`anforderungs_befund`, und
    zwar **mit dieser Funktion** — zwei Rechenwege wären zwei Aussagen über
    dieselbe Anforderung.
    """
    from shared.req_risks import traegt_begruendete_abweichung
    src_id = f"cra:requirement:{requirement_id}"
    for r in risks_by_src.get(src_id, []):
        if traegt_begruendete_abweichung(r):
            return r
    return None


#: Gründe, aus denen eine Anforderung im Gate als offener Punkt zählt, obwohl
#: der Anwender gerade etwas daran getan hat. Die Oberfläche kennt sie als
#: Schlüssel und setzt den Text aus ihrem Nachrichten-Katalog (beide Sprachen).
HINWEIS_BEGRUENDUNG_FEHLT = "begruendung_fehlt"
HINWEIS_BEGRUENDUNG_UNGEPRUEFT = "begruendung_ungepruefbar"


def anforderungs_befund(projekt_name: str, requirement_id: str, *,
                        bewertung: int | None = None) -> dict[str, Any]:
    """Zählt diese Anforderung im Gate als offener Punkt — und warum? (#1965)

    Der Befund aus dem Betrieb: Bei ``AI1-04`` standen 2141 Zeichen Begründung
    im **Kommentarfeld** der Anforderung, und das Gate meldete sie unverändert
    als offenen Punkt. Die Regel ist richtig (siehe
    :func:`_accepted_gap_for`) — es sagte nur nichts. Wer in ein großes
    Textfeld eine Begründung schreibt, hat allen Grund zu glauben, damit etwas
    begründet zu haben; es passierte nur nichts, und das sieht aus wie Trotz
    der Software (dieselbe Klasse wie #1805 und #1840).

    Diese Funktion ist die **eine** Rechnung hinter dem Hinweis. Sie ruft
    denselben :func:`_accepted_gap_for`, den :func:`evaluate` ruft; eine
    zweite Fassung wäre eine zweite Aussage über dieselbe Anforderung
    (#1726/#1727). ``bewertung`` darf der Aufrufer mitgeben, der sie gerade
    gespeichert hat — fehlt sie, wird sie gelesen.

    **Unprüfbar ist nicht erfüllt** (#1751): Lässt sich die verknüpfte
    Risikobewertung nicht lesen, gilt die Abweichung als *nicht* begründet und
    der Befund trägt ``ungeprueft=True``. Die Richtung ist hier die sichere —
    der Hinweis fordert zum Hinsehen auf und winkt nichts durch.
    """
    befund: dict[str, Any] = {
        "requirement_id": str(requirement_id),
        "bewertung": None,
        "schwelle": _ERFUELLT_AB,
        "erfuellt": False,
        "begruendet": False,
        "ungeprueft": False,
        "rb_projekt": "",
        "risiko": None,
        "offen": False,
        "hinweis_code": None,
    }
    from cra.db import load_bewertungen, load_projekt
    projekt = _gc.merke(f"projekt:{CRA_DB}:{projekt_name}", lambda: load_projekt(CRA_DB, projekt_name)) or {}
    meta = projekt.get("meta") if isinstance(projekt.get("meta"), dict) else {}
    rb_name = (meta.get("linked_risk_projekt") or "").strip()
    befund["rb_projekt"] = rb_name

    if bewertung is None:
        try:
            eintrag = load_bewertungen(CRA_DB, projekt_name).get(str(requirement_id)) or {}
            bewertung = int(eintrag.get("bewertung", 0) or 0)
        except Exception:  # noqa: BLE001
            bewertung = 0
    befund["bewertung"] = int(bewertung or 0)
    if befund["bewertung"] >= _ERFUELLT_AB:
        befund["erfuellt"] = True
        return befund

    risks_by_src: dict[str, list[dict]] = {}
    if rb_name:
        try:
            from risikobewertung.db import load_risiken
            for r in _gc.merke(f"risiken:{RB_DB}:{rb_name}", lambda: load_risiken(RB_DB, rb_name)):
                fe = r.get("felder") or {}
                sid = str(fe.get("_source_id") or "")
                if sid:
                    risks_by_src.setdefault(sid, []).append(r)
        except Exception:  # noqa: BLE001
            befund["ungeprueft"] = True

    acc = _accepted_gap_for(rb_name, str(requirement_id), risks_by_src) if rb_name else None
    if acc and not befund["ungeprueft"]:
        befund["begruendet"] = True
        befund["risiko"] = {"id": acc.get("id"), "nr": acc.get("nr"),
                            "kategorie": acc.get("akzeptanz_kategorie") or "",
                            "grund": acc.get("akzeptanz_grund") or ""}
        return befund

    befund["offen"] = True
    befund["hinweis_code"] = (HINWEIS_BEGRUENDUNG_UNGEPRUEFT if befund["ungeprueft"]
                              else HINWEIS_BEGRUENDUNG_FEHLT)
    return befund


# ── Phase 2: Release-Pflichten (#1745) ────────────────────────────────────────
#
# Ampel-Wirkung je Prüfpunkt — bewusst so und nicht anders:
#
# ``rot``      überfällige Meldefrist (Art. 14), ein Release außerhalb des
#              Support-Zeitraums (Art. 13 Abs. 8) und eine von uns
#              veröffentlichte Schwachstelle in fremdem Code, deren Hersteller
#              nie unterrichtet wurde (Art. 13 Abs. 6, #1761). Alles drei ist
#              eine *Pflichtverletzung* gegenüber Behörde, Nutzer bzw. einem
#              Dritten, kein Nachweismangel — das Release darf nicht als
#              konform ausgewiesen werden.
# ``bedingt``  fehlendes Advisory (Anhang I Teil II Nr. 4), keine SBOM zur
#              Release-Version (Anhang I Teil II Nr. 1), nicht dokumentierte
#              Schwachstellenbehandlung (Anhang I Teil II), fehlende Angaben zum
#              Support-Zeitraum, nicht bewertete neue Fremdkomponenten und noch
#              offene Upstream-Meldungen (Art. 13 Abs. 5/6, #1761). Begründung:
#              Ein fehlendes Advisory macht ein Release nicht nicht-konform, aber
#              nicht nachweisbar. Die Akte ist unvollständig, der Inhalt kann
#              stimmen.
#
# Ein Prüfpunkt, der wegen eines Datenfehlers **nicht geprüft werden konnte**,
# erscheint als eigener Punkt mit ``ungeprueft=True`` und wirkt wie ``bedingt``.
# Das ist hier die wichtigste Regel: Ein stilles ``except: pass`` ließe den Punkt
# verschwinden, die Ampel würde grün — und der Anwender hielte für geprüft, was
# niemand geprüft hat. Unprüfbar ist nicht erfüllt.

# Punkte der Phase 2 tragen zusätzlich ``phase`` und ``ampel_wirkung``; die Felder
# der Phase-1-Punkte bleiben unangetastet (Panel-Vertrag).
_WIRKUNG_ROT = "rot"
_WIRKUNG_BEDINGT = "bedingt"


def _norm_version(value: Any) -> str:
    """Versionsangaben vergleichbar machen: Leerraum weg, Kleinschreibung, ein
    führendes ``v`` entfällt.

    Grund: Release-Tags kommen als ``v7.4.8`` aus dem Repo, ``fixed_in_version``
    tippt ein Mensch meist als ``7.4.8``. Ohne diese Angleichung findet der
    Advisory-Check seine Schwachstellen nicht — und ein Prüfpunkt, der nichts
    findet, sieht aus wie ein erfüllter.
    """
    s = str(value or "").strip().lower()
    return s[1:] if len(s) > 1 and s.startswith("v") else s


def _punkt(typ: str, titel: str, hinweis: str, link: str,
           *, wirkung: str = _WIRKUNG_BEDINGT, phase: str = "release",
           **extra: Any) -> dict[str, Any]:
    """Offener Punkt in der Form, die das Panel erwartet.

    #2017: ``phase`` war hart ``"release"``, und der Docstring nannte sie
    „Phase 2". Drei Prüfungen rufen diese Funktion aber aus der
    **Produkt**-Kette — ``_check_akzeptanz_verknuepfung`` (#1941), ihr
    Gegenpart aus #1965 und ``_check_ki_pruefung``. Deren Kommentar sagt
    ausdrücklich, warum sie dort laufen: „weil der Widerspruch eine Eigenschaft
    der **Akte** ist, nicht des Release." Die Begründung war richtig, die
    Beschriftung widersprach ihr.

    An Ampel und Zählung ändert das nichts (``alle_punkte`` bleibt die
    Vereinigung) — es stand nur das Falsche an der Stelle, an der ein Prüfer
    liest. Wer die Phasen trennt (Panel, Vorgangsbericht je Release), ordnete
    diese Punkte dem Release zu, obwohl sie dem Produkt gehören. Nach einer
    wesentlichen Änderung ist das die Frage, die zählt: Betrifft der Mangel das
    Produkt oder diesen Vorgang?
    """
    p: dict[str, Any] = {"typ": typ, "titel": titel, "hinweis": hinweis, "link": link,
                         "phase": phase, "ampel_wirkung": wirkung}
    p.update(extra)
    return p


def _ungeprueft(typ: str, titel: str, link: str, exc: BaseException, *,
                phase: str = "release") -> dict[str, Any]:
    """Punkt für eine Prüfung, die nicht laufen konnte — sichtbar, nicht verschluckt."""
    return _punkt(typ, titel,
                  f"konnte nicht geprüft werden ({type(exc).__name__}: {exc}) — "
                  "Datenquelle prüfen und erneut bewerten",
                  link, ungeprueft=True, phase=phase)


# ── Art. 32: Bewertungsweg gegen die Produktklasse (#1759) ───────────────────
#
# Dieser Prüfpunkt gilt in **beiden** Phasen, denn die Frage stellt sich zweimal:
# am Produkt (welcher Weg wurde für dieses Produkt gewählt?) und am Release
# (welcher Weg steht im Vorgang dieser Version?). Er wirkt **rot** — ein für die
# Produktklasse unzulässiger Weg ist keine Lücke in der Akte, sondern eine
# Nicht-Konformität: Die darauf gestützte EU-Konformitätserklärung trägt nicht.

def _weg_befund(projekt_name: str, version: str) -> dict[str, Any]:
    """Ist der gewählte Bewertungsweg für die Produktklasse zulässig?

    ``zulaessig`` ist ``True`` (geprüft, in Ordnung), ``False`` (unzulässig) oder
    ``None`` — und ``None`` heißt zwei verschiedene Dinge, die auseinandergehalten
    werden müssen: Es ist **kein Weg gewählt** (dann gibt es nichts zu beurteilen;
    dass die Erklärung fehlt, meldet der DoC-Prüfpunkt), oder die **Quelle fiel
    aus** (dann zusätzlich ``ungeprueft`` — ungeprüft ist nicht erfüllt, #1751).

    Wirft nicht: Die Ampel darf an einem Datenfehler nicht hängen bleiben,
    sichtbar bleibt er über ``ungeprueft``.
    """
    befund: dict[str, Any] = {"zulaessig": None, "ungeprueft": False,
                              "klasse": "", "weg": ""}
    try:
        from cra import konformitaet_db as kdb
        from cra import requirements as req
        from cra.db import load_projekt

        rec = _gc.merke(f"konf:{CRA_DB}:{projekt_name}:{version or chr(39)}",
                     lambda: kdb.get_konformitaet(CRA_DB, projekt_name,
                                                  str(version or ""))) or {}
        weg = str(rec.get("bewertungsweg") or "").strip()
        if not weg:
            return befund
        # Die Klasse liegt an zwei Stellen (Projekt + Kopie im Record) und die
        # Oberfläche schickt beim Speichern des Records keine mit. Die strengere
        # gilt — sonst hebt ein leeres Feld die Prüfung auf.
        klasse = req.strengste_klasse(
            rec.get("produktklasse"),
            (_gc.merke(f"projekt:{CRA_DB}:{projekt_name}", lambda: load_projekt(CRA_DB, projekt_name)) or {}).get("produktklasse"))
        befund.update({"klasse": klasse, "weg": weg,
                       "ref": req.weg_regel_referenz(klasse)})
        ablehnung = req.weg_ablehnung(klasse, weg)
        if not ablehnung:
            befund["zulaessig"] = True
            return befund
        befund.update({
            "zulaessig": False,
            "titel": (f"Bewertungsweg {weg} ist für die Produktklasse "
                      f"„{req.klasse_label(klasse)}“ nicht zulässig"),
            "hinweis": ablehnung,
        })
        return befund
    except Exception as exc:  # noqa: BLE001
        return {"zulaessig": None, "ungeprueft": True, "klasse": "", "weg": "",
                "fehler": exc}


def _weg_flach(befund: dict[str, Any]) -> bool | None:
    """Flacher Gate-Wert: ``True`` meldet den **Mangel** (Muster ``sbom_version_fehlt``)."""
    zulaessig = befund.get("zulaessig")
    return None if zulaessig is None else (not zulaessig)


def _check_bewertungsweg(projekt_name: str, version: str,
                         befunde: dict[str, Any], punkte: list[dict[str, Any]]) -> None:
    """Art. 32 — der gewählte Weg muss für die Produktklasse zulässig sein (#1759)."""
    b = _weg_befund(projekt_name, str(version or ""))
    befunde["bewertungsweg"] = {"klasse": b.get("klasse"), "weg": b.get("weg"),
                                "zulaessig": b.get("zulaessig")}
    befunde["bewertungsweg_unzulaessig"] = _weg_flach(b)
    if b.get("ungeprueft"):
        punkte.append(_ungeprueft("bewertungsweg",
                                  "Bewertungsweg der Produktklasse ungeprüft",
                                  "konformitaet", b.get("fehler") or RuntimeError("?")))
    elif b.get("zulaessig") is False:
        punkte.append(_punkt("bewertungsweg", str(b.get("titel")), str(b.get("hinweis")),
                             "konformitaet", wirkung=_WIRKUNG_ROT,
                             ref=str(b.get("ref") or "Art. 32")))


def _check_advisories(projekt_name: str, version: str,
                      befunde: dict[str, Any], punkte: list[dict[str, Any]]) -> None:
    """Anhang I Teil II Nr. 4 — behobene Schwachstellen veröffentlichen.

    Rechenbar: welche ``cra_vuln`` tragen ``fixed_in_version = <Release>`` und haben
    keine ``advisory_url``? ``wontfix`` bleibt außen vor — dort wurde nichts behoben,
    also ist auch nichts zu veröffentlichen.
    """
    try:
        from cra.db import list_vuln
        ziel = _norm_version(version)
        ohne: list[str] = []
        behoben = 0
        for v in _gc.merke(f"vuln:{CRA_DB}:{projekt_name}", lambda: list_vuln(CRA_DB, projekt_name)):
            if _norm_version(v.get("fixed_in_version")) != ziel:
                continue
            if str(v.get("status") or "") == "wontfix":
                continue
            behoben += 1
            if not str(v.get("advisory_url") or "").strip():
                ohne.append(str(v.get("cve_id") or f"#{v.get('id')}"))
        befunde["behobene_in_version"] = behoben
        befunde["behobene_ohne_advisory"] = ohne
        if ohne:
            gelistet = ", ".join(ohne[:5]) + (" …" if len(ohne) > 5 else "")
            punkte.append(_punkt(
                "advisory",
                f"{len(ohne)} in {version} behobene Schwachstelle(n) ohne Advisory",
                f"Advisory-URL je behobener Schwachstelle hinterlegen ({gelistet})",
                "pflichtdoku", ref="Anhang I Teil II Nr. 4"))
    except Exception as exc:  # noqa: BLE001 — Nebenquelle darf das Gate nicht sprengen
        befunde["behobene_ohne_advisory"] = None
        punkte.append(_ungeprueft("advisory",
                                  "Advisories zu behobenen Schwachstellen ungeprüft",
                                  "pflichtdoku", exc))


def _check_sbom(projekt_name: str, version: str,
                befunde: dict[str, Any], punkte: list[dict[str, Any]]) -> None:
    """Anhang I Teil II Nr. 1 — SBOM zur Release-Version.

    ``cra_sbom.release_version`` existiert seit Anlage der Tabelle (Teil des
    UNIQUE-Keys), eine Schema-Ergänzung ist nicht nötig. Altbestand ohne
    Versionsangabe gilt als **nicht zuordenbar**: er belegt das Release nicht, ist
    aber auch kein Datenfehler — der Hinweis sagt das ausdrücklich, damit niemand
    eine vorhandene SBOM für verloren hält.
    """
    try:
        from cra.db import list_sbom
        ziel = _norm_version(version)
        treffer = ohne_version = 0
        for s in _gc.merke(f"sbom:{CRA_DB}:{projekt_name}", lambda: list_sbom(CRA_DB, projekt_name)):
            rv = _norm_version(s.get("release_version"))
            if not rv:
                ohne_version += 1
            elif rv == ziel:
                treffer += 1
        befunde["sbom_version_fehlt"] = treffer == 0
        befunde["sbom_ohne_versionsbezug"] = ohne_version
        if treffer == 0:
            hinweis = f"SBOM für {version} hinterlegen"
            if ohne_version:
                hinweis += (f" — {ohne_version} vorhandene(r) SBOM-Eintrag/Einträge ohne "
                            "Versionsangabe sind diesem Release nicht zuordenbar")
            punkte.append(_punkt("sbom", f"Keine SBOM zur Release-Version {version}",
                                 hinweis, "pflichtdoku", ref="Anhang I Teil II Nr. 1"))
    except Exception as exc:  # noqa: BLE001
        befunde["sbom_version_fehlt"] = None
        punkte.append(_ungeprueft("sbom", f"SBOM zur Version {version} ungeprüft",
                                  "pflichtdoku", exc))


def _check_fremdkomponenten(projekt_name: str, version: str,
                            befunde: dict[str, Any], punkte: list[dict[str, Any]]) -> None:
    """Art. 13 Abs. 5 — Sorgfaltspflicht bei Komponenten Dritter (#1761).

    Bis v8.0.0 war dies der einzige Punkt der Release-Checkliste, den die
    Anwendung hätte rechnen können und trotzdem den Menschen fragte: ``cra_sbom``
    kannte nur eine Komponenten-**Zahl**, also gab es nichts zu vergleichen und
    nichts zu belegen. Gerechnet wird jetzt in ``cra/sbom_komponenten.py``; hier
    steht nur, was der Befund für die Ampel bedeutet.

    **Wirkung bedingt, nicht rot.** Eine neu aufgenommene Abhängigkeit ohne
    dokumentierte Bewertung heißt: Wir wissen es nicht. Das ist ein Mangel in
    der Nachweiskette und keine Eigenschaft des Produkts — rot bleibt der
    Nicht-Konformität vorbehalten. Der Fall, in dem die fremde Komponente
    tatsächlich eine bekannte kritische Schwachstelle einträgt, ist davon
    unberührt: Den meldet ``keine_offenen_kritischen`` weiterhin rot.

    Drei Lagen, drei verschiedene Sätze — weil sie Verschiedenes bedeuten:
    SBOM fehlt (meldet der SBOM-Prüfpunkt, hier nichts), Komponentenliste fehlt
    (Sorgfaltspflicht **nicht belegbar**), oder Komponenten ohne Bewertung
    (benannt, mit Anzahl).
    """
    try:
        from cra.sbom_komponenten import befund as komp_befund
        b = komp_befund(CRA_DB, projekt_name, str(version or ""))
        v = b.get("vergleich") or {}
        befunde["fremdkomponenten"] = {
            "komponenten": b.get("komponenten"),
            "vorgaenger_version": b.get("vorgaenger_version"),
            "erstbewertung": b.get("erstbewertung"),
            "liste_fehlt": b.get("liste_fehlt"),
            "neu": len(v.get("neu") or []),
            "angehoben": len(v.get("angehoben") or []),
            "entfallen": len(v.get("entfallen") or []),
            "pflichtig": b.get("pflichtig"),
            "bewertet": b.get("bewertet"),
        }
        if b.get("sbom_fehlt"):
            # Ohne SBOM ist nichts zu rechnen — und ``None`` heißt hier wie
            # überall „nicht geprüft", nicht „in Ordnung".
            befunde["fremdkomponenten_unbewertet"] = None
            return
        if b.get("liste_fehlt"):
            befunde["fremdkomponenten_unbewertet"] = None
            punkte.append(_punkt(
                "fremdkomponenten",
                f"Komponentenliste zur SBOM {version} fehlt",
                "SBOM-Datei (CycloneDX/SPDX) einlesen oder Komponenten erfassen — "
                "ohne Komponentenliste ist die Sorgfaltspflicht bei Komponenten "
                "Dritter nicht belegbar",
                "pflichtdoku", ref="Art. 13(5)"))
            return
        unbewertet = b.get("unbewertet") or []
        befunde["fremdkomponenten_unbewertet"] = [
            f"{u.get('name')} {u.get('version')}".strip() for u in unbewertet]
        if not unbewertet:
            return
        gelistet = ", ".join(
            f"{u.get('name')} {u.get('version')}".strip() for u in unbewertet[:5])
        if len(unbewertet) > 5:
            gelistet += " …"
        woher = ("Erst-Release ohne Vorgänger — jede Komponente gilt als neu "
                 "integriert" if b.get("erstbewertung")
                 else f"neu oder angehoben gegenüber {b.get('vorgaenger_version')}")
        punkte.append(_punkt(
            "fremdkomponenten",
            f"{len(unbewertet)} Fremdkomponente(n) ohne dokumentierte Bewertung",
            f"{woher}: {gelistet} — je Komponente bewerten oder begründet als "
            "nicht relevant kennzeichnen",
            "pflichtdoku", ref="Anhang I Teil II Nr. 1, Art. 13 Abs. 5"))
    except Exception as exc:  # noqa: BLE001
        befunde["fremdkomponenten_unbewertet"] = None
        punkte.append(_ungeprueft("fremdkomponenten",
                                  "Fremdkomponenten dieses Releases ungeprüft",
                                  "pflichtdoku", exc))


def _check_komponenten_befunde(projekt_name: str, version: str,
                               befunde: dict[str, Any],
                               punkte: list[dict[str, Any]]) -> None:
    """Art. 13 Abs. 5 — widerspricht eine Bewertung dem eigenen Befund? (#1774)

    Die Anwendung weiß beides: In der Komponentenliste steht die Bewertung, in
    ``cra_vuln`` steht der Befund gegen dieselbe Komponente. Zusammengebracht
    hat sie das bisher nur in eine Richtung (Meldepflicht an den Hersteller,
    Art. 13 Abs. 6). Hier zählt die andere Richtung.

    **Genau ein Fall wird gemeldet**, und zwar der eindeutige:
    ``nicht_relevant`` heißt „diese Komponente berührt die
    Sicherheitseigenschaften des Produkts nicht". Liegt gegen sie ein **offener**
    Befund vor, ist das Gegenteil durch die eigene Akte belegt. ``geprueft``
    mit offenem Befund bleibt unbeanstandet — das ist der normale Lauf: Die
    Komponente ist angesehen, der Befund wird in C3 behandelt. Ein Prüfpunkt,
    der bei richtigem Verhalten anschlägt, wird abgeschaltet.

    **Wirkung bedingt, nicht rot.** Der Widerspruch ist ein Mangel in der
    Nachweiskette — die Bewertung ist zu korrigieren. Dass die Schwachstelle
    selbst das Produkt betrifft, meldet ``keine_offenen_kritischen`` unabhängig
    davon und, wenn sie schwer genug ist, rot.
    """
    try:
        from cra.komponenten_befunde import befund_fuer_release

        b = befund_fuer_release(CRA_DB, projekt_name, str(version or ""))
        befunde["komponenten_mit_befund"] = b.get("komponenten_mit_befund")
        if b.get("ohne_komponentenliste"):
            # Ohne Komponentenliste ist nichts zu vergleichen. Dass sie fehlt,
            # meldet ``_check_fremdkomponenten``; ``None`` heißt hier wie
            # überall „nicht geprüft" und nicht „in Ordnung".
            befunde["komponenten_befund_widerspruch"] = None
            return
        if b.get("ohne_vulnliste"):
            # #2074: Dieselbe Unterscheidung für die **andere** Quelle. Fällt die
            # Schwachstellenliste aus, war der Punkt bis v8.6.3 „erfüllt" — und
            # zwar aus derselben Ursache, die ``offene_kritische_schwachstellen``
            # ungeprüft lässt. Ein Vorgangsbericht trug damit zwei grüne Haken
            # für eine nicht gelesene Quelle.
            befunde["komponenten_befund_widerspruch"] = None
            punkte.append(_ungeprueft(
                "komponenten_befunde",
                "Befunde an Fremdkomponenten ungeprüft — Schwachstellenliste "
                "nicht lesbar",
                "pflichtdoku", RuntimeError("Schwachstellenliste nicht lesbar")))
            return
        wid = b.get("widersprueche") or []
        befunde["komponenten_befund_widerspruch"] = [
            f"{w.get('name')} {w.get('version')}".strip() for w in wid]
        if not wid:
            return
        gelistet = ", ".join(
            f"{w.get('name')} {w.get('version')} ({', '.join(w.get('befunde') or [])})".strip()
            for w in wid[:5])
        if len(wid) > 5:
            gelistet += " …"
        punkte.append(_punkt(
            "komponenten_befunde",
            f"{len(wid)} Fremdkomponente(n) als „nicht relevant“ bewertet, "
            f"obwohl ein offener Befund gegen sie vorliegt",
            f"{gelistet} — Bewertung korrigieren: Der Befund belegt, dass die "
            f"Komponente die Sicherheitseigenschaften des Produkts berührt",
            "pflichtdoku", ref="Anhang I Teil II Nr. 1, Art. 13 Abs. 5"))
    except Exception as exc:  # noqa: BLE001
        befunde["komponenten_befund_widerspruch"] = None
        punkte.append(_ungeprueft("komponenten_befunde",
                                  "Befunde an Fremdkomponenten ungeprüft",
                                  "pflichtdoku", exc))


def _check_upstream_meldung(projekt_name: str, version: str,
                            befunde: dict[str, Any], punkte: list[dict[str, Any]]) -> None:
    """Art. 13 Abs. 6 — Meldung an den Hersteller der Fremdkomponente (#1761).

    Wer in fremdem Code eine Schwachstelle findet, muss sie dessen Hersteller
    melden und die Meldung dokumentieren. Wann die Pflicht greift, entscheidet
    ``cra/upstream_meldung.py``; die Kurzfassung: eigene Funde in einer
    Komponente, die in der SBOM steht. Aus Advisories und Dependabot übernommene
    CVEs sind ausgenommen — die hat der Upstream selbst veröffentlicht.

    **Zwei Wirkungen, und der Unterschied ist der Punkt.** Art. 13 Abs. 6 nennt
    keine Frist, deshalb darf ein frischer Befund kein Release blockieren:
    offene Meldepflichten wirken ``bedingt``. Endgültig wird das Versäumnis in
    dem Moment, in dem wir mit dem Befund selbst nach außen gehen (behoben,
    offengelegt oder mit Advisory-Adresse). Dann haben wir über eine Schwachstelle
    in fremdem Code informiert, ohne ihren Hersteller zu unterrichten — das ist
    eine Pflichtverletzung gegenüber einem Dritten und wirkt ``rot``, nach
    derselben Regel wie die versäumte Meldefrist aus Art. 14.
    """
    try:
        from cra.upstream_meldung import befund as up_befund
        b = up_befund(CRA_DB, projekt_name)
        offen = b.get("offen") or []
        ueberfaellig = b.get("ueberfaellig") or []
        befunde["upstream_meldung"] = {
            "pflichtig": b.get("pflichtig"), "gemeldet": b.get("gemeldet"),
            "nicht_erforderlich": b.get("nicht_erforderlich"),
            "offen": len(offen), "ueberfaellig": len(ueberfaellig),
            "ohne_komponentenliste": b.get("ohne_komponentenliste"),
        }
        if b.get("ohne_komponentenliste"):
            # Ohne Komponentenliste lässt sich der Fremdbezug nicht belegen —
            # also auch keine Meldepflicht. Dass die Liste fehlt, meldet
            # ``_check_fremdkomponenten``; eine zweite Meldung wäre Lärm.
            befunde["upstream_meldung_offen"] = None
            return
        befunde["upstream_meldung_offen"] = [str(z.get("cve_id")) for z in offen]
        def _liste(zeilen: list[dict[str, Any]]) -> str:
            text = ", ".join(f"{z.get('cve_id')} ({z.get('komponente')})"
                             for z in zeilen[:5])
            return text + (" …" if len(zeilen) > 5 else "")
        if ueberfaellig:
            punkte.append(_punkt(
                "upstream_meldung",
                f"{len(ueberfaellig)} Schwachstelle(n) in Fremdkomponenten "
                f"veröffentlicht, ohne den Hersteller der Komponente zu melden",
                f"Meldung an den Komponenten-Hersteller nachholen und mit Kanal "
                f"und Referenz dokumentieren ({_liste(ueberfaellig)})",
                "pflichtdoku", wirkung=_WIRKUNG_ROT, ref="Art. 13(6)"))
        rest = [z for z in offen if z not in ueberfaellig]
        if rest:
            punkte.append(_punkt(
                "upstream_meldung",
                f"{len(rest)} offene Meldepflicht(en) an Hersteller von Fremdkomponenten",
                f"je Befund melden oder begründet als „nicht erforderlich“ "
                f"kennzeichnen ({_liste(rest)})",
                "pflichtdoku", ref="Art. 13(6)"))
    except Exception as exc:  # noqa: BLE001
        befunde["upstream_meldung_offen"] = None
        punkte.append(_ungeprueft("upstream_meldung",
                                  "Meldepflichten an Komponenten-Hersteller ungeprüft",
                                  "pflichtdoku", exc))


def _check_support_zeitraum(projekt_name: str, version: str,
                            befunde: dict[str, Any], punkte: list[dict[str, Any]]) -> None:
    """Art. 13 Abs. 8 — der Support-Zeitraum muss das Release tragen.

    Gemessen wird gegen **heute**: bewertet wird, ob dieses Release *jetzt* als
    konform ausgewiesen werden darf. Ein Release nach EOL ist ``rot`` — der
    Hersteller verspricht Sicherheitsupdates, die er nicht mehr liefert.
    Fehlen Markteintritt/Support-Jahre, ist die Frage nicht entscheidbar: dann
    ``bedingt`` (Akte unvollständig), nicht ``rot`` (Pflichtverletzung).
    """
    try:
        from cra.db import load_support_period
        sp = _gc.merke(f"support:{CRA_DB}:{projekt_name}",
              lambda: load_support_period(CRA_DB, projekt_name)) or {}
        eol_raw = str(sp.get("eol_datum") or "")[:10]
        kanal = str(sp.get("update_kanal") or "").strip()
        befunde["support"] = {
            "markteintritt": str(sp.get("markteintritt_datum") or "")[:10] or None,
            "support_jahre": sp.get("support_jahre"),
            "eol": eol_raw or None,
            "update_kanal": kanal,
        }
        # ``None`` = nicht entscheidbar. Ein ``False`` an dieser Stelle wäre die
        # Aussage „Support deckt das Release" — die darf nur fallen, wenn ein
        # lesbares Support-Ende vorliegt.
        befunde["support_ueberschritten"] = None
        if not eol_raw:
            punkte.append(_punkt(
                "support", "Support-Zeitraum nicht festgelegt",
                "Markteintritt und Support-Jahre erfassen — das Support-Ende (EOL) "
                "wird daraus berechnet",
                "pflichtdoku", ref="Art. 13(8)"))
        else:
            try:
                eol = date.fromisoformat(eol_raw)
            except ValueError:
                # Unlesbares Datum ist ein Datenmangel, kein erfüllter Prüfpunkt.
                punkte.append(_punkt(
                    "support", f"Support-Ende '{eol_raw}' ist kein gültiges Datum",
                    "Support-Ende als ISO-Datum (JJJJ-MM-TT) erfassen",
                    "pflichtdoku", ref="Art. 13(8)", ungeprueft=True))
            else:
                befunde["support_ueberschritten"] = eol < date.today()
                befunde["support"]["eol_ueberschritten"] = befunde["support_ueberschritten"]
                if eol < date.today():
                    punkte.append(_punkt(
                        "support",
                        f"Release {version} liegt nach dem Support-Ende ({eol.isoformat()})",
                        "Support-Zeitraum verlängern und begründen — oder dieses Release "
                        "nicht als CRA-konform ausweisen",
                        "pflichtdoku", wirkung=_WIRKUNG_ROT, ref="Art. 13(8)"))
        if not kanal:
            punkte.append(_punkt(
                "support", "Update-Kanal nicht dokumentiert",
                "Wie erreichen Sicherheitsupdates die Nutzer? (Art. 13 Abs. 8: Angabe "
                "zum Support-Zeitraum inkl. Bereitstellungsweg)",
                "pflichtdoku", ref="Art. 13(8)"))
    except Exception as exc:  # noqa: BLE001
        befunde["support"] = None
        befunde["support_ueberschritten"] = None
        punkte.append(_ungeprueft("support", "Support-Zeitraum ungeprüft",
                                  "pflichtdoku", exc))


def _check_meldefristen(projekt_name: str, version: str,
                        befunde: dict[str, Any], punkte: list[dict[str, Any]]) -> None:
    """Art. 14 — offene und überfällige Meldefristen.

    Ein Release während einer laufenden 24h/72h-Frist ist ein Signal (``bedingt``);
    eine **versäumte** Frist ist eine Pflichtverletzung (``rot``).

    Eine Stufe gilt als erledigt, wenn sie **oder eine spätere** Stufe gemeldet ist:
    ``set_stufe`` stempelt nur die erreichte Stufe, ein Sprung von „erkannt" direkt
    auf die 72h-Meldung lässt ``early_warning_gemeldet_am`` leer. Ohne diese Regel
    meldete das Gate eine Frist als versäumt, die der spätere Bericht abgedeckt hat.

    **#1760 — richtiger Fristbeginn.** Gerechnet wird über ``art14_fristen`` statt
    ``evaluate``: Die Abschlussstufe läuft ab Verfügbarkeit der Korrekturmaßnahme
    bzw. ab Einreichung der 72-h-Meldung, nicht ab Erkennung. Das Gate war die
    letzte Stelle, die noch ab Erkennung rechnete — und damit die sichtbarste:
    Eine Ampel, die zu früh rot zeigt, stellt die ganze Fristenrechnung in Frage.

    Fehlt der Anker, ist die Stufe ``unbestimmt`` — **nicht** überfällig und auch
    nicht „laufend". Sie erscheint als eigener, ``bedingt`` wirkender Punkt: Dass
    die Frist nicht läuft, ist keine Pflichtverletzung, aber die Akte sagt dann
    auch nicht, wann sie zu laufen beginnt.
    """
    try:
        import cra.deadlines as dl
        from cra import meldung_db as mdb
        ueberfaellig: list[dict[str, Any]] = []
        laufend: list[dict[str, Any]] = []
        unbestimmt: list[dict[str, Any]] = []
        unlesbar: list[str] = []
        for m in mdb.list_meldungen(CRA_DB, projekt_name):
            stage_set = ("cra_art14_incident"
                         if str(m.get("typ") or "") == "serious_incident" else "cra_art14")
            try:
                res = dl.art14_fristen(
                    str(m.get("erkannt_am") or ""), stage_set,
                    massnahme_verfuegbar_ab=m.get("massnahme_verfuegbar_ab"),
                    notification_gemeldet_am=m.get("notification_gemeldet_am"))
            except Exception:  # noqa: BLE001 — je Meldung, nicht für alle
                unlesbar.append(str(m.get("titel") or m.get("id")))
                continue
            stages = res.get("stages", [])
            # Rückwärts laufen: sobald eine Stufe gemeldet ist, sind die früheren abgedeckt.
            abgedeckt = False
            for st in reversed(stages):
                if str(m.get(f"{st['key']}_gemeldet_am") or "").strip():
                    abgedeckt = True
                    continue
                if abgedeckt:
                    continue
                eintrag = {"meldung_id": m.get("id"), "titel": m.get("titel"),
                           "stufe": st.get("label"), "due_at": st.get("due_at")}
                if st.get("unbestimmt"):
                    eintrag["hinweis"] = st.get("hinweis")
                    unbestimmt.append(eintrag)
                elif st.get("overdue"):
                    ueberfaellig.append(eintrag)
                else:
                    laufend.append(eintrag)
        befunde["meldefristen"] = {"ueberfaellig": ueberfaellig, "laufend": laufend,
                                   "unbestimmt": unbestimmt, "unlesbar": unlesbar}
        befunde["unbestimmte_meldefristen"] = unbestimmt
        befunde["ueberfaellige_meldungen"] = ueberfaellig
        befunde["laufende_meldefristen"] = laufend
        if ueberfaellig:
            stufen = "; ".join(f"{e['titel'] or 'Meldung'} — {e['stufe']}"
                               for e in ueberfaellig[:5])
            punkte.append(_punkt(
                "meldefrist", f"{len(ueberfaellig)} überfällige Meldefrist(en)",
                f"Meldung an die zuständige Stelle nachholen und dokumentieren ({stufen})",
                "meldungen", wirkung=_WIRKUNG_ROT, ref="Art. 14"))
        if laufend:
            stufen = "; ".join(f"{e['titel'] or 'Meldung'} — {e['stufe']} bis {e['due_at']}"
                               for e in laufend[:5])
            punkte.append(_punkt(
                "meldefrist", f"{len(laufend)} laufende Meldefrist(en) zum Release-Zeitpunkt",
                f"Frist vor der Veröffentlichung bedienen ({stufen})",
                "meldungen", ref="Art. 14"))
        if unbestimmt:
            # Die Frist läuft nicht, weil ihr Anker fehlt (Maßnahme verfügbar ab
            # bzw. Einreichung der 72-h-Meldung). Das ist keine Pflichtverletzung
            # — aber die Akte sagt dann auch nicht, wann die Pflicht beginnt.
            stufen = "; ".join(f"{e['titel'] or 'Meldung'} — {e['stufe']}"
                               for e in unbestimmt[:5])
            punkte.append(_punkt(
                "meldefrist", f"{len(unbestimmt)} Abschlussfrist(en) ohne Fristbeginn",
                "Zeitpunkt erfassen, ab dem die Frist läuft — solange er fehlt, ist "
                f"nicht bestimmbar, wann der Abschlussbericht fällig ist ({stufen})",
                "meldungen", ref="Art. 14"))
        for titel in unlesbar:
            punkte.append(_punkt(
                "meldefrist", f"Meldefristen der Meldung '{titel}' ungeprüft",
                "Erkennungszeitpunkt (erkannt_am) ist nicht lesbar — Frist kann nicht "
                "berechnet werden",
                "meldungen", ungeprueft=True))
    except Exception as exc:  # noqa: BLE001
        befunde["meldefristen"] = None
        befunde["ueberfaellige_meldungen"] = None
        befunde["laufende_meldefristen"] = None
        befunde["unbestimmte_meldefristen"] = None
        punkte.append(_ungeprueft("meldefrist", "Meldefristen ungeprüft", "meldungen", exc))


def _check_vuln_handling(projekt_name: str, version: str,
                         befunde: dict[str, Any], punkte: list[dict[str, Any]]) -> None:
    """Anhang I Teil II — Schwachstellenbehandlung dokumentiert.

    Quelle ist ``cra_psirt`` (#1745 nennt die Tabelle ``cra_vuln_handling``; die
    genannten Felder ``disclosure_policy_url``/``psirt_contacts``/``security_md_url``
    liegen tatsächlich dort). Eine SECURITY.md zählt wie eine Disclosure-Policy —
    beide beantworten dieselbe Pflicht: Wohin melden Dritte eine Schwachstelle?

    Dieselbe Überlegung gilt seit #1796 für den Kontakt: Der **Intake-Kanal**
    zählt mit (``cra.psirt.kontakte``). Vorher verlangte der Punkt ein Feld, das
    die Oberfläche nicht anbot, und las an der Adresse vorbei, die daneben
    stand — ein Prüfpunkt, der sich nicht erfüllen lässt, wird nicht gründlicher
    beantwortet, sondern ignoriert.
    """
    try:
        from cra.db import load_psirt
        from cra.psirt import kontakte as psirt_kontakte
        p = load_psirt(CRA_DB, projekt_name) or {}
        policy = (str(p.get("disclosure_policy_url") or "").strip()
                  or str(p.get("security_md_url") or "").strip())
        kontakte = psirt_kontakte(p)
        befunde["vuln_handling"] = {"policy_url": bool(policy),
                                    "psirt_kontakte": len(kontakte)}
        fehlt = []
        if not policy:
            fehlt.append("Disclosure-Policy- oder SECURITY.md-URL")
        if not kontakte:
            fehlt.append("PSIRT-Kontakt oder Intake-Kanal (C2)")
        if fehlt:
            punkte.append(_punkt(
                "vuln_handling", "Schwachstellenbehandlung nicht vollständig dokumentiert",
                "fehlt: " + ", ".join(fehlt),
                "pflichtdoku", ref="Anhang I Teil II"))
    except Exception as exc:  # noqa: BLE001
        befunde["vuln_handling"] = None
        punkte.append(_ungeprueft("vuln_handling", "Schwachstellenbehandlung ungeprüft",
                                  "pflichtdoku", exc))


# Reihenfolge = Reihenfolge im Panel. Jede Prüfung kapselt ihre Fehler selbst, damit
# ein Ausfall die folgenden Prüfungen nicht mitnimmt.
def _check_neubewertung(projekt_name: str, version: str,
                        befunde: dict[str, Any], punkte: list[dict[str, Any]]) -> None:
    """#1755 — Wesentliche Änderung (Art. 3 Nr. 30) zieht eine Neubewertung nach.

    Die vier Punkte wirken **rot**, nicht ``bedingt``: Eine wesentliche Änderung
    ohne wiederholte Konformitätsbewertung ist eine Nicht-Konformität und keine
    Lücke in der Akte. Das ist der einzige Ort in Phase 2, an dem ein offener
    Punkt das Release wirklich stoppt — und so soll es sein.

    Zusätzlich wird für die Risikoabschätzung **gerechnet**, ob in der
    verknüpften Risikobewertung seit Beginn des Vorgangs etwas passiert ist.
    Das ersetzt die Aussage des Menschen nicht (eine Änderung ohne neue Risiken
    ist möglich), aber es macht den Unterschied sichtbar zwischen „geprüft und
    nichts gefunden" und „niemand hat nachgesehen".
    """
    from cra import konformitaet_db as kdb
    from cra import release_checkliste as rc

    rec = _gc.merke(f"konf:{CRA_DB}:{projekt_name}:{version or chr(39)}",
                     lambda: kdb.get_konformitaet(CRA_DB, projekt_name,
                                                  version)) or {}
    wesentlich = str(rec.get("wesentliche_aenderung") or "")
    befunde["wesentliche_aenderung"] = wesentlich or None
    if wesentlich != "ja":
        # Ohne wesentliche Änderung gibt es nichts nachzubewerten. Die Frage
        # selbst ist ein `entscheidung`-Punkt und wird dort eingefordert.
        return

    stand = rec.get("release_checkliste") or {}
    offen = [i for i in rc.KATALOG if i.art == "neubewertung"
             and str((stand.get(i.id) or {}).get("status") or "offen") == "offen"]
    befunde["neubewertung_offen"] = [i.id for i in offen]
    for item in offen:
        punkte.append(_punkt(
            "neubewertung", f"Neubewertung offen: {item.label}",
            "wesentliche Änderung erklärt — diesen Punkt bearbeiten und begründen",
            item.link or "releases", wirkung=_WIRKUNG_ROT, ref=item.rechtsbezug))

    # Gerechneter Hinweis zur Risikoabschätzung.
    projekt = {}
    try:
        from cra.db import load_projekt
        projekt = _gc.merke(f"projekt:{CRA_DB}:{projekt_name}", lambda: load_projekt(CRA_DB, projekt_name)) or {}
    except Exception as exc:  # noqa: BLE001
        punkte.append(_ungeprueft("neubewertung",
                                  "Verknüpfte Risikobewertung ungeprüft", "releases", exc))
        return
    meta = projekt.get("meta") if isinstance(projekt.get("meta"), dict) else {}
    rb_name = str((meta or {}).get("linked_risk_projekt") or "").strip()
    if not rb_name:
        befunde["rb_neue_risiken"] = None
        # Zwei verschiedene Lagen, und sie verdienen verschiedene Farben:
        #   • Der Punkt ist noch offen und es gibt keine Risikobewertung → der
        #     Neubewertung fehlt die Grundlage, auf die Art. 13 verweist: rot.
        #   • Jemand hat die Neubewertung ausdrücklich erklärt, nur ist keine
        #     Risikobewertung verknüpft → die Aussage steht, der Nachweis zeigt
        #     auf nichts. Das ist ein Nachweismangel, keine Nicht-Konformität:
        #     bedingt. Wer seine Risikoabschätzung außerhalb der Suite führt,
        #     wird sonst nie grün — und das Werkzeug hätte über die Arbeitsweise
        #     entschieden statt über die Konformität.
        risiko_offen = any(i.id == "neubewertung_risikobewertung" for i in offen)
        punkte.append(_punkt(
            "neubewertung", "Keine Risikobewertung verknüpft",
            ("Art. 13 verweist auf die Risikoabschätzung — ohne verknüpftes "
             "Projekt fehlt die Grundlage der Neubewertung")
            if risiko_offen else
            ("Neubewertung erklärt, aber keine Risikobewertung verknüpft — der "
             "Nachweis zeigt auf kein Projekt"),
            "releases",
            wirkung=_WIRKUNG_ROT if risiko_offen else _WIRKUNG_BEDINGT,
            ref="Art. 13 Abs. 1"))
        return

    seit = str(rec.get("created_at") or "")
    try:
        from risikobewertung.db import load_risiken
        neue = [r for r in _gc.merke(f"risiken:{RB_DB}:{rb_name}", lambda: load_risiken(RB_DB, rb_name))
                if str(r.get("updated_at") or r.get("created_at") or "") > seit]
        befunde["rb_neue_risiken"] = len(neue)
        befunde["rb_projekt"] = rb_name
    except Exception as exc:  # noqa: BLE001
        befunde["rb_neue_risiken"] = None
        punkte.append(_ungeprueft("neubewertung",
                                  "Verknüpfte Risikobewertung ungeprüft", "releases", exc))


def _check_ki_pruefung(projekt_name: str, version: str,
                       befunde: dict[str, Any], punkte: list[dict[str, Any]]) -> None:
    """#1765 — Steht hinter jeder KI-Bewertung ein Mensch?

    Seit v8.0.0 trägt der gespeicherte Text die Kennzeichnung nicht mehr; sie
    steht in ``shared/ki_herkunft``, zusammen mit der Angabe, wer sie geprüft
    hat. Damit ist die Frage erstmals **beantwortbar** — und sie gehört hierher:
    Eine EU-Konformitätserklärung ist die Aussage eines Herstellers, nicht die
    Ausgabe eines Modells.

    **Wirkung bedingt, nicht rot.** Zwei Gründe. Erstens trägt den Vorgang die
    Freigabe durch einen Menschen (Vier-Augen-Prinzip, #1743); die Aussage ist
    also nicht unbeaufsichtigt. Zweitens ist ein ungeprüfter Entwurf ein Mangel
    in der **Nachweiskette**, keine Eigenschaft des Produkts — rot ist für
    Nicht-Konformität reserviert.

    Was ungeprüft bleibt, wird dafür **nicht gedruckt**: Die Berichte für
    Kunden und die Konformitätsunterlagen lassen solche Inhalte weg
    (``cra/kundenfassung.py``, ``cra/konformitaet_report.py``). Beides
    zusammen ist die Regel: Das Release ist nicht blockiert, aber ein
    ungeprüfter Entwurf wird nirgends als geprüfte Aussage ausgegeben.
    """
    from shared import ki_herkunft

    offen: list[str] = []
    for art in ("requirement", "owasp"):
        for objekt_id, st in ki_herkunft.fuer_projekt("cra", projekt_name, art).items():
            if not st.get("geprueft"):
                offen.append(f"{art}:{objekt_id}")
    befunde["ki_ungeprueft"] = len(offen)
    befunde["ki_ungeprueft_ids"] = sorted(offen)[:20]
    if not offen:
        return
    punkte.append(_punkt(
        "ki_pruefung",
        f"{len(offen)} KI-Bewertung(en) fachlich nicht geprüft",
        "im Anforderungsregister je Eintrag „Fachlich geprüft“ bestätigen — "
        "ungeprüfte Entwürfe werden nicht in die Nachweise übernommen",
        "anforderungen", ref="AI Act Art. 14 (menschliche Aufsicht)", phase="produkt"))


def _check_akzeptanz_verknuepfung(rb_name: str, akzeptanzen: dict[str, dict],
                                  punkte: list[dict[str, Any]]) -> list[str]:
    """#1941 — zwei Quellen für dieselbe Beziehung, und sie laufen auseinander.

    Eine akzeptierte Abweichung hängt auf **zwei** Wegen an ihrer Anforderung:

    * ``felder._source_id == "cra:requirement:<ID>"`` im Risiko — das liest
      ``_accepted_gap_for``, und **nur** das entscheidet, ob die Anforderung als
      *begründet akzeptiert* statt *offen* zählt.
    * eine Zeile in ``risk_requirement_links`` — das zeigt die Maske, und das
      entfernt der Knopf „lösen".

    Aus dem Betrieb: Der Anwender wollte vier Akzeptanzen loswerden, fand an der
    Anforderung keinen Rückweg (der „akzeptieren"-Knopf verschwindet, sobald
    akzeptiert ist) und löste die Verknüpfungen. Gemessen danach: Verknüpfungen
    weg, und das Gate meldete ``IMPL-06`` weiter als ``begruendet`` mit dem
    Grund „Schulung nicht notwendig, da keine Anwender".

    **Das ist schlechter als vorher.** Eine falsche Begründung, die das Gate
    trägt, ist für einen Prüfer schon ein Problem; eine, die es trägt und an der
    Anforderung nicht mehr zu sehen ist, lässt sich nicht einmal mehr finden.

    Wirkung **bedingt**, und die Richtung ist bewusst so: Die Akzeptanz wird
    *nicht* stillschweigend entwertet. Sie zu verwerfen, weil eine Zeile in
    einer Anzeigetabelle fehlt, wäre dieselbe Art stiller Entscheidung — nur in
    die andere Richtung. Der Widerspruch wird **benannt**, und die Auflösung
    bleibt bei dem Menschen, der die Begründung getragen hat.
    """
    if not rb_name or not akzeptanzen:
        return []
    try:
        from shared import risk_req_links
        links = risk_req_links.list_for_project(RB_DB, rb_projekt_name=rb_name)
    except Exception:  # noqa: BLE001
        # #1751: Was nicht geprüft werden konnte, gilt nicht als erfüllt — aber
        # ein nicht lesbares Register macht aus einer vorhandenen Akzeptanz
        # keinen Widerspruch. Hier ist Schweigen richtig, weil die *Aussage*
        # fehlt und nicht der Nachweis.
        return []
    verknuepft = {(str(getattr(li, "modul", "") or "cra"),
                   str(getattr(li, "object_kind", "") or "requirement"),
                   str(getattr(li, "anforderung_id", "") or ""),
                   int(getattr(li, "risk_id", 0) or 0)) for li in links}

    ohne = sorted(str(rid) for rid, risiko in akzeptanzen.items()
                  if ("cra", "requirement", str(rid),
                      int(risiko.get("id") or 0)) not in verknuepft)
    if not ohne:
        return []
    punkte.append(_punkt(
        "akzeptanz_verknuepfung",
        f"{len(ohne)} begründete Abweichung(en) ohne Verknüpfung an der Anforderung: "
        + ", ".join(sorted(ohne)[:6]),
        "Die Akzeptanz zählt weiter, ist an der Anforderung aber nicht mehr zu "
        "sehen. Entweder das Risiko erneut verknüpfen oder die Akzeptanz über "
        "„↩️ zurücknehmen“ im Risiko-Editor aufheben — das Lösen der "
        "Verknüpfung allein hebt sie nicht auf",
        "anforderungen", ref="Art. 13 Abs. 2 und 3 (risikobasierte Begründung)", phase="produkt"))
    return ohne


def _check_akzeptanz_nicht_gelesen(rb_name: str, risiken: dict[int, dict],
                                   punkte: list[dict[str, Any]]) -> list[str]:
    """#1965 — die Gegenrichtung zu :func:`_check_akzeptanz_verknuepfung`.

    Dort fehlt die Verknüpfung zu einer Akzeptanz, die das Gate zählt. Hier ist
    es umgekehrt: Die Verknüpfung ist da, das Risiko ist begründet akzeptiert —
    und das Gate liest es **nicht**, weil die Herkunft des Risikos auf etwas
    anderes zeigt (ein CVE, ein Threat-Model oder die Nichterfüllung einer
    *anderen* Anforderung). ``felder`` hält genau eine Herkunft, die
    Verknüpfung ist n:m.

    Seit #1965 schreibt ``shared/req_risks.link_risk`` die Herkunft beim
    Verknüpfen mit, **wenn der Platz frei ist**. Er ist es nicht immer, und
    genau dann entsteht der stille Verlust, den dieser Punkt benennt: Der
    Anwender sieht an der Anforderung ein akzeptiertes Risiko und im Gate einen
    offenen Punkt, ohne dass etwas fehlschlägt.

    Wirkung **bedingt** und bewusst kein Katalog-Punkt (wie der Nachbar
    darüber und ``ki_pruefung``): Was er zu sagen hat, steht in
    ``offene_punkte`` — das liest das Panel wie der Vorgangsbericht.

    Gelesen wird die Tabelle nur, wenn es überhaupt eine begründete Akzeptanz
    gibt. Ein Prüfpunkt, der jedes Projekt anfasst, trifft keines
    (#1774/#1877).
    """
    from shared.req_risks import quell_id, traegt_begruendete_abweichung
    if not rb_name or not risiken:
        return []
    kandidaten = {rid: r for rid, r in risiken.items() if traegt_begruendete_abweichung(r)}
    if not kandidaten:
        return []
    try:
        from shared import risk_req_links
        links = risk_req_links.list_for_project(RB_DB, rb_projekt_name=rb_name)
    except Exception:  # noqa: BLE001
        # Wie beim Nachbarn: Ohne Register fehlt die *Aussage* und nicht der
        # Nachweis — eine behauptete Widersprüchlichkeit wäre hier schlimmer
        # als Schweigen. Dieser Punkt macht nichts grün, sein Ausfall kann
        # also nichts durchwinken (#1751).
        return []
    stumm: list[str] = []
    for li in links:
        if str(getattr(li, "modul", "") or "cra") != "cra":
            continue
        if str(getattr(li, "object_kind", "") or "requirement") != "requirement":
            continue
        req = str(getattr(li, "anforderung_id", "") or "")
        risiko = kandidaten.get(int(getattr(li, "risk_id", 0) or 0))
        if not req or not risiko:
            continue
        felder = risiko.get("felder") if isinstance(risiko.get("felder"), dict) else {}
        if str(felder.get("_source_id") or "") == quell_id("cra", "requirement", req):
            continue        # genau der Normalfall — das Gate liest sie
        stumm.append(req)
    stumm = sorted(set(stumm))
    if not stumm:
        return []
    punkte.append(_punkt(
        "akzeptanz_nicht_gelesen",
        f"{len(stumm)} Anforderung(en) mit akzeptiertem, aber nicht angerechnetem "
        f"Risiko: " + ", ".join(stumm[:6]),
        "Das verknüpfte Risiko ist begründet akzeptiert, trägt seine Herkunft "
        "aber woanders (CVE, Threat-Model oder eine andere Anforderung) — das "
        "Konformitäts-Gate liest die Akzeptanz dort und nicht hier. Für diese "
        "Anforderung ein eigenes Risiko „Nichterfüllung …“ ausweisen und "
        "akzeptieren",
        "anforderungen", ref="Art. 13 Abs. 2 und 3 (risikobasierte Begründung)", phase="produkt"))
    return stumm


def _check_update_zusagen(projekt_name: str, version: str,
                          befunde: dict[str, Any], punkte: list[dict[str, Any]]) -> None:
    """#1762 — die zwei Zusagen zu Sicherheitsupdates und der Kaufhinweis.

    Drei Angaben, die der Kunde bekommt und auf die er sich verlassen soll:
    Sicherheitsupdates sind **kostenlos**, sie kommen **getrennt** von
    Funktionsupdates (wer sicher bleiben will, muss keine Funktionsänderung
    übernehmen), und das **Support-Ende ist vor dem Kauf einsehbar**.

    **Stelle unsicher.** Das Issue verortet die ersten beiden Zusagen bei
    Art. 13 Abs. 12-14, den Kaufhinweis bei Abs. 16 — beide Angaben sind in
    diesem Repo nicht am Verordnungstext nachgeprüft worden (und in #1763 sind
    widersprüchliche Artikelzitate aufgefallen). Hier steht deshalb bewusst
    „Art. 13 (Stelle nicht geprüft)" und keine erfundene Absatznummer: Der
    Prüfpunkt trägt auch ohne sie, falsch zitiert trägt er nicht.

    **Wirkung bedingt, nicht rot.** Was fehlt, ist die *dokumentierte* Zusage —
    ein Mangel der Angaben nach Anhang II und damit der Nachweiskette. Dass ein
    Hersteller tatsächlich für Sicherheitsupdates Geld verlangt, wäre eine
    Nicht-Konformität; das kann dieses Register nicht wissen, und es soll keine
    Behauptung über Tatsachen aufstellen, die es nicht erhebt.

    Geprüft wird bei jedem Release, weil die Angaben mit jeder in Verkehr
    gebrachten Fassung erneut beim Kunden landen.
    """
    ref = "Art. 13 (Stelle nicht geprüft, siehe Docstring)"
    try:
        from cra.db import load_support_period
        sp = _gc.merke(f"support:{CRA_DB}:{projekt_name}",
              lambda: load_support_period(CRA_DB, projekt_name)) or {}
        kostenlos = bool(sp.get("sicherheitsupdates_kostenlos"))
        getrennt = bool(sp.get("kanaele_getrennt"))
        sec_kanal = str(sp.get("sicherheitsupdate_kanal") or "").strip()
        kaufhinweis_url = str(sp.get("support_end_kaufhinweis_url") or "").strip()
        kaufhinweis_nw = str(sp.get("support_end_kaufhinweis_nachweis") or "").strip()
        befunde["update_zusagen"] = {
            "kostenlos": kostenlos, "getrennt": getrennt,
            "sicherheitsupdate_kanal": sec_kanal,
            "funktionsupdate_kanal": str(sp.get("funktionsupdate_kanal") or "").strip(),
            "nachweis": str(sp.get("update_zusagen_nachweis") or "").strip(),
        }
        befunde["update_zusagen_fehlen"] = not (kostenlos and getrennt and sec_kanal)
        befunde["kaufhinweis_fehlt"] = not (kaufhinweis_url or kaufhinweis_nw)

        if not kostenlos:
            punkte.append(_punkt(
                "update_zusage", "Zusage fehlt: Sicherheitsupdates kostenlos",
                "Im Unterstützungszeitraum (C4) bestätigen, dass Sicherheitsupdates "
                "ohne Entgelt bereitgestellt werden — und festhalten, wo diese Zusage "
                "gegenüber dem Kunden steht",
                "pflichtdoku", ref=ref))
        if not getrennt or not sec_kanal:
            punkte.append(_punkt(
                "update_zusage",
                "Sicherheits- und Funktionsupdates nicht getrennt ausgewiesen",
                "Eigenen Kanal für Sicherheitsupdates benennen und bestätigen, dass "
                "er ohne Funktionsupdates bezogen werden kann — ein einziges "
                "Freitextfeld für beide Kanäle lässt die Trennung offen",
                "pflichtdoku", ref=ref))
        if befunde["kaufhinweis_fehlt"]:
            punkte.append(_punkt(
                "update_zusage", "Support-Ende beim Kauf nicht nachweisbar sichtbar",
                "Adresse erfassen, unter der das Support-Ende vor dem Kauf einsehbar "
                "ist (oder den Nachweis beschreiben) — ein intern bekanntes "
                "Support-Ende hilft dem Käufer nicht",
                "pflichtdoku", ref=ref))
    except Exception as exc:  # noqa: BLE001
        befunde["update_zusagen"] = None
        befunde["update_zusagen_fehlen"] = None
        befunde["kaufhinweis_fehlt"] = None
        punkte.append(_ungeprueft("update_zusage", "Update-Zusagen ungeprüft",
                                  "pflichtdoku", exc))


def _check_aufbewahrungsfristen(projekt_name: str, version: str,
                                befunde: dict[str, Any],
                                punkte: list[dict[str, Any]]) -> None:
    """#1762 — laufen die Aufbewahrungs- und Update-Verfügbarkeitsfristen?

    Die Fristen wurden bisher gerechnet und angezeigt, aber nicht überwacht.
    Eine 2035 ablaufende Aufbewahrungsfrist fällt niemandem auf — und wer sie
    nicht kennt, wirft die Akte 2030 weg. Die Uhr steht in
    ``cra/fristenuhr.py`` (tagesgenau und mit absoluten Vorlaufzeiten; die
    Anteils-Ampel aus ``cra/deadlines.py`` passt auf Zehnjahresfristen nicht).

    **Wirkung bedingt, nie rot** — und das ist hier keine Milde, sondern die
    Logik der Fristen: Es sind **endende Pflichten**. Läuft die
    Aufbewahrungsfrist ab, darf die Akte weg; das ist kein Versäumnis. Zwei
    Dinge sind trotzdem Mängel der Nachweiskette:

    - Die Fristen sind **nicht bestimmbar** (kein Markteintritt erfasst) — dann
      weiß niemand, wie lange die Akte zu halten ist.
    - Eine Frist ist **verstrichen**, während dieses Release als konform
      ausgewiesen werden soll: Dann passt der erfasste Markteintritt nicht zur
      aktuellen Fassung, denn für sie laufen die Pflichten ab ihrem eigenen
      Inverkehrbringen.
    """
    try:
        from cra import fristenuhr
        uhr = fristenuhr.fristen_fuer_projekt(CRA_DB, projekt_name)
        befunde["aufbewahrung"] = {
            "schlechteste_ampel": uhr["schlechteste_ampel"],
            "naechste": uhr["naechste"],
            "verstrichen": uhr["verstrichen"],
            "unbestimmbar": uhr["unbestimmbar"],
            "fristen": uhr["fristen"],
        }
        befunde["aufbewahrungsfristen_unbestimmbar"] = not uhr["berechenbar"]
        if not uhr["berechenbar"]:
            punkte.append(_punkt(
                "aufbewahrung",
                "Aufbewahrungs- und Update-Verfügbarkeitsfristen nicht bestimmbar",
                "Markteintritt im Unterstützungszeitraum (C4) erfassen — daraus "
                "werden die Fristen für technische Dokumentation, "
                "EU-Konformitätserklärung und Update-Verfügbarkeit berechnet",
                "pflichtdoku", ref="Art. 13 Abs. 9/13 (Zitat des Repos)"))
            return
        for f in uhr["fristen"]:
            if f["verstrichen"]:
                punkte.append(_punkt(
                    "aufbewahrung",
                    f"Frist verstrichen: {f['label']} (seit {f['datum']})",
                    "prüfen, ob der erfasste Markteintritt noch zur aktuellen "
                    "Fassung passt — Aufbewahrungs- und Update-Pflichten laufen ab "
                    "dem Inverkehrbringen der jeweiligen Fassung",
                    "pflichtdoku", ref=f["ref"]))
    except Exception as exc:  # noqa: BLE001
        befunde["aufbewahrung"] = None
        befunde["aufbewahrungsfristen_unbestimmbar"] = None
        punkte.append(_ungeprueft("aufbewahrung", "Aufbewahrungsfristen ungeprüft",
                                  "pflichtdoku", exc))


def _check_marktaufsicht(projekt_name: str, version: str,
                         befunde: dict[str, Any], punkte: list[dict[str, Any]]) -> None:
    """#1762 — offene und versäumte Vorgänge der Marktüberwachung (Art. 52-56).

    **Wirkung rot bei versäumter Frist** — dieselbe Kategorie wie die versäumte
    Meldefrist aus Art. 14, und aus demselben Grund: Eine von der Behörde
    gesetzte Frist, die unbeantwortet verstreicht, ist eine Pflichtverletzung
    gegenüber der Behörde, kein Nachweismangel. Ein Release in diesem Zustand
    als CRA-konform auszuweisen, wäre genau die Aussage, die gerade bestritten
    wird.

    Ein **laufender** Vorgang ist dagegen nur ein Signal (``bedingt``):
    Auskunftsverlangen und Prüfungen sind Normalbetrieb, und ein Release während
    eines laufenden Vorgangs ist weder verboten noch verdächtig — es soll nur
    nicht unbemerkt bleiben.
    """
    try:
        from cra import marktueberwachung_db as mdb
        u = mdb.uebersicht(CRA_DB, projekt_name)
        befunde["marktaufsicht"] = u
        befunde["marktaufsicht_versaeumt"] = int(u["versaeumt"])
        for v in u["versaeumte_vorgaenge"]:
            kennung = v.get("aktenzeichen") or f"#{v['id']}"
            punkte.append(_punkt(
                "marktaufsicht",
                f"Behördenfrist versäumt: {kennung} ({v.get('behoerde_name') or 'Behörde'}), "
                f"fällig war {v.get('frist_am')}",
                "Vorgang beantworten und die bereitgestellten Unterlagen im "
                "Marktüberwachungs-Register festhalten — oder, wenn beantwortet "
                "wurde, den Stand dort nachtragen",
                "korrektur", wirkung=_WIRKUNG_ROT, ref="Art. 52-56"))
        laufend_offen = int(u["laufend"]) - int(u["versaeumt"])
        if laufend_offen > 0:
            punkte.append(_punkt(
                "marktaufsicht",
                f"{laufend_offen} laufender Vorgang der Marktüberwachung",
                "Stand und Frist prüfen, bevor das Release als konform "
                "ausgewiesen wird",
                "korrektur", ref="Art. 52-56"))
    except Exception as exc:  # noqa: BLE001
        befunde["marktaufsicht"] = None
        befunde["marktaufsicht_versaeumt"] = None
        punkte.append(_ungeprueft("marktaufsicht",
                                  "Vorgänge der Marktüberwachung ungeprüft",
                                  "korrektur", exc))


def _check_sicherheitstests(projekt_name: str, version: str,
                            befunde: dict[str, Any],
                            punkte: list[dict[str, Any]]) -> None:
    """Anhang I Teil II Nr. 3 — regelmäßig und wirksam testen (#1824).

    Bis v8.0.12 prüfte das Gate fünfzehn Punkte und **keiner** davon diese
    Pflicht. Der Testbericht war ein Haken in der Anhang-VII-Beleg-Matrix:
    vorhanden oder nicht. Ob er den ausgelieferten Stand überhaupt noch
    beschreibt, rechnete niemand — von den drei Wörtern der Vorschrift war
    damit eines abgebildet und zwei nicht.

    **Gerechnet, nicht gefragt.** Die Anwendung kennt die Nachweise (sie stehen
    in ihrer eigenen Akte), ihre Daten und die Release-Historie. Ein
    ``entscheidung``-Punkt wäre hier genau der Sammelhaken, vor dem der
    Dateikopf von ``cra/release_checkliste.py`` warnt.

    **Was wirkt wie.** Alle Befunde wirken ``bedingt`` — fehlender Nachweis,
    überholter Nachweis, zu alter Nachweis und der erklärte Verzicht. Sie sagen
    „die Akte belegt die Regelmäßigkeit nicht", nicht „das Produkt ist nicht
    konform". **Rot** ist genau ein Fall: ein schwerer offener Befund aus dem
    eigenen Testbericht, den das Schwachstellenregister nicht kennt — dann weiß
    die Akte von einer Schwachstelle und keine andere Prüfung sieht sie.

    **Offene Befunde meldet dieser Punkt nicht noch einmal.** Pentest-Befunde
    landen über ``pentest/verknuepfung.py`` als ``cra_vuln`` mit
    ``source='pentest'`` und werden von ``offene_kritische_schwachstellen``
    bereits rot gemeldet. Zwei Prüfpunkte für denselben Sachverhalt wären zwei
    Wahrheiten (#1726/#1727/#1776); hier steht die Zahl deshalb nur in den
    Befunden und im Hinweistext.
    """
    from cra import sicherheitstests as st

    b = st.befund(CRA_DB, projekt_name, str(version or ""))
    befunde["sicherheitstests"] = {
        "art": b["art"], "art_label": b["art_label"],
        "nachweis_count": b["nachweis_count"], "juengster": b["juengster"],
        "alter_tage": b["alter_tage"], "bezug": b["bezug"],
        "verzicht": b["verzicht"], "offene_befunde": b["offene_befunde"],
        "nachweise": b["nachweise"][:10],
        # #2298: Welcher Nachweis belegt diese Fassung (genau/vorab)?
        "fassung_beleg": b.get("fassung_beleg"),
    }
    befunde["sicherheitstests_mangel"] = [m["id"] for m in b["maengel"]]
    for m in b["maengel"]:
        hinweis = m["hinweis"]
        if m["id"] != "befunde_nicht_im_register" and b["offene_befunde"]:
            # Kein zweiter Befund, nur der Verweis: Die Zahl steht hier, damit
            # der Anwender den Zusammenhang sieht — gemeldet (und rot) wird sie
            # bei den offenen kritischen Schwachstellen.
            hinweis += (f" · Hinweis: {b['offene_befunde']} schwere(r) offene(r) "
                        "Befund(e) aus Testberichten — gemeldet unter „offene "
                        "kritische/hohe Schwachstellen“")
        punkte.append(_punkt("sicherheitstests", m["text"], hinweis,
                             "konformitaet",
                             wirkung=(_WIRKUNG_ROT if m["wirkung"] == "rot"
                                      else _WIRKUNG_BEDINGT),
                             ref="Anhang I Teil II Nr. 3, Anhang VII Nr. 6"))


def _check_release_art(projekt_name: str, version: str,
                       befunde: dict[str, Any], punkte: list[dict[str, Any]]) -> None:
    """#1793 — Die erklärte Art des Releases gegen die eigene Akte rechnen.

    Die Art (Sicherheitsupdate · Funktionsupdate · wesentliche Änderung) nimmt
    dem Anwender bei jedem Sicherheitsupdate das Neuschreiben derselben
    Begründung ab. Damit das keine Abkürzung an der Sache vorbei wird, prüft
    diese Stelle, ob die Erklärung zu dem passt, was in der Akte steht.

    **Die Zahlen werden hier nicht neu gerechnet**, sondern aus ``befunde``
    gelesen — ``behobene_in_version`` setzt :func:`_check_advisories`, die neu
    aufgenommenen Komponenten :func:`_check_fremdkomponenten`. Beide laufen
    vorher (siehe ``_RELEASE_CHECKS``). Ein zweiter Rechenweg für dieselbe Zahl
    wären zwei Wahrheiten, und die Abweichung fiele erst auf, wenn jemand die
    beiden Stellen nebeneinanderlegt (die Lehre aus #1726/#1727).

    Wirkung **bedingt**: Die Befunde sagen „das sieht nicht zusammen aus", nicht
    „das Produkt ist nicht konform". Rot bleibt der Nicht-Konformität
    vorbehalten.
    """
    from cra import konformitaet_db as kdb
    from cra import release_art as ra

    rec = _gc.merke(f"konf:{CRA_DB}:{projekt_name}:{version or chr(39)}",
                     lambda: kdb.get_konformitaet(CRA_DB, projekt_name,
                                                  version)) or {}
    art = str(rec.get("release_art") or "")
    befunde["release_art"] = art or None

    komp = befunde.get("fremdkomponenten")
    neue = komp.get("neu") if isinstance(komp, dict) else None
    # Bei der Erstbewertung ist **jede** Komponente neu — daraus folgt nichts
    # über die Art des Releases, und der Befund wäre beim ersten Release jedes
    # Produkts falsch positiv.
    if isinstance(komp, dict) and komp.get("erstbewertung"):
        neue = None

    if not art:
        # #2080: Ohne erklärte Art gibt ``ra.widersprueche`` eine leere Liste
        # zurück (``art not in ARTEN`` → ``[]``), und daraus machte
        # ``release_bericht._aus_liste`` „erfüllt — die erklärte Art des Releases
        # passt zur Akte". Betroffen war **jeder Bestandsvorgang vor #1793**.
        # Das ``ReleasesPanel`` hatte für genau diesen Fall längst einen eigenen
        # Zweig („Keine Art erklärt — ohne Erklärung ist kein Abgleich
        # möglich"): Dieselbe Zeile derselben Checkliste behauptete in zwei
        # Lesern Verschiedenes, und die Dokument-Fassung ist die, die ein Prüfer
        # behält.
        befunde["release_art_widersprueche"] = None
        return

    widersprueche = ra.widersprueche(
        art,
        wesentliche_aenderung=str(rec.get("wesentliche_aenderung") or ""),
        neue_komponenten=neue,
        behobene_schwachstellen=befunde.get("behobene_in_version"))
    befunde["release_art_widersprueche"] = [w["id"] for w in widersprueche]
    for w in widersprueche:
        punkte.append(_punkt("release_art", w["text"], w["hinweis"],
                             "releases", ref=w["rechtsbezug"]))


def _check_normen(projekt_name: str, version: str,
                  befunde: dict[str, Any],
                  punkte: list[dict[str, Any]]) -> None:
    """Anhang V Nr. 6 — die Angabe muss zum Bewertungsweg passen (#1884).

    Zwei Befunde, beide ``bedingt``:

    **Erstens, Nr. 6 ohne Aussage.** Die Angabe ist keine Pflichtangabe (zur
    CRA gibt es keine harmonisierten Normen), aber Anhang V will entweder die
    Fundstellen der angewandten Normen — oder, wenn keine angewandt wurden, die
    Spezifikationen, mit denen Anhang I nachgewiesen wurde. Im Dokument stand
    dafür bis v8.2.2 ein Gedankenstrich; der sagt weder das eine noch das
    andere.

    **Zweitens, der Widerspruch zum Weg.** ``cra/requirements.py`` nennt für
    ``important_i`` den Weg **A** nur „bei vollständiger Anwendung
    harmonisierter Normen, gemeinsamer Spezifikationen oder eines europäischen
    Cybersicherheits-Zertifizierungsschemas". Die Erklärung „keine
    harmonisierten Normen angewandt" und ein Weg, der genau das voraussetzt,
    widersprechen sich.

    **Warum ``bedingt`` und nicht rot:** Die Bedingung des Wegs ist nach
    Art. 32 Abs. 2 mit harmonisierten Normen **oder** gemeinsamen
    Spezifikationen **oder** einem Zertifikat erfüllbar. Ob die genannten
    Spezifikationen „gemeinsame Spezifikationen" im Sinne des Art. 27 Abs. 2
    sind, entscheidet nicht diese Anwendung — sie kann nur sagen, dass die
    Angabe in der Erklärung und der gewählte Weg zusammen erklärt werden
    müssen. Rot bleibt der Nicht-Konformität vorbehalten (#1765).
    """
    from cra import requirements as _r
    from cra.db import load_projekt
    from cra.doc_export import doc_daten

    d = doc_daten(CRA_DB, projekt_name, version or None)
    doc = d.get("doc") or {}
    normen = list(doc.get("normen") or [])
    verneint = bool(doc.get("keine_harmonisierten"))
    weg = str(d.get("bewertungsweg") or "")
    # Die strengere der beiden Klassen gilt (wie in `_bewertungsweg_befund`):
    # Sie liegt am Projekt und als Kopie im Record, und ein leeres Feld darf
    # die Prüfung nicht aufheben.
    klasse = _r.strengste_klasse(
        (d.get("record") or {}).get("produktklasse"),
        (_gc.merke(f"projekt:{CRA_DB}:{projekt_name}", lambda: load_projekt(CRA_DB, projekt_name)) or {}).get("produktklasse"))
    bedingung = _r.weg_bedingung(klasse, weg) if weg else ""

    # **Nur prüfen, wenn es eine Erklärung gibt.** Ist noch keine erfasst,
    # meldet das bereits ``doc_ausgestellt``; ein zweiter Punkt zur Nr. 6
    # träfe dann jedes Projekt, das noch nicht so weit ist — und eine Liste,
    # die bei allen anschlägt, trifft niemanden (#1774/#1877). Maßgeblich sind
    # Felder, die ``doc_daten`` **nicht** vorbelegt: Hersteller und Produktname
    # kommen aus den Stammdaten und wären kein Zeichen für eine Erfassung.
    erfasst = bool((d.get("record") or {}).get("doc_ausgestellt")) or any(
        str(doc.get(f) or "").strip()
        for f in ("gegenstand", "ort", "unterzeichner_name"))
    maengel: list[str] = []
    if not erfasst:
        befunde["normen"] = {"anzahl": len(normen), "keine_harmonisierten": verneint,
                             "weg": weg, "weg_bedingung": bedingung,
                             "erfasst": False}
        # #2076: Hier stand ``maengel`` (== ``[]``), und daraus machte
        # ``release_bericht._aus_liste`` „erfüllt — Anhang V Nr. 6 ist erklärt
        # und passt zum Bewertungsweg" in grüner Zelle, obwohl gar keine
        # Erklärung erfasst ist. ``normen.erfasst`` las **niemand** (geprüft
        # über ``cra/`` und ``frontend/src``). ``None`` heißt wie überall im
        # Gate „nicht geprüft".
        befunde["normen_widerspruch"] = None
        return
    if not verneint and not normen:
        maengel.append("normen_unbestimmt")
        punkte.append(_punkt(
            "normen_konsistent",
            "Anhang V Nr. 6 trägt keine Aussage zu angewandten Normen",
            "Die Erklärung braucht entweder die ausdrückliche Feststellung, "
            "dass keine harmonisierten Normen angewandt wurden, oder die "
            "Spezifikationen, mit denen Anhang I nachgewiesen wurde. Zu "
            "pflegen im Tab „✅ Konformität“ unter „Nr. 6 — Angewandte Normen "
            "und Spezifikationen“.",
            "konformitaet", wirkung=_WIRKUNG_BEDINGT,
            ref="Anhang V Nr. 6"))
    if verneint and not normen and bedingung:
        maengel.append("weg_verlangt_normen")
        punkte.append(_punkt(
            "normen_konsistent",
            f"Bewertungsweg {weg} setzt angewandte Normen voraus, die "
            "Erklärung nennt keine",
            f"Für die Produktklasse {_r.klasse_label(klasse)} gilt Modul {weg} "
            f"{bedingung}. Die Erklärung stellt fest, dass keine "
            "harmonisierten Normen angewandt wurden, und nennt auch keine "
            "Spezifikationen — beides zusammen ist nicht erklärbar.",
            "konformitaet", wirkung=_WIRKUNG_BEDINGT,
            ref=_r.weg_regel_referenz(klasse)))

    befunde["normen"] = {"anzahl": len(normen), "keine_harmonisierten": verneint,
                         "weg": weg, "weg_bedingung": bedingung,
                         "erfasst": True}
    befunde["normen_widerspruch"] = maengel


_RELEASE_CHECKS = (_check_bewertungsweg, _check_advisories, _check_sbom,
                   # #1761: direkt hinter der SBOM — die Komponentenliste ist
                   # ihr Inhalt, und die Upstream-Meldung hängt an ihr.
                   _check_fremdkomponenten, _check_komponenten_befunde,
                   _check_upstream_meldung,
                   _check_support_zeitraum, _check_meldefristen,
                   _check_vuln_handling, _check_neubewertung, _check_ki_pruefung,
                   # #1762
                   _check_update_zusagen, _check_aufbewahrungsfristen,
                   _check_marktaufsicht,
                   # #1824: Anhang I Teil II Nr. 3
                   _check_sicherheitstests,
                   # #1884: Anhang V Nr. 6 gegen den Bewertungsweg
                   _check_normen,
                   # #1793 zuletzt: liest die Zahlen, die _check_advisories und
                   # _check_fremdkomponenten vorher eingetragen haben.
                   _check_release_art)


def _release_punkte(projekt_name: str, version: str) -> tuple[list[dict[str, Any]],
                                                              dict[str, Any]]:
    """Alle Release-Prüfungen laufen lassen → (offene Punkte, gerechnete Befunde)."""
    punkte: list[dict[str, Any]] = []
    befunde: dict[str, Any] = {}
    for check in _RELEASE_CHECKS:
        try:
            check(projekt_name, version, befunde, punkte)
        except Exception as exc:  # noqa: BLE001 — Netz unter dem Netz
            punkte.append(_ungeprueft(getattr(check, "__name__", "release"),
                                      f"Prüfung {getattr(check, '__name__', '?')} ungeprüft",
                                      "pflichtdoku", exc))
    return punkte, befunde


def evaluate(projekt_name: str, *, version: str | None = None) -> dict[str, Any]:
    """Bewertet die Konformität eines Projekts/Release. Best effort, nie Exception nach außen.

    Ohne ``version`` ist das Ergebnis die Phase-1-Bewertung des Bestands (#1612) —
    die Release-Prüfungen aus #1745 laufen dann nicht, ``release_punkte`` ist leer.

    #2084: Der ganze Lauf steht in ``gate_cache.lauf()``. Innerhalb wird jede
    Zeile höchstens **einmal** geholt — vorher dasselbe Projekt achtmal, derselbe
    Konformitätsdatensatz sechsmal, dieselbe Schwachstellenliste sechsmal, in
    Summe 113 Verbindungen. Der Merkzettel endet mit diesem Aufruf: Ein Cache,
    der ihn überlebt, zeigte nach dem nächsten Speichern die Ampel von vorher
    (#1805/#1820).
    """
    with _gc.lauf():
        return _evaluate(projekt_name, version=version)


def _evaluate(projekt_name: str, *, version: str | None = None) -> dict[str, Any]:
    from cra.db import load_bewertungen, load_projekt, list_vuln
    from cra.requirements import CRA_ANFORDERUNGEN, berechne_reifegrad
    from cra.traceability_db import annex_vii_status

    projekt = _gc.merke(f"projekt:{CRA_DB}:{projekt_name}", lambda: load_projekt(CRA_DB, projekt_name)) or {}
    meta = projekt.get("meta") if isinstance(projekt.get("meta"), dict) else {}
    rb_name = (meta.get("linked_risk_projekt") or "").strip()

    bewertungen_raw = load_bewertungen(CRA_DB, projekt_name)
    bewertungen = {rid: d.get("bewertung", 0) for rid, d in bewertungen_raw.items()}

    # akzeptierte Nichterfüllungs-Risiken je Quelle einsammeln
    risks_by_src: dict[str, list[dict]] = {}
    # #1965: zusätzlich alle Risiken je ID — für die Gegenprobe, ob eine
    # begründete Akzeptanz an einer verknüpften Anforderung vom Gate
    # überhaupt gelesen wird.
    risks_by_id: dict[int, dict] = {}
    if rb_name:
        try:
            from risikobewertung.db import load_risiken
            for r in _gc.merke(f"risiken:{RB_DB}:{rb_name}", lambda: load_risiken(RB_DB, rb_name)):
                fe = r.get("felder") or {}
                sid = str(fe.get("_source_id") or "")
                if sid:
                    risks_by_src.setdefault(sid, []).append(r)
                if r.get("id") is not None:
                    risks_by_id[int(r["id"])] = r
        except Exception:  # noqa: BLE001
            pass

    erfuellt = begruendet = offen = 0
    offene_punkte: list[dict[str, Any]] = []
    abweichungen: list[dict[str, Any]] = []
    # #1941: je Anforderung das Risiko, das ihre Akzeptanz traegt — fuer die
    # Gegenprobe gegen die Verknuepfungstabelle nach der Schleife.
    akzeptanzen: dict[str, dict] = {}
    for req in CRA_ANFORDERUNGEN:
        rid = req["id"]
        bew = int(bewertungen.get(rid, 0) or 0)
        if bew >= _ERFUELLT_AB:
            erfuellt += 1
            continue
        acc = _accepted_gap_for(rb_name, rid, risks_by_src) if rb_name else None
        if acc:
            begruendet += 1
            akzeptanzen[str(rid)] = acc
            abweichungen.append({"requirement_id": rid, "titel": req.get("titel"),
                                 "ref": req.get("ref"), "art": "begruendet",
                                 "kategorie": acc.get("akzeptanz_kategorie"),
                                 "grund": acc.get("akzeptanz_grund"),
                                 "von": acc.get("akzeptanz_von"),
                                 "rechtsgrundlage": acc.get("rechtsgrundlage")})
        else:
            offen += 1
            offene_punkte.append({"typ": "anforderung", "requirement_id": rid,
                                  "titel": req.get("titel"), "ref": req.get("ref"),
                                  "hinweis": "nicht erfüllt und nicht begründet akzeptiert",
                                  "link": "requirements"})
            abweichungen.append({"requirement_id": rid, "titel": req.get("titel"),
                                 "ref": req.get("ref"), "art": "offen"})

    # #1941: Trägt jede gezählte Akzeptanz auch die Verknüpfung, über die man
    # sie an der Anforderung findet? Läuft hier und nicht in der Phase-2-Kette,
    # weil nur hier bekannt ist, welches Risiko welche Akzeptanz trägt — und
    # weil der Widerspruch eine Eigenschaft der Akte ist, nicht des Release.
    # Bewusst **kein** neuer flacher Schlüssel im Ergebnis: Flache Schlüssel
    # gehören zu Katalog-Punkten (#1745), und dieser Punkt hat keinen — wie
    # `ki_pruefung`. Was er zu sagen hat, steht in `offene_punkte`, und das
    # liest sowohl das Panel als auch der Vorgangsbericht.
    _check_akzeptanz_verknuepfung(rb_name, akzeptanzen, offene_punkte)
    # #1965: und die Gegenrichtung — eine Verknüpfung mit einer begründeten
    # Akzeptanz, die das Gate nicht liest, weil die Herkunft des Risikos
    # woanders hinzeigt. Eigene Funktion und nicht ein zweiter Zweig im
    # Nachbarn: Der liest die Tabelle ausdrücklich **nur**, wenn eine Akzeptanz
    # gezählt wurde (ein Wächter hält das fest) — hier ist der gemeldete Fall
    # genau der, in dem keine gezählt wurde.
    _check_akzeptanz_nicht_gelesen(rb_name, risks_by_id, offene_punkte)

    # Schwachstellen
    offene_krit = 0
    vuln_ungeprueft = False
    try:
        for v in _gc.merke(f"vuln:{CRA_DB}:{projekt_name}", lambda: list_vuln(CRA_DB, projekt_name)):
            if str(v.get("status") or "open") in ("open", "triaging") \
               and str(v.get("schwere") or "").lower() in ("critical", "high"):
                offene_krit += 1
    except Exception as e:  # noqa: BLE001
        # #1751: Hier stand ``pass``. Fiel die Abfrage aus, blieb ``offene_krit``
        # auf 0 und die Ampel wurde GRÜN, obwohl nichts geprüft worden war —
        # in einem Konformitäts-Gate der gefährlichste Fehler, weil er wie ein
        # gutes Ergebnis aussieht. Der Annex-VII-Block daneben fiel immer auf die
        # sichere Seite (``annex_ok`` blieb False); dieser nicht.
        vuln_ungeprueft = True
        offene_punkte.append({
            "typ": "schwachstelle",
            "titel": "Schwachstellen konnten nicht geprüft werden",
            "hinweis": f"Datenquelle prüfen ({type(e).__name__}: {e}) — "
                       f"ungeprüft ist nicht erfüllt",
            "link": "pflichtdoku", "ungeprueft": True})
    if offene_krit:
        offene_punkte.append({"typ": "schwachstelle", "titel": f"{offene_krit} offene kritische/hohe Schwachstelle(n)",
                              "hinweis": "beheben oder als Risiko akzeptieren", "link": "pflichtdoku"})
    # #2074: ``vuln_ungeprueft`` stand nur lokal und in der Ampel — in keinem
    # Schlüssel des Ergebnisses. Der flache Befund blieb ``0``, und daraus machte
    # ``release_bericht._aus_zahl`` „erfüllt — keine offenen kritischen oder
    # hohen Befunde" in grüner Zelle, während zwei Abschnitte weiter unter
    # „Offene Punkte" stand, dass die Schwachstellen nicht geprüft werden
    # konnten. Ein Vorgangsbericht, der beides behauptet, ist schlechter als
    # einer, der nur die zweite Zeile trägt.
    #
    # Die ``None``-Semantik ist in ``evaluate`` sonst durchgängig (SBOM,
    # Fremdkomponenten, Upstream-Meldung, Support, Meldefristen, Marktaufsicht,
    # Update-Zusagen, Kaufhinweis, Bewertungsweg). Die **Ampel** liest weiterhin
    # die Zahl — #1751 hat sie bewusst auf ``bedingt`` gestellt, und das bleibt.
    offene_krit_ausgabe = None if vuln_ungeprueft else offene_krit

    # Annex VII
    annex_ok = False
    try:
        annex = annex_vii_status(CRA_DB, projekt_name)
        annex_ok = bool(annex.get("vollstaendig"))
        for b in annex.get("bausteine", []):
            if b.get("ampel") != "belegt":
                offene_punkte.append({"typ": "annex", "titel": f"Annex VII: {b.get('label')} fehlt",
                                      "hinweis": "Nachweis ergänzen", "link": "traceability"})
    except Exception:  # noqa: BLE001
        pass

    # DoC — der formale Konformitäts-Record (#1665-Rückweg über das Register: #2304 entfernt)
    #
    # #1805: Die am **Produkt** ausgestellte Erklärung zählt auch für ein
    # Release. Vorher wurde bei gesetzter Version ausschließlich die Zeile
    # dieser Version betrachtet — und ausgestellt wird die Erklärung im
    # Konformitäts-Tab, also am Produkt-Datensatz. Auf Produktiv stand genau
    # das: Produkt `doc_ausgestellt=1, doc_version=3`, Release 8.0.1 auf 0. Der
    # gerechnete Punkt meldete „keine EU-Konformitätserklärung", obwohl sie
    # dreimal ausgestellt worden war, und verwies in den Tab, in dem sie steht.
    #
    # Fachlich tragend ist dieselbe Stelle wie beim Bewertungsweg: Nach
    # Erwägungsgrund 39 löst eine Sicherheitsaktualisierung **keine** neue
    # Konformitätserklärung aus (#1792/#1793 — sie ist einer der vier Punkte in
    # `_NEUBEWERTUNG`, die dann entfallen). Verlangt eine wesentliche Änderung
    # eine neue, erscheint das als eigener Punkt
    # (`neubewertung_konformitaetserklaerung`) und nicht hier.
    doc_ok = False
    try:
        from cra import konformitaet_db as kdb
        zeilen = _gc.merke(f"konfliste:{CRA_DB}:{projekt_name}",
                            lambda: kdb.list_konformitaet(CRA_DB, projekt_name))
        # Die eigene Zeile zuerst, danach die des Produkts: Eine für dieses
        # Release ausgestellte Erklärung ist die genauere Aussage.
        erlaubt = {str(version or ""), ""} if version else {""}
        for k in sorted(zeilen, key=lambda z: str(z.get("release_version") or "") == ""):
            eigene = str(k.get("release_version") or "")
            if eigene not in erlaubt:
                continue
            if k.get("doc_ausgestellt"):
                doc_ok = True
                break
            # Vom Produkt wird nur die **ausgestellte Erklärung** übernommen.
            # Der Freigabestatus gehört dem einzelnen Vorgang: Stünde die
            # Produkt-Zeile auf „freigegeben", gälte die Erklärung sonst für
            # jedes Release als vorhanden, ohne dass eine ausgestellt wurde.
            if eigene == str(version or "") and k.get("freigabe_status") == "freigegeben":
                doc_ok = True
                break
    except Exception:  # noqa: BLE001
        pass
    # #2304: Der Weg aus #1665 — „eine im Dokumente-Tab freigegebene
    # EU-Konformitätserklärung zählt ebenfalls" — ist entfernt. Er war die
    # zweite Wahrheit über dasselbe Rechtsdokument und umging dabei die
    # Anhang-V-Pflichtprüfung (`doc_export.fehlende_pflichtfelder`), die #1814
    # für den Ausstellungsweg erzwingt: Eine freigegebene Register-Seite mit
    # beliebigem Text galt als ausgestellte Erklärung. Ausgestellt wird im Tab
    # „✅ Konformität", erzeugt im Berichts-Center — nirgends sonst.
    if not doc_ok:
        offene_punkte.append({"typ": "doc", "titel": "EU-Konformitätserklärung (DoC) nicht ausgestellt",
                              "hinweis": "DoC ausstellen/freigeben", "link": "konformitaet"})

    # #1759: Bewertungsweg gegen die Produktklasse — in der **Produktsicht** am
    # Datensatz ohne Version (das ist der Produkt-Datensatz, Phase 1). Der Punkt
    # trägt bewusst nur die Phase-1-Felder: ``phase``/``ampel_wirkung`` hängen
    # ausschließlich an Release-Punkten (Panel-Vertrag), die Wirkung läuft hier
    # über die Ampel-Flags.
    weg_befund = _weg_befund(projekt_name, "")
    weg_unzulaessig = weg_befund.get("zulaessig") is False
    weg_ungeprueft = bool(weg_befund.get("ungeprueft"))
    if weg_ungeprueft:
        offene_punkte.append({
            "typ": "bewertungsweg",
            "titel": "Bewertungsweg der Produktklasse ungeprüft",
            "hinweis": f"Datenquelle prüfen ({type(weg_befund.get('fehler')).__name__}: "
                       f"{weg_befund.get('fehler')}) — ungeprüft ist nicht erfüllt",
            "link": "konformitaet", "ungeprueft": True})
    elif weg_unzulaessig:
        offene_punkte.append({
            "typ": "bewertungsweg", "titel": str(weg_befund.get("titel")),
            "hinweis": str(weg_befund.get("hinweis")), "link": "konformitaet",
            "ref": str(weg_befund.get("ref") or "Art. 32")})

    reife = berechne_reifegrad(bewertungen)

    # ── Phase 2 (#1745): nur mit Version. Ohne Version bleibt alles wie bisher.
    produkt_punkte = list(offene_punkte)
    release_punkte: list[dict[str, Any]] = []
    release_befunde: dict[str, Any] = {}
    if version:
        release_punkte, release_befunde = _release_punkte(projekt_name, str(version))
    # ``offene_punkte`` bleibt die Vereinigung — Panel und ``release-check`` lesen sie
    # unverändert; wer die Phasen trennen will, nimmt produkt_punkte/release_punkte.
    alle_punkte = produkt_punkte + release_punkte

    # Ampel
    if offen == 0 and offene_krit == 0 and not vuln_ungeprueft \
            and not weg_ungeprueft and annex_ok and doc_ok:
        ampel = "gruen"
    elif offen == 0 and offene_krit == 0:
        ampel = "bedingt"   # inhaltlich konform, aber Akte/DoC noch unvollständig
    else:
        ampel = "rot"
    # #1759: Ein unzulässiger Bewertungsweg ist eine Nicht-Konformität, nicht ein
    # Nachweismangel — er sticht die obige Einstufung durch. Steht er allein,
    # wäre die Ampel sonst „bedingt": alle Anforderungen erfüllt, Akte
    # vollständig, DoC ausgestellt — und das Verfahren dahinter unzulässig.
    if weg_unzulaessig:
        ampel = "rot"

    # Release-Punkte können die Ampel nur verschärfen, nie entschärfen.
    if any(p.get("ampel_wirkung") == _WIRKUNG_ROT for p in release_punkte):
        ampel = "rot"
    elif release_punkte and ampel == "gruen":
        ampel = "bedingt"

    konform = ampel == "gruen"
    return {
        "projekt_name": projekt_name,
        "version": version,
        "phase": "release" if version else "produkt",
        "ampel": ampel,
        "konform": konform,
        "erfuellt": erfuellt,
        "begruendet_akzeptiert": begruendet,
        "offen": offen,
        "gesamt_anforderungen": len(CRA_ANFORDERUNGEN),
        "offene_kritische_schwachstellen": offene_krit_ausgabe,
        "annex_vollstaendig": annex_ok,
        "doc_ausgestellt": doc_ok,
        "reifegrad_pct": reife.get("gesamt_pct"),
        "offene_punkte": alle_punkte,
        "produkt_punkte": produkt_punkte,
        "release_punkte": release_punkte,
        "release_befunde": release_befunde,
        # Gerechnete Release-Befunde flach — unter genau den Namen, die der
        # Release-Katalog (#1744) als ``quelle`` seiner gerechneten Punkte nennt,
        # passend zu den vorhandenen flachen Befunden (``annex_vollstaendig`` …).
        # Die Werte sind **Kopien** aus ``release_befunde``, kein zweiter Rechenweg;
        # ``None`` heißt „nicht geprüft" — in Phase 1 (nicht Teil der Produktsicht)
        # genauso wie nach einem Ausfall der Datenquelle.
        "behobene_ohne_advisory": release_befunde.get("behobene_ohne_advisory"),
        "sbom_version_fehlt": release_befunde.get("sbom_version_fehlt"),
        "support_ueberschritten": release_befunde.get("support_ueberschritten"),
        "ueberfaellige_meldungen": release_befunde.get("ueberfaellige_meldungen"),
        # #1761: die beiden Befunde, die den früheren Sammelhaken ersetzen.
        # ``fremdkomponenten_unbewertet`` ist die Liste der neu aufgenommenen
        # oder angehobenen Komponenten ohne Bewertung (Art. 13 Abs. 5),
        # ``upstream_meldung_offen`` die der nicht gemeldeten eigenen Funde in
        # Fremdkomponenten (Art. 13 Abs. 6). Leere Liste = geprüft und nichts
        # offen; ``None`` = nicht geprüft (keine SBOM, keine Komponentenliste,
        # Phase 1 oder Quellenausfall).
        "fremdkomponenten_unbewertet": release_befunde.get("fremdkomponenten_unbewertet"),
        # #1774: Der Widerspruch zwischen Bewertung und eigenem Befund. Der
        # flache Schlüssel ist keine Bequemlichkeit — ``release_bericht`` liest
        # die ``quelle`` des Katalog-Eintrags **hier**; fehlt sie, zeigt der
        # Bericht „nicht geprüft", obwohl gerechnet wurde (die Lehre aus #1762).
        "komponenten_befund_widerspruch":
            release_befunde.get("komponenten_befund_widerspruch"),
        "upstream_meldung_offen": release_befunde.get("upstream_meldung_offen"),
        # #1759: Der einzige flache Befund, der auch in Phase 1 einen Wert hat —
        # die Frage „zulässiger Weg für diese Klasse?" stellt sich am Produkt
        # genauso wie am Release. In Phase 2 gilt der Vorgang dieser Version;
        # hat er keinen eigenen Weg (kein Record zur Version), fällt der Wert
        # auf die Produktsicht zurück, statt als „nicht geprüft" zu erscheinen,
        # obwohl geprüft wurde.
        "bewertungsweg_unzulaessig": (
            release_befunde.get("bewertungsweg_unzulaessig")
            if release_befunde.get("bewertungsweg_unzulaessig") is not None
            else _weg_flach(weg_befund)),
        # #1762: Die vier Befunde wurden gerechnet, standen aber weder hier noch
        # im Release-Katalog — und der Katalogtest prüft nur die Richtung
        # Katalog → Quelle. Ein gerechneter Wert ohne diesen Eintrag erscheint im
        # Vorgangsbericht stumm als „nicht geprüft", also wie ein Punkt, den
        # niemand angesehen hat. ``True``/Zahl = Mangel, ``False``/0 = geprüft
        # und in Ordnung, ``None`` = nicht geprüft.
        "update_zusagen_fehlen": release_befunde.get("update_zusagen_fehlen"),
        "kaufhinweis_fehlt": release_befunde.get("kaufhinweis_fehlt"),
        "aufbewahrungsfristen_unbestimmbar":
            release_befunde.get("aufbewahrungsfristen_unbestimmbar"),
        "marktaufsicht_versaeumt": release_befunde.get("marktaufsicht_versaeumt"),
        # #1793: Die erklärte Art des Releases und die Widersprüche dazu. Der
        # flache Schlüssel ist Pflicht, nicht Bequemlichkeit — ``release_bericht``
        # liest die ``quelle`` des Katalog-Eintrags hier; fehlt sie, meldet der
        # Vorgangsbericht „nicht geprüft", obwohl gerechnet wurde.
        # Leere Liste = geprüft und widerspruchsfrei, ``None`` = nicht geprüft
        # (Phase 1 oder Quellenausfall).
        "release_art": release_befunde.get("release_art"),
        "release_art_widersprueche": release_befunde.get("release_art_widersprueche"),
        # #1824: Anhang I Teil II Nr. 3. Liste der Mangel-IDs; leer = geprüft
        # und in Ordnung, ``None`` = nicht geprüft (Phase 1 oder
        # Quellenausfall). Der flache Schlüssel ist auch hier Pflicht und nicht
        # Bequemlichkeit — ``release_bericht`` liest die ``quelle`` des
        # Katalog-Eintrags hier; fehlt sie, meldet der Vorgangsbericht „nicht
        # geprüft", obwohl gerechnet wurde (die Lehre aus #1762 und #1773).
        "sicherheitstests_mangel": release_befunde.get("sicherheitstests_mangel"),
        # #1884: Anhang V Nr. 6. Gleiche Regel wie oben — der flache Schlüssel
        # ist Pflicht, sonst meldet der Vorgangsbericht „nicht geprüft".
        "normen": release_befunde.get("normen"),
        "normen_widerspruch": release_befunde.get("normen_widerspruch"),
        "abweichungen": abweichungen,
    }
