"""CRA Phase B — KI-Wizards (Issues #477-#480).

Pattern: Backend baut Prompt mit JSON-Schema, User kopiert nach ChatGPT,
Antwort wird per parse_*_response zurück-geparsed und ins Modell übernommen.
"""
from __future__ import annotations

from typing import Any

from shared.json_io import extrahiere_json_mit_bericht  # #2186: robuste JSON-Extraktion

from cra import requirements as _req


# ─────────────────────────────────────────────────────────────────────────
# C6 — Klassifikator-Wizard (#477)
# Bestimmt CRA-Produktklasse aus Beschreibung
# ─────────────────────────────────────────────────────────────────────────

# Canonical Keys gemäß cra.requirements.PRODUKTKLASSEN — von dort gelesen und
# nicht abgeschrieben (#1759).
PRODUKTKLASSEN_CRA = list(_req.PRODUKTKLASSEN)

# Synonyme → canonical (akzeptiert deutsche/englische Schreibweisen aus ChatGPT)
_KLASSE_SYNONYMS = {
    'default': 'default',
    'standard': 'default',
    'nicht-kritisch': 'default',
    'non-critical': 'default',
    'important_i': 'important_i',
    'important-i': 'important_i',
    'important i': 'important_i',
    'wichtig-klasse-1': 'important_i',
    'wichtig klasse 1': 'important_i',
    'klasse 1': 'important_i',
    'class i': 'important_i',
    'annex iii klasse i': 'important_i',
    'important_ii': 'important_ii',
    'important-ii': 'important_ii',
    'important ii': 'important_ii',
    'wichtig-klasse-2': 'important_ii',
    'wichtig klasse 2': 'important_ii',
    'klasse 2': 'important_ii',
    'class ii': 'important_ii',
    'annex iii klasse ii': 'important_ii',
    'critical': 'critical',
    'kritisch': 'critical',
    'annex iv': 'critical',
}


def _normalize_klasse(value: str) -> str:
    key = (value or '').strip().lower()
    return _KLASSE_SYNONYMS.get(key, 'default')


def _wege_hinweis_block() -> str:
    """Die Zulässigkeits-Matrix als Prompt-Text — gelesen, nicht abgeschrieben.

    #1759: Der erwartete Bewertungsweg je Produktklasse stand hier als
    handgeführter Hinweistext neben der Regel, die ``cra.requirements`` führt.
    Zwei Orte, eine Wahrheit — und die KI hätte eine Regel genannt, die das Gate
    nicht prüft (oder umgekehrt).
    """
    return "\n".join(f"- {_req.weg_hinweis(k)}" for k in _req.PRODUKTKLASSEN)


def build_klassifikator_prompt(projekt: dict[str, Any]) -> str:
    return f"""Du bist ein CRA-Experte (EU Cyber Resilience Act).

Klassifiziere das folgende Produkt nach den CRA-Risikoklassen:

**Produkt:** {projekt.get('name', '')}
**Hersteller:** {projekt.get('unternehmen', '')}
**Beschreibung:** {projekt.get('beschreibung', '')}
**Aktuelle Klasse:** {projekt.get('produktklasse', 'default')}

CRA-Klassen (gib genau einen dieser **technischen Keys** zurück):
- "default"       — Nicht-kritische Produkte (Standard-Anforderungen CRA Annex I)
- "important_i"   — CRA Annex III Klasse I („Wichtig Klasse 1"): Browser, Password-Manager,
                    VPN-Clients, IAM-Software, Public-Key-Infrastruktur
- "important_ii"  — CRA Annex III Klasse II („Wichtig Klasse 2"): Hypervisoren, Firewalls,
                    IDS/IPS, Smart-Cards, Boot-Manager
- "critical"      — CRA Annex IV („Kritisch"): Hardware-Security-Module, Smart-Meter-Gateways

Zulässige Konformitätsbewertungswege je Klasse (Art. 32 i.V.m. Anhang VIII —
maßgeblich, nicht davon abweichen):
{_wege_hinweis_block()}

Antworte **ausschließlich** als JSON in genau diesem Schema. Verwende die technischen Keys oben:
```json
{{
  "klasse": "default|important_i|important_ii|critical",
  "begruendung": "Erklärung in 2-3 Sätzen unter Bezug auf konkrete CRA-Anhänge",
  "konfidenz": "hoch|mittel|niedrig",
  "indikatoren": ["Stichwort 1", "Stichwort 2"],
  "konformitaetsbewertung": "Selbstbewertung|Modul B+C|Modul H|nicht erforderlich"
}}
```
"""


def parse_klassifikator_response(raw: str) -> dict[str, Any]:
    data = _extract_json(raw)
    klasse = _normalize_klasse(data.get('klasse', 'default'))
    return {
        'klasse': klasse,
        'begruendung': data.get('begruendung', ''),
        'konfidenz': data.get('konfidenz', 'mittel'),
        'indikatoren': data.get('indikatoren', []) or [],
        'konformitaetsbewertung': data.get('konformitaetsbewertung', 'Selbstbewertung'),
    }


# ─────────────────────────────────────────────────────────────────────────
# C7 — Branchen-Templates (#478)
# Branchen-spezifische CRA-Vorlagen
# ─────────────────────────────────────────────────────────────────────────

