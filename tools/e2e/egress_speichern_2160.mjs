/**
 * #2160 — "Erlaubte Ziele" (Egress-Allowlist) speichern, über einen echten
 * Firefox und echte Klicks. Reproduziert den Betriebsfund
 * ("gespeichert, dann wieder weg") und beweist den Fix.
 *
 * Der Weg ist der des Nutzers: /admin/settings → Kachel "Erlaubte Ziele" →
 * Textfeld → der PROMINENTE Footer-"Speichern" (nicht der tab-eigene Button).
 * Auf 8.7.11 geht der Eintrag beim Reopen verloren (Bug), auf 8.7.12 bleibt er.
 *
 * ENV: AICS_BASE · AICS_EMAIL · AICS_PASSWORD · AICS_HEADED=1
 * Exit 0 = Ziele persistiert (und ungültige/URL-Eingabe akzeptiert), sonst 1.
 */
import { mkdirSync, readFileSync } from 'node:fs';
import { firefox } from 'playwright';

const BASE = process.env.AICS_BASE || 'https://aics-dev.290985.intern:8444';
const SPRACHE = process.env.AICS_LOCALE || 'de-DE';
const OUT = new URL('./out/egress_2160/', import.meta.url).pathname;
const funde = [];
const gut = [];
const warte = (ms) => new Promise((r) => setTimeout(r, ms));

function zugang() {
  if (process.env.AICS_EMAIL && process.env.AICS_PASSWORD) {
    return { email: process.env.AICS_EMAIL, pw: process.env.AICS_PASSWORD };
  }
  const datei = `${process.env.HOME}/Downloads/aics-dev-zugangsdaten.md`;
  for (const z of readFileSync(datei, 'utf-8').split('\n')) {
    const t = z.match(/^\|\s*`(dev\.admin@[^`]+)`\s*\|\s*`([^`]+)`\s*\|/);
    if (t) return { email: t[1], pw: t[2] };
  }
  throw new Error('Kein Admin-Zugang gefunden');
}

async function schuss(page, name) {
  try { await page.screenshot({ path: `${OUT}${name}.png`, fullPage: false }); } catch { /* egal */ }
}

/** Kachel "Erlaubte Ziele" öffnen und warten, bis das Textfeld GEFÜLLT ist.
 * Wichtig: nicht nur bis das Textfeld sichtbar ist — es rendert sofort leer und
 * wird erst durch die asynchrone loadEgress-GET-Antwort befüllt. Früher gelesen
 * = Race = Fehlalarm. Darum ausdrücklich auf die GET-Antwort warten. */
async function oeffneEgress(page) {
  await page.goto(`${BASE}/admin/settings`, { waitUntil: 'domcontentloaded' });
  await page.waitForLoadState('networkidle').catch(() => {});
  await warte(700);
  const kachel = page.locator('text=/Erlaubte Ziele/').first();
  await kachel.waitFor({ state: 'visible', timeout: 15000 });
  // Auf die loadEgress-GET-Antwort warten, die der Kachel-Klick auslöst.
  const getResp = page.waitForResponse(
    (r) => r.url().includes('/admin/egress-allowlist') && r.request().method() === 'GET',
    { timeout: 10000 }).catch(() => null);
  await kachel.click();
  const ta = page.locator('.modal-content textarea, .modal textarea, textarea').first();
  await ta.waitFor({ state: 'visible', timeout: 10000 });
  await getResp;               // GET abgeschlossen → egressText ist befüllt
  await warte(300);            // Vue-Render des befüllten Werts
  return ta;
}

/** Den PROMINENTEN Footer-"Speichern" klicken (nicht den tab-eigenen Button). */
async function footerSpeichern(page) {
  const btn = page.locator('.modal-footer button.btn-primary').first();
  await btn.waitFor({ state: 'visible', timeout: 10000 });
  await btn.click();
}

