/**
 * Umfassender Klicktest: Administration → Einstellungen, inkl. vollem
 * Zertifikats-Flow (Self-Signed erzeugen→anwenden, Manager anwenden/download/
 * löschen, CSR erzeugen). Findet Konsolenfehler, HTTP≥400, tote Buttons und
 * ungewollte Logouts (401 → /login).
 *
 * ENV: AICS_BASE · AICS_HEADED=1
 * Exit 0 = keine Funde, sonst 1.
 */
import { mkdirSync, readFileSync } from 'node:fs';
import { firefox } from 'playwright';

const BASE = process.env.AICS_BASE || 'https://aics-dev.290985.intern:8444';
const OUT = new URL('./out/einstellungen_cert/', import.meta.url).pathname;
const funde = [];
const gut = [];
const warte = (ms) => new Promise((r) => setTimeout(r, ms));
const fund = (t) => { funde.push(t); console.log('  ✘ ' + t); };
const ok = (t) => { gut.push(t); console.log('  ✔ ' + t); };

function zugang() {
  const datei = `${process.env.HOME}/Downloads/aics-dev-zugangsdaten.md`;
  for (const z of readFileSync(datei, 'utf-8').split('\n')) {
    const m = z.match(/^\|\s*`(dev\.admin@[^`]+)`\s*\|\s*`([^`]+)`\s*\|/);
    if (m) return { email: m[1], pw: m[2] };
  }
  throw new Error('kein Admin-Zugang');
}
const schuss = async (page, n) => { try { await page.screenshot({ path: `${OUT}${n}.png` }); } catch {} };