BRANCHEN_TEMPLATES = {
    'medical': {
        'name': 'Medizingerät / MDR',
        'pflicht_doku_defaults': {
            'support_jahre': 10,
            'threat_framework': 'STRIDE',
            'triage_sla': '24h',
            'fix_sla_critical': '7 Tage',
        },
        'zusatz_normen': ['IEC 62443', 'ISO 14971', 'EN ISO 13485', 'MDR 2017/745'],
        'hinweise': 'Verzahnung CRA ↔ MDR — Berichtspflichten an BfArM + ENISA parallel.',
    },
    'iot-consumer': {
        'name': 'IoT-Consumer (Smart-Home)',
        'pflicht_doku_defaults': {
            'support_jahre': 5,
            'threat_framework': 'STRIDE',
            'triage_sla': '48h',
            'fix_sla_critical': '14 Tage',
        },
        'zusatz_normen': ['ETSI EN 303 645', 'NIST 8425'],
        'hinweise': 'CRA Annex III meist Klasse I; Default-Passwörter verboten, Auto-Updates Pflicht.',
        'cra_klasse': 'important_i',
    },
    'iot-industrial': {
        'name': 'Industrial IoT / OT',
        'pflicht_doku_defaults': {
            'support_jahre': 10,
            'threat_framework': 'STRIDE',
            'triage_sla': '24h',
            'fix_sla_critical': '7 Tage',
        },
        'zusatz_normen': ['IEC 62443', 'NIS2'],
        'hinweise': 'Häufig Annex III Klasse II.',
        'cra_klasse': 'important_ii',
    },
    'b2b-saas': {
        'name': 'B2B-SaaS / Web-App',
        'pflicht_doku_defaults': {
            'support_jahre': 5,
            'threat_framework': 'STRIDE',
            'triage_sla': '48h',
            'fix_sla_critical': '7 Tage',
        },
        'zusatz_normen': ['OWASP ASVS', 'ISO 27001'],
        'hinweise': 'Selbstbewertung meist ausreichend, wenn nicht in Annex III gelistet.',
        'cra_klasse': 'default',
    },
    'firewall': {
        'name': 'Firewall / Network-Security',
        'pflicht_doku_defaults': {
            'support_jahre': 7,
            'threat_framework': 'STRIDE',
            'triage_sla': '12h',
            'fix_sla_critical': '3 Tage',
        },
        'zusatz_normen': ['Common Criteria EAL4+', 'IEC 62443-3-3'],
        'hinweise': 'Annex III Klasse II.',
        'cra_klasse': 'important_ii',
    },
}


def _mit_wege_hinweis(template: dict[str, Any]) -> dict[str, Any]:
    """Ergänzt den Hinweis um die zulässigen Bewertungswege — aus der Matrix.

    #1759: In den Branchen-Hinweisen stand der erwartete Weg als Satz neben der
    Regel („Modul B+C oder H zwingend"). Die Branche bleibt eine Erfahrungs-
    aussage (welche Klasse ist hier üblich?), die **Folge** daraus kommt aus
    ``cra.requirements`` — sonst sagen Hinweis und Prüfung irgendwann
    verschiedene Dinge.
    """
    klasse = str(template.get('cra_klasse') or '')
    if not klasse:
        return dict(template)
    ergaenzt = dict(template)
    hinweis = str(template.get('hinweise') or '').strip()
    ergaenzt['wege_hinweis'] = _req.weg_hinweis(klasse)
    ergaenzt['hinweise'] = (f"{hinweis} Konformitätsbewertung: "
                            f"{_req.weg_hinweis(klasse)}.").strip()
    return ergaenzt


def list_branchen_templates() -> list[dict[str, Any]]:
    return [{'id': k, **_mit_wege_hinweis(v)} for k, v in BRANCHEN_TEMPLATES.items()]


def get_branchen_template(branche_id: str) -> dict[str, Any] | None:
    t = BRANCHEN_TEMPLATES.get(branche_id)
    return ({'id': branche_id, **_mit_wege_hinweis(t)}) if t else None


# ─────────────────────────────────────────────────────────────────────────
# C8 — Vuln-Handling-Policy-Generator (#479)
# ─────────────────────────────────────────────────────────────────────────

def build_vuln_policy_prompt(projekt: dict[str, Any], psirt: dict[str, Any]) -> str:
    return f"""Erstelle einen CRA-konformen Vulnerability-Handling-Policy-Text (deutsch).

**Produkt:** {projekt.get('name', '')}
**Hersteller:** {projekt.get('unternehmen', '')}
**Aktuelle PSIRT-Konfiguration:**
- Intake-Kanal: {psirt.get('intake_kanal', '(noch nicht gesetzt)')}
- Triage-SLA: {psirt.get('triage_sla', '(noch nicht gesetzt)')}
- Fix-SLA Critical/High/Medium: {psirt.get('fix_sla_critical', '?')} / {psirt.get('fix_sla_high', '?')} / {psirt.get('fix_sla_medium', '?')}

Generiere einen vollständigen Policy-Text mit folgenden Abschnitten:
1. Scope (welche Produkte/Versionen)
2. Reporting-Kanal + PGP-Key-Hinweis
3. Triage-Prozess + Akzeptanz-Kriterien
4. SLAs nach Schwere
5. Coordinated Disclosure (90/180-Tage-Frist)
6. CVE-Zuweisung + Hall of Fame
7. Verweis auf SECURITY.md / Advisories
8. Kontakt + Eskalation

Antworte als JSON:
```json
{{
  "titel": "Vulnerability-Disclosure-Policy für <Produkt>",
  "policy_text": "Vollständiger Policy-Text im Markdown",
  "publikationspfad_vorschlag": "/.well-known/security.txt oder SECURITY.md",
  "review_frequenz": "12 Monate"
}}
```
"""


