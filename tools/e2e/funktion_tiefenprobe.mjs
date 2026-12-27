/**
 * Funktionale Tiefenprobe: Berichtserzeugung (DOCX) in CRA + Gutachten-Reiter
 * mit einem ECHTEN Projekt. Fängt 500er/Downloads-Fehler, die ein reiner
 * Navigations-Sweep nicht sieht.
 */
import { mkdirSync, readFileSync } from 'node:fs';
import { firefox } from 'playwright';

const BASE = process.env.AICS_BASE || 'https://aics-dev.290985.intern:8444';
const OUT = new URL('./out/tiefenprobe/', import.meta.url).pathname;
const funde = [], gut = [];
const warte = ms => new Promise(r => setTimeout(r, ms));
const fund = t => { funde.push(t); console.log('  ✘ ' + t); };
const ok = t => { gut.push(t); console.log('  ✔ ' + t); };
function zugang() {
  for (const z of readFileSync(`${process.env.HOME}/Downloads/aics-dev-zugangsdaten.md`, 'utf-8').split('\n')) {
    const m = z.match(/^\|\s*`(dev\.admin@[^`]+)`\s*\|\s*`([^`]+)`\s*\|/); if (m) return { email: m[1], pw: m[2] };
  } throw new Error('kein Zugang');
}

(async () => {
  mkdirSync(OUT, { recursive: true });
  const { email, pw } = zugang();
  const browser = await firefox.launch({ headless: !process.env.AICS_HEADED });
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true, locale: 'de-DE',
                                         viewport: { width: 1366, height: 950 }, acceptDownloads: true });
  const page = await ctx.newPage();
  const httpF = [];
  page.on('response', r => { if (r.status() >= 500 && r.url().includes('/api/')) httpF.push(`${r.status()} ${r.url().replace(BASE, '')}`); });

  await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
  await page.fill('input[type="email"], input[name="email"]', email);
  await page.fill('input[type="password"]', pw);
  await page.click('button[type="submit"]');
  await page.waitForLoadState('networkidle').catch(() => {});
  await warte(800);

  // ── CRA Bericht (DOCX) für ein echtes Projekt ──
  console.log('\n── CRA Bericht');
  try {
    // Server-seitig generieren über die Seiten-Session (echtes fetch mit Token),
    // unabhängig von Sidebar-Klickpfaden — prüft den Berichts-Endpunkt direkt.
    const res = await page.evaluate(async (base) => {
      const tok = sessionStorage.getItem('auth_token') || sessionStorage.getItem('token');
      const h = { 'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json' };
      const p = encodeURIComponent('Nordlicht NX-800');
      // Berichts-Center: verfügbare Typen
      const b = await fetch(`${base}/api/cra/projekte/${p}/berichte`, { headers: h });
      const typen = b.ok ? await b.json() : null;
      let gen = null, genStatus = 0;
      const typ = (typen?.berichte?.[0]?.typ) || (Array.isArray(typen) ? typen[0]?.typ : 'gesamt') || 'gesamt';
      const g = await fetch(`${base}/api/cra/projekte/${p}/berichte/${typ}/generate`, {
        method: 'POST', headers: h, body: JSON.stringify({ format: 'docx' }) });
      genStatus = g.status;
      try { gen = await g.json(); } catch { gen = { _: 'non-json ' + (g.headers.get('content-type') || '') }; }
      return { berichteStatus: b.status, typ, genStatus, gen: JSON.stringify(gen).slice(0, 200) };
    }, BASE);
    console.log('   ', JSON.stringify(res));
    if (res.berichteStatus < 400) ok(`CRA Berichts-Center erreichbar (${res.berichteStatus})`); else fund(`CRA /berichte → ${res.berichteStatus}`);
    if (res.genStatus < 400) ok(`CRA Bericht generiert (${res.typ}, ${res.genStatus})`); else fund(`CRA generate → ${res.genStatus}: ${res.gen}`);
  } catch (e) { fund('CRA Bericht: Ausnahme ' + e.message.slice(0, 140)); }

  // ── Gutachten: Projekt öffnen, Reiter da? ──
  console.log('\n── Gutachten');
  try {
    await page.goto(`${BASE}/gutachten`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle').catch(() => {});
    await warte(1200);
    if (page.url().includes('/login')) fund('Gutachten: Logout');
    const proj = page.locator('aside a, aside li, aside button').first();
    if (await proj.count()) { await proj.click().catch(() => {}); await warte(1000); }
    const tabCount = await page.locator('.tabs button, [role="tab"], .tab, .tab-btn, nav a').count();
    ok(`Gutachten: geladen, ${tabCount} Reiter-Kandidaten sichtbar`);
    await page.screenshot({ path: `${OUT}gutachten.png` }).catch(() => {});
  } catch (e) { fund('Gutachten: Ausnahme ' + e.message.slice(0, 140)); }

  if (httpF.length) fund('5xx: ' + httpF.slice(0, 5).join(' | '));
  await browser.close();
  console.log(`\n──────── ERGEBNIS ────────\n✔ ${gut.length} ok · ✘ ${funde.length} Funde`);
  process.exit(funde.length ? 1 : 0);
})();
