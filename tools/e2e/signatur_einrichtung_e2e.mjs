// Firefox-E2E: Unterschriften einrichten + externer Ablauf + AES-Rundlauf (#2217–#2221).
//
// Geht den Weg, den Admin und Anwender gehen — und prüft das ERGEBNIS, nicht die
// Existenz eines Elements: Der frühere Check „Download-Link ✔" war grün, während
// der Link 401 lieferte (#2219). Hier wird die Datei wirklich geladen und auf
// %PDF geprüft, und das signierte PDF wird durch die Verifikation geschickt.
//
// Kein externer Versand: Der Egress-Dialog wird geöffnet und ABGEBROCHEN. Die
// DocuSign-Zugangsdaten sind Attrappen; am Ende wird DocuSign wieder deaktiviert
// und der QES-Standard zurückgesetzt (AICS_AUFRAEUMEN=0 lässt den Stand stehen).
//
// ENV: AICS_BASE (Vorgabe lokal https://localhost:5173) · AICS_EMAIL/AICS_PASSWORD
//      (Vorgabe Demo-Admin) · AICS_FRISCH=1 → Anfangszustand prüfen (frische DB)
//      · AICS_HEADED=1
import { firefox } from 'playwright';
import { mkdirSync, readFileSync, existsSync } from 'fs';

const BASE = process.env.AICS_BASE || 'https://localhost:5173';
const EMAIL = process.env.AICS_EMAIL || 'admin@example.com';
const PW = process.env.AICS_PASSWORD || 'admin-password';
const PDF = process.env.AICS_PDF || '/tmp/e2e_sig_test.pdf';
const FRISCH = process.env.AICS_FRISCH === '1';
const AUFRAEUMEN = process.env.AICS_AUFRAEUMEN !== '0';
const SHOTS = new URL('./out/signatur_einrichtung/', import.meta.url).pathname;
const STEMPEL = new Date().toISOString().slice(11, 19).replace(/:/g, '');

const fehler = [], funde = [];
const warte = ms => new Promise(r => setTimeout(r, ms));
const chk = (ok, txt) => { funde.push((ok ? '✔ OK' : '✖ FEHLT') + ': ' + txt); };
// Auf einen ZUSTAND warten, nicht eine feste Zeit: Auf Dev (zwei gunicorn-Worker,
// RSA-Erzeugung, PKCS#12 je Katalogabfrage) kam der Katalog nach 2,5 s noch nicht
// zurück — der Test las einen Zwischenstand ab und meldete einen Fehler, den es
// nicht gab. Gibt den letzten Wert der Prüfung zurück.
async function bis(pruefung, ms = 20000) {
  const ende = Date.now() + ms;
  let letzter = false;
  while (Date.now() < ende) {
    try { letzter = await pruefung(); } catch { letzter = false; }
    if (letzter) return true;
    await warte(300);
  }
  return false;
}
async function schuss(p, n) {
  try { await p.screenshot({ path: `${SHOTS}${n}.png`, fullPage: true }); console.log('  📷 ' + n); } catch { /* egal */ }
}
async function zustand(page, stufe) {
  return (await page.locator(`[data-testid="as-status"] tr[data-stufe="${stufe}"] .as-zustand`)
    .innerText()).trim();
}
async function karte(page, name) { return page.locator(`[data-anbieter="${name}"]`); }

// Seit Sprint #52 (#2231) öffnet ein lokaler Vorgang nach dem Anlegen direkt den
// Unterschreiben-Dialog (DocuSign-Ablauf). Dieser Test prüft den Weg ohne
// sichtbare Unterschrift — den Dialog also schließen; der Vorgang bleibt stehen.
async function unterschreibenDialogSchliessen(page) {
  const d = page.locator('.mr-dialog:has([data-testid="ud-ansicht"])');
  // #2259: 3 s reichten unter Last auf docker01 nicht — der Dialog kam später,
  // blieb offen und verdeckte die Liste. Jetzt bis 60 s.
  for (let i = 0; i < 300; i++) {
    if (await d.count()) { await d.locator('.mr-schliessen').click(); await page.waitForTimeout(500); return true; }
    await page.waitForTimeout(200);
  }
  return false;
}