def parse_vuln_policy_response(raw: str) -> dict[str, Any]:
    data = _extract_json(raw)
    return {
        'titel': data.get('titel', 'Vulnerability-Disclosure-Policy'),
        'policy_text': data.get('policy_text', ''),
        'publikationspfad_vorschlag': data.get('publikationspfad_vorschlag', 'SECURITY.md'),
        'review_frequenz': data.get('review_frequenz', '12 Monate'),
    }


# ─────────────────────────────────────────────────────────────────────────
# C9 — Update-Policy-Generator (#480)
# ─────────────────────────────────────────────────────────────────────────

def build_update_policy_prompt(projekt: dict[str, Any], support_period: dict[str, Any]) -> str:
    return f"""Erstelle eine CRA-konforme Security-Update-Policy (deutsch).

**Produkt:** {projekt.get('name', '')}
**Markteintritt:** {support_period.get('markteintritt_datum', '(noch nicht gesetzt)')}
**Support-Jahre:** {support_period.get('support_jahre', 5)}
**Geplantes EOL:** {support_period.get('eol_datum', '(berechnet sobald Markteintritt gesetzt)')}
**Update-Kanal:** {support_period.get('update_kanal', '(noch nicht gesetzt)')}

Erstelle eine Update-Policy mit folgenden Abschnitten:
1. Support-Zeitraum (mit konkretem EOL-Datum)
2. Update-Kanäle (Auto-Update, manueller Pull, Repo)
3. Update-Kadenz (Security-Patches: 30 Tage, Feature: vierteljährlich, etc.)
4. Notfall-Patches (Out-of-Band für Critical CVEs)
5. Signatur + Integrität (Code-Signing, Hash-Verification)
6. Backwards-Compat-Versprechen
7. Migration-Pfad für EOL (LTS-Branch oder Forced-Upgrade)
8. End-User-Kommunikation

Antworte als JSON:
```json
{{
  "titel": "Security-Update-Policy für <Produkt>",
  "policy_text": "Vollständiger Policy-Text im Markdown",
  "kadenz_security": "30 Tage / Out-of-Band für Critical",
  "kadenz_feature": "vierteljährlich",
  "eol_kommunikation": "12 Monate Vorlauf via Newsletter + In-App-Banner"
}}
```
"""


def parse_update_policy_response(raw: str) -> dict[str, Any]:
    data = _extract_json(raw)
    return {
        'titel': data.get('titel', 'Security-Update-Policy'),
        'policy_text': data.get('policy_text', ''),
        'kadenz_security': data.get('kadenz_security', '30 Tage'),
        'kadenz_feature': data.get('kadenz_feature', 'vierteljährlich'),
        'eol_kommunikation': data.get('eol_kommunikation', '12 Monate Vorlauf'),
    }


# ─────────────────────────────────────────────────────────────────────────
# C10 — EU-Konformitätserklärung (Annex V, Art. 28) — #1237
# ─────────────────────────────────────────────────────────────────────────

# Produktklassen, die eine Beteiligung einer notifizierten Stelle (Notified
# Body) verlangen können (Annex III Klasse I/II, Annex IV kritisch).
# #1759: aus der Zulässigkeits-Matrix gelesen — wahr überall, wo die
# Selbstbewertung nach Modul A nicht uneingeschränkt offensteht. Die frühere
# handgeführte Menge sagte dasselbe, aber an einem zweiten Ort.
_NB_PFLICHT_KLASSEN = frozenset(k for k in _req.PRODUKTKLASSEN
                                if _req.klasse_nb_moeglich(k))


def _klasse_label(klasse: str) -> str:
    return _req.klasse_label(klasse)


