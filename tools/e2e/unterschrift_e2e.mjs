// Firefox-E2E: sichtbar unterschreiben wie DocuSign (Sprint #52, #2226–#2233).
//
// Geht die Wege, die ein Anwender geht, und prüft das ERGEBNIS:
//   A) PDF hochladen → Dialog öffnet sich → Vorschlag setzt das Feld auf die
//      Unterschriftslinie → Datum dazu, verschieben, löschen → Unterschrift
//      im Stil-Reiter wählen → zustimmen → fertig → signierte Seite unterscheidet
//      sich vom Original, Download ist ein PDF.
//   B) Unterschrift ZEICHNEN, C) HOCHLADEN (je eigener Vorgang).
//   D) „Meine Unterschrift" verwalten (gespeichert → sichtbar → löschen).
//   E) CRA: EU-Konformitätserklärung → „Unterschreiben & herunterladen" direkt
//      vor dem Download → Dialog mit Vorschlag → Download „…_unterschrieben.pdf".
//   F) Berichts-Center: derselbe Knopf an einer Berichtskarte.
//
// Test-PDF und Test-PNG erzeugt das Skript selbst (kein Fremdbestand nötig).
// ENV: AICS_BASE (Vorgabe https://localhost:4174 = vite preview) ·
//      AICS_EMAIL/AICS_PASSWORD · AICS_HEADED=1 · AICS_OHNE_CRA=1 (E/F aus)
import { firefox } from 'playwright';
import { mkdirSync, readFileSync, writeFileSync } from 'fs';

const BASE = process.env.AICS_BASE || 'https://localhost:4174';
const EMAIL = process.env.AICS_EMAIL || 'admin@example.com';
const PW = process.env.AICS_PASSWORD || 'admin-password';
const OUT = new URL('./out/unterschrift/', import.meta.url).pathname;
const STEMPEL = new Date().toISOString().slice(11, 19).replace(/:/g, '');

const fehler = [], funde = [];
const warte = ms => new Promise(r => setTimeout(r, ms));
const chk = (ok, txt) => { funde.push((ok ? '✔ OK' : '✖ FEHLT') + ': ' + txt); };
async function bis(pruefung, ms = 25000) {
  const ende = Date.now() + ms;
  while (Date.now() < ende) {
    try { if (await pruefung()) return true; } catch { /* weiter */ }
    await warte(300);
  }
  return false;
}
async function schuss(p, n) {
  try { await p.screenshot({ path: `${OUT}${n}.png` }); console.log('  📷 ' + n); } catch { /* egal */ }
}

