// Firefox-E2E: Korrekturen aus Logik- und Nachvollziehbarkeitsprüfung übernehmen (#2314).
// Nur Copy/Paste-Weg — kein KI-Aufruf. Testgutachten E2E-KO-<Zeit> wird am Ende gelöscht.
// ENV: AICS_BASE · AICS_EMAIL/AICS_PASSWORD · AICS_HEADED=1
import { firefox } from 'playwright';
import { mkdirSync } from 'fs';

const BASE = process.env.AICS_BASE || 'http://localhost:5173';
const EMAIL = process.env.AICS_EMAIL || 'admin@example.com';
const PW = process.env.AICS_PASSWORD || 'admin-password';
const OUT = new URL('./out/korrektur/', import.meta.url).pathname;
const STAMM = `E2E-KO-${Date.now().toString(36)}`;
const fehler = []; let ok = 0;
const pruef = (bed, text) => { if (bed) { ok++; console.log('  ✓', text) } else { fehler.push(text); console.log('  ✘', text) } };
const api = (page, pfad, init = {}) => page.evaluate(async ([pfad, init]) => {
  const r = await fetch('/api' + pfad, { ...init, headers: { 'Content-Type': 'application/json',
    Authorization: 'Bearer ' + sessionStorage.getItem('auth_token') } });
  let body = null; try { body = await r.json() } catch { /* leer */ }
  return { status: r.status, body };
}, [pfad, init]);
const post = (page, pfad, d) => api(page, pfad, { method: 'POST', body: JSON.stringify(d) });