def _anhang_v_zeilen(doc: dict[str, Any], nb_pflichtig: bool) -> tuple[str, list[str]]:
    """Die Anhang-V-Pflichtangaben mit den **erfassten Werten** — und was fehlt.

    #1874: Vorher zählte dieser Prompt die acht Punkte von Hand in Prosa auf
    und wies die KI an, Fehlendes als ``[zu ergänzen]`` zu markieren. Weil die
    erfassten Werte nie mitgeschickt wurden, war für die KI **jedes** Feld
    fehlend — der Entwurf musste voller Platzhalter sein, auch wenn der
    Anwender alles ausgefüllt hatte.

    Die Liste kommt jetzt aus ``doc_export.ANHANG_V``, derselben Quelle, gegen
    die ``ausstellen()`` seit #1814 prüft. Zwei Listen für dieselbe
    Rechtspflicht wären die Spiegel-Liste aus #1731/#1735 — und gepflegt würde
    nur eine.
    """
    from cra.doc_export import ANHANG_V, UNTERSCHRIFT_FELDER, fehlende_pflichtfelder

    fehlend = fehlende_pflichtfelder(doc, nb_pflichtig=nb_pflichtig)
    fehlende_felder = {f for e in fehlend for f in e["felder"]}

    zeilen: list[str] = []
    for a in ANHANG_V:
        if a.bedingt == "nb" and not nb_pflichtig:
            continue
        werte = []
        for feld in a.felder:
            if feld in UNTERSCHRIFT_FELDER and feld not in a.felder:
                continue
            roh = doc.get(feld)
            wert = ", ".join(str(x) for x in roh) if isinstance(roh, list) else str(roh or "")
            if wert.strip():
                werte.append(f"{feld}={wert.strip()}")
            elif a.daten_pflicht and (not a.bedingt or nb_pflichtig):
                werte.append(f"{feld}=[FEHLT]")
            else:
                # #1885: „Leer" und „fehlt" sind nicht dasselbe. Für jedes leere
                # Feld ``[FEHLT]`` zu schreiben hat eine Bemerkung erzeugt, die
                # die Anwendung selbst provoziert hat: ``zusatzangaben`` ist
                # keine Pflichtangabe, leer ist dort der Normalfall — und die
                # KI meldete pflichtgemäß zurück, dass etwas fehlt. Ein Prompt,
                # der seine eigenen Befunde erzeugt, ist dieselbe Klasse wie der
                # Wächter, der einen Kommentar liest (#1834/#1867/#1878).
                werte.append(f"{feld}=(optional, leer)")
        zeilen.append(f"{a.nr}. {a.bezeichnung}: " + " · ".join(werte))
    return "\n".join(zeilen), sorted(fehlende_felder)


def _vorschlag_block(vorschlag: dict[str, Any] | None) -> str:
    """Der gerechnete Stand als Vorgabe im Prompt (#1887).

    **Ohne ``vorschlag`` ist das Ergebnis der leere String** — der Prompt
    bleibt dann byte-identisch zu vorher, und jeder Bestandstest ist weiter
    Regressionsschutz.

    Der Block ist eine **Vorgabe**, keine Anregung: Version, Image-Referenz und
    Digest sind gerechnet, und das Modell darf sie nicht umschreiben. Dieselbe
    Linie wie im Compliance-Audit, wo die Wasserstandsstufe als Vorgabe
    übergeben wird und die KI nur formuliert (#1713).
    """
    if not vorschlag:
        return ""
    teile: list[str] = []
    geg = (vorschlag.get("gegenstand") or {}) if isinstance(
        vorschlag.get("gegenstand"), dict) else {}
    if str(geg.get("text") or "").strip():
        teile.append("**Gegenstand (aus der Akte gerechnet — Version, "
                     "Image-Referenz und Digest sind verbindlich):**\n"
                     + str(geg["text"]).strip())
    fehlend = [str(f.get("text") or "") for f in (geg.get("fehlend") or [])]
    if fehlend:
        teile.append("**Zum Gegenstand fehlt in der Akte:** "
                     + " · ".join(f for f in fehlend if f))
    kand = vorschlag.get("normen") or []
    if kand:
        teile.append("**Spezifikationen, die die Akte belegt:** "
                     + ", ".join(f"{k.get('bezeichnung')} ({k.get('herkunft')})"
                                 for k in kand))
    if not teile:
        return ""
    return ("\n" + "\n\n".join(teile) + "\n\n**Diese Angaben nicht ändern.** "
            "Formuliere ausschließlich die Prosa (Produkttyp, Zusatzangaben, "
            "sprachlicher Feinschliff am Gegenstand). Version, Hersteller, "
            "Anschrift, Unterzeichner, Datum und Digest stammen aus der Akte; "
            "eine abweichende Angabe wäre eine Falschaussage in einem "
            "unterschriebenen Dokument.\n")


