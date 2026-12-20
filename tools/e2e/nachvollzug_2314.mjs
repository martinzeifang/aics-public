// Firefox-E2E: Nachvollziehbarkeit je Beweisfrage (#2314), ganzer Pfad bis zur Antwort.
// Nur Copy/Paste-Weg — kein KI-Aufruf. Testgutachten E2E-NV-<Zeit> wird am Ende gelöscht.
// ENV: AICS_BASE · AICS_EMAIL/AICS_PASSWORD · AICS_HEADED=1
import { firefox } from 'playwright';
import { mkdirSync } from 'fs';

const BASE = process.env.AICS_BASE || 'http://localhost:5173';
const EMAIL = process.env.AICS_EMAIL || 'admin@example.com';
const PW = process.env.AICS_PASSWORD || 'admin-password';
const OUT = new URL('./out/nachvollzug/', import.meta.url).pathname;
const STAMM = `E2E-NV-${Date.now().toString(36)}`;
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
    for (let i = 1; i <= 6; i++)
      await post(page, `${G}/befunde`, { titel: `Befund Nummer ${i}`, beschreibung_text: 'Text', methode: 'statisch',
        werkzeug_name: 'VS Code', werkzeug_version: i === 1 ? '' : '1.9', beweisfrage_id: fid });
    const bef = (await api(page, `${G}/befunde`)).body.befunde;
    await post(page, `${G}/beurteilungen`, { titel: 'Fehlertoleranz', norm_referenz: 'ISO 25010', soll_text: 'S', ist_text: 'I',
      kausalitaet_text: 'A führt zu B', bewertung_text: 'W', befund_ids: [bef[0].id], beweisfrage_id: fid });
    const antworten = {
      befunde: ids => ({ befunde: bef.filter(b => ids.includes(b.id)).map(b => ({ nr: b.nr, nachstellbar: 'ja',
        dokumentiert: ['Code gelesen'], fehlt: b === bef[0] ? [{ was: 'Commit-Stand', warum: 'sonst anderer Code', vorschlag: 'Hash nennen' }] : [] })) }),
      beurteilung: () => ({ stufen: ['soll', 'ist', 'kausalitaet', 'wuerdigung'].map(x => ({ stufe: x, traegt: 'ja',
        begruendung: 'B-' + x, befunde: x === 'ist' ? [bef[0].nr] : [] })), andere_ursachen: [{ ursache: 'Netzausfall', ausschliessen: 'Log prüfen' }] }),
      antwort: () => ({ traegt: 'teilweise', begruendung: 'Umfang offen', unbeantwortet: ['Lastfall'], bezug: ['5.1.1', '8.8'] }),
    };
    const plan = async () => (await post(page, `${G}/nachvollzug/plan`, { beweisfrage_id: fid })).body.schritte;
    const durchlauf = async schritte => {
      for (const [i, x] of schritte.entries()) {
        await page.getByText(`Schritt ${i + 1} von ${schritte.length}`).waitFor();
        await page.waitForFunction(() => document.querySelector('textarea.pa-prompt')?.value.length > 100);
        await page.locator('textarea.pa-feld:not([readonly])').fill(JSON.stringify(antworten[x.art](x.ids)));
        await knopf(/^Auswerten/).click();
      }
      await page.getByText('Alle Schritte sind geprüft').waitFor();
    };
    const qs = () => reiter(/Qualitätsprüfung/);

    await page.goto(`${BASE}/gutachten/gerichts`, { waitUntil: 'domcontentloaded' });
    await page.getByText(STAMM, { exact: true }).first().click();
    await reiter(/^\s*Bericht\s*\d*$/);
    await page.waitForTimeout(600);
    await page.screenshot({ path: OUT + '0_start.png' });
    await qs();
    await page.getByText('✗ Version').waitFor();
    pruef(await page.getByText('✗ Version').count() === 1, 'fehlende Version ohne KI sichtbar');
    const s = await plan();
    pruef(s.map(x => x.art).join() === 'befunde,befunde,beurteilung,antwort', 'vier Schritte: 6 Befunde in zwei Paketen');
    await page.screenshot({ path: OUT + '1_formal.png', fullPage: true });

    await knopf(/Copy\/Paste \(4 Prompts\)/).click();
    await durchlauf(s);
    await page.screenshot({ path: OUT + '2_ergebnis.png', fullPage: true });
    pruef(await page.getByText('Pflichtangabe fehlt (Version)').count() === 1, 'KI-Urteil „ja“ wegen fehlender Version herabgestuft');
    pruef(await page.getByText('Commit-Stand').count() === 1 && await page.getByText('Netzausfall').count() === 1, 'Lücke und andere Ursache sichtbar');
    pruef(await page.getByText('kein verknüpfter Befund als Beleg').count() === 1, 'Kausalität ohne Beleg herabgestuft');
    pruef(await page.getByText('Lastfall').count() === 1 && await page.getByText(/8\.8.*Bezug entfernt/).count() === 1, 'Antwort geprüft, erfundene Nummer genannt');

    // Lücke schließen → nur dieser Schritt gilt als überholt
    await page.locator('article', { hasText: 'Befund Nummer 1' }).getByRole('button', { name: '✏ bearbeiten' }).click();
    const form = page.locator('.add-form');
    await form.getByPlaceholder('Version').fill('1.95');
    await form.getByLabel('Datum der Erhebung').fill('12.12.2026');
    await form.getByLabel('Quellcode').check();
    await page.screenshot({ path: OUT + '3_formular.png' });
    await form.getByRole('button', { name: /Speichern/ }).click();
    await page.waitForTimeout(1200);
    const neu = (await api(page, `${G}/befunde`)).body.befunde.find(b => b.id === bef[0].id);
    pruef(neu.werkzeug_version === '1.95' && neu.asset_ids.length === 1 && neu.erhebung_datum === '12.12.2026', 'Datum und Asservat gespeichert');
    await reiter(/^\s*Bericht\s*\d*$/); await qs();
    await page.getByText('seit der Prüfung geändert').first().waitFor();
    pruef(await page.getByText('Netzausfall').count() === 1, 'Ergebnis überlebt den Reiterwechsel');
    const offen = await page.getByText('seit der Prüfung geändert').count();
    pruef(offen === 2, 'nur Befundpaket und zugehörige Beurteilung überholt (' + offen + ')');
    await page.screenshot({ path: OUT + '4_geaendert.png', fullPage: true });
    await knopf(/Copy\/Paste \(2 Prompts\)/).click();
    await durchlauf([s[0], s[2]]);
    pruef(await page.getByText('Pflichtangabe fehlt').count() === 0, 'nach Ergänzung nicht mehr herabgestuft');

    // Begrenzt auf Befunde
    await page.getByLabel(/Beurteilungen bis zur Kausalität/).uncheck();
    await page.getByText('Netzausfall').waitFor({ state: 'detached' });
    pruef(await page.getByText('3. Antwort auf die Beweisfrage').count() === 0, 'Beurteilungen abwählbar');

    // Sicherungsprotokoll lädt wieder
    const aid = (await api(page, `${G}/assets`)).body.assets[0].id;
    const pdf = await page.evaluate(async id => (await fetch(`/api/gutachten/gerichts/assets/${id}/sicherungsprotokoll.pdf`,
      { headers: { Authorization: 'Bearer ' + sessionStorage.getItem('auth_token') } })).status, aid);
    pruef(pdf === 200, 'Sicherungsprotokoll-PDF');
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