/** Minimales, gültiges PDF (A4, 2 Seiten), Seite 2 mit Unterschriftslinie. */
function testPdf() {
  const inhalt = [
    'BT /F1 14 Tf 72 760 Td (Testdokument Sprint 52 - Seite 1) Tj ET',
    'BT /F1 12 Tf 72 700 Td (Ort, Datum: Berlin) Tj ET\nBT /F1 12 Tf 72 150 Td (________________________________________) Tj ET\nBT /F1 10 Tf 72 135 Td (Name, Funktion) Tj ET',
  ];
  const obj = [];
  obj.push('<< /Type /Catalog /Pages 2 0 R >>');
  obj.push('<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >>');
  obj.push('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 7 0 R >> >> >>');
  obj.push(`<< /Length ${inhalt[0].length} >>\nstream\n${inhalt[0]}\nendstream`);
  obj.push('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 6 0 R /Resources << /Font << /F1 7 0 R >> >> >>');
  obj.push(`<< /Length ${inhalt[1].length} >>\nstream\n${inhalt[1]}\nendstream`);
  obj.push('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>');
  let s = '%PDF-1.4\n';
  const offs = [];
  obj.forEach((o, i) => { offs.push(s.length); s += `${i + 1} 0 obj\n${o}\nendobj\n`; });
  const xref = s.length;
  s += `xref\n0 ${obj.length + 1}\n0000000000 65535 f \n`;
  offs.forEach(o => { s += String(o).padStart(10, '0') + ' 00000 n \n'; });
  s += `trailer\n<< /Size ${obj.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(s, 'latin1');
}

async function api(page, pfad, init = {}) {
  return page.evaluate(async ([p, i]) => {
    const tok = sessionStorage.getItem('auth_token');
    const r = await fetch('/api' + p, { ...i, headers: { 'Content-Type': 'application/json',
      Authorization: 'Bearer ' + tok, ...(i.headers || {}) } });
    let body = null; try { body = await r.json(); } catch { /* kein JSON */ }
    return { status: r.status, body };
  }, [pfad, init]);
}

async function neuerVorgang(page, pdfPfad, titel) {
  await page.goto(`${BASE}/signatur`, { waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: /Neuer Signaturvorgang/i }).waitFor({ timeout: 20000 });
  await page.getByRole('button', { name: /Neuer Signaturvorgang/i }).click();
  await page.locator('.sv-form input[type="file"]').setInputFiles(pdfPfad);
  await page.locator('.sv-form input[type="text"]').first().fill(titel);
  await page.locator('[data-testid="sv-stufe"]').selectOption('SES');
  await page.getByRole('button', { name: /^Vorgang anlegen$/i }).click();
}

/** Bilder im Dialog geladen? (alle Seiten) */
async function seitenGeladen(page, n) {
  return bis(async () => (await page.locator('.ud-seite > img').count()) === n);
}

/** Liegt das erste Feld im sichtbaren Bereich der Seitenansicht? (#2237) */
async function imBlick(page) {
  return bis(async () => {
    const a = await page.locator('[data-testid="ud-ansicht"]').boundingBox();
    const f = await page.locator('.ud-feld').first().boundingBox();
    return a && f && f.y >= a.y - 2 && f.y + f.height <= a.y + a.height + 2;
  }, 8000);
}

async function feldAnzahl(page) { return page.locator('[data-testid="ud-feldliste"] li').count(); }

// #2259: so lange wie die Anwendung selbst (utils/langlauf.ts PDF_LAUF_MS = 180 s) —
// 30 s reichten unter einer Lastspitze auf docker01 nicht, obwohl der Server signierte.
const FERTIG_MS = 180000;
async function fertigstellen(page) {
  await page.locator('[data-testid="ud-zustimmung"]').check();
  await page.locator('[data-testid="ud-fertigstellen"]').click();
  const ok = await bis(async () => page.locator('[data-testid="ud-fertig"]').isVisible(), FERTIG_MS);
  if (!ok) await schuss(page, 'zeitueberschreitung_fertigstellen');
  return ok;
}

async function vorgangsIdAusListe(page, titel) {
  const zeile = page.locator('tr[data-vorgang]', { hasText: titel }).first();
  return Number(await zeile.getAttribute('data-vorgang'));
}

(async () => {
  mkdirSync(OUT, { recursive: true });
  const pdfPfad = `${OUT}test.pdf`;
  writeFileSync(pdfPfad, testPdf());
  const b = await firefox.launch({ headless: !process.env.AICS_HEADED });
  const ctx = await b.newContext({ locale: 'de-DE', ignoreHTTPSErrors: true, acceptDownloads: true,
    viewport: { width: 1440, height: 950 } });
  const page = await ctx.newPage();
  page.on('console', m => { if (m.type() === 'error') fehler.push('console: ' + m.text()); });
  page.on('pageerror', e => fehler.push('pageerror: ' + e.message));
  page.on('dialog', async d => { fehler.push('nativer Dialog: ' + d.message()); await d.dismiss().catch(() => {}); });

  try {
    await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.fill('input[type="email"],input[name="email"]', EMAIL);
    await page.fill('input[type="password"]', PW);
    await page.keyboard.press('Enter');
    await page.waitForSelector('nav', { timeout: 90000 });
    // Frischer Stand: keine gespeicherte Unterschrift (sonst ist B/C nicht aussagekräftig).
    await api(page, '/signatur/unterschrift/meine', { method: 'DELETE' });

    // ── A) Hochladen → platzieren → Stil → fertig ───────────────────────────
    const titelA = `E2E Stil ${STEMPEL}`;
    await neuerVorgang(page, pdfPfad, titelA);
    chk(await bis(async () => page.locator('[data-testid="ud-ansicht"]').isVisible()),
      'A: Nach dem Anlegen öffnet sich der Unterschreiben-Dialog (wie DocuSign)');
    chk(await seitenGeladen(page, 2), 'A: Beide Seiten werden in der Vorschau angezeigt');
    chk(await bis(async () => (await feldAnzahl(page)) === 1),
      'A: Vorschlag setzt automatisch ein Unterschriftsfeld (Unterschriftslinie gefunden)');
    const vorschlagAufSeite2 = await page.locator('.ud-seite[data-seite="2"] .ud-feld').count();
    chk(vorschlagAufSeite2 === 1, 'A: Das vorgeschlagene Feld liegt auf Seite 2 (bei der Linie)');
    chk(await imBlick(page), 'A: Der Dialog zeigt das vorgeschlagene Feld (#2237)');
    await schuss(page, 'a1_dialog_vorschlag');

    // Fertigstellen ist gesperrt, solange die Unterschrift fehlt.
    chk(await page.locator('[data-testid="ud-fertigstellen"]').isDisabled(),
      'A: „Fertigstellen" gesperrt ohne Unterschrift/Zustimmung');
    chk((await page.locator('[data-testid="ud-fehlt"]').innerText()).includes('Unterschrift wählen'),
      'A: Der Grund steht neben dem Knopf');

    // Datum auf Seite 1 setzen
    await page.locator('[data-testid="ud-palette-datum"]').click();
    chk(await page.locator('[data-testid="ud-modus"]').isVisible(), 'A: Platziermodus wird angezeigt');
    // Der Vorschlag hat zu Seite 2 gescrollt — erst Seite 1 sichtbar machen.
    const s1 = page.locator('.ud-seite[data-seite="1"]');
    await s1.evaluate(el => el.scrollIntoView({ block: 'start' }));
    await warte(400);
    const box1 = await s1.boundingBox();
    await page.mouse.click(box1.x + box1.width * 0.6, box1.y + box1.height * 0.15);
    chk(await bis(async () => (await feldAnzahl(page)) === 2), 'A: Datumsfeld per Klick gesetzt');
    // Verschieben per Ziehen
    const feld = page.locator('.ud-seite[data-seite="1"] .ud-feld').first();
    const vorher = await feld.boundingBox();
    await page.mouse.move(vorher.x + 10, vorher.y + 8);
    await page.mouse.down();
    await page.mouse.move(vorher.x + 90, vorher.y + 68, { steps: 6 });
    await page.mouse.up();
    const nachher = await feld.boundingBox();
    chk(Math.abs(nachher.x - vorher.x - 80) < 6 && Math.abs(nachher.y - vorher.y - 60) < 6,
      'A: Feld lässt sich mit der Maus verschieben');
    // Pfeiltaste
    await feld.focus();
    const vorTaste = await feld.boundingBox();
    await page.keyboard.press('Shift+ArrowRight');
    chk((await feld.boundingBox()).x > vorTaste.x + 5, 'A: Feld lässt sich mit Pfeiltasten verschieben');
    // Löschen + wieder setzen
    await page.keyboard.press('Delete');
    chk(await bis(async () => (await feldAnzahl(page)) === 1), 'A: Entf-Taste löscht das Feld');
    await page.locator('[data-testid="ud-palette-datum"]').click();
    await page.mouse.click(box1.x + box1.width * 0.6, box1.y + box1.height * 0.15);
    await bis(async () => (await feldAnzahl(page)) === 2);

    // Unterschrift wählen: Stil
    await page.locator('[data-testid="ud-waehlen"]').click();
    await page.locator('[data-testid="uw-name"]').fill('Erika Musterfrau');
    chk(await bis(async () => (await page.locator('[data-testid="uw-stil-greatvibes"] img').count()) === 1),
      'A: Stil-Vorschauen des Namens erscheinen (serverseitig gerendert)');
    await page.locator('[data-testid="uw-stil-greatvibes"]').click();
    await schuss(page, 'a2_stil_waehlen');
    await page.locator('[data-testid="uw-uebernehmen"]').click();
    chk(await bis(async () => page.locator('[data-testid="ud-sig-vorschau"]').isVisible()),
      'A: Gewählte Unterschrift steht in der Leiste');
    chk(await page.locator('.ud-feld-unterschrift img').count() === 1,
      'A: Das Unterschriftsfeld zeigt die Unterschrift');
    await schuss(page, 'a3_bereit');
    chk(await fertigstellen(page), 'A: Fertigstellen → „Unterschrieben"');
    await schuss(page, 'a4_fertig_signierte_fassung');
    const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 20000 }),
      page.locator('[data-testid="ud-download"]').click()]);
    const pfadA = `${OUT}a_${dl.suggestedFilename()}`;
    await dl.saveAs(pfadA);
    const bytesA = readFileSync(pfadA);
    chk(bytesA.subarray(0, 5).toString() === '%PDF-' && /unterschrieben\.pdf$/.test(dl.suggestedFilename()),
      `A: Download ist ein PDF (${dl.suggestedFilename()}, ${bytesA.length} B)`);
    chk(bytesA.length > readFileSync(pdfPfad).length + 2000,
      'A: Das signierte PDF trägt die eingebetteten Bilder (deutlich größer als das Original)');
    await page.locator('[data-testid="ud-schliessen"]').click();
    const id = await vorgangsIdAusListe(page, titelA);
    const orig = await api(page, `/signatur/vorgaenge/${id}/seiten/2?breite=400`);
    const sig = await api(page, `/signatur/vorgaenge/${id}/seiten/2?breite=400&fassung=signiert`);
    chk(orig.status === 200 && sig.status === 200 && orig.body.png_b64 !== sig.body.png_b64,
      'A: Signierte Seite 2 unterscheidet sich vom Original');
    const detail = await api(page, `/signatur/vorgaenge/${id}`);
    chk(detail.body?.vorgang?.status === 'signiert', 'A: Vorgang steht auf „signiert"');
    chk((detail.body?.ereignisse || []).some(e => e.ereignis === 'unterschrift.gestempelt'),
      'A: Revisionspfad nennt das Stempeln');
    chk(await page.locator(`[data-testid="sv-ansehen-${id}"]`).count() === 1,
      'A: Liste bietet „Ansehen" für den signierten Vorgang');

    // ── B) Zeichnen ─────────────────────────────────────────────────────────
    const titelB = `E2E Zeichnen ${STEMPEL}`;
    await neuerVorgang(page, pdfPfad, titelB);
    await bis(async () => page.locator('[data-testid="ud-ansicht"]').isVisible());
    await seitenGeladen(page, 2);
    await page.locator('[data-testid="ud-waehlen"]').click();
    chk(await bis(async () => page.locator('[data-testid="uw-meine"]').isVisible()),
      'B: Die in A gespeicherte Unterschrift wird angeboten');
    await page.locator('[data-testid="uw-reiter-zeichnen"]').click();
    const lw = await page.locator('[data-testid="uw-leinwand"]').boundingBox();
    await page.mouse.move(lw.x + 40, lw.y + lw.height * 0.7);
    await page.mouse.down();
    for (let i = 1; i <= 20; i++) {
      await page.mouse.move(lw.x + 40 + i * 25, lw.y + lw.height * (0.7 - 0.4 * Math.sin(i / 3)));
    }
    await page.mouse.up();
    await page.locator('[data-testid="uw-speichern"]').uncheck();
    await schuss(page, 'b1_zeichnen');
    await page.locator('[data-testid="uw-uebernehmen"]').click();
    chk(await bis(async () => page.locator('[data-testid="ud-sig-vorschau"]').isVisible()),
      'B: Gezeichnete Unterschrift übernommen (freigestellt vom Server)');
    chk(await fertigstellen(page), 'B: Mit gezeichneter Unterschrift unterschrieben');
    await page.locator('[data-testid="ud-schliessen"]').click();

    // ── C) Hochladen ────────────────────────────────────────────────────────
    const pngB64 = await page.evaluate(() => {
      const c = document.createElement('canvas'); c.width = 600; c.height = 200;
      const x = c.getContext('2d'); x.fillStyle = '#fff'; x.fillRect(0, 0, 600, 200);
      x.strokeStyle = '#0a2a80'; x.lineWidth = 7; x.beginPath(); x.moveTo(30, 150);
      x.bezierCurveTo(150, 10, 300, 190, 560, 40); x.stroke();
      return c.toDataURL('image/png').split(',')[1];
    });
    const pngPfad = `${OUT}upload.png`;
    writeFileSync(pngPfad, Buffer.from(pngB64, 'base64'));
    const titelC = `E2E Upload ${STEMPEL}`;
    await neuerVorgang(page, pdfPfad, titelC);
    await bis(async () => page.locator('[data-testid="ud-ansicht"]').isVisible());
    await seitenGeladen(page, 2);
    await page.locator('[data-testid="ud-waehlen"]').click();
    await page.locator('[data-testid="uw-reiter-hochladen"]').click();
    await page.locator('[data-testid="uw-datei"]').setInputFiles(pngPfad);
    chk(await bis(async () => page.locator('[data-testid="uw-upload-vorschau"]').isVisible()),
      'C: Hochgeladenes Bild wird freigestellt angezeigt');
    await page.locator('[data-testid="uw-speichern"]').uncheck();
    await page.locator('[data-testid="uw-uebernehmen"]').click();
    chk(await fertigstellen(page), 'C: Mit hochgeladener Unterschrift unterschrieben');
    await page.locator('[data-testid="ud-schliessen"]').click();

    // ── D) Meine Unterschrift ───────────────────────────────────────────────
    await page.goto(`${BASE}/signatur`, { waitUntil: 'domcontentloaded' });
    chk(await bis(async () => page.locator('[data-testid="sv-meine-bild"]').isVisible()),
      'D: Gespeicherte Unterschrift im Kopf der Ansicht sichtbar');
    await schuss(page, 'd1_liste_meine');

    // ── E) CRA: EU-Konformitätserklärung direkt vor dem Download ────────────
    if (!process.env.AICS_OHNE_CRA) {
      const projekt = `E2E-U52-${STEMPEL}`;
      const r = await api(page, '/cra/projekte', { method: 'POST',
        body: JSON.stringify({ name: projekt, unternehmen: 'E2E Hersteller GmbH' }) });
      chk(r.status === 201 || r.status === 200, `E: CRA-Projekt angelegt (HTTP ${r.status})`);
      await page.goto(`${BASE}/cra?projekt=${encodeURIComponent(projekt)}&tab=konformitaet`,
        { waitUntil: 'domcontentloaded' });
      const knopf = page.locator('[data-testid="unterschreiben-knopf"]').first();
      chk(await bis(async () => knopf.isVisible()), 'E: „Unterschreiben & herunterladen" an der EU-KE');
      // #2235: Ein Entwurf darf nicht unterzeichnet werden — der Knopf sagt warum.
      chk(await knopf.isDisabled(), 'E: Entwurf → Knopf gesperrt');
      chk((await page.locator('[data-testid="unterschreiben-sperre"]').first().innerText())
        .includes('Entwurf'), 'E: Der Sperrgrund steht am Knopf');
      await schuss(page, 'e0_euke_entwurf_gesperrt');
      // Auch der Server lehnt den Entwurf ab (jeder Weg, z. B. Berichts-Center).
      const entwurfPdf = await page.evaluate(async (p) => {
        const tok = sessionStorage.getItem('auth_token');
        const r = await fetch(`/api/cra/projekte/${encodeURIComponent(p)}/berichte/konformitaetserklaerung?format=pdf`,
          { headers: { Authorization: 'Bearer ' + tok } });
        const buf = new Uint8Array(await r.arrayBuffer());
        let bin = ''; for (let i = 0; i < buf.length; i++) bin += String.fromCharCode(buf[i]);
        return btoa(bin);
      }, projekt);
      const abw = await api(page, '/signatur/vorgaenge', { method: 'POST',
        body: JSON.stringify({ dokument_b64: entwurfPdf, titel: 'Entwurf', herkunft_modul: 'cra' }) });
      chk(abw.status === 409 && /Entwurf/.test(abw.body?.error || ''),
        `E: Server weist den Entwurf ab (HTTP ${abw.status})`);

      // Erklärung ausstellen (REST, wie der Knopf „Erklärung ausstellen").
      await api(page, `/cra-konformitaet/projekte/${encodeURIComponent(projekt)}/konformitaet`,
        { method: 'PUT', body: JSON.stringify({ bewertungsweg: 'A', bewertung_abgeschlossen: true }) });
      const doc = { produkt_name: projekt, produkt_typ: 'Software', produkt_charge: 'Version 1.0.0',
        hersteller: 'E2E Hersteller GmbH', hersteller_adresse: 'Musterweg 1, 12345 Musterstadt',
        gegenstand: `${projekt}, Version 1.0.0`, ort: 'Musterstadt',
        datum: new Date().toISOString().slice(0, 10), unterzeichner_name: 'Erika Musterfrau',
        unterzeichner_funktion: 'Geschäftsführung', keine_harmonisierten: true };
      let aus = await api(page, `/cra-konformitaet/projekte/${encodeURIComponent(projekt)}/konformitaet/doc`,
        { method: 'POST', body: JSON.stringify({ doc }) });
      if (aus.status === 428) {
        const codes = (aus.body?.befunde || aus.body?.bestaetigung || []).map(b => b.code || b).filter(Boolean);
        aus = await api(page, `/cra-konformitaet/projekte/${encodeURIComponent(projekt)}/konformitaet/doc`,
          { method: 'POST', body: JSON.stringify({ doc, bestaetigt: codes }) });
      }
      chk(aus.status === 200, `E: Erklärung ausgestellt (HTTP ${aus.status}${aus.status !== 200 ? ' ' + JSON.stringify(aus.body).slice(0, 200) : ''})`);
      // Das Formular lädt den Datensatz nach dem Neuladen zweimal; dazwischen ist
      // der Knopf kurz gesperrt. Erst klicken, wenn die Seite fertig geladen hat —
      // sonst fällt der Klick in dieses Fenster (Fund im Dev-Lauf, kein Produktfehler).
      await page.reload({ waitUntil: 'networkidle' });
      chk(await bis(async () => knopf.isEnabled()), 'E: Ausgestellt → Knopf frei');
      await page.waitForLoadState('networkidle');
      await schuss(page, 'e1_euke_knopf');
      await knopf.click();
      chk(await bis(async () => page.locator('[data-testid="ud-ansicht"]').isVisible(), 40000),
        'E: Dialog öffnet sich mit der erzeugten Erklärung');
      const nSeiten = await bis(async () => (await page.locator('.ud-seite > img').count()) >= 1
        && (await page.locator('.ud-seite-laedt').count()) === 0, 40000);
      chk(nSeiten, 'E: Seiten der Erklärung werden angezeigt');
      chk(await bis(async () => (await feldAnzahl(page)) >= 1),
        'E: Vorschlag setzt das Feld auf die Unterschriftslinie der Erklärung');
      chk(await bis(async () => page.locator('[data-testid="ud-sig-vorschau"]').isVisible()),
        'E: Die gespeicherte Unterschrift ist schon gewählt');
      chk(await imBlick(page), 'E: Der Dialog zeigt das vorgeschlagene Feld an der Unterschriftslinie');
      await schuss(page, 'e2_euke_dialog');
      await page.locator('[data-testid="ud-zustimmung"]').check();
      const [dlE] = await Promise.all([page.waitForEvent('download', { timeout: 40000 }),
        page.locator('[data-testid="ud-fertigstellen"]').click()]);
      const pfadE = `${OUT}e_${dlE.suggestedFilename()}`;
      await dlE.saveAs(pfadE);
      chk(readFileSync(pfadE).subarray(0, 5).toString() === '%PDF-'
          && /^EU-Konformitaetserklaerung_.*_unterschrieben\.pdf$/.test(dlE.suggestedFilename()),
        `E: Signierte Erklärung sofort heruntergeladen (${dlE.suggestedFilename()})`);
      await bis(async () => page.locator('[data-testid="ud-fertig"]').isVisible());
      // #2236: Unter „Unterschrieben" steht die SIGNIERTE Fassung.
      await schuss(page, 'e3_euke_signiert');
      await page.locator('[data-testid="ud-schliessen"]').click();
      chk(await bis(async () => page.locator('[data-testid="unterschreiben-fertig"]').isVisible()),
        'E: Nach dem Schließen nennt der Knopf den Vorgang + Link zur Liste');
      const liste = await api(page, '/signatur/vorgaenge?modul=cra');
      chk((liste.body || []).some(v => v.projekt_name === projekt && v.status === 'signiert'),
        'E: Vorgang trägt Herkunft CRA/Projekt und ist signiert');

      // ── F) Berichts-Center ────────────────────────────────────────────────
      await page.goto(`${BASE}/cra?projekt=${encodeURIComponent(projekt)}&tab=berichte`,
        { waitUntil: 'domcontentloaded' });
      const rcKnopf = page.locator('.rc-card-actions [data-testid="unterschreiben-knopf"]').first();
      chk(await bis(async () => rcKnopf.isVisible(), 30000),
        'F: Berichts-Center bietet „Unterschreiben" an der Berichtskarte');
      await schuss(page, 'f1_berichte');

      // ── G) AI Act: derselbe Knopf an der Erklärung (Art. 47), im Entwurf gesperrt
      const aiProj = `E2E-U52-KI-${STEMPEL}`;
      const rk = await api(page, '/aiact/projekte', { method: 'POST',
        body: JSON.stringify({ name: aiProj, organisation: 'E2E Hersteller GmbH' }) });
      chk(rk.status === 201 || rk.status === 200, `G: AI-Act-Projekt angelegt (HTTP ${rk.status})`);
      await page.goto(`${BASE}/aiact?projekt=${encodeURIComponent(aiProj)}`, { waitUntil: 'domcontentloaded' });
      await page.getByText('Compliance & Register').first().click({ timeout: 20000 });
      await page.getByText('Art. 43/48 Konformität').first().click({ timeout: 20000 });
      const kiKnopf = page.locator('[data-testid="unterschreiben-knopf"]').first();
      chk(await bis(async () => kiKnopf.isVisible()), 'G: AI Act — „Unterschreiben & herunterladen" an der Erklärung');
      chk(await kiKnopf.isDisabled()
          && (await page.locator('[data-testid="unterschreiben-sperre"]').first().innerText()).includes('Entwurf'),
        'G: AI Act — Entwurf gesperrt, Grund steht am Knopf');
      await schuss(page, 'g1_aiact');
    }

    // ── Aufräumen ───────────────────────────────────────────────────────────
    await page.goto(`${BASE}/signatur`, { waitUntil: 'domcontentloaded' });
    await bis(async () => page.locator('[data-testid="sv-meine-loeschen"]').isVisible());
    await page.locator('[data-testid="sv-meine-loeschen"]').click();
    chk(await bis(async () => (await page.locator('[data-testid="sv-meine-bild"]').count()) === 0),
      'D: Gespeicherte Unterschrift lässt sich löschen');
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