def build_konformitaetserklaerung_prompt(projekt: dict[str, Any],
                                         konformitaet: dict[str, Any] | None = None,
                                         normen: list[str] | None = None,
                                         doc: dict[str, Any] | None = None,
                                         nb_pflichtig: bool | None = None,
                                         vorschlag: dict[str, Any] | None = None) -> str:
    """Annex-V-DoC-Prompt (Copy/Paste). Kein API-Call.

    ``doc`` ist der **erfasste** Datensatz der Erklärung (``doc_export.
    doc_daten``). Ohne ihn verhält sich die Funktion wie vorher — damit
    bleiben Bestandsaufrufer und ihre Tests gültig.

    ``vorschlag`` ist der aus den Quellen gerechnete Stand
    (``doc_vorschlag.vorschlag``, #1884). Er kommt in den Prompt, damit das
    Modell Version, Image und Digest **nicht erfindet**, sondern den
    gerechneten Satz als Vorlage sieht — und ausdrücklich nur die Prosa
    formuliert. Ohne ``vorschlag`` ist der Prompt byte-identisch zu vorher
    (dasselbe Versprechen wie ``evidence_section``, #1483).
    """
    konformitaet = konformitaet or {}
    klasse = projekt.get('produktklasse', 'default') or 'default'
    nb_pflicht = (klasse in _NB_PFLICHT_KLASSEN) if nb_pflichtig is None else bool(nb_pflichtig)
    norm_liste = ", ".join(normen or []) or "(noch nicht erfasst)"
    weg = konformitaet.get('bewertungsweg', '(noch nicht gewählt)')
    nb_nr = konformitaet.get('nb_kennnummer', '') or "(noch nicht erfasst)"

    if doc:
        zeilen, fehlende = _anhang_v_zeilen(doc, nb_pflicht)
        if fehlende:
            # Nur DAS benennen, was wirklich leer ist — und nur dann überhaupt
            # von Platzhaltern sprechen.
            pflicht_block = (
                "Die folgenden Anhang-V-Angaben sind **erfasst**; übernimm sie "
                "wörtlich und erfinde nichts dazu:\n\n" + zeilen + "\n\n"
                "Nur diese Felder sind leer und dürfen als \u201e[zu ergänzen]\u201c "
                "erscheinen: " + ", ".join(fehlende) + ".")
        else:
            pflicht_block = (
                "Alle Anhang-V-Pflichtangaben sind **erfasst**. Übernimm sie "
                "wörtlich:\n\n" + zeilen + "\n\n"
                "**Die Erklärung muss vollständig sein — verwende KEINE "
                "Platzhalter wie \u201e[zu ergänzen]\u201c.**")
    else:
        # Bestandsverhalten ohne erfassten Datensatz.
        pflicht_block = """Annex V verlangt folgende **Pflicht-Felder** (alle ausfüllen, fehlende als
„[zu ergänzen]" markieren):
1. Name und Anschrift des Herstellers (ggf. EU-Bevollmächtigter)
2. Eindeutige Produktidentifikation (Name/Typ/Charge/Version)
3. Erklärung: „Diese EU-Konformitätserklärung wird unter alleiniger Verantwortung
   des Herstellers ausgestellt."
4. Gegenstand der Erklärung (Produktbeschreibung zur Rückverfolgbarkeit)
5. Erklärung, dass der Gegenstand die einschlägigen Harmonisierungsrechtsvorschriften
   der Union erfüllt — insb. die **Verordnung (EU) 2024/2847 (CRA)**
6. Verweis auf die angewandten **harmonisierten Normen** oder Spezifikationen
7. Falls erforderlich (Annex III/IV): Name/Kennnummer der **notifizierten Stelle**
8. Ort und Datum der Ausstellung, Name/Funktion + Unterschriftszeile"""

    return f"""Erstelle eine EU-Konformitätserklärung (EU Declaration of Conformity) nach
CRA (VO 2024/2847) **Annex V** i.V.m. Art. 28 (deutsch).
{_vorschlag_block(vorschlag)}

**Produkt:** {projekt.get('name', '')}
**Hersteller:** {projekt.get('unternehmen', '')}
**Produktbeschreibung:** {projekt.get('beschreibung', '')}
**CRA-Produktklasse:** {_klasse_label(klasse)}
**Konformitätsbewertungsweg (Annex VIII):** {weg}
**Zulässig für diese Klasse (Art. 32):** {_req.weg_hinweis(klasse)}
**Notified-Body-Kennnummer:** {nb_nr}
**Angewandte harmonisierte Normen/Spezifikationen:** {norm_liste}

{pflicht_block}

Antworte **ausschließlich** als JSON in genau diesem Schema:
```json
{{
  "titel": "EU-Konformitätserklärung — <Produkt>",
  "doc_text": "Vollständiger Markdown-Text der DoC nach Annex V (alle 8 Punkte)",
  "produkt_identifikation": "Name/Typ/Version",
  "angewandte_normen": ["..."],
  "konformitaetsbewertung_modul": "Modul A|Modul B+C|Modul H|EUCC",
  "notified_body_pflicht": {str(nb_pflicht).lower()},
  "notified_body_kennnummer": "Kennnummer oder leer",
  "fehlende_pflichtfelder": ["Liste der noch zu ergänzenden Annex-V-Felder"],
  "felder": {{
    "produkt_typ": "Typ-/Modellbezeichnung",
    "zusatzangaben": "weitere Angaben nach Anhang V Nr. 8 oder leer",
    "gegenstand": "Gegenstand der Erklärung, sprachlich ausformuliert"
  }}
}}
```

`felder` sind die **einzigen** Angaben, die in das Formular übernommen werden
können — und nur diese drei. Version, Hersteller, Anschrift, Unterzeichner,
Datum, Digest und die Angaben zur notifizierten Stelle stammen aus der Akte;
wird dort etwas anderes geliefert, wird es verworfen.
"""