(async () => {
  mkdirSync(OUT, { recursive: true });
  const { email, pw } = zugang();
  const browser = await firefox.launch({ headless: !process.env.AICS_HEADED });
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true, locale: 'de-DE',
                                         viewport: { width: 1366, height: 950 } });
  const page = await ctx.newPage();

  const konsole = [];
  const httpFehler = [];
  page.on('console', (m) => { if (m.type() === 'error') konsole.push(m.text().slice(0, 300)); });
  page.on('pageerror', (e) => konsole.push('pageerror: ' + e.message.slice(0, 300)));
  page.on('response', (r) => {
    const u = r.url(); const s = r.status();
    if (s >= 400 && u.includes('/api/')) httpFehler.push(`${s} ${r.request().method()} ${u.replace(BASE, '')}`);
  });
  const dialoge = [];
  page.on('dialog', async (d) => { dialoge.push(d.message()); await d.accept(); });

  const istLogin = () => page.url().includes('/login');

  async function abschnitt(name, fn) {
    const vorKon = konsole.length, vorHttp = httpFehler.length;
    try { await fn(); }
    catch (e) { fund(`${name}: Ausnahme ${e.message.slice(0, 160)}`); await schuss(page, `err-${name}`); }
    if (istLogin()) { fund(`${name}: wurde zum Login ausgeloggt (401?)`); }
    const neueHttp = httpFehler.slice(vorHttp);
    if (neueHttp.length) fund(`${name}: HTTP-Fehler ${neueHttp.slice(0, 4).join(' | ')}`);
    const neueKon = konsole.slice(vorKon).filter(k => !k.includes('favicon'));
    if (neueKon.length) fund(`${name}: Konsole ${neueKon.slice(0, 3).join(' | ')}`);
  }

  try {
    // ── Login ──
    await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
    await page.fill('input[type="email"], input[name="email"]', email);
    await page.fill('input[type="password"]', pw);
    await page.click('button[type="submit"]');
    await page.waitForLoadState('networkidle').catch(() => {});
    await warte(800);

    // ── Einstellungen laden ──
    await abschnitt('settings-laden', async () => {
      await page.goto(`${BASE}/admin/settings`, { waitUntil: 'domcontentloaded' });
      await page.waitForLoadState('networkidle').catch(() => {});
      await warte(800);
      const n = await page.locator('.settings-tile').count();
      if (n > 0) ok(`Einstellungen: ${n} Kacheln`); else fund('Einstellungen: keine Kacheln');
      await schuss(page, '00-settings');
    });

    // ── Jede Kachel öffnen, Fehler einsammeln, schließen ──
    const titel = await page.locator('.settings-tile').evaluateAll(
      els => els.map(e => (e.querySelector('.st-title,.tile-title,h3,strong')?.textContent || e.textContent || '').trim().split('\n')[0].slice(0, 40)));
    for (let i = 0; i < titel.length; i++) {
      await abschnitt(`kachel:${titel[i] || i}`, async () => {
        await page.goto(`${BASE}/admin/settings`, { waitUntil: 'domcontentloaded' });
        await warte(500);
        const tile = page.locator('.settings-tile').nth(i);
        await tile.click();
        await warte(1200);          // Panel/Dialog + dessen Lade-Requests
        // offen? (Overlay/Modal sichtbar)
        const offen = await page.locator('.hub-overlay, .modal-overlay, .modal-content, [class*="overlay"]').first().isVisible().catch(() => false);
        if (offen) ok(`Kachel „${titel[i]}" öffnet`); else fund(`Kachel „${titel[i]}" öffnet NICHTS`);
        await schuss(page, `kachel-${i}`);
        // schließen: Escape
        await page.keyboard.press('Escape').catch(() => {});
        await warte(300);
      });
    }

    // ── Cert-Flow: Self-Signed erzeugen → anwenden ──
    const ts = Date.now();
    await abschnitt('cert-selfsigned', async () => {
      await page.goto(`${BASE}/admin/settings`, { waitUntil: 'domcontentloaded' });
      await warte(600);
      await page.locator('.settings-tile', { hasText: 'Zertifikate' }).first().click();
      await warte(800);
      await page.locator('.hub-body .btn-row button', { hasText: 'Self-Signed' }).first().click();
      await warte(600);
      await page.locator('input').first().fill(`e2e-cert-${ts}.dev`);
      await page.locator('button', { hasText: 'Erzeugen' }).first().click();
      await warte(2500);          // Krypto
      const erzeugt = await page.locator('text=/Zertifikat erzeugt/').isVisible().catch(() => false);
      if (erzeugt) ok('Self-Signed: erzeugt'); else { fund('Self-Signed: kein "erzeugt"'); return; }
      await page.locator('button', { hasText: 'Weiter' }).first().click();
      await warte(400);
      await page.locator('button', { hasText: 'Auf Server anwenden' }).first().click();
      await warte(2500);
      const angewendet = await page.locator('text=/Angewendet/').isVisible().catch(() => false);
      const fehler = await page.locator('.err').first().textContent().catch(() => '');
      if (angewendet) ok('Self-Signed: angewendet'); else fund(`Self-Signed: nicht angewendet (err: ${(fehler || '').slice(0, 120)})`);
      await schuss(page, 'cert-selfsigned');
      await page.keyboard.press('Escape').catch(() => {});
    });

    // ── Cert-Manager: Liste, Anwenden, Download, Löschen ──
    await abschnitt('cert-manager', async () => {
      await page.goto(`${BASE}/admin/settings`, { waitUntil: 'domcontentloaded' });
      await warte(600);
      await page.locator('.settings-tile', { hasText: 'Zertifikate' }).first().click();
      await warte(800);
      await page.locator('button', { hasText: 'Zertifikate verwalten' }).first().click();
      await warte(1500);
      const zeilen = await page.locator('.tbl tbody tr').count();
      if (zeilen > 0) ok(`Manager: ${zeilen} Zertifikate gelistet`); else fund('Manager: Liste leer/fehlt');
      // nicht-aktives "Anwenden" (Button enabled)
      const applyBtns = page.locator('.tbl tbody tr td.actions button:not([disabled])', { hasText: 'Anwenden' });
      const na = await applyBtns.count();
      if (na > 0) {
        await applyBtns.first().click();
        await warte(2000);
        const okbox = await page.locator('.ok-box').isVisible().catch(() => false);
        const err = await page.locator('.err').first().textContent().catch(() => '');
        if (okbox) ok('Manager: Anwenden ok'); else fund(`Manager: Anwenden ohne Erfolg (${(err || '').slice(0, 120)})`);
      } else ok('Manager: kein nicht-aktives Zertifikat zum Anwenden (ok)');
      await schuss(page, 'cert-manager');
      // Löschen eines nicht-aktiven (danach reload)
      const delBtns = page.locator('.tbl tbody tr td.actions button.danger:not([disabled])');
      if (await delBtns.count() > 0) {
        const vor = await page.locator('.tbl tbody tr').count();
        await delBtns.first().click();      // window.confirm → page.on('dialog') accept
        await warte(1500);
        const nach = await page.locator('.tbl tbody tr').count();
        if (nach < vor) ok(`Manager: Löschen (${vor}→${nach})`); else fund('Manager: Löschen ohne Wirkung');
      }
      await page.keyboard.press('Escape').catch(() => {});
    });

    // ── CSR-Wizard: erzeugen ──
    await abschnitt('cert-csr', async () => {
      await page.goto(`${BASE}/admin/settings`, { waitUntil: 'domcontentloaded' });
      await warte(600);
      await page.locator('.settings-tile', { hasText: 'Zertifikate' }).first().click();
      await warte(800);
      await page.locator('.hub-body .btn-row button', { hasText: 'CSR' }).first().click();
      await warte(600);
      await page.locator('input').first().fill(`e2e-csr-${ts}.dev`);
      const genBtn = page.locator('button', { hasText: /Erzeugen|CSR erzeugen|Generieren/ }).first();
      if (await genBtn.count()) {
        await genBtn.click();
        await warte(2500);
        const err = await page.locator('.err').first().textContent().catch(() => '');
        const csrSichtbar = await page.locator('text=/BEGIN CERTIFICATE REQUEST|CSR|\\.csr/').first().isVisible().catch(() => false);
        if (err && err.trim()) fund(`CSR: Fehler ${err.slice(0, 120)}`); else ok('CSR: erzeugt (kein Fehler)');
      } else fund('CSR: kein Erzeugen-Button');
      await schuss(page, 'cert-csr');
      await page.keyboard.press('Escape').catch(() => {});
    });

  } finally {
    await browser.close();
  }

  console.log('\n──────── ERGEBNIS ────────');
  console.log(`✔ ${gut.length} ok · ✘ ${funde.length} Funde`);
  if (dialoge.length) console.log(`(bestätigte Dialoge: ${dialoge.length})`);
  console.log(`Screenshots: ${OUT}`);
  process.exit(funde.length ? 1 : 0);
})();
