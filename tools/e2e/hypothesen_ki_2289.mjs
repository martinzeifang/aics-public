// Firefox-E2E: KI-Hypothesenvorschläge aus Spuren (#2289) + fehlende Beweise (#2290).
//
// Prüft das ERGEBNIS in der Oberfläche über den Copy/Paste-Weg (kein KI-Aufruf,
// keine Daten verlassen die Installation):
//   1) Forensik → Hypothesen → „🤖 Hypothesen vorschlagen“ → Prompt kopieren
//      → Antwort einfügen → Vorschau mit Pfad, Spuren dafür/dagegen, fehlenden Beweisen
//      und dem Hinweis auf eine erfundene Spur-Nummer.
//   2) Vorschlag überarbeiten und übernehmen → Karte im Panel mit „🤖 KI-Vorschlag“.
//   3) Fehlenden Beweis „als Lücke in die Spuren“ → Spur der Art „luecke“ existiert.
// Testdaten: ein Gutachten E2E-HKI-<Zeit> mit drei Spuren, am Ende gelöscht.
// ENV: AICS_BASE · AICS_EMAIL/AICS_PASSWORD · AICS_HEADED=1
import { firefox } from 'playwright';
import { mkdirSync } from 'fs';

const BASE = process.env.AICS_BASE || 'https://localhost:5173';
const EMAIL = process.env.AICS_EMAIL || 'admin@example.com';
const PW = process.env.AICS_PASSWORD || 'admin-password';
const OUT = new URL('./out/hypothesen_ki/', import.meta.url).pathname;
const GG = `E2E-HKI-${Date.now().toString(36)}`;
const fehler = [];
let ok = 0;
const pruef = (bed, text) => { if (bed) { ok++; console.log('  ✓', text) } else { fehler.push(text); console.log('  ✘', text) } };

async function api(page, pfad, init = {}) {
  return page.evaluate(async ([pfad, init]) => {
    const r = await fetch('/api' + pfad, { ...init, headers: { 'Content-Type': 'application/json',
      Authorization: 'Bearer ' + sessionStorage.getItem('auth_token') } });
    let body = null; try { body = await r.json() } catch { /* leer */ }
    return { status: r.status, body };
  }, [pfad, init]);
}

