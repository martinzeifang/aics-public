// Firefox-E2E: API-Token anlegen, benutzen, Verlauf ansehen, sperren (#2328).
// Legt zwei Testfirmen und ein Konto an (E2E-TK-<Zeit>) und räumt sie wieder weg.
// Das Token wird am Ende gesperrt; der Verlauf bleibt als Protokoll bestehen.
// ENV: AICS_BASE · AICS_EMAIL/AICS_PASSWORD · AICS_HEADED=1 · AICS_MCP_PYTHON (optional)
import { firefox } from 'playwright';
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';

const BASE = process.env.AICS_BASE || 'http://localhost:5099';
const EMAIL = process.env.AICS_EMAIL || 'admin@example.com';
const PW = process.env.AICS_PASSWORD || 'admin-password';
const OUT = new URL('./out/api_tokens/', import.meta.url).pathname;
const S = `E2E-TK-${Date.now().toString(36)}`;
const [A, B] = [`${S} Alpha`, `${S} Beta`];
const fehler = []; let ok = 0;
const pruef = (b, t) => { if (b) { ok++; console.log('  ✓', t) } else { fehler.push(t); console.log('  ✘', t) } };
const api = (page, pfad, methode = 'GET', d) => page.evaluate(async ([pfad, methode, d]) => {
  const r = await fetch('/api' + pfad, { method: methode, body: d ? JSON.stringify(d) : undefined,
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + sessionStorage.getItem('auth_token') } });
  let body = null; try { body = await r.json() } catch { /* leer */ }
  return { status: r.status, body };
}, [pfad, methode, d]);