(async () => {
  mkdirSync(OUT, { recursive: true });
  const { email, pw } = zugang();
  const stamp = Date.now();
  const eintrag = `e2e-${stamp}.firma.de`;            // eindeutig, gültiger Host
  const urlEingabe = `https://gitlab-${stamp}.kunde.de:8443/pfad`; // soll zu Host werden
  const erwarteterHost = `gitlab-${stamp}.kunde.de`;

  const browser = await firefox.launch({ headless: !process.env.AICS_HEADED });
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true, locale: SPRACHE,
                                         viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  const konsole = [];
  page.on('console', (m) => { if (m.type() === 'error') konsole.push(m.text()); });
  page.on('pageerror', (e) => konsole.push(`pageerror: ${e.message}`));

  try {
    // ── Login ──────────────────────────────────────────────────────────
    await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
    await page.fill('input[type="email"], input[name="email"]', email);
    await page.fill('input[type="password"]', pw);
    await page.click('button[type="submit"]');
    await page.waitForLoadState('networkidle').catch(() => {});
    await warte(800);
    await schuss(page, '00-angemeldet');

    // ── Ziele öffnen, Textfeld auf GENAU unsere zwei Zeilen setzen ───────
    let ta = await oeffneEgress(page);
    await ta.fill(`${eintrag}\n${urlEingabe}`);
    await schuss(page, '01-eingegeben');

    // ── Der prominente Footer-"Speichern" ───────────────────────────────
    await footerSpeichern(page);
    await warte(2500);          // onSave: PUT + Settings + setTimeout(close,1500)
    await schuss(page, '02-nach-footer-speichern');

    // ── Dialog neu öffnen und prüfen, was wirklich gespeichert wurde ─────
    ta = await oeffneEgress(page);
    const inhalt = await ta.inputValue();
    await schuss(page, '03-nach-reopen');
    console.log('Nach Reopen im Feld:\n' + inhalt);

    if (inhalt.includes(eintrag)) gut.push(`Host-Eintrag bleibt nach Footer-Speichern: ${eintrag}`);
    else funde.push(`Host-Eintrag NACH Footer-Speichern WEG (der Betriebsfund): ${eintrag}`);

    if (inhalt.includes(erwarteterHost)) gut.push(`URL-Eingabe akzeptiert und auf Host reduziert: ${erwarteterHost}`);
    else funde.push(`URL-Eingabe nicht als Host übernommen: erwartet ${erwarteterHost}`);

    if (inhalt.includes(urlEingabe)) funde.push('URL wurde roh gespeichert (Schema/Port/Pfad nicht abgestreift)');

    // ── Gegenprobe: tab-eigener Button speichert ebenfalls ───────────────
    const tabBtn = page.locator('.tab-content button.btn-primary, .modal-content .row button.btn-primary').first();
    if (await tabBtn.count()) {
      const zweit = `e2e-tab-${stamp}.firma.de`;
      await ta.fill(`${eintrag}\n${erwarteterHost}\n${zweit}`);
      await tabBtn.click();
      await warte(1500);
      await schuss(page, '04-tab-button');
      // Reopen über frische Navigation (oeffneEgress → page.goto), kein fragiles
      // "Schließen" nötig — im only-Modus gibt es keinen Abbrechen-Button.
      ta = await oeffneEgress(page);
      const inhalt2 = await ta.inputValue();
      if (inhalt2.includes(zweit)) gut.push(`Tab-eigener Button speichert ebenfalls: ${zweit}`);
      else funde.push(`Tab-eigener Button speichert nicht: ${zweit}`);
    }

    if (konsole.length) funde.push(`Konsolenfehler: ${konsole.slice(0, 5).join(' | ')}`);

  } catch (e) {
    funde.push(`Ausnahme im Lauf: ${e.message}`);
    await schuss(page, 'zz-ausnahme');
  } finally {
    await browser.close();
  }

  console.log('\n──────── ERGEBNIS ────────');
  for (const g of gut) console.log(`  ✔ ${g}`);
  for (const f of funde) console.log(`  ✘ ${f}`);
  console.log(`\nScreenshots: ${OUT}`);
  console.log(funde.length === 0 ? '\nGRÜN — Ziele bleiben über Footer-Speichern erhalten.'
                                 : `\nROT — ${funde.length} Fund(e).`);
  process.exit(funde.length === 0 ? 0 : 1);
})();
