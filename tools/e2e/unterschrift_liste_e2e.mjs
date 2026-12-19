// Firefox-E2E: Unterschriften-Liste — Sichtbarkeit, Filter, Archiv (Sprint #53, #2243–#2248).
//
// Prüft das ERGEBNIS in der Oberfläche, nicht nur die API:
//   A) Filter: Suche, Status-Chip (Zähler bleiben), Sortierung per Spaltenkopf,
//      Herkunft-Filter, Seitenwechsel (> 25 Vorgänge), Zurücksetzen.
//   B) Archiv: einzeln ablegen → verschwindet aus „Aktiv", steht in „Archiv",
//      zurückholen; Auswahl ablegen; laufender Vorgang hat keinen Archiv-Knopf.
//   C) Sichtbarkeit: ein Nutzer mit Firmen-Whitelist (per Admin-API angelegt)
//      sieht in der Oberfläche nur Vorgänge seiner Firma — und eine fremde
//      Vorgangs-ID liefert ihm 404.
// Testdaten werden per API angelegt (Präfix E2E-L<Zeit>) und am Ende abgelegt.
// ENV: AICS_BASE · AICS_EMAIL/AICS_PASSWORD (Admin) · AICS_OHNE_NUTZER=1 (C aus,
//      z. B. auf Test, wo keine Testnutzer angelegt werden sollen) · AICS_HEADED=1
import { firefox } from 'playwright';
import { mkdirSync } from 'fs';

const BASE = process.env.AICS_BASE || 'https://localhost:4174';
const EMAIL = process.env.AICS_EMAIL || 'admin@example.com';
const PW = process.env.AICS_PASSWORD || 'admin-password';
const OUT = new URL('./out/unterschrift_liste/', import.meta.url).pathname;
const TAG = 'E2E-L' + new Date().toISOString().slice(11, 19).replace(/:/g, '');

const fehler = [], funde = [];
const warte = ms => new Promise(r => setTimeout(r, ms));
const chk = (ok, txt) => { funde.push((ok ? '✔ OK' : '✖ FEHLT') + ': ' + txt); };
async function bis(p, ms = 20000) {
  const ende = Date.now() + ms;
  while (Date.now() < ende) { try { if (await p()) return true; } catch { /* weiter */ } await warte(250); }
  return false;
}
async function schuss(p, n) { try { await p.screenshot({ path: `${OUT}${n}.png` }); console.log('  📷 ' + n); } catch { /* egal */ } }

/** Minimales PDF (eine Seite) — Inhalt egal, nur gültig. */
function pdfB64(text) {
  const inhalt = `BT /F1 14 Tf 72 760 Td (${text}) Tj ET`;
  const obj = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
    `<< /Length ${inhalt.length} >>\nstream\n${inhalt}\nendstream`, '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'];
  let s = '%PDF-1.4\n'; const off = [];
  obj.forEach((o, i) => { off.push(s.length); s += `${i + 1} 0 obj\n${o}\nendobj\n`; });
  const x = s.length; s += `xref\n0 ${obj.length + 1}\n0000000000 65535 f \n`;
  off.forEach(o => { s += String(o).padStart(10, '0') + ' 00000 n \n'; });
  s += `trailer\n<< /Size ${obj.length + 1} /Root 1 0 R >>\nstartxref\n${x}\n%%EOF\n`;
  return Buffer.from(s, 'latin1').toString('base64');
}

async function api(page, pfad, init = {}) {
  return page.evaluate(async ([p, i]) => {
    const r = await fetch('/api' + p, { ...i, headers: { 'Content-Type': 'application/json',
      Authorization: 'Bearer ' + sessionStorage.getItem('auth_token') } });
    let body = null; try { body = await r.json(); } catch { /* kein JSON */ }
    return { status: r.status, body };
  }, [pfad, init]);
}

