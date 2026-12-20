// Firefox-E2E: KI-Assistenten an der Beurteilung (#2311) und Logikprüfung (#2312).
// Nur Copy/Paste-Weg — kein KI-Aufruf, keine Daten verlassen die Installation.
// Testdaten: zwei Gutachten E2E-BKI-<Zeit>-{gericht,privat}, am Ende gelöscht.
// ENV: AICS_BASE · AICS_EMAIL/AICS_PASSWORD · AICS_HEADED=1
import { firefox } from 'playwright';
import { mkdirSync } from 'fs';

const BASE = process.env.AICS_BASE || 'http://localhost:5173';
const EMAIL = process.env.AICS_EMAIL || 'admin@example.com';
const PW = process.env.AICS_PASSWORD || 'admin-password';
const OUT = new URL('./out/beurteilung_ki/', import.meta.url).pathname;
const STAMM = `E2E-BKI-${Date.now().toString(36)}`;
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
  const copyPaste = async (antwort, weiter) => {
    await knopf('Prompt anzeigen').click();
    await page.locator('textarea.pa-feld:not([readonly])').fill(JSON.stringify(antwort));
    await knopf(weiter).click();
    await knopf(weiter).waitFor({ state: 'detached' });   // Ergebnis ist da
  };
  try {
    await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.fill('input[type="email"],input[name="email"]', EMAIL);
    await page.fill('input[type="password"]', PW);
    await page.keyboard.press('Enter');
    await page.waitForSelector('nav', { timeout: 90000 });

    for (const art of ['gericht', 'privat']) {
      console.log(art);
      const name = `${STAMM}-${art}`, G = `/gutachten/gerichts/${name}`;
      await post(page, '/gutachten/gerichts', { name, gutachten_art: art });
      await post(page, `${G}/beweisfragen`, { nr: 1, frage_text: 'Ist die Software fehlertolerant?' });
      const fid = (await api(page, `${G}/beweisfragen`)).body.beweisfragen[0].id;
      for (const t of ['Keine Fehlerbehandlung', 'Absturz im Log'])
        await post(page, `${G}/befunde`, { titel: t, beschreibung_text: t, beweisfrage_id: fid });
      const nrn = (await api(page, `${G}/befunde`)).body.befunde.map(x => x.nr);
      await page.goto(`${BASE}/gutachten/gerichts`, { waitUntil: 'domcontentloaded' });
      await page.getByText(name, { exact: true }).first().click();
      await reiter(/^\s*Gutachten\s*5/);
      await page.waitForTimeout(500);
      await page.screenshot({ path: OUT + art + '_0_start.png' });
      await reiter(/Beurteilungen/);

      // 1. Beurteilung aus Befunden
      await knopf(/Beurteilungen aus Befunden/).click();
      await copyPaste({ beurteilungen: [{ titel: 'Fehlertoleranz', befunde: [nrn[0], '9.9'], norm_referenz: 'N',
        soll: 'Fehler werden abgefangen.', ist: 'Keine Fehlerbehandlung.', kausalitaet: 'offen' }] }, 'Vorschläge anzeigen');
      pruef(await page.getByText(/9\.9.*Bezug entfernt/).count() > 0, 'erfundener Befund wird gemeldet');
      await page.screenshot({ path: OUT + art + '_1_aus_befunden.png' });
      await knopf('✓ Übernehmen').click();
      await page.getByText('✓ übernommen').waitFor();
      await knopf('Schließen').last().click();
      const lies = async () => (await api(page, `${G}/beurteilungen`)).body.beurteilungen[0];
      pruef((await lies())?.titel === 'Fehlertoleranz', 'Beurteilung gespeichert');

      // 2. Kausalität → Formular
      await page.locator('tr', { hasText: 'Fehlertoleranz' }).getByRole('button', { name: '✏' }).click();
      await knopf(/^🔗 aus Soll/).click();
      await copyPaste({ kausalitaet: 'Aus informationstechnischer Sicht führt **A** zu B.', befunde: [nrn[0]], offen: ['Messung fehlt'] }, 'Vorschlag anzeigen');
      pruef(await page.getByText('Messung fehlt').count() === 1, 'offene Punkte sichtbar');
      await knopf(/^Übernehmen/).click();
      pruef((await lies()).kausalitaet_text.includes('offen'), 'Übernahme ins Formular speichert noch nicht');

      // 3. Rechtliche Einordnung
      await knopf(/^⚖ rechtliche/).click();
      await copyPaste({ wuerdigung: 'Das Verhalten war fahrlässig.', anknuepfungspunkte: [{ rechtsgrundlage: 'DSGVO <b>x</b>',
        fundstelle: 'Art. 999', tatsache: 'Absturz', befunde: [nrn[1]] }] }, 'Vorschlag anzeigen');
      pruef(await page.getByText(/nicht belegt/).count() > 0, 'unbelegte Fundstelle markiert');
      pruef(await page.getByText('Sprachprüfung des KI-Vorschlags').count() === 1, 'Rechtsbegriff wird angezeigt');
      const box = page.getByLabel(/Rechtsgrundlagen als Liste/);
      pruef(await box.count() === (art === 'privat' ? 1 : 0), art === 'privat' ? 'Grundlagen übernehmbar' : 'Anknüpfungspunkte NICHT übernehmbar');
      if (art === 'privat') await box.check();
      await page.screenshot({ path: OUT + art + '_2_rechtlich.png' });
      await knopf(/^Übernehmen/).click();
      await page.getByRole('button', { name: /^(💾 )?Speichern$/ }).last().click();
      await page.waitForTimeout(1200);
      const u = await lies();
      pruef(u.kausalitaet_text.includes('<strong>A</strong>'), 'Kausalität nach Speichern in der Akte');
      pruef(u.bewertung_text.includes(art === 'privat' ? 'RDG' : 'bleibt dem Gericht'), 'Pflichthinweis in der Würdigung');
      pruef(u.bewertung_text.includes('Art. 999') === (art === 'privat'), 'Rechtsgrundlagen nur im Privatgutachten');

      // 4. Logikprüfung der Beweisfrage
      await reiter(/Beweisfragen/);
      await page.locator('tr', { hasText: 'fehlertolerant' }).getByRole('button', { name: '🧠' }).click();
      await page.getByText('Die Beweisfrage ist noch nicht beantwortet.').waitFor();
      pruef(await page.getByText(/in keiner Beurteilung dieser Frage/).count() === 1, 'ungenutzter Befund ohne KI gefunden');
      await copyPaste({ gesamt: 'Kette unvollständig', hinweise: [{ art: 'sprung', stelle: '5.1', beschreibung: 'Schluss nicht getragen',
        vorschlag: 'Messung ergänzen', bezug: [nrn[0], '8.8'] }] }, 'Vorschlag anzeigen');
      pruef(await page.getByText('Begründungssprung').count() === 1 && await page.getByText(/8\.8/).count() > 0, 'KI-Hinweise und unbekannte Nummer');
      await page.screenshot({ path: OUT + art + '_3_logik.png' });
      await knopf('Schließen').last().click();
    }
  } catch (e) {
    fehler.push('Abbruch: ' + e.message);
    await page.screenshot({ path: OUT + 'fehler.png' }).catch(() => {});
  } finally {
    for (const art of ['gericht', 'privat']) await api(page, `/gutachten/gerichts/${STAMM}-${art}`, { method: 'DELETE' }).catch(() => {});
    await b.close();
  }
  console.log(`\n${ok} OK, ${fehler.length} Fehler`);
  fehler.forEach(f => console.log('  -', f));
  process.exit(fehler.length ? 1 : 0);
})();
