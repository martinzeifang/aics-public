import { firefox } from 'playwright'
const SP = process.env.SP
const BASE = 'https://localhost:5173'
const shot = async (p,n)=>{ await p.screenshot({path:`${SP}/re_${n}.png`,fullPage:true}).catch(()=>{}); console.log('shot',n) }
const sleep = ms=>new Promise(r=>setTimeout(r,ms))
const b = await firefox.launch({ headless:true })
const page = await (await b.newContext({ ignoreHTTPSErrors:true, viewport:{width:1440,height:1050} })).newPage()
page.on('console', m=>{ if(m.type()==='error') console.log('PAGEERR:', m.text().slice(0,140)) })
try{
  await page.goto(BASE,{waitUntil:'domcontentloaded'}); await sleep(1500)
  await page.fill('input[type=email]','admin@example.com').catch(()=>{})
  await page.fill('input[type=password]','admin-password').catch(()=>{})
  await page.locator('button[type=submit],button:has-text("Anmelden")').first().click().catch(()=>{})
  await sleep(2500)
  await page.getByText('DE',{exact:true}).first().click().catch(()=>{}); await sleep(700)
  await page.goto(BASE+'/risikobewertung',{waitUntil:'domcontentloaded'}); await sleep(2000)
  await page.locator('text=E2E-Reassess-Test').first().click().catch(()=>{}); await sleep(1200)
  await page.locator('text=Risiken').first().click().catch(()=>{}); await sleep(800)
  await page.locator('text=SSRF Repo-Scan').first().click().catch(()=>{}); await sleep(1200)
  await shot(page,'1_editor')
  // Neubewertung öffnen
  await page.locator('button:has-text("Neubewertung mit Issue-Feedback")').first().click({timeout:8000})
  await sleep(800); await shot(page,'2_modus')
  // Modus "Automatisch (KI-API)"
  await page.locator('text=Automatisch (KI-API)').first().click().catch(()=>{}); await sleep(600)
  // Kontext eintragen
  await page.locator('.modal-overlay.nested textarea, textarea').last().fill('Issue #2181 geschlossen. SSRF im Repo-Scan-Pfad durch PR #2171 (Egress-Guard) behoben.').catch(()=>{})
  await sleep(300)
  // Neubewertung starten
  await page.locator('button:has-text("Neubewertung starten")').first().click({timeout:8000}).catch(e=>console.log('start-fehler',String(e).slice(0,80)))
  await sleep(1000); await shot(page,'3_egressgate')
  // Egress bestätigen
  await page.locator('button:has-text("Übermitteln & ausführen")').first().click({timeout:8000}).catch(e=>console.log('egress-fehler',String(e).slice(0,80)))
  // auf Ergebnis warten
  await page.waitForSelector('text=/als gelöst|Risiko-Veränderung|reduziert|Vorschlag/i',{timeout:30000}).catch(()=>{})
  await sleep(2500); await shot(page,'4_ergebnis_editor_offen')
  const body = await page.textContent('body').catch(()=>'')
  console.log('EDITOR_NOCH_OFFEN:', /bearbeiten|Neubewertung mit Issue-Feedback|Risiko-Veränderung/i.test(body||''))
  console.log('GELOEST_BLOCK:', /als gelöst bestätigen|KI-Vorschlag/i.test(body||''))
  // Als gelöst bestätigen
  const btn = page.locator('button:has-text("Als gelöst bestätigen")')
  if (await btn.count()){ await btn.first().click().catch(()=>{}); await sleep(2000); await shot(page,'5_bestaetigt') ; console.log('BESTAETIGT-geklickt') }
  else console.log('KEIN Bestätigen-Button gefunden')
}catch(e){ console.log('ERR',String(e).slice(0,250)); await shot(page,'error') }
finally{ await b.close(); console.log('DONE') }