(async () => {
  mkdirSync(OUT, { recursive: true });
  const b = await firefox.launch({ headless: !process.env.AICS_HEADED });
  const ctx = await b.newContext({ locale: 'de-DE', ignoreHTTPSErrors: true, viewport: { width: 1440, height: 1000 } });
  await ctx.grantPermissions?.(['clipboard-read', 'clipboard-write']).catch(() => {});
  const page = await ctx.newPage();
  page.on('pageerror', e => fehler.push('pageerror: ' + e.message));
  try {
    await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.fill('input[type="email"],input[name="email"]', EMAIL);
    await page.fill('input[type="password"]', PW);
    await page.keyboard.press('Enter');
    await page.waitForSelector('nav', { timeout: 90000 });

    const G = `/gutachten/gerichts/${encodeURIComponent(GG)}`;
    pruef((await api(page, '/gutachten/gerichts', { method: 'POST',
      body: JSON.stringify({ name: GG, gutachten_art: 'privat' }) })).status === 201, 'Gutachten angelegt');
    await api(page, `${G}/spuren`, { method: 'POST', body: JSON.stringify({ herkunft: 'manuell', spuren: [
      { art: 'ereignis', titel: 'Anmeldung m.muster', zeitpunkt: '2026-03-02T08:15:00Z' },
      { art: 'ereignis', titel: 'Massenlöschung ARTIKEL', zeitpunkt: '2026-03-02T08:47:00Z' },
      { art: 'ereignis', titel: 'Update v4.2 gestartet', zeitpunkt: '2026-03-02T08:49:00Z' }] }) });
    const ids = (await api(page, `${G}/spuren`)).body.spuren.map(s => s.id)
    const antwort = JSON.stringify({ hypothesen: [
      { hypothese: 'Bedienhandlung über das Konto m.muster', typ: 'hauptannahme',
        pfad: [{ schritt: 'Anmeldung', spuren: [ids[0]] }, { schritt: 'Löschung über die Maske', spuren: [ids[1]] }],
        spuren_dafuer: [ids[0], ids[1], 987654], spuren_dagegen: [ids[2]], begruendung: 'zeitliche Nähe',
        fehlende_beweise: [{ beweis: 'Quell-IP der Anmeldung', warum: 'Wer saß am Konto?', wo: 'Firewall-Log',
                             prioritaet: 'hoch', wirkung: 'beides' }] },
      { hypothese: 'Migrationsschritt des Updates', typ: 'unverfaenglich',
        pfad: [{ schritt: 'Update löscht Altdaten', spuren: [] }], spuren_dafuer: [ids[2]],
        fehlende_beweise: [{ beweis: 'Changelog v4.2', wo: 'Hersteller', prioritaet: 'mittel', wirkung: 'widerlegen' }] }] });

    await page.goto(`${BASE}/gutachten/gerichts`, { waitUntil: 'domcontentloaded' });
    await page.getByText(GG, { exact: true }).first().click();
    await page.locator('button, [role=tab]').filter({ hasText: /^\s*Forensik/ }).first().click();
    await page.locator('button, [role=tab]').filter({ hasText: /Hypothesen\s*$/ }).first().click();
    await page.click('[data-testid="hki-oeffnen"]');
    await page.getByText('3 Spur(en) gehen in den Vorschlag').waitFor({ timeout: 10000 });
    pruef(true, 'Dialog nennt die Grundlage (3 Spuren)');
    await page.getByRole('button', { name: /Prompt kopieren/ }).click();
    await page.locator('textarea').last().fill(antwort);
    await page.getByRole('button', { name: 'Vorschläge anzeigen' }).click();
    await page.getByText('Migrationsschritt des Updates').waitFor({ timeout: 10000 }).catch(() => {});
    const dlg = page.locator('section.ki');
    pruef(await dlg.locator('article.hyp').count() === 2, 'zwei Vorschläge in der Vorschau');
    pruef(await dlg.getByText('987654').count() > 0 && await dlg.getByText(/gibt es in diesem Gutachten nicht/).count() === 1,
      'erfundene Spur-Nummer wird gemeldet');
    pruef(await dlg.getByText('Annahme — keine Spur').count() === 1, 'Schritt ohne Spur ist als Annahme markiert');
    pruef(await dlg.getByText('Quell-IP der Anmeldung').count() === 1, 'fehlende Beweise werden angezeigt');
    pruef(await dlg.locator('.fb input[type=checkbox]').count() === 0
          && await dlg.getByRole('button', { name: 'als Lücke in die Spuren' }).count() === 0,
      'keine Bedienknöpfe an Beweisen im Entwurf (#1805)');
    await dlg.screenshot({ path: OUT + '1_vorschau.png' });

    await dlg.locator('input.hyp-text').first().fill('Bedienhandlung über das Konto m.muster (geprüft)');
    await dlg.getByRole('button', { name: 'Als Hypothese übernehmen' }).first().click();
    await dlg.getByText('✓ übernommen').waitFor({ timeout: 10000 });
    pruef(true, 'Vorschlag übernommen');
    await page.getByRole('button', { name: 'schließen' }).click();
    const karte = page.locator('article.hyp').filter({ has: page.locator('input.hyp-text') }).first();
    pruef(await karte.locator('input.hyp-text').inputValue() === 'Bedienhandlung über das Konto m.muster (geprüft)',
      'überarbeiteter Text steht an der Hypothese');
    pruef(await karte.getByText('🤖 KI-Vorschlag').count() === 1, 'Herkunft „KI-Vorschlag“ sichtbar');
    pruef(await karte.getByText('Hauptannahme').count() === 1, 'Typ sichtbar');

    await karte.getByRole('button', { name: 'als Lücke in die Spuren' }).click();
    await karte.getByText(/als Lücke in den Spuren \(S\d+\)/).waitFor({ timeout: 10000 });
    const sp = (await api(page, `${G}/spuren`)).body.spuren;
    pruef(sp.some(s => s.art === 'luecke' && s.titel === 'Quell-IP der Anmeldung'), 'Lücke als Spur angelegt');
    await karte.locator('.fb input[type=checkbox]').first().check();
    await page.waitForTimeout(600);
    const h = (await api(page, `${G}/hypothesen`)).body.hypothesen[0];
    pruef(h.fehlende_beweise[0].erledigt === true && h.pfad.length === 2, 'Beweis abgehakt, Pfad bleibt');
    await karte.screenshot({ path: OUT + '2_hypothese.png' });
  } catch (e) {
    fehler.push('Abbruch: ' + e.message);
    await page.screenshot({ path: OUT + 'fehler.png', fullPage: true }).catch(() => {});
  } finally {
    await api(page, `/gutachten/gerichts/${encodeURIComponent(GG)}`, { method: 'DELETE' }).catch(() => {});
    await b.close();
  }
  console.log(`\n${ok} OK, ${fehler.length} Fehler`);
  fehler.forEach(f => console.log('  -', f));
  process.exit(fehler.length ? 1 : 0);
})();