async function login(page, email, pw) {
  await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.fill('input[type="email"],input[name="email"]', email);
  await page.fill('input[type="password"]', pw);
  await page.keyboard.press('Enter');
  await page.waitForSelector('nav', { timeout: 90000 });
}

const zeilen = page => page.locator('[data-testid="sv-tabelle"] tbody tr');

(async () => {
  mkdirSync(OUT, { recursive: true });
  const b = await firefox.launch({ headless: !process.env.AICS_HEADED });
  const ctx = await b.newContext({ locale: 'de-DE', ignoreHTTPSErrors: true, viewport: { width: 1440, height: 950 } });
  const page = await ctx.newPage();
  page.on('console', m => { if (m.type() === 'error') fehler.push('console: ' + m.text()); });
  page.on('pageerror', e => fehler.push('pageerror: ' + e.message));
  const angelegt = [];
  try {
    await login(page, EMAIL, PW);
    // ── Testdaten: 27 Vorgänge (Seitenwechsel bei 25), davon 3 verworfen ───
    for (let i = 0; i < 27; i++) {
      const r = await api(page, '/signatur/vorgaenge', { method: 'POST', body: JSON.stringify({
        dokument_b64: pdfB64(`${TAG} ${i}`), titel: `${TAG} Nr ${String(i).padStart(2, '0')}` }) });
      if (r.status === 201) angelegt.push(r.body.id);
    }
    chk(angelegt.length === 27, `Testdaten: 27 Vorgänge angelegt (${angelegt.length})`);
    for (const id of angelegt.slice(0, 3)) {
      await api(page, `/signatur/vorgaenge/${id}/verwerfen`, { method: 'POST',
        body: JSON.stringify({ grund: 'E2E-Listentest: zum Archivieren verworfen' }) });
    }
    await page.goto(`${BASE}/signatur`, { waitUntil: 'domcontentloaded' });
    await page.locator('[data-testid="sv-filter"]').waitFor({ timeout: 20000 });
    // Gemerkte Filter eines früheren Laufs zurücksetzen.
    if (await page.locator('[data-testid="sv-filter-reset"]').count()) await page.locator('[data-testid="sv-filter-reset"]').click();
    await page.locator('[data-testid="sv-ansicht-aktiv"]').click();

    // ── H) Hilfe (#2251): Stufen, Anbieter, wann was richtig ist ────────
    for (const [ort, pfad] of [['Ansicht', '/signatur'], ['Einrichtung', '/admin/signatur']]) {
      await page.goto(`${BASE}${pfad}`, { waitUntil: 'domcontentloaded' });
      const knopf = page.locator('.module-help-btn').first();
      await knopf.waitFor({ timeout: 20000 });
      await knopf.click();
      const dlg = page.getByRole('dialog');
      const offen = await bis(async () => (await dlg.count()) > 0
        && (await dlg.first().innerText()).includes('Die drei Stufen'));
      const text = offen ? await dlg.first().innerText() : '';
      chk(offen && ['SES', 'AES', 'QES', '§ 126a', 'Möglichkeiten und Grenzen', 'Welche Stufe für welches Dokument']
        .every(w => text.includes(w)), `H: Hilfe in der ${ort} erklärt Stufen, Anbieter und Dokumente`);
      // #2252: ohne Bereichsbezug oben öffnen — die Stufen sind sofort im Blick.
      chk(await bis(async () => {
        const k = page.locator('.mh-fw-grid').first(); const bb = await k.boundingBox();
        return !!bb && bb.y >= 0 && bb.y < 900;
      }, 5000), `H: Hilfe öffnet oben, die Stufen sind sichtbar (${ort})`);
      if (ort === 'Einrichtung') await schuss(page, 'h1_hilfe_einrichtung');
      await page.keyboard.press('Escape');
      chk(await bis(async () => (await page.getByText('Die drei Stufen').count()) === 0, 5000), `H: Escape schließt die Hilfe (${ort})`);
    }
    // #2258: Das Erstladen (ohne Suche) absichtlich verzögern — kommt es NACH
    // der Suchantwort an, darf es die gefilterte Liste nicht überschreiben.
    const verzoegern = async (route) => {
      if (!route.request().url().includes('suche=')) await new Promise(r => setTimeout(r, 4000));
      await route.continue();
    };
    await page.route('**/api/signatur/vorgaenge?*', verzoegern);
    await page.goto(`${BASE}/signatur`, { waitUntil: 'domcontentloaded' });
    await page.locator('[data-testid="sv-filter"]').waitFor({ timeout: 20000 });

    // ── A) Filter ───────────────────────────────────────────────────────
    // Gesucht wird EIN Vorgang: Die ungefilterte Erstantwort enthält 25 Zeilen,
    // eine Überschreibung ist damit sichtbar. (Mit der Suche nach TAG allein
    // wären die 25 neuesten Zeilen ohnehin die Testvorgänge — der Prüfer sähe
    // den Fehler nicht; die erste Fassung war genau so blind.)
    await page.locator('[data-testid="sv-suche"]').fill(`${TAG} Nr 07`);
    await page.waitForTimeout(6000);   // die verzögerte Erstantwort ist jetzt sicher da
    const nachher = await zeilen(page).allInnerTexts();
    chk(nachher.length === 1 && nachher[0].includes(`${TAG} Nr 07`),
      `A: Verspätete Erstantwort überschreibt die Suche nicht (#2258) — ${nachher.length} Zeile(n)`);
    await page.unroute('**/api/signatur/vorgaenge?*', verzoegern);
    await page.locator('[data-testid="sv-suche"]').fill(TAG);
    chk(await bis(async () => (await zeilen(page).count()) === 25
        && (await zeilen(page).allInnerTexts()).every(t => t.includes(TAG))),
      'A: Suche findet die Testvorgänge, erste Seite = 25 Zeilen');
    chk(await page.locator('[data-testid="sv-seiten"]').isVisible(), 'A: Seitenleiste erscheint bei > 25 Treffern');
    // #2249: Tippen und SOFORT blättern — die entprellte Suche darf das Blättern
    // nicht überholen (vorher sprang die Liste auf Seite 1 zurück).
    await page.locator('[data-testid="sv-suche"]').fill(`${TAG} Nr`);
    await page.locator('[data-testid="sv-weiter"]').click();
    chk(await bis(async () => (await zeilen(page).count()) === 2), 'A: Tippen + sofort blättern → Seite 2 mit den restlichen 2 (#2249)');
    await warte(800);
    chk((await zeilen(page).count()) === 2, 'A: … und bleibt auf Seite 2 (keine nachlaufende Suche)');
    await schuss(page, 'a1_seite2');
    await page.locator('[data-testid="sv-sort-titel"]').click();
    chk(await bis(async () => (await zeilen(page).first().innerText()).includes('Nr 00')),
      'A: Sortierung Titel aufsteigend (Spaltenkopf), Seite springt auf 1');
    await page.locator('[data-testid="sv-sort-titel"]').click();
    chk(await bis(async () => (await zeilen(page).first().innerText()).includes('Nr 26')),
      'A: Zweiter Klick sortiert absteigend');
    const zahlVorher = await page.locator('[data-testid="sv-chip-verworfen"] .sv-chip-zahl').innerText();
    await page.locator('[data-testid="sv-chip-verworfen"]').click();
    chk(await bis(async () => (await zeilen(page).count()) === 3), 'A: Status-Chip „Verworfen“ filtert auf 3');
    chk((await page.locator('[data-testid="sv-chip-entwurf"] .sv-chip-zahl').innerText()).trim() === '24'
        && zahlVorher.trim() === '3', 'A: Zähler der übrigen Chips bleiben stehen (Entwurf 24, Verworfen 3)');
    await schuss(page, 'a2_chip');
    await page.locator('[data-testid="sv-chip-verworfen"]').click();
    await page.locator('[data-testid="sv-f-herkunft"]').selectOption('signatur');
    chk(await bis(async () => (await page.locator('[data-testid="sv-seiten"]').count()) === 1), 'A: Herkunft „Hochgeladen“ behält die Testvorgänge');

    // ── B) Archiv ───────────────────────────────────────────────────────
    await page.locator('[data-testid="sv-filter-reset"]').click();
    await page.locator('[data-testid="sv-suche"]').fill(TAG);
    await page.locator('[data-testid="sv-chip-verworfen"]').waitFor();
    await page.locator('[data-testid="sv-chip-verworfen"]').click();
    await bis(async () => (await zeilen(page).count()) === 3);
    const [eins, zwei, drei] = angelegt;
    chk(await page.locator(`[data-testid="sv-archivieren-${eins}"]`).isVisible(), 'B: Verworfener Vorgang hat „Archivieren“');
    await page.locator(`[data-testid="sv-archivieren-${eins}"]`).click();
    chk(await bis(async () => (await zeilen(page).count()) === 2), 'B: Einzeln archiviert → aus der aktiven Liste verschwunden');
    await page.locator(`[data-testid="sv-wahl-${zwei}"]`).check();
    await page.locator(`[data-testid="sv-wahl-${drei}"]`).check();
    chk(await page.locator('[data-testid="sv-sammel"]').isVisible(), 'B: Auswahl zeigt die Sammelleiste');
    await page.locator('[data-testid="sv-sammel-archivieren"]').click();
    chk(await bis(async () => (await page.locator('[data-testid="sv-leer"]').count()) === 1), 'B: Auswahl archiviert → keine verworfenen mehr aktiv');
    await page.locator('[data-testid="sv-ansicht-archiv"]').click();
    chk(await bis(async () => (await zeilen(page).count()) === 3), 'B: Ansicht „Archiv“ zeigt die 3 abgelegten');
    chk(/\(\d+\)/.test(await page.locator('[data-testid="sv-ansicht-archiv"]').innerText()), 'B: Archiv-Umschalter nennt die Anzahl');
    await schuss(page, 'b1_archiv');
    await page.locator(`[data-testid="sv-zurueckholen-${eins}"]`).click();
    chk(await bis(async () => (await zeilen(page).count()) === 2), 'B: Zurückgeholt → nicht mehr im Archiv');
    await page.locator('[data-testid="sv-ansicht-aktiv"]').click();
    await page.locator('[data-testid="sv-chip-verworfen"]').waitFor();
    chk(await bis(async () => (await zeilen(page).count()) === 1), 'B: … und wieder in der aktiven Liste');
    await page.locator('[data-testid="sv-chip-verworfen"]').click();
    const laufend = angelegt[10];
    await bis(async () => (await page.locator(`tr[data-vorgang="${laufend}"]`).count()) === 1
      || (await page.locator('[data-testid="sv-seiten"]').count()) === 1);
    if (!(await page.locator(`tr[data-vorgang="${laufend}"]`).count())) await page.locator('[data-testid="sv-weiter"]').click();
    await bis(async () => (await page.locator(`tr[data-vorgang="${laufend}"]`).count()) === 1);
    chk(await page.locator(`[data-testid="sv-archivieren-${laufend}"]`).count() === 0, 'B: Laufender Vorgang (Entwurf) hat keinen Archiv-Knopf');

    // ── C) Sichtbarkeit ─────────────────────────────────────────────────
    if (!process.env.AICS_OHNE_NUTZER) {
      const firmen = (await api(page, '/firmen')).body || [];
      const liste = Array.isArray(firmen) ? firmen : (firmen.items || []);
      // /api/firmen: `id` ist der NAME, die Zahl steht in `firmen_id`.
      const [fa, fb] = liste.map(f => ({ ...f, id: f.firmen_id ?? f.id }));
      if (fa && fb) {
        const ra = await api(page, '/signatur/vorgaenge', { method: 'POST', body: JSON.stringify({
          dokument_b64: pdfB64('A'), titel: `${TAG} Firma A`, firmen_id: fa.id }) });
        const rb = await api(page, '/signatur/vorgaenge', { method: 'POST', body: JSON.stringify({
          dokument_b64: pdfB64('B'), titel: `${TAG} Firma B`, firmen_id: fb.id }) });
        angelegt.push(ra.body.id, rb.body.id);
        const email = `e2e-${TAG.toLowerCase()}@example.com`, pw = 'E2E-Listentest-sehr-lang-2248!';
        const ru = await api(page, '/admin/users', { method: 'POST', body: JSON.stringify({
          email, password: pw, roles: ['signatur_verantwortlicher'], allowed_firmen: [fa.id] }) });
        chk(ru.status === 201 || ru.status === 200, `C: Testnutzer mit Whitelist (nur ${fa.name}) angelegt (HTTP ${ru.status})`);
        const p2 = await (await b.newContext({ locale: 'de-DE', ignoreHTTPSErrors: true, viewport: { width: 1440, height: 950 } })).newPage();
        p2.on('pageerror', e => fehler.push('pageerror(C): ' + e.message));
        await login(p2, email, pw);
        await p2.goto(`${BASE}/signatur`, { waitUntil: 'domcontentloaded' });
        await p2.locator('[data-testid="sv-suche"]').fill(TAG);
        await bis(async () => (await p2.locator('[data-testid="sv-tabelle"]').count()) === 1, 15000);
        const texte = await zeilen(p2).allInnerTexts();
        chk(texte.some(t => t.includes('Firma A')) && !texte.some(t => t.includes('Firma B')),
          'C: Whitelist-Nutzer sieht Firma A, aber nicht Firma B');
        chk(!texte.some(t => / Nr \d\d/.test(t)), 'C: … und keine Admin-Uploads ohne Firma');
        const direkt = await api(p2, `/signatur/vorgaenge/${rb.body.id}`);
        chk(direkt.status === 404, `C: Fremde Vorgangs-ID per URL → 404 (HTTP ${direkt.status})`);
        const optionen = (await api(p2, '/signatur/vorgaenge?limit=5')).body;
        chk(!(optionen.optionen.firmen || []).includes(fb.id), 'C: Firmen-Filter bietet die fremde Firma nicht an');
        await schuss(p2, 'c1_whitelist_nutzer');
        await p2.context().close();
        // Testnutzer wieder entfernen (Antwort ist je nach Stand Liste oder {users}).
        const ul = (await api(page, '/admin/users')).body;
        const uid = (Array.isArray(ul) ? ul : (ul?.users || [])).find(u => u.email === email)?.id;
        if (uid) await api(page, `/admin/users/${uid}`, { method: 'DELETE' });
      } else chk(false, 'C: mindestens zwei Firmen nötig');
    }
  } catch (e) {
    fehler.push('ABBRUCH: ' + e.message.split('\n')[0]);
    await schuss(page, 'abbruch');
  } finally {
    // Aufräumen: Testvorgänge verwerfen + ins Archiv (gelöscht wird in einer Nachweisakte nichts).
    for (const id of angelegt) {
      await api(page, `/signatur/vorgaenge/${id}/verwerfen`, { method: 'POST',
        body: JSON.stringify({ grund: 'E2E-Listentest abgeschlossen (Aufräumen)' }) }).catch(() => {});
    }
    if (angelegt.length) await api(page, '/signatur/vorgaenge/archiv', { method: 'POST',
      body: JSON.stringify({ ids: angelegt }) }).catch(() => {});
    console.log('\n=== FUNDE ==='); funde.forEach(f => console.log('  ' + f));
    console.log('\n=== KONSOLENFEHLER (' + fehler.length + ') ==='); fehler.forEach(f => console.log('  ✖ ' + f));
    await b.close();
    process.exit(funde.some(f => f.startsWith('✖')) || fehler.length ? 1 : 0);
  }
})();
