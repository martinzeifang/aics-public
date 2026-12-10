# Unterschrift (SES · AES · QES)

Mit dem Modul **Unterschrift** werden Dokumente elektronisch unterschrieben —
von der einfachen Unterschrift im Haus bis zur qualifizierten elektronischen
Signatur über einen Vertrauensdiensteanbieter. Grundlage ist die
eIDAS-Verordnung (EU) Nr. 910/2014.

> Allgemeine Orientierung — ersetzt keine Rechtsberatung. Maßgeblich sind
> Gesetz, Vertrag und die Anforderung des Empfängers.

## Die drei Stufen

Die **Stufe** bestimmt die Rechtswirkung, nicht das Aussehen. Ein eingefügtes
Bild einer Unterschrift ist für sich keine AES oder QES; die Stufe kommt aus der
kryptografischen Signatur dahinter.

| Stufe | Fundstelle | Wann richtig | Grenzen |
|---|---|---|---|
| **SES** — einfach | eIDAS Art. 3 Nr. 10, Art. 25 Abs. 1 | Interne Freigaben, Protokolle, Berichte, alles ohne Formvorschrift | Kein eingebettetes Zertifikat; Zuordnung über Anmeldung und Revisionspfad; ersetzt keine Schriftform |
| **AES** — fortgeschritten | eIDAS Art. 3 Nr. 11, Art. 26 | EU-Konformitätserklärung, Privatgutachten, Nachweise gegenüber Kunden | Mit Haus-Zertifikat steht die Signatur für die Organisation; persönliche AES braucht ein persönliches Zertifikat; ersetzt keine Schriftform |
| **QES** — qualifiziert | eIDAS Art. 3 Nr. 12, Art. 25 Abs. 2; BGB § 126a; ZPO §§ 130a, 371a | Gesetzliche Schriftform, Gerichtsgutachten, wo der Empfänger sie verlangt | Nur über einen qualifizierten Anbieter mit Identitätsprüfung; Kosten je Signatur; Datenausgang; bei ausgeschlossener elektronischer Form (z. B. § 623 BGB) unwirksam |

**Art. 26 eIDAS** verlangt für die AES: eindeutig dem Unterzeichner zugeordnet,
Identifizierung möglich, erstellt mit Daten unter seiner alleinigen Kontrolle,
nachträgliche Änderung erkennbar. Nur die **QES** hat nach Art. 25 Abs. 2 die
Rechtswirkung einer handschriftlichen Unterschrift; nach § 126a BGB ersetzt nur
sie die gesetzliche Schriftform.

## Anbieter und Typen

| Anbieter | Stufen | Möglichkeiten | Grenzen |
|---|---|---|---|
| Lokal · SES | SES | Sofort, ohne Zertifikat, ohne Datenausgang | Keine in Acrobat sichtbare Signatur |
| Lokal · AES mit Haus-Zertifikat | AES | Kostenlos, eingebettete PAdES-Signatur, ohne Datenausgang | Acrobat meldet „Identität unbekannt“, bis das Stammzertifikat beim Empfänger installiert ist; steht für die Organisation |
| Lokal · AES mit importiertem Zertifikat | AES | Identität von der Zertifizierungsstelle geprüft; mit AATL-Zertifikat in Acrobat vertrauenswürdig | Schlüssel liegt verschlüsselt auf dem Server — „alleinige Kontrolle“ eingeschränkt |
| D-Trust sign-me (CSC) | QES | Echte QES; nur der Hash verlässt das Haus | Konto, Identifizierung per Ausweis, Kosten je Signatur |
| DocuSign | je nach Produkt | Externe Unterzeichner per E-Mail | Ganzes PDF geht an den Anbieter; QES nur mit EU-qualifiziertem Angebot |
| Adobe Acrobat Sign | je nach Produkt | Wie DocuSign | Wie DocuSign |

Weitere qualifizierte Anbieter mit **CSC-Schnittstelle** werden wie D-Trust
angebunden. Externe Anbieter melden das Ergebnis per Webhook; ist die
Installation von außen nicht erreichbar, holt **Status abrufen** am Vorgang das
Ergebnis.

## Welche Stufe für welches Dokument?

- **Interne Freigaben, Protokolle, Berichte** → SES.
- **EU-Konformitätserklärung** (CRA Anhang V Nr. 8, AI Act Art. 47) → AES, am
  besten mit persönlichem Zertifikat; QES, wenn Kunde oder Behörde sie verlangt.
  Eine Erklärung im **Entwurf** lässt die Suite nicht unterschreiben.
