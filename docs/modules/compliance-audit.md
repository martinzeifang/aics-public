# Compliance-Audit

Das Compliance-Audit erhebt per Fragenkatalog, **wie weit eine Organisation
gegenüber einem Framework tatsächlich ist**, und meldet ihr das Ergebnis als
*Wasserstandsmeldung* zurück: vollständig, weitgehend, teilweise oder nicht
compliant.

Es ist damit die Standortbestimmung am Anfang eines Vorhabens — nicht die
gutachterliche Äußerung am Ende. Dafür gibt es das
[Gutachten-Modul](gutachten.md), in das sich ein Audit überführen lässt.

!!! info "Im Grundpreis enthalten"
    Das Compliance-Audit gehört wie die Risikobewertung zu den Grundpreis-Modulen
    und ist bei jeder gültigen Lizenz nutzbar. In den Einstellungen lässt es sich
    ausblenden, wenn es nicht gebraucht wird.

## Abgrenzung zum Gutachten

|  | Compliance-Audit | Gutachten |
| --- | --- | --- |
| Zweck | Umsetzungsstand erheben | gutachterlich Stellung nehmen |
| Ergebnis | Wasserstandsmeldung mit Stufe | Gutachten (ggf. für ein Gericht) |
| Adressat | der Kunde selbst | Auftraggeber, Gericht, Dritte |
| Lizenz | im Grundpreis | kostenpflichtig, nur mit expliziter Nennung |

Bis Version 7.3.0 war das Audit Teil des Gutachten-Moduls. Seit **7.4.0** ist es
ein eigenes Modul mit eigener Navigation, eigener Lizenzierung und eigenen
Berechtigungen. Die Verbindung bleibt: aus einem Audit lässt sich ein Gutachten
ableiten, wobei die übernommenen Befunde bewusst leer bleiben und persönlich neu
formuliert werden müssen (§ 407a ZPO).

## Ablauf

1. **Audit anlegen** und einer Firma zuordnen. Die Zuordnung ist Grundlage für
   Mandantentrennung und Abrechnung.
2. **Framework-Bibliothek füllen**: Regulierungstext herunterladen oder als PDF
   hochladen, dann in Abschnitte einlesen. Die Fragen bleiben auf diese
   Fundstellen bezogen.
3. **Fragen erzeugen**: Prompt generieren, von der KI beantworten lassen,
   Fragen importieren. Eigene Fragen lassen sich ergänzen.
4. **Fragebogen exportieren** (XLSX), beim Kunden ausfüllen lassen und
   **wieder importieren**.
5. **Erfüllung setzen** je Frage: erfüllt · teilweise · nicht erfüllt ·
   nicht anwendbar · offen.
6. **Wasserstandsmeldung erstellen** — die Stufe wird gerechnet, die KI
   formuliert den Text für den Kunden.

## Wie die Stufe zustande kommt

Die Compliance-Stufe ist eine Zusage an den Kunden. Sie wird deshalb
**deterministisch aus den Antworten berechnet** und nicht von der KI vergeben:
bei gleichen Antworten kommt immer dieselbe Stufe heraus, und jede Stufe lässt
sich Frage für Frage belegen.

```
Quote = (1 × erfüllt + 0,5 × teilweise) ÷ (alle Fragen − nicht anwendbare)
```

| Stufe | Bedingung |
| --- | --- |
| vollständig compliant | Quote 100 % **und** keine offene Frage |
| weitgehend compliant | Quote ab 80 % |
| teilweise compliant | Quote ab 40 % |
| nicht compliant | darunter |

Zwei Festlegungen sind dabei wichtig:

- **Nicht anwendbare Fragen fallen vollständig heraus.** Das ist eine
  Scope-Entscheidung des Auditors und muss begründbar sein, denn sie hebt die
  Quote.
- **Offene Fragen zählen wie „nicht erfüllt".** Was nicht belegt ist, ist nicht
  nachgewiesen. Ein Audit mit 10 von 200 beantworteten Fragen kann deshalb nicht
  „vollständig compliant" ergeben, auch wenn alle 10 Antworten gut sind.

Damit der Unterschied zwischen *schlecht erfüllt* und *noch nicht erhoben*
sichtbar bleibt, weist das Modul zusätzlich die Quote nur der bewerteten Fragen
und die Abdeckung aus.

Die Rolle der KI ist bewusst eng: Sie erhält die Stufe als Vorgabe, darf sie
nicht ändern, und liefert Begründung, Hauptlücken und Maßnahmenvorschläge. Jede
Meldung wird mit gerechnetem Stand und KI-Text **getrennt** archiviert, damit
nachvollziehbar bleibt, was gerechnet und was formuliert wurde.

## Bestehende Audits aus älteren Versionen