async function neuerVorgang(page, titel, stufe, anbieter) {
  await page.getByRole('button', { name: /Neuer Signaturvorgang/i }).click(); await warte(400);
  await page.locator('.sv-form input[type="file"]').setInputFiles(PDF);
  await page.locator('.sv-form input[type="text"]').first().fill(titel);
  await page.locator('[data-testid="sv-stufe"]').selectOption(stufe);
  if (anbieter) await page.locator('[data-testid="sv-anbieter"]').selectOption(anbieter);
  // #2259: auf die Antwort des Anlegens warten statt auf eine feste Zeit.
  const antwort = page.waitForResponse(r => r.request().method() === 'POST'
    && /\/api\/signatur\/vorgaenge$/.test(new URL(r.url()).pathname), { timeout: 180000 });
  await page.getByRole('button', { name: /^Vorgang anlegen$/i }).click();
  await antwort; await warte(500);
  // Nur der lokale Anbieter öffnet direkt die Platzierung (#2231).
  if (!anbieter || anbieter === 'lokal') {
    if (!(await unterschreibenDialogSchliessen(page))) await schuss(page, 'dialog_kam_nicht');
  } else {
    // Extern öffnet die Anwendung nach der Anlage das Detail (#2220) — das ist
    // ein zweiter Abruf; auf ihn warten, nicht auf eine feste Zeit.
    await page.locator('[data-testid="sv-detail"]').waitFor({ state: 'visible', timeout: 60000 })
      .catch(() => {});
  }
}