def parse_konformitaetserklaerung_response(raw: str,
                                           projekt: dict[str, Any] | None = None) -> dict[str, Any]:
    """Parsed Annex-V-DoC-Antwort + ergänzt serverseitige Plausibilitätshinweise."""
    data, reparaturen = _extract_json_mit_bericht(raw)
    klasse = (projekt or {}).get('produktklasse', 'default') or 'default'
    nb_pflicht = klasse in _NB_PFLICHT_KLASSEN
    normen = data.get('angewandte_normen', []) or []
    fehlend = list(data.get('fehlende_pflichtfelder', []) or [])

    # #1885: Die vier handgeschriebenen Hinweise sind entfallen. Drei prüften
    # Leere und wiederholten damit `doc_export.fehlende_pflichtfelder`, der
    # vierte („Keine angewandten Normen angegeben (Annex V Pkt. 6)") war
    # **falsch**: `ANHANG_V` führt Nr. 6 bewusst nicht als Pflichtangabe, weil
    # es zur CRA keine harmonisierten Normen gibt. Zwei Haltungen zur gleichen
    # Rechtsfrage an zwei Stellen sind die Fehlerklasse aus #1731/#1735 — hier
    # in einer Rechtsaussage.
    #
    # Geprüft wird jetzt mit `doc_pruefung`, und zwar nur das, was sich **ohne
    # die Akte** beurteilen lässt: Platzhalter im Modelltext. Widersprüche zur
    # Version und zum Freigabedatum brauchen den Datenbestand; sie entstehen im
    # Endpunkt und beim Ausstellen (`_pruefe_anhang_v`).
    from cra.doc_pruefung import pruefe as _pruefe
    from cra.doc_vorschlag import uebernahme_filter

    felder, verworfen = uebernahme_filter(data.get('felder') or {})
    hinweise = [b['text'] for b in _pruefe(
        {**felder, 'doc_text': data.get('doc_text', '')},
        nb_pflichtig=nb_pflicht) if b.get('art') == 'platzhalter']
    if verworfen:
        hinweise.append(
            "Nicht übernommen, weil diese Angaben aus der Akte stammen und "
            "nicht aus einem Entwurf: " + ", ".join(verworfen) + ".")
    if reparaturen:
        # #2006: Eine stille Reparatur ist eine Lüge — der Mensch soll das
        # Ergebnis gerade dann prüfen, wenn die Antwort beschädigt war.
        hinweise.insert(0, "Die KI-Antwort war kein sauberes JSON und wurde "
                        "automatisch repariert (" + "; ".join(reparaturen)
                        + "). Bitte das übernommene Ergebnis prüfen.")

    return {
        'felder': felder,
        'verworfen': verworfen,
        'titel': data.get('titel', 'EU-Konformitätserklärung (Annex V)'),
        'doc_text': data.get('doc_text', ''),
        'produkt_identifikation': data.get('produkt_identifikation', ''),
        'angewandte_normen': normen,
        'konformitaetsbewertung_modul': data.get('konformitaetsbewertung_modul', 'Modul A'),
        'notified_body_pflicht': bool(data.get('notified_body_pflicht', nb_pflicht)),
        'notified_body_kennnummer': data.get('notified_body_kennnummer', ''),
        'fehlende_pflichtfelder': fehlend,
        'plausibilitaet_hinweise': hinweise,
    }


# ─────────────────────────────────────────────────────────────────────────
# C11 — SBOM-Begleitdokument (Anhang I Teil II) — #1239
# ─────────────────────────────────────────────────────────────────────────

def build_sbom_begleitdoc_prompt(projekt: dict[str, Any],
                                 sboms: list[dict[str, Any]] | None = None) -> str:
    """SBOM-Begleitdokument-Prompt (Copy/Paste). Vorbefüllung aus C1-SBOM-
    Verzeichnis (`cra_sbom`); funktioniert auch ohne SBOM-Daten."""
    sboms = sboms or []
    if sboms:
        zeilen = []
        lizenzen_gesamt: set[str] = set()
        for s in sboms:
            lz = s.get('lizenzen') or []
            if isinstance(lz, list):
                lizenzen_gesamt.update(str(x) for x in lz)
            zeilen.append(
                f"- Release {s.get('release_version', '?')}: Format "
                f"{str(s.get('sbom_format', 'spdx')).upper()}, "
                f"{s.get('komponenten_count', 0)} Komponenten, "
                f"Quelle: {s.get('quelle', '(manuell)')}")
        sbom_block = "\n".join(zeilen)
        lizenz_block = ", ".join(sorted(lizenzen_gesamt)) or "(nicht erfasst)"
    else:
        sbom_block = ("(Noch kein SBOM im C1-Verzeichnis erfasst — bitte Geltungsbereich, "
                      "Format und Komponenten manuell beschreiben.)")
        lizenz_block = "(nicht erfasst)"
    return f"""Erstelle ein CRA-konformes **SBOM-Begleitdokument** (deutsch) nach
CRA (VO 2024/2847) **Anhang I Teil II** (Schwachstellenbehandlung) i.V.m. Anhang VII.

**Produkt:** {projekt.get('name', '')}
**Hersteller:** {projekt.get('unternehmen', '')}
**Vorhandene SBOM-Stände (C1-Verzeichnis):**
{sbom_block}
**Erfasste Lizenzen:** {lizenz_block}

Das Begleitdokument ordnet die SBOM ein und beschreibt:
1. Zweck und Geltungsbereich der SBOM (welche Releases/Komponenten abgedeckt sind)
2. SBOM-Format und -Standard (SPDX / CycloneDX) + Versionsstand
3. Tiefe (Top-Level- vs. transitive Abhängigkeiten)
4. Aktualisierungszyklus/-politik (wann wird die SBOM neu erzeugt)
5. Komponenten- und Lizenzübersicht (inkl. Umgang mit kritischen Lizenzen)
6. Bezug zur Schwachstellenbehandlung (Anhang I Teil II): Monitoring, CVE-Mapping,
   Sicherheitsupdates für Drittkomponenten
7. Bezugsquelle/Verteilung der SBOM für Nutzer und Marktaufsicht

Antworte **ausschließlich** als JSON:
```json
{{
  "titel": "SBOM-Begleitdokument — <Produkt>",
  "doc_text": "Vollständiger Markdown-Text des Begleitdokuments (Punkte 1-7)",
  "sbom_format": "SPDX|CycloneDX|gemischt",
  "geltungsbereich": "Kurzbeschreibung des abgedeckten Umfangs",
  "aktualisierungszyklus": "z.B. je Release / monatlich / bei jedem Build",
  "bezug_schwachstellenbehandlung": "Wie die SBOM in das PSIRT/CVE-Monitoring einfließt"
}}
```
"""