mkdirSync(OUT, { recursive: true });
const b = await firefox.launch({ headless: !process.env.AICS_HEADED });
const ctx = await b.newContext({ locale: 'de-DE', ignoreHTTPSErrors: true, viewport: { width: 1440, height: 1000 } });
const page = await ctx.newPage();
page.setDefaultTimeout(12000);
page.on('pageerror', e => fehler.push('pageerror: ' + e.message));
page.on('console', m => { if (/Content.Security.Policy|Not found '/.test(m.text())) fehler.push('Konsole: ' + m.text()) });
page.on('dialog', d => d.accept());
let konto = null; let tokenId = null;
try {
  await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.fill('input[type="email"],input[name="email"]', EMAIL);
  await page.fill('input[type="password"]', PW);
  await page.keyboard.press('Enter');
  await page.waitForSelector('nav', { timeout: 60000 });
  for (const f of [A, B]) await api(page, '/firmen', 'POST', { name: f, unternehmen: f });
  const k = await api(page, '/admin/users', 'POST', { email: `${S.toLowerCase()}@test.example`,
    password: 'E2e-Langes-Kennwort-2328!', roles: ['viewer'] });
  konto = k.body?.id;
  pruef(!!konto, 'Testkonto angelegt');

  await page.goto(`${BASE}/admin`, { waitUntil: 'domcontentloaded' });
  await page.locator('a.admin-card', { hasText: 'API-Tokens' }).click();
  await page.getByRole('button', { name: 'Token anlegen' }).click();
  const dlg = page.getByRole('dialog');
  const los = dlg.getByRole('button', { name: 'Anlegen', exact: true });
  await dlg.locator('[name=token-name]').fill(S);
  await dlg.locator('[name=token-konto]').selectOption(konto);
  await dlg.locator('label', { hasText: A }).locator('input').check();
  for (const m of ['CRA', 'Firmen']) await dlg.locator('fieldset', { hasText: 'Gutachten sind' }).locator('label', { hasText: new RegExp(`^\\s*${m}\\s*$`) }).locator('input').check();
  pruef(await dlg.locator('label', { hasText: `CRA · ${A}` }).count() === 1
    && await dlg.locator('label', { hasText: `CRA · ${B}` }).count() === 0, 'nur Projekte der gewählten Firma zur Auswahl');
  pruef(await dlg.locator('label', { hasText: /^\s*Gutachten\s*$/ }).locator('input').isDisabled(), 'Gutachten ohne „Alle Firmen“ gesperrt');
  await dlg.locator('[name=token-ziel][value=cloud]').check();
  await dlg.locator('[name=token-nachweis]').fill('falsch-falsch');
  pruef(await los.isDisabled(), 'ohne Cloud-Bestätigung kein Anlegen');
  await dlg.locator('[name=token-cloud]').check();
  await page.screenshot({ path: OUT + 'anlegen.png' });
  await los.click();
  await dlg.locator('.fh').waitFor();
  pruef(await dlg.locator('.fh').isVisible(), 'falsches Kennwort wird im Dialog gemeldet');
  await dlg.locator('[name=token-nachweis]').fill(PW);
  await los.click();
  const klar = (await page.locator('code.klartext').innerText()).trim();
  pruef(/^aics_[\w-]{40,}$/.test(klar), 'Klartext wird einmal angezeigt');
  await page.keyboard.press('Escape');
  tokenId = (await api(page, '/admin/api-tokens')).body.items.find(t => t.name === S)?.id;

  // Benutzen wie ein fremdes Programm: ohne Sitzung des Browsers.
  const ruf = async (pfad, h, method = 'GET') => ctx.request.fetch(BASE + pfad, { method, headers: { Authorization: `Bearer ${h}` } });
  const jwt = (await (await ruf('/api/auth/token', klar, 'POST')).json()).access_token;
  const firmen = await (await ruf('/api/firmen', jwt)).json();
  pruef(firmen.length === 1 && firmen[0].name === A, 'Token sieht nur die freigegebene Firma');
  pruef((await ruf(`/api/firmen/${encodeURIComponent(B)}`, jwt)).status() === 403, 'fremde Firma 403');
  pruef((await ruf('/api/admin/users', jwt)).status() === 403, 'Administration 403');
  pruef((await ruf(`/api/firmen/${encodeURIComponent(A)}`, jwt, 'DELETE')).status() === 403, 'Löschen 403');
  if (process.env.AICS_MCP_PYTHON) {
    const aus = execFileSync(process.env.AICS_MCP_PYTHON, [new URL('../mcp/aics_mcp.py', import.meta.url).pathname, '--pruefen'],
      { env: { ...process.env, AICS_URL: BASE, AICS_API_TOKEN: klar }, encoding: 'utf8' });
    pruef(/1 Firma\(en\) sichtbar/.test(aus), 'MCP-Server verbindet sich');
  }

  const zeile = page.locator('tr', { hasText: S });
  await zeile.getByRole('button', { name: 'Verlauf' }).click();
  await page.locator('tr.abgelehnt').first().waitFor();
  pruef(await page.locator('tr.abgelehnt', { hasText: 'firma-nicht-freigegeben' }).count() >= 1, 'Verlauf nennt die Ablehnung mit Grund');
  await page.screenshot({ path: OUT + 'verlauf.png' });
  await page.keyboard.press('Escape');
  await zeile.getByRole('button', { name: 'Sperren' }).click();
  await zeile.getByText('Gesperrt').waitFor();
  pruef((await ruf('/api/firmen', jwt)).status() === 401, 'Sperren wirkt sofort auf laufende Sitzung');
  pruef((await ruf('/api/auth/token', klar, 'POST')).status() === 401, 'gesperrtes Token wird nicht mehr getauscht');
  pruef(!(await page.content()).includes(klar), 'Klartext steht nicht mehr in der Seite');
} catch (e) {
  fehler.push('Abbruch: ' + e.message.split('\n')[0]);
  await page.screenshot({ path: OUT + 'abbruch.png' }).catch(() => {});
} finally {
  if (tokenId) await api(page, `/admin/api-tokens/${tokenId}`, 'DELETE').catch(() => {});
  for (const f of [A, B]) {
    for (const m of ['cra', 'nis2', 'aiact', 'dsgvo', 'wiba', 'risikobewertung']) await api(page, `/${m}/projekte/${encodeURIComponent(f)}`, 'DELETE').catch(() => {});
    await api(page, `/firmen/${encodeURIComponent(f)}/permanent`, 'DELETE').catch(() => {});
  }
  if (konto) await api(page, `/admin/users/${konto}`, 'DELETE').catch(() => {});
  await b.close();
}
console.log(`\n${ok} in Ordnung, ${fehler.length} Fehler`);
fehler.forEach(f => console.log('  ✘', f));
process.exit(fehler.length ? 1 : 0);