(async () => {
  mkdirSync(SHOTS, { recursive: true });
  if (!existsSync(PDF)) throw new Error(`Test-PDF fehlt: ${PDF}`);
  const b = await firefox.launch({ headless: !process.env.AICS_HEADED });
  const ctx = await b.newContext({ locale: 'de-DE', ignoreHTTPSErrors: true, acceptDownloads: true });
  const page = await ctx.newPage();
  page.on('console', m => { if (m.type() === 'error') fehler.push('console: ' + m.text()); });
  page.on('pageerror', e => fehler.push('pageerror: ' + e.message));
  let nativerDialog = false;
  page.on('dialog', async d => { nativerDialog = true; await d.dismiss().catch(() => {}); });

  try {
    await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.fill('input[type="email"],input[name="email"]', EMAIL);
    await page.fill('input[type="password"]', PW);
    await page.keyboard.press('Enter');
    await page.waitForSelector('nav', { timeout: 90000 });

    // ── 1) Unterschrift-Ansicht: Weg zur Einrichtung, nur machbare Stufen ──────
    await page.goto(`${BASE}/signatur`, { waitUntil: 'domcontentloaded' }); await warte(1500);
    chk(await page.locator('[data-testid="sv-einrichten"]').count() === 1,
      'Admin sieht „Einrichten" in der Unterschrift-Ansicht');
    if (FRISCH) {
      await page.getByRole('button', { name: /Neuer Signaturvorgang/i }).click(); await warte(400);
      const qesAus = await page.locator('[data-testid="sv-stufe"] option[value="QES"]').isDisabled();
      const aesAus = await page.locator('[data-testid="sv-stufe"] option[value="AES"]').isDisabled();
      chk(qesAus && aesAus, 'Frisch: AES und QES ausgegraut (kein Zertifikat, kein Anbieter)');
      chk(await page.locator('[data-testid="sv-stufe-hinweis"]').isVisible(),
        'Hinweis, wo man die Stufen einrichtet');
      await schuss(page, 'e1_stufen_ausgegraut');
      await page.getByRole('button', { name: /^Abbrechen$/i }).first().click();
    }

    // ── 2) Administration → Unterschriften ────────────────────────────────────
    await page.locator('[data-testid="sv-einrichten"]').click();
    await page.waitForURL(/\/admin\/signatur/, { timeout: 15000 }); await warte(1500);
    chk(await page.locator('[data-testid="as-status"] tr[data-stufe]').count() === 3,
      'Einsatzbereitschaft zeigt SES/AES/QES');
    chk((await zustand(page, 'SES')) === 'bereit', 'SES ist ohne Einrichtung bereit');
    // Felder kommen vom Server-Schema — die Beschriftung beweist die Übersetzung.
    chk(await (await karte(page, 'docusign')).getByText('Konto-ID (Account ID)').count() === 1,
      'DocuSign-Karte zeigt Server-Felder mit Beschriftung');
    chk(await (await karte(page, 'dtrust_signme')).getByText('Client-Secret').count() === 1,
      'D-Trust-Karte zeigt Server-Felder mit Beschriftung');
    await schuss(page, 'e2_admin_start');

    // ── 3) AES: Haus-Zertifikat erzeugen → für AES gewählt → AES bereit ───────
    const certName = `E2E Haus-Zertifikat ${STEMPEL}`;
    await page.locator('[data-testid="as-ca-erzeugen"]').click(); await warte(400);
    await page.locator('[data-testid="as-ca-name"]').fill(certName);
    await page.locator('[data-testid="as-ca-ok"]').click(); await warte(2500);
    chk(await bis(async () => await page.locator('[data-testid="as-zertifikate"]').getByText(certName).count() === 1),
      'Neues Haus-Zertifikat erscheint in der Liste');
    chk(await bis(async () => (await zustand(page, 'AES')) === 'bereit'), 'AES ist nach Zertifikat bereit (#2218)');
    await schuss(page, 'e3_aes_bereit');

    // ── 4) DocuSign: ohne Zugangsdaten ehrlich „nicht verfügbar", dann verfügbar ─
    const ds = await karte(page, 'docusign');
    // Ausgangslage herstellen: Zugangsdaten eines früheren Laufs über den eigenen
    // Löschweg entfernen („leer = unverändert" löscht nicht).
    if (await page.locator('[data-testid="as-loeschen-docusign"]').count()) {
      await page.locator('[data-testid="as-loeschen-docusign"]').click(); await warte(400);
      await page.locator('[data-testid="as-loeschen-ok"]').click(); await warte(1500);
    }
    await page.locator('[data-testid="as-aktiv-docusign"]').check();
    await page.locator('[data-testid="as-feld-docusign-account_id"]').fill('e2e-konto');
    await page.locator('[data-testid="as-speichern-docusign"]').click(); await warte(2000);
    chk(await bis(async () => (await ds.locator('.as-zustand').innerText()).includes('nicht verfügbar')
        && await ds.getByText(/Zugangsdaten/).count() > 0),
      'Aktiv ohne Zugangsdaten: „nicht verfügbar" mit Grund (kein falsches „bereit")');
    await schuss(page, 'e4_docusign_ohne_token');
    await page.locator('[data-testid="as-feld-docusign-access_token"]').fill('e2e-attrappe');
    await page.locator('[data-testid="as-speichern-docusign"]').click(); await warte(2000);
    chk(await bis(async () => (await ds.locator('.as-zustand').innerText()).trim() === 'verfügbar'),
      'Mit Zugangsdaten: DocuSign verfügbar');
    const tok = page.locator('[data-testid="as-feld-docusign-access_token"]');
    chk((await tok.inputValue()) === '' && /gespeichert/.test(await tok.getAttribute('placeholder') || ''),
      'Gespeichertes Geheimnis wird nie angezeigt, Feld sagt „gespeichert"');
    // Standard-QES → DocuSign → QES bereit
    await page.locator('[data-testid="as-std-QES"]').selectOption('docusign');
    await page.locator('[data-testid="as-std-speichern"]').click(); await warte(2000);
    chk(await bis(async () => (await zustand(page, 'QES')) === 'bereit'), 'QES bereit über DocuSign');
    await schuss(page, 'e5_qes_bereit');

    // ── 5) AES-Rundlauf: anlegen → lokal signieren → ECHTER Download → prüfen ─
    await page.goto(`${BASE}/signatur`, { waitUntil: 'domcontentloaded' }); await warte(1500);
    const aesTitel = `E2E AES ${STEMPEL}`;
    await neuerVorgang(page, aesTitel, 'AES');
    const aesZeile = page.locator('tr', { hasText: aesTitel });
    await aesZeile.getByRole('button', { name: /Lokal signieren/i }).click(); await warte(2000);
    chk(await bis(async () => await aesZeile.getByText('Signiert').count() === 1), 'AES-Vorgang ist signiert');
    const [download] = await Promise.all([
      page.waitForEvent('download', { timeout: 15000 }),
      aesZeile.getByRole('button', { name: /Dokument herunterladen/i }).click(),
    ]);
    const ziel = `${SHOTS}signiert_${STEMPEL}.pdf`;
    await download.saveAs(ziel);
    const kopf = readFileSync(ziel).subarray(0, 5).toString('latin1');
    chk(kopf === '%PDF-', `Download liefert ein PDF (#2219) — Kopf: ${JSON.stringify(kopf)}`);
    // Verifikation des heruntergeladenen Dokuments
    await page.getByRole('button', { name: /Signatur prüfen/i }).first().click(); await warte(400);
    await page.locator('.sv-verify input[type="file"]').setInputFiles(ziel);
    await page.locator('.sv-verify').getByRole('button', { name: /^Prüfen$/i }).click(); await warte(2500);
    chk(await bis(async () => await page.getByText('unverändert seit der Signatur').count() > 0),
      'Verifikation: eingebettete AES-Signatur intakt');
    await schuss(page, 'e6_aes_verifiziert');

    // ── 6) Externer Vorgang: Unterzeichner Pflicht, Egress-Dialog (abgebrochen) ─
    const qesTitel = `E2E QES ${STEMPEL}`;
    await neuerVorgang(page, qesTitel, 'QES', 'docusign');
    chk(await page.locator('[data-testid="sv-detail"]').isVisible(),
      'Externer Vorgang öffnet direkt das Detail (#2220)');
    chk(await page.locator('[data-testid="sv-uz-pflicht"]').isVisible(),
      'Hinweis: externe Anbieter brauchen Unterzeichner');
    await page.locator('[data-testid="sv-uz-name"]').fill('E2E Prüferin');
    await page.locator('[data-testid="sv-uz-hinzu"]').click(); await warte(800);
    chk(await page.getByText('E-Mail-Adresse Pflicht').count() > 0,
      'Ohne E-Mail abgewiesen (DocuSign adressiert über die E-Mail)');
    await page.locator('[data-testid="sv-uz-kennung"]').fill('pruefung@example.invalid');
    await page.locator('[data-testid="sv-uz-hinzu"]').click(); await warte(1500);
    chk(await bis(async () => await page.locator('[data-testid="sv-uz-liste"]').getByText('E2E Prüferin').count() === 1),
      'Unterzeichner erscheint in der Liste');
    chk(await page.locator('[data-testid="sv-revisionspfad"]').count() === 1, 'Revisionspfad sichtbar');
    await schuss(page, 'e7_detail_unterzeichner');
    await page.locator('[data-testid="sv-detail-extern"]').click(); await warte(800);
    const egress = page.getByText('Datenausgang bestätigen');
    chk(await egress.count() > 0, 'Egress-Bestätigung erscheint vor dem Versand');
    await schuss(page, 'e8_egress');
    // ABBRECHEN — kein Versand an einen echten Anbieter.
    await page.locator('.mr-schmal').getByRole('button', { name: /^Abbrechen$/i }).click(); await warte(600);
    chk(await page.getByText('Datenausgang bestätigen').count() === 0, 'Egress abgebrochen, nichts gesendet');
    await page.keyboard.press('Escape'); await warte(500);

    // ── 7) Englisch ───────────────────────────────────────────────────────────
    await page.goto(`${BASE}/admin/signatur`, { waitUntil: 'domcontentloaded' }); await warte(1200);
    await page.locator('header,.topbar,.app-header').getByText(/^EN$/).first().click().catch(() => {});
    await warte(1000);
    chk(await page.getByText('Set up signatures').count() > 0
        && await page.getByText('Account ID').count() > 0, 'Einrichtung auf Englisch (inkl. Server-Felder)');
    await schuss(page, 'e9_englisch');
    await page.locator('header,.topbar,.app-header').getByText(/^DE$/).first().click().catch(() => {});
    await warte(800);

    // ── 8) Aufräumen: Zugangsdaten löschen, DocuSign aus, QES-Standard zurück ──
    if (AUFRAEUMEN) {
      await page.goto(`${BASE}/admin/signatur`, { waitUntil: 'domcontentloaded' }); await warte(1500);
      await page.locator('[data-testid="as-loeschen-docusign"]').click(); await warte(400);
      chk(await page.getByText('Zugangsdaten löschen?').count() > 0,
        'Löschen der Zugangsdaten verlangt eine Bestätigung');
      await page.locator('[data-testid="as-loeschen-ok"]').click(); await warte(1500);
      const dsNach = await karte(page, 'docusign');
      chk(await bis(async () => (await dsNach.locator('.as-zustand').innerText()).includes('nicht verfügbar')
          && await page.locator('[data-testid="as-loeschen-docusign"]').count() === 0),
        'Zugangsdaten gelöscht: DocuSign nicht mehr verfügbar, nichts mehr gespeichert');
      await schuss(page, 'e10_zugangsdaten_geloescht');
      await page.locator('[data-testid="as-aktiv-docusign"]').uncheck();
      await page.locator('[data-testid="as-speichern-docusign"]').click(); await warte(1500);
      await page.locator('[data-testid="as-std-QES"]').selectOption('dtrust_signme');
      await page.locator('[data-testid="as-std-speichern"]').click(); await warte(1500);
      chk(await bis(async () => (await zustand(page, 'QES')) === 'nicht bereit'), 'Aufgeräumt: QES wieder nicht eingerichtet');
    }
    chk(!nativerDialog, 'Kein nativer Browser-Dialog (alert/prompt)');
  } catch (e) {
    fehler.push('ABBRUCH: ' + e.message.split('\n')[0]);
    await schuss(page, 'abbruch');
  } finally {
    console.log('\n=== FUNDE ==='); funde.forEach(f => console.log('  ' + f));
    console.log('\n=== KONSOLENFEHLER (' + fehler.length + ') ==='); fehler.forEach(f => console.log('  ✖ ' + f));
    await b.close();
    process.exit(funde.some(f => f.startsWith('✖')) || fehler.length ? 1 : 0);
  }
})();