- **Privatgutachten, Prüfberichte** → AES; QES bei Verlangen oder vereinbarter Schriftform.
- **Gerichtsgutachten** → QES (§ 130a Abs. 3 ZPO) — oder einfach signiert über
  einen sicheren Übermittlungsweg (z. B. eBO, beA) außerhalb der Suite.
- **Gesetzliche Schriftform** → QES (§ 126a BGB).
- **Unterschriften Externer** → DocuSign oder Adobe Acrobat Sign.

## Einrichtung

*Administration → Unterschriften* (Recht `signatur:manage`). Der Knopf
**Hilfe** oben rechts öffnet diese Übersicht.

1. **Einsatzbereitschaft** — zeigt je Stufe, ob und über welchen Anbieter sie
   nutzbar ist. SES ist ohne Einrichtung bereit.
2. **AES-Zertifikat** — Haus-Zertifikat erzeugen (Name, Organisation) oder ein
   Zertifikat als PKCS#12 mit Passwort importieren, dann für AES wählen. Das
   Passwort wird verschlüsselt gespeichert.
3. **Externe Anbieter (QES)** — Zugangsdaten je Anbieter eintragen und
   aktivieren. „verfügbar“ erscheint erst mit vollständigen Zugangsdaten; ein
   leeres Geheimnisfeld überschreibt nichts.
4. **Standard-Anbieter je Stufe** — wer einen neuen Vorgang übernimmt.
5. **Abweichend je Mandant** — anderer Anbieter für einzelne Firmen.

## Unterschreiben

- PDF hochladen → der Dialog zeigt das Dokument; Felder für **Unterschrift**,
  **Name** und **Datum** setzen (Klick, Ziehen, Pfeiltasten). Eine
  Unterschriftslinie im Dokument wird als Feld vorgeschlagen.
- Unterschrift wählen: **Stil** (Name in einer Handschrift), **Zeichnen** oder
  **Hochladen**; als „Meine Unterschrift“ speicherbar.
- **Fertigstellen** stempelt die Unterschrift sichtbar ein (mit Zeile
  „Elektronisch unterschrieben · Vorgang · Name · Zeit“) und versiegelt danach
  in der Stufe des Vorgangs.
- **Unterschreiben & herunterladen** steht direkt an der EU-Konformitätserklärung
  und an den Berichten im Berichts-Center.

## Liste, Sichtbarkeit und Archiv

- Jede Person sieht nur Vorgänge, auf die sie Zugriff hat: der eigenen Firmen
  (Firmen-Freigabe), der Module, in denen sie Rechte hat, sowie eigene und
  solche, in denen sie Unterzeichner ist.
- Filter: Suche, Status, Stufe, Anbieter, Herkunft, Firma, Zeitraum, „nur
  meine“; Spalten sortierbar; Seiten zu 25.
- **Archiv**: abgeschlossene Vorgänge einzeln oder als Auswahl ablegen. Sie
  verschwinden aus der Liste, bleiben unverändert erhalten und lassen sich
  zurückholen. Die Ablage ändert die Gültigkeit der Unterschrift nicht.

## Prüfen

**Prüfen** unterscheidet **intakt** (seit der Signatur unverändert) von
**vertrauenswürdig** (Zertifikat aus einer anerkannten Liste wie der
EU-Vertrauensliste oder der Adobe-Liste). Eine AES mit Haus-Zertifikat ist
intakt, aber ohne installiertes Stammzertifikat nicht vertrauenswürdig.

## Sicherheit der Einrichtung

- **Wer richtet ein?** Anbieter, Zugangsdaten, Zuordnungen und Zertifikate gelten
  für alle Mandanten. Sie verwalten Administratoren und die Rolle
  „Signatur-Verantwortlicher“ — nur Konten **ohne** Firmenbeschränkung. Die
  allgemeine Rolle „Bearbeiter“ (editor) bereitet Vorgänge vor, verwaltet aber
  nicht.
- **Welche Adressen?** Die Basis-URL eines Anbieters muss ein bekannter Endpunkt
  sein (DocuSign: `docusign.net`/`docusign.com`, Adobe: `adobesign.com`,
  D-Trust: `sign-me.de`/`d-trust.net`). Ein weiterer QTSP über die generische
  CSC-Schnittstelle wird unter *Einstellungen → Erlaubte Ziele (Egress)*
  freigegeben. Private und interne Adressen sind nur über diese Liste erreichbar.
  Geprüft wird beim Speichern **und** vor jedem Aufruf.
- **Zugangsdaten gehören zur Adresse.** Wird die Basis-URL geändert, ohne neue
  Zugangsdaten mitzugeben, werden die gespeicherten verworfen.