(async () => {
  mkdirSync(OUT, { recursive: true });
  const b = await firefox.launch({ headless: !process.env.AICS_HEADED });
  const page = await (await b.newContext({ locale: 'de-DE', ignoreHTTPSErrors: true, viewport: { width: 1440, height: 1000 } })).newPage();
  page.setDefaultTimeout(12000);
  page.on('pageerror', e => fehler.push('pageerror: ' + e.message));
  const knopf = n => page.getByRole('button', { name: n });
  const reiter = n => page.locator('button, [role=tab]').filter({ hasText: n }).first().click();
  try {
    await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.fill('input[type="email"],input[name="email"]', EMAIL);
    await page.fill('input[type="password"]', PW);
    await page.keyboard.press('Enter');
    await page.waitForSelector('nav', { timeout: 90000 });

    const G = `/gutachten/gerichts/${STAMM}`;
    await post(page, '/gutachten/gerichts', { name: STAMM, gutachten_art: 'gericht' });
    await post(page, `${G}/beweisfragen`, { nr: 1, frage_text: 'Ist die Software fehlertolerant?', antwort_kurz: 'nein' });
    const fid = (await api(page, `${G}/beweisfragen`)).body.beweisfragen[0].id;
    await post(page, `${G}/assets`, { bezeichnung: 'Quellcode', sha256: 'a'.repeat(64) });
    for (let i = 1; i <= 2; i++)
      await post(page, `${G}/befunde`, { titel: `Befund Nummer ${i}`, beschreibung_text: 'Text', methode: 'statisch',
        werkzeug_name: 'VS Code', werkzeug_version: i === 1 ? '' : '1.9', beweisfrage_id: fid });
    const bef = (await api(page, `${G}/befunde`)).body.befunde;
    await post(page, `${G}/beurteilungen`, { titel: 'Fehlertoleranz', norm_referenz: 'ISO 25010', soll_text: '', ist_text: '<p>Die <strong>API</strong> stürzt ab. Zweiter Satz.</p>',
      kausalitaet_text: '<p>A führt zu B</p>', bewertung_text: 'W', befund_ids: bef.map(b => b.id), beweisfrage_id: fid });
    const beurt = async () => (await api(page, `${G}/beurteilungen`)).body.beurteilungen[0];
    const u = await beurt();
    const einfuegen = async d => {
      await page.waitForFunction(() => [...document.querySelectorAll('textarea.pa-prompt')].pop()?.value.length > 100);
      await page.locator('textarea.pa-feld:not([readonly])').last().fill(JSON.stringify(d));
    };
    const box = t => page.locator('.kb', { hasText: t });

    await page.goto(`${BASE}/gutachten/gerichts`, { waitUntil: 'domcontentloaded' });
    await page.getByText(STAMM, { exact: true }).first().click();
    await reiter(/^\s*Gutachten\s*5/);
    await reiter(/II\. Beweisfragen/);

    console.log('Logikprüfung einer Beweisfrage');
    await knopf('🧠 Logik prüfen').first().click();
    await knopf('Prompt anzeigen').click();
    await einfuegen({ gesamt: 'G', hinweise: [
      { art: 'formulierung', stelle: `Beurteilung ${u.nr}, Ist`, beschreibung: 'Umgangssprachlich', bezug: [u.nr],
        korrektur: { ziel: u.nr, feld: 'ist', alt: 'Die API stürzt ab.', neu: 'Die API beendet sich.' } },
      { art: 'luecke', stelle: `Beurteilung ${u.nr}, Kausalität`, beschreibung: 'Dauer fehlt',
        korrektur: { ziel: u.nr, feld: 'kausalitaet', alt: '', neu: 'Dauer: [Angabe fehlt: Minuten]' } }] });
    await knopf('Vorschlag anzeigen').click();
    await box('beendet sich').waitFor();
    await page.screenshot({ path: OUT + '1_logik.png' });
    await box('beendet sich').getByRole('button', { name: '✓ Übernehmen' }).click();
    await page.getByText(/Übernommen und gespeichert/).waitFor();
    const n1 = await beurt();
    pruef(/beendet sich\..*Zweiter Satz/.test(n1.ist_text) && n1.kausalitaet_text === u.kausalitaet_text, 'einfache Korrektur gespeichert, Rest unverändert');

    const lu = box('[Angabe fehlt');
    pruef(await lu.getByRole('button', { name: '✓ Übernehmen' }).count() === 0, 'offene Angabe nicht direkt übernehmbar');
    await lu.getByRole('button', { name: /Korrektur formulieren/ }).click();
    await page.getByLabel(/Ihre Angabe dazu/).fill('Absturz nach 42 Minuten');
    await page.screenshot({ path: OUT + '2_formulieren.png' });
    await knopf(/Prompt anzeigen/).last().click();
    await einfuegen({ korrektur: { alt: '', neu: 'Der Absturz erfolgt nach 42 Minuten.' } });
    pruef((await page.locator('textarea.pa-prompt').last().inputValue()).includes('42 Minuten'), 'Angabe steht im Prompt');
    await knopf('Korrektur anzeigen').click();
    await box('nach 42 Minuten').getByRole('button', { name: '✓ Übernehmen' }).click();
    await page.waitForTimeout(1200);
    pruef((await beurt()).kausalitaet_text === '<p>A führt zu B</p><p>Der Absturz erfolgt nach 42 Minuten.</p>', 'formulierte Korrektur angefügt');
    await knopf('Schließen').last().click();

    console.log('Formular (ungespeichert)');
    await reiter(/V\. Beurteilungen|Beurteilungen/);
    await page.locator('table.tbl tr', { hasText: 'Fehlertoleranz' }).getByRole('button', { name: /✏/ }).click();
    await page.locator('.add-form').getByRole('button', { name: '🧠 Logik prüfen' }).click();
    const leer = page.locator('.lh li', { hasText: 'Soll ist leer' });
    await leer.getByRole('button', { name: /Korrektur formulieren/ }).click();
    await leer.getByRole('button', { name: /Prompt anzeigen/ }).click();
    await einfuegen({ korrektur: { alt: '', neu: 'Die Software behandelt Fehler.' } });
    await knopf('Korrektur anzeigen').click();
    await leer.getByRole('button', { name: '✓ Übernehmen' }).click();
    await leer.waitFor({ state: 'detached' });
    pruef(true, 'formaler Hinweis verschwindet nach der Korrektur');
    pruef(!(await beurt()).soll_text, 'Formularkorrektur noch nicht gespeichert');
    await knopf('Schließen').last().click();
    await page.locator('.add-form').getByRole('button', { name: /Speichern/ }).click();
    await page.waitForTimeout(1200);
    const n3 = await beurt();
    pruef(/behandelt Fehler/.test(n3.soll_text) && /42 Minuten/.test(n3.kausalitaet_text), 'mit dem Formular gespeichert');

    console.log('Nachvollziehbarkeit aus der Zeile der Beweisfrage');
    await reiter(/II\. Beweisfragen/);
    await knopf('🔁 Nachvollziehbarkeit').first().click();
    await page.getByLabel(/Beurteilungen bis zur Kausalität/).uncheck();
    await knopf(/Copy\/Paste \(1 Prompt\)/).click();
    await einfuegen({ befunde: bef.map((b, i) => ({ nr: b.nr, nachstellbar: 'teilweise', fehlt: i ? [] : [
      { was: 'Wortlaut', korrektur: { alt: 'Text', neu: 'Geprüfter Text' } }] })) });
    await knopf(/^Auswerten/).click();
    await box('Geprüfter Text').waitFor();
    await page.screenshot({ path: OUT + '3_nachvollzug.png' });
    await box('Geprüfter Text').getByRole('button', { name: '✓ Übernehmen' }).click();
    await page.getByText('seit der Prüfung geändert').waitFor();
    pruef(/Geprüfter Text/.test((await api(page, `${G}/befunde`)).body.befunde[0].beschreibung_text), 'Befund korrigiert, Schritt gilt als geändert');
  } catch (e) {
    fehler.push('Abbruch: ' + e.message);
    await page.screenshot({ path: OUT + 'fehler.png' }).catch(() => {});
  } finally {
    await api(page, `/gutachten/gerichts/${STAMM}`, { method: 'DELETE' }).catch(() => {});
    await b.close();
  }
  console.log(`\n${ok} OK, ${fehler.length} Fehler`);
  fehler.forEach(f => console.log('  -', f));
  process.exit(fehler.length ? 1 : 0);
})();