def parse_sbom_begleitdoc_response(raw: str) -> dict[str, Any]:
    data, reparaturen = _extract_json_mit_bericht(raw)
    hinweise: list[str] = []
    if reparaturen:
        hinweise.append("Die KI-Antwort war kein sauberes JSON und wurde "
                        "automatisch repariert (" + "; ".join(reparaturen)
                        + "). Bitte das übernommene Ergebnis prüfen.")
    return {
        'titel': data.get('titel', 'SBOM-Begleitdokument'),
        'doc_text': data.get('doc_text', ''),
        'sbom_format': data.get('sbom_format', 'SPDX'),
        'geltungsbereich': data.get('geltungsbereich', ''),
        'aktualisierungszyklus': data.get('aktualisierungszyklus', 'je Release'),
        'bezug_schwachstellenbehandlung': data.get('bezug_schwachstellenbehandlung', ''),
        'plausibilitaet_hinweise': hinweise,
    }


# ─────────────────────────────────────────────────────────────────────────
# Versions-Änderungen zusammenfassen (#1249)
# Aufbau auf dem Repo-Import (#1248): rohe Commits/PRs/Changelog → kompakte
# „Wesentliche Änderungen je Version"-Liste für DoC (Annex V) + Tech-Doku (Annex VII).
# ─────────────────────────────────────────────────────────────────────────

# Stichworte, die typischerweise auf eine CRA-/security-relevante (ggf.
# „wesentliche") Änderung hindeuten — als Hinweis im Prompt + Heuristik-Markierung.
_CRA_RELEVANT_HINTS = (
    'auth', 'login', 'passwort', 'password', 'token', 'oauth', 'session',
    'crypto', 'krypto', 'tls', 'ssl', 'cipher', 'encrypt', 'hash', 'signatur',
    'cve', 'vuln', 'security', 'sicherheit', 'xss', 'sqli', 'injection',
    'permission', 'berechtigung', 'rbac', 'privilege', 'sandbox',
    'network', 'netzwerk', 'port', 'endpoint', 'api', 'interface', 'schnittstelle',
    'dependency', 'dependencies', 'abhängigkeit', 'upgrade', 'bump', 'sbom',
    'update', 'patch', 'firmware', 'boot', 'secret',
)


def _changes_block(changes: dict[str, Any] | None) -> str:
    """Rohe Änderungsliste (#1248-Format) als kompakten Prompt-Text rendern.
    Funktioniert auch mit manuell eingefügtem Freitext (Fallback ohne Repo)."""
    changes = changes or {}
    commits = changes.get('commits') or []
    files = changes.get('changed_files') or []
    changelog = str(changes.get('changelog') or '').strip()
    zeilen: list[str] = []
    for c in commits[:200]:
        if isinstance(c, dict):
            msg = str(c.get('message') or '').strip().splitlines()[0:1]
            zeilen.append(f"- {msg[0] if msg else ''} ({c.get('sha', '')})")
        else:
            zeilen.append(f"- {str(c).strip()}")
    commit_block = "\n".join(zeilen) or "(keine Commits übermittelt)"
    file_block = ", ".join(str(f) for f in files[:80]) or "(keine Dateiliste)"
    out = f"**Commits / PR-Titel:**\n{commit_block}\n\n**Geänderte Dateien:** {file_block}"
    if changelog:
        out += f"\n\n**CHANGELOG-Auszug:**\n{changelog[:4000]}"
    return out


