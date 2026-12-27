/**
 * Navigations-/Fehler-Sweep über die Module, die der module_funktionstest nicht
 * abdeckt: Firmen, Gutachten, Compliance-Audit (+ Pentest-Reiter).
 * Öffnet je Route das erste Projekt und klickt alle Reiter durch; sammelt
 * Konsolenfehler, HTTP≥400, pageerror, Logout.
 */
import { mkdirSync, readFileSync } from 'node:fs';
import { firefox } from 'playwright';

const BASE = process.env.AICS_BASE || 'https://aics-dev.290985.intern:8444';
const OUT = new URL('./out/rest_sweep/', import.meta.url).pathname;
const funde = [], gut = [];
const warte = (ms) => new Promise(r => setTimeout(r, ms));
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
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true, locale: 'de-DE', viewport: { width: 1366, height: 950 } });
  const page = await ctx.newPage();
  const konsole = [], httpF = [];
  page.on('console', m => { if (m.type() === 'error') konsole.push(m.text().slice(0, 240)); });
  page.on('pageerror', e => konsole.push('pageerror: ' + e.message.slice(0, 240)));
  page.on('response', r => { if (r.status() >= 400 && r.url().includes('/api/')) httpF.push(`${r.status()} ${r.url().replace(BASE, '')}`); });

  await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
  await page.fill('input[type="email"], input[name="email"]', email);
  await page.fill('input[type="password"]', pw);
  await page.click('button[type="submit"]');
  await page.waitForLoadState('networkidle').catch(() => {});
  await warte(800);

  for (const route of ['/firmen', '/gutachten', '/compliance-audit']) {
    const vK = konsole.length, vH = httpF.length;
    console.log(`\n── ${route}`);
    try {
      await page.goto(`${BASE}${route}`, { waitUntil: 'domcontentloaded' });
      await page.waitForLoadState('networkidle').catch(() => {});
      await warte(1000);
      if (page.url().includes('/login')) { fund(`${route}: Logout`); continue; }
      // erste Firma/Projekt in der Sidebar öffnen (🏢 ggf. aufklappen)
      const grp = page.locator('aside >> text=🏢').first();
      if (await grp.count()) { await grp.click().catch(() => {}); await warte(500); }
      const item = page.locator('aside a, aside li, aside .projekt, aside button').filter({ hasNotText: '🏢' }).first();
      if (await item.count()) { await item.click().catch(() => {}); await warte(1000); }
      // alle Reiter klicken
      const tabs = page.locator('.tabs button, [role="tab"], .tab, nav.tabs a');
      const n = Math.min(await tabs.count(), 20);
      let geklickt = 0;
      for (let i = 0; i < n; i++) {
        try { await tabs.nth(i).click({ timeout: 4000 }); await warte(500); geklickt++; } catch {}
      }
      ok(`${route}: geladen, ${geklickt}/${n} Reiter geklickt`);
      await page.screenshot({ path: `${OUT}${route.replace(/\//g, '_')}.png` }).catch(() => {});
    } catch (e) { fund(`${route}: Ausnahme ${e.message.slice(0, 140)}`); }
    const nH = httpF.slice(vH); if (nH.length) fund(`${route}: HTTP ${nH.slice(0, 5).join(' | ')}`);
    const nK = konsole.slice(vK).filter(k => !k.includes('favicon')); if (nK.length) fund(`${route}: Konsole ${nK.slice(0, 3).join(' | ')}`);
  }

  await browser.close();
  console.log(`\n──────── ERGEBNIS ────────\n✔ ${gut.length} ok · ✘ ${funde.length} Funde`);
  process.exit(funde.length ? 1 : 0);
})();