Vor 7.4.0 gab es je Frage nur ein Freitext-Feld mit einer je Projekt
konfigurierbaren Notenskala. Daraus lässt sich keine belastbare Compliance-Aussage
rechnen. Für Bestandsprojekte gibt es deshalb die Funktion
**„Alte Bewertungen übernehmen"**: Sie leitet die Erfüllung einmalig aus dem
Freitext ab (`erfüllt`, `ja`, `konform` → erfüllt; `teilweise`, `ausreichend` →
teilweise; `mangelhaft`, `nein` → nicht erfüllt; `n/a`, `entfällt` → nicht
anwendbar). Bereits gesetzte Werte werden dabei **nie** überschrieben — eine
bewusste Entscheidung des Auditors gewinnt immer.

## Eigene Word-Vorlagen

Neben den programmatischen Berichten (Berichts-Center) lässt sich der Auditbericht
in eine **eigene Word-Vorlage** rendern — DOCX und PDF, über die zentrale,
Admin-verwaltete [Word-Vorlagen-Engine](../index.md). Der Weg ist derselbe wie in
CRA/NIS2/AI-Act/DSGVO: Vorlage unter **Administration → Word-Vorlagen** hochladen
(Modul „Compliance-Audit"), Platzhalter als `{{ jinja }}` schreiben. Rendern erfordert
die Permission `COMPLIANCE_AUDIT_EXPORT`.

**Verwendet wird die Vorlage im Berichts-Center** (Reiter „📄 Berichte"): oben die
Auswahl **Vorlage** — „Standard-Bericht (ohne Vorlage)" oder eine der hochgeladenen.
Eine als Standard markierte Vorlage ist vorausgewählt. Die Auswahl gilt für „📝 Word",
„📄 PDF" und „💾 Ablegen"; in der Historie steht je Bericht, mit welcher Vorlage er
erzeugt wurde.

Eine Vorlage ist das **ganze Dokument**, nicht ein Berichtstyp. Der gewählte Typ steht
als `{{ bericht_typ }}` im Kontext (`gesamt` · `anforderungen` · `massnahmen`), die
Vorlage kann also selbst verzweigen:

```jinja
{% if bericht_typ == 'massnahmen' %}…nur die Lücken…{% endif %}
```

Die vollständige Variablenliste zeigt die Admin-Oberfläche vor dem Hochladen; sie
kommt aus `compliance_audit/template_context.py`. Die wichtigsten Platzhalter:

| Platzhalter | Inhalt |
|---|---|
| `{{ projekt.name }}`, `{{ projekt.unternehmen }}` | Projekt und auditierte Organisation |
| `{{ projekt.frameworks_text }}` | geprüfte Frameworks als Text, z. B. „NIS2, CRA" |
| `{{ meta.stufe_label }}` | gerechnete Stufe im Klartext, z. B. „weitgehend compliant" |
| `{{ meta.stufe }}` | dieselbe Stufe als Schlüsselwort, für `{% if %}` in der Vorlage |
| `{{ meta.quote_prozent }}` | Erfüllungsquote; offene Fragen zählen wie „nicht erfüllt" |
| `{{ meta.abdeckung_prozent }}` | Erhebungsstand (Anteil beantworteter Fragen) |
| `{{ meta.fragen.offen }}` | Zählung je Erfüllungsgrad (`gesamt`, `erfuellt`, `offen`, …) |
| `{% for f in frameworks %}` | Stand je Framework (`quote_prozent`, `stufe_label`) |
| `{% for q in fragen %}` | alle Fragen mit `erfuellung_label` im Klartext |
| `{% for lk in luecken %}` | nur die Lücken, nicht erfüllt zuerst |
| `{{ bericht.zusammenfassung }}` | KI-Auditbericht-Entwurf, falls erzeugt |

Zwei Eigenschaften sind bewusst so gebaut:

- **Die Zahlen sind dieselben wie in der App.** Stufe und Quote kommen aus
  derselben Berechnung wie Wasserstandsmeldung, Dashboard und Berichts-Center.
  Eine Vorlage kann keine abweichende Zahl drucken.
- **Fehlende Daten brechen den Export nicht.** Der Kontext enthält niemals
  `None` — ohne KI-Entwurf bleiben dessen Felder leer, und ein unbekanntes
  Projekt rendert mit leeren Vorgaben statt mit einem Fehler.

## KI-Texte überarbeiten (v8.0.4)

Wasserstandsmeldung und Auditbericht-Entwurf trugen den Hinweis „🤖 KI-generiert —
fachlich zu prüfen" und waren **nur ansehbar**. Prüfen hieß: neu erzeugen lassen
und hoffen. Beide lassen sich jetzt überarbeiten.

* **Wasserstandsmeldung:** „✏️ Text überarbeiten" öffnet Mitteilung, Einschätzung
  je Framework, Hauptlücken, nächste Schritte, Maßnahmen (mit Priorität und
  Aufwand) und Fazit zum Bearbeiten. Gespeichert wird über
  `PUT /api/compliance-audit/<projekt>/wasserstand/<id>`.
* **Auditbericht-Entwurf:** „✏️ Entwurf überarbeiten" im Reiter „📄 Berichte";
  gespeichert über den vorhandenen `PUT …/bericht/draft`. Der Gesamtbericht
  übernimmt den überarbeiteten Entwurf.

**Der gerechnete Stand bleibt unberührt.** Stufe und Quote folgen den Antworten
(`compliance_audit/status.py`) und sind nicht verhandelbar; überarbeitet wird nur,
was formuliert wurde. Die KI-Fassung wandert beim ersten Bearbeiten nach
`ki_original_json` und bleibt erhalten — sonst wäre später nicht unterscheidbar,
was die Maschine formuliert und was ein Mensch verantwortet hat. `bearbeitet_von`
und `bearbeitet_am` halten fest, wer den Text übernommen hat; die Herkunftszeile
wechselt dann von „fachlich noch nicht geprüft" auf „überarbeitet von <Person> am
<Datum> — damit fachlich verantwortet".

**Darstellung:** Modelltext wird als Markdown gerendert (`ProsaText`, escapen →
DOMPurify). Vorher stand `**teilweise erfüllt**` mit Sternchen im Kundentext, und
aus „- Punkt" wurde keine Liste. Die Maßnahmen stehen als Liste statt in einer
vierspaltigen Tabelle, in der die Begründung zur Spalte von zwei Wörtern Breite
wurde.

## Mandantentrennung neuer Audits (v8.9.1 · #2297)

Ein Compliance-Audit gehört über das Feld **Unternehmen** zu einer Firma. Die
Zugriffsprüfung je Firma (`allowed_firmen`) liest dafür die Spalte `firmen_id`. Bis 8.9.1
wurde sie nur beim **Start der Anwendung** nachgetragen: Ein neu angelegtes Audit war bis
zum nächsten Neustart **keiner Firma zugeordnet**, und die Prüfung ließ den Zugriff zu.
Konten anderer Mandanten konnten es über die Audit-Seiten lesen.

Seit 8.9.1 wird die Firma **beim Speichern** zugeordnet, also beim Anlegen und bei jeder
Änderung des Unternehmens. Das ist dieselbe Funktion wie in CRA, NIS2, DSGVO, AI Act und
Risikobewertung (`shared/firmen_link.assign_firmen_id_on_save`). Ein Audit, dessen
Unternehmen keiner angelegten Firma entspricht, bleibt ohne Zuordnung; unter
**Administration → Firmen-Zuordnung** lässt es sich von Hand zuordnen.

Betroffen waren die Fassungen **8.7.0 bis 8.8.0** sowie die Vorabfassungen 8.9.x. Davor
deckte die Firmen-Prüfung Audits gar nicht ab (#2031, behoben in 8.7.0). Der
Sicherheitshinweis steht in den Freigabehinweisen von 8.9.1.


## Projektnamen (v8.9.2 · #2305/#2306)

- **Kein Schrägstrich im Namen.** Der Projektname ist Teil der Adresse
  (`/api/compliance-audit/<name>/…`). Neue Projekte mit `/` oder `\` im Namen
  lehnt der Server mit 400 ab — wie im Gutachten-Modul (#944). Für eine Norm wie
  „ISO/IEC 27001“ im Namen genügt „ISO-IEC 27001“; die ausformulierte Prüffrage
  gehört in das Feld **Audit-Frage** (#2133), nicht in den Namen. Bestehende
  Projekte mit Schrägstrich bleiben erreichbar: Die Routen nehmen den Namen als
  Pfad und lassen sich damit öffnen, bearbeiten und löschen.
- **Lange Namen verschieben die Anzeige nicht.** Projektauswahl und Sidebar
  kürzen mit Auslassungspunkten und zeigen den vollen Namen als Tooltip; die
  Kacheln der Startansicht brechen um.
- **Namen nachträglich ändern (#2307).** Im Dialog „Projekt bearbeiten“ steht
  der Projektname als Feld. Der Name ist der Schlüssel des Audits; umbenannt
  werden deshalb in **einer** Transaktion auch Fragen, Bewertungen,
  Berichtsentwurf, Wasserstandsmeldungen, Berichtsliste, KI-Herkunft,
  gespeicherte Prompt-Hinweise und die Norm-Zitate der Gutachten-Brücke
  (`compliance_audit/umbenennen.py`, `POST /api/compliance-audit/<name>/umbenennen`).
  Abgelehnt werden leere Namen, Schrägstriche (400) und ein bereits vergebener
  Name (409). **Historie bleibt**: Audit-Protokoll, Konvertierungs-Protokoll,
  Freitexte und Dateinamen erzeugter Berichte tragen weiter den damaligen Namen.
