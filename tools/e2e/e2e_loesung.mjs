import { firefox } from 'playwright'

const SP = process.env.SP
const BASE = 'https://localhost:5174'
const shot = async (page, name) => {
  await page.screenshot({ path: `${SP}/shot_${name}.png`, fullPage: true }).catch(() => {})
  console.log('shot', name)
}
const sleep = ms => new Promise(r => setTimeout(r, ms))

const b = await firefox.launch({ headless: true })
const ctx = await b.newContext({ ignoreHTTPSErrors: true, viewport: { width: 1440, height: 1000 } })
const page = await ctx.newPage()
page.on('console', m => { if (m.type() === 'error') console.log('PAGEERR:', m.text().slice(0, 200)) })

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded' })
  await sleep(1500)
  // Login
  await page.fill('input[type=email]', 'admin@example.com').catch(() => {})
  // evtl. ein "Weiter" vor dem Passwort
  const weiter = page.locator('button:has-text("Weiter")')
  if (await weiter.count()) { await weiter.first().click().catch(() => {}); await sleep(600) }
  await page.fill('input[type=password]', 'admin-password').catch(() => {})
  await page.locator('button[type=submit], button:has-text("Anmelden"), button:has-text("Login")').first().click().catch(() => {})
  await sleep(2500)
  // Auf Deutsch umschalten
  await page.getByText('DE', { exact: true }).first().click().catch(() => {})
  await sleep(800)
  await shot(page, '1_nachlogin')

  // RB öffnen
  await page.goto(BASE + '/risikobewertung', { waitUntil: 'domcontentloaded' })
  await sleep(2000)
  await shot(page, '2_rb')

  // Projekt in der Seitenleiste wählen
  await page.locator('text=E2E-Loesung-Test').first().click().catch(() => {})
  await sleep(1200)
  // Reiter „Risiken" / „Risks"
  await page.locator('button:has-text("Risiken"), button:has-text("Risks"), [role=tab]:has-text("Risiken"), [role=tab]:has-text("Risks")').first().click().catch(() => {})
  await sleep(1200)
  await shot(page, '3_risikenliste')
  // Risiko-Zeile öffnen
  await page.locator('text=SSRF Repo-Scan').first().click().catch(() => {})
  await sleep(1800)
  await shot(page, '4_risiko')

  // Automatische Bewertung (DE oder EN)
  const autoBtn = page.locator('button:has-text("Automatische Bewertung"), button:has-text("Automatic assessment")')
  await autoBtn.first().scrollIntoViewIfNeeded().catch(() => {})
  await autoBtn.first().click({ timeout: 10000 })
  await sleep(1200)
  await shot(page, '5_dialog')

  // Datenvorschau bestätigen: die RICHTIGE Checkbox ("Ich habe geprüft …")
  await page.getByText('Ich habe geprüft', { exact: false }).first().click().catch(() => {})
  await sleep(400)
  const best = page.locator('button:has-text("Bestätigen"), button:has-text("Confirm")')
  if (await best.count()) { await best.first().click().catch(() => {}); }
  await sleep(2500)
  await shot(page, '5b_nachbestaetigen')
  // auf Ergebnis + Vorschlag warten
  await page.waitForSelector('text=/als gelöst|mark as resolved/i', { timeout: 25000 }).catch(() => {})
  await sleep(1500)
  await shot(page, '6_vorschlag')

  // „Als gelöst bestätigen"
  const g = page.locator('button:has-text("Als gelöst bestätigen"), button:has-text("Confirm as resolved")')
  if (await g.count()) {
    await g.first().click().catch(() => {})
    await sleep(2000)
    await shot(page, '7_bestaetigt')
    console.log('CONFIRM-BUTTON: gefunden und geklickt')
  } else {
    console.log('CONFIRM-BUTTON: NICHT gefunden')
  }

  // Textnachweis
  const body = await page.textContent('body').catch(() => '')
  console.log('HAS_VORSCHLAG_TEXT:', /als gelöst zu markieren|gelöst bestätig/i.test(body || ''))
} catch (e) {
  console.log('ERR', String(e).slice(0, 300))
  await shot(page, 'error')
} finally {
  await b.close()
  console.log('DONE')
}