def build_version_changes_prompt(changes: dict[str, Any] | None,
                                 base: str = '', head: str = '',
                                 projekt: dict[str, Any] | None = None) -> str:
    """Prompt (Copy/Paste) für die Verdichtung der Versions-Änderungen (#1249).

    Erzeugt eine kompakte „Wesentliche Änderungen"-Liste, markiert CRA-/security-
    relevante Punkte und gibt einen Hinweis „mögliche wesentliche Änderung →
    Konformität prüfen". Input = strukturierte Liste aus dem Import (#1248) oder
    manuell eingefügter Freitext (Fallback)."""
    projekt = projekt or {}
    spanne = f"{base or '?'} → {head or '?'}"
    return f"""Du bist ein CRA-Experte (EU Cyber Resilience Act, VO 2024/2847).

Fasse die folgenden Repository-Änderungen einer Produktversion zu einer prägnanten
**„Wesentliche Änderungen"**-Liste zusammen. Hebe **CRA-/security-relevante**
Änderungen hervor (z. B. neue Netzwerk-Schnittstellen, Krypto-/Auth-Änderungen,
neue Abhängigkeiten, Schwachstellen-Fixes). Eine **wesentliche Änderung**
(„substantial modification") kann eine erneute Konformitätsbewertung auslösen —
markiere solche Kandidaten ausdrücklich.

**Produkt:** {projekt.get('name', '')}
**Hersteller:** {projekt.get('unternehmen', '')}
**Versions-Spanne:** {spanne}

{_changes_block(changes)}

Antworte **ausschließlich** als JSON in genau diesem Schema:
```json
{{
  "version": "{head or ''}",
  "zusammenfassung": "1-3 Sätze Gesamteinordnung der Version",
  "aenderungen": [
    {{
      "titel": "Kurztitel der Änderung",
      "beschreibung": "1-2 Sätze",
      "cra_relevant": true,
      "moegliche_wesentliche_aenderung": false,
      "kategorie": "security|feature|fix|dependency|sonstiges"
    }}
  ],
  "konformitaet_pruefen": false,
  "hinweis": "Begründung, falls eine Konformitätsprüfung empfohlen wird"
}}
```
"""


def parse_version_changes_response(raw: str) -> dict[str, Any]:
    """Parsed die Versions-Zusammenfassung + härtet die Markierungen serverseitig
    (Heuristik markiert security-Stichworte zusätzlich, falls ChatGPT sie übersieht)."""
    data = _extract_json(raw)
    aenderungen_in = data.get('aenderungen') or []
    aenderungen: list[dict[str, Any]] = []
    konformitaet_pruefen = bool(data.get('konformitaet_pruefen', False))
    for a in aenderungen_in:
        if not isinstance(a, dict):
            a = {'titel': str(a), 'beschreibung': ''}
        text = f"{a.get('titel', '')} {a.get('beschreibung', '')}".lower()
        heur = any(h in text for h in _CRA_RELEVANT_HINTS)
        cra_relevant = bool(a.get('cra_relevant', False)) or heur
        wesentlich = bool(a.get('moegliche_wesentliche_aenderung', False))
        if wesentlich:
            konformitaet_pruefen = True
        aenderungen.append({
            'titel': str(a.get('titel', '')),
            'beschreibung': str(a.get('beschreibung', '')),
            'cra_relevant': cra_relevant,
            'moegliche_wesentliche_aenderung': wesentlich,
            'kategorie': str(a.get('kategorie', 'sonstiges')),
        })
    return {
        'version': str(data.get('version', '')),
        'zusammenfassung': str(data.get('zusammenfassung', '')),
        'aenderungen': aenderungen,
        'konformitaet_pruefen': konformitaet_pruefen,
        'hinweis': str(data.get('hinweis', '')),
    }


def version_changes_to_markdown(parsed: dict[str, Any]) -> str:
    """Geparstes Ergebnis als Markdown-Abschnitt „Wesentliche Änderungen" rendern —
    zum Übernehmen in Konformitätserklärung (#1237) / technische Doku (#1236)."""
    version = parsed.get('version') or ''
    lines = [f"## Wesentliche Änderungen{f' — Version {version}' if version else ''}", ""]
    if parsed.get('zusammenfassung'):
        lines += [parsed['zusammenfassung'], ""]
    for a in parsed.get('aenderungen') or []:
        marker = ''
        if a.get('moegliche_wesentliche_aenderung'):
            marker = ' ⚠️ **mögliche wesentliche Änderung — Konformität prüfen**'
        elif a.get('cra_relevant'):
            marker = ' 🔒 *CRA-/security-relevant*'
        titel = a.get('titel') or '(ohne Titel)'
        beschreibung = a.get('beschreibung') or ''
        lines.append(f"- **{titel}**{marker}" + (f": {beschreibung}" if beschreibung else ''))
    if parsed.get('konformitaet_pruefen'):
        # Hinweis außerhalb des f-Strings bauen (mehrzeilige f-String-Ausdrücke
        # sind erst ab Python 3.12 / PEP 701 erlaubt; Prod läuft auf 3.11).
        _hinweis = parsed.get('hinweis') or (
            'Diese Version enthält mögliche wesentliche Änderungen — '
            'Konformitätsbewertung prüfen.')
        lines += ["", f"> ⚠️ {_hinweis}"]
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────
# Helper
# ─────────────────────────────────────────────────────────────────────────

def _extract_json_mit_bericht(raw: str) -> tuple[dict[str, Any], list[str]]:
    """Robuste JSON-Extraktion mit Reparaturbericht — die eine Stelle (#2186).

    Daran scheiterten die **Dokument**-Assistenten (EU-Konformitätserklärung,
    SBOM-Begleitdokument): lange deutsche Prosa mit Begriffen in geraden
    Anführungszeichen, ein unescaptes ``"`` → früher ``{}`` → „parst nicht"."""
    return extrahiere_json_mit_bericht(raw, context="cra-wizard")


def _extract_json(raw: str) -> dict[str, Any]:
    """Wie :func:`_extract_json_mit_bericht`, ohne den Reparaturbericht."""
    return extrahiere_json_mit_bericht(raw, context="cra-wizard")[0]
