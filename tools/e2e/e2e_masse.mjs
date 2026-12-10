import { firefox } from 'playwright'
const SP = process.env.SP
const BASE = 'https://localhost:5174'
const shot = async (p, n) => { await p.screenshot({ path: `${SP}/mass_${n}.png`, fullPage: true }).catch(() => {}); console.log('shot', n) }
const sleep = ms => new Promise(r => setTimeout(r, ms))

const b = await firefox.launch({ headless: true })
const page = await (await b.newContext({ ignoreHTTPSErrors: true, viewport: { width: 1440, height: 1050 } })).newPage()
page.on('console', m => { if (m.type() === 'error') console.log('PAGEERR:', m.text().slice(0, 160)) })
try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded' }); await sleep(1500)
  await page.fill('input[type=email]', 'admin@example.com').catch(() => {})
  await page.fill('input[type=password]', 'admin-password').catch(() => {})
  await page.locator('button[type=submit], button:has-text("Anmelden")').first().click().catch(() => {})
  await sleep(2500)
  await page.getByText('DE', { exact: true }).first().click().catch(() => {}); await sleep(700)
  await page.goto(BASE + '/risikobewertung', { waitUntil: 'domcontentloaded' }); await sleep(2000)
  await page.locator('text=E2E-Masse-Test').first().click().catch(() => {}); await sleep(1200)

  // Projekt-Werkzeugleiste → Automatische Massenbewertung
  await page.locator('button:has-text("Automatische Massenbewertung")').first().click({ timeout: 10000 })
  await sleep(1200); await shot(page, '1_auswahl')
  // Alle Risiken auswählen (Checkboxen im Dialog)
  const cbs = page.locator('.modal-content input[type=checkbox], [class*=modal] input[type=checkbox]')
  const n = await cbs.count()
  for (let i = 0; i < n; i++) { await cbs.nth(i).check().catch(() => {}) }
  await page.locator('button:has-text("Weiter")').first().click().catch(() => {}); await sleep(1000)
  await shot(page, '2_bestaetigung')
  // Bestätigungsschritt: ack + Weiter/Bestätigen/Starten
  await page.getByText('Ich habe geprüft', { exact: false }).first().click().catch(() => {})
  await sleep(300)
  for (const txt of ['Bewerten', 'Starten', 'Weiter', 'Bestätigen', 'Los']) {
    const btn = page.locator(`button:has-text("${txt}")`)
    if (await btn.count()) { await btn.first().click().catch(() => {}); break }
  }
  // auf den Sammelknopf / Vorschlag warten
  await page.waitForSelector('text=/als gelöst bestätigen|gelöst\\?/i', { timeout: 30000 }).catch(() => {})
  await sleep(2000); await shot(page, '3_ergebnis')

  const body = await page.textContent('body').catch(() => '')
  console.log('HAS_SAMMELKNOPF:', /als gelöst bestätigen/i.test(body || ''))
  console.log('HAS_GELOEST_BADGE:', /gelöst\?/i.test(body || ''))
  // Sammelknopf klicken
  const sammel = page.locator('button:has-text("als gelöst bestätigen")')
  if (await sammel.count()) { await sammel.first().click().catch(() => {}); await sleep(2000); await shot(page, '4_nachbestaetigen') }
} catch (e) { console.log('ERR', String(e).slice(0, 250)); await shot(page, 'error') }
finally { await b.close(); console.log('DONE') }
