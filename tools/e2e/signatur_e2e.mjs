// Firefox-E2E Signatur-Modul (#2187) — umfassend, robuste Selektoren.
// ENV: AICS_BASE (Vorgabe Dev) · liest Dev-Admin aus ~/Downloads/aics-dev-zugangsdaten.md · AICS_HEADED=1
import { firefox } from 'playwright';
import { mkdirSync, readFileSync } from 'fs';
const BASE = process.env.AICS_BASE || 'https://aics-dev.290985.intern:8444';
const SHOTS = new URL('./out/signatur/', import.meta.url).pathname;
const PDF = '/tmp/e2e_sig_test.pdf';
const fehler = [], funde = [];
const warte = ms => new Promise(r => setTimeout(r, ms));
function zugang(){ if(process.env.AICS_EMAIL&&process.env.AICS_PASSWORD)return{email:process.env.AICS_EMAIL,pw:process.env.AICS_PASSWORD};
  const d=`${process.env.HOME}/Downloads/aics-dev-zugangsdaten.md`;
  for(const z of readFileSync(d,'utf-8').split('\n')){const t=z.match(/^\|\s*`(dev\.admin@[^`]+)`\s*\|\s*`([^`]+)`\s*\|/);if(t)return{email:t[1],pw:t[2]};}
  throw new Error('kein Zugang'); }
async function schuss(p,n){ try{await p.screenshot({path:`${SHOTS}${n}.png`,fullPage:true});console.log('  📷 '+n);}catch{} }
const chk=(ok,txt)=>{ funde.push((ok?'✔ OK':'✖ FEHLT')+': '+txt); };
async function neuerVorgang(page,titel,stufe){
  await page.getByRole('button',{name:/Neuer Signaturvorgang/i}).click(); await warte(500);
  await page.locator('.sv-form input[type="file"]').setInputFiles(PDF);
  await page.locator('.sv-form input[type="text"]').first().fill(titel);
  if(stufe) await page.locator('.sv-form select').first().selectOption(stufe);
  await page.getByRole('button',{name:/^Vorgang anlegen$/i}).click(); await warte(1500);
}
(async()=>{
  mkdirSync(SHOTS,{recursive:true});
  const {email,pw}=zugang();
  const b=await firefox.launch({headless:!process.env.AICS_HEADED});
  const page=await (await b.newContext({locale:'de-DE',ignoreHTTPSErrors:true})).newPage();
  page.on('console',m=>{if(m.type()==='error')fehler.push('console: '+m.text());});
  page.on('pageerror',e=>fehler.push('pageerror: '+e.message));
  let prompt=false; page.on('dialog',async d=>{prompt=true;await d.dismiss().catch(()=>{});});
  try{
    await page.goto(`${BASE}/`,{waitUntil:'domcontentloaded',timeout:60000});
    await page.fill('input[type="email"],input[name="email"]',email); await page.fill('input[type="password"]',pw); await page.keyboard.press('Enter');
    await page.waitForSelector('nav',{timeout:30000});
    // 1) Nav-Eintrag
    chk(await page.locator('nav').getByText(/Unterschrift/i).count()>0, 'Nav-Eintrag „Unterschrift"');
    await page.goto(`${BASE}/signatur`,{waitUntil:'domcontentloaded'}); await warte(1500);
    // 2) keine fremde Sidebar
    chk(await page.locator('.app-sidebar').count()===0, 'Keine Firmen-Sidebar auf /signatur');
    await schuss(page,'r1_view');
    // 3) QES-Vorgang → Stufe/Anbieter/externer Button
    await neuerVorgang(page,'E2E QES','QES');
    const qZeile=page.locator('table.sv-tabelle tbody tr').filter({hasText:'E2E QES'}).first();
    chk(/QES/.test(await qZeile.innerText().catch(()=>'')), 'QES-Vorgang trägt Stufe QES');
    const extBtn=qZeile.getByRole('button',{name:/Beim Anbieter signieren/i});
    chk(await extBtn.count()>0, 'Externer „Beim Anbieter signieren"-Button bei QES');
    if(await extBtn.count()){ await extBtn.click(); await warte(700);
      chk(await page.locator('.mr-overlay').filter({hasText:/Datenausgang/i}).count()>0,'Egress-Dialog erscheint');
      await schuss(page,'r2_egress'); await page.keyboard.press('Escape'); await warte(400); }
    // 4) SES signieren + Download
    await neuerVorgang(page,'E2E SES',null);
    const sZeile=page.locator('table.sv-tabelle tbody tr').filter({hasText:'E2E SES'}).first();
    await sZeile.getByRole('button',{name:/Lokal signieren/i}).click(); await warte(1800);
    chk(/Signiert/i.test(await sZeile.innerText().catch(()=>'')),'SES signiert');
    chk(await sZeile.getByRole('link',{name:/Dokument herunterladen/i}).count()>0,'Download-Link');
    await schuss(page,'r3_signiert');
    // 5) Verwerfen → ModalRahmen (kein window.prompt)
    const vZeile=page.locator('table.sv-tabelle tbody tr').filter({hasText:'E2E QES'}).first();
    await vZeile.getByRole('button',{name:/^Verwerfen$/i}).click(); await warte(600);
    const modal=await page.locator('.mr-overlay').filter({hasText:/Verwerfen/i}).count();
    chk(modal>0 && !prompt, 'Verwerfen über ModalRahmen (nicht window.prompt)');
    if(modal>0){ await page.locator('.mr-overlay textarea').fill('E2E Verwerfensgrund mit genug Zeichen'); await schuss(page,'r4_verwerfen');
      await page.locator('.mr-overlay').getByRole('button',{name:/^Verwerfen$/i}).click(); await warte(1200);
      chk(/Verworfen/i.test(await vZeile.innerText().catch(()=>'')),'Status nach Verwerfen'); }
    // 6) EN-Umschaltung
    await page.locator('header,.topbar,.app-header').getByText(/^EN$/).first().click().catch(()=>{});
    await warte(1000);
    chk(await page.getByText(/Document Signing|New signing process/i).count()>0,'EN-Übersetzung');
    await schuss(page,'r5_en');
  }catch(e){ fehler.push('EXCEPTION: '+e.message.split('\n')[0]); await schuss(page,'r_exception'); }
  console.log('\n=== FUNDE ==='); funde.forEach(f=>console.log('  '+f));
  console.log('\n=== KONSOLENFEHLER ('+fehler.length+') ==='); fehler.forEach(f=>console.log('  ✖ '+f));
  await b.close();
  process.exit(funde.some(f=>f.startsWith('✖'))||fehler.length?1:0);
})();
