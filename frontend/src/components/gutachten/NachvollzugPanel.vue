<!--
  #2314 — Nachvollziehbarkeit einer Beweisfrage prüfen (ersetzt den
  Drittgutachter-Simulator G6-2).

  Ein Durchgang über den gespeicherten Stand: Frage → Befunde → Soll → Ist →
  Kausalität → Würdigung → Antwort. Der Server teilt ihn in Schritte; jeder
  Schritt hat einen `stand` (Fingerabdruck der geprüften Texte). Wird ein Befund
  danach geändert, gilt nur dieser Schritt als überholt und lässt sich einzeln
  nachprüfen. Geschrieben wird nur über KorrekturBox — ein Feld je Klick.

  Ergebnisse überleben den Reiterwechsel (ABLAGE), nicht das Neuladen der Seite.
-->
<template>
  <section class="nv">
    <h4>🔁 Nachvollziehbarkeit prüfen</h4>
    <p class="muted">Kann ein anderer Sachverständiger Ihre Feststellungen wiederholen, und trägt jeder Schritt bis zur Antwort?
      Geprüft wird der gespeicherte Stand (DIN EN 16775). Geändert wird nur, was Sie übernehmen: einfache Korrekturen mit einem Klick, fehlt eine Angabe, über „Korrektur formulieren“.</p>
    <p v-if="!fragen.length" class="muted">Noch keine Beweisfrage angelegt.</p>
    <template v-else>
      <div class="zeile">
        <label>Beweisfrage
          <select v-model.number="frageId" :disabled="!!modus">
            <option v-for="f in fragen" :key="f.id" :value="f.id">{{ f.nr }}. {{ kurz(f.frage_text) }}</option>
          </select></label>
        <label class="chk"><input type="checkbox" v-model="mitBeurteilung" :disabled="!!modus" />
          Beurteilungen bis zur Kausalität und die Antwort einbeziehen</label>
      </div>
      <FehlerHinweis :text="error" @close="error = ''" />
      <details v-if="antwortVorschau"><summary>Antwort der KI ansehen</summary><pre>{{ antwortVorschau }}</pre></details>

      <template v-if="plan">
        <p v-if="!plan.schritte.length" class="warn">Der Frage ist nichts zugeordnet, das sich prüfen lässt.</p>
        <template v-else>
          <ol class="schritte">
            <li v-for="s in plan.schritte" :key="s.key" :class="'s-' + zustand(s)">
              {{ SYMBOL[zustand(s)] }} {{ s.titel }}
              <small v-if="zustand(s) === 'veraltet'">seit der Prüfung geändert</small>
            </li>
          </ol>

          <div v-if="!modus && offen.length" class="start">
            <p v-if="provider === 'cloud'" class="warn">Der KI-Anbieter ist ein <strong>Cloud-Dienst</strong> — der Text verlässt die Organisation.</p>
            <p v-else-if="provider === 'on_prem'" class="muted">Der KI-Anbieter läuft lokal.</p>
            <label class="chk"><input type="checkbox" v-model="bestaetigt" /> Übermittlung an den KI-Provider bestätigen.</label>
            <PromptZusatzFeld v-model="zusatz" modul="gutachten" :projekt="projekt" bereich="nachvollzug" />
            <div class="zeile">
              <button class="btn-primary" :disabled="!bestaetigt" @click="starte('direkt')">⚡ {{ startText }}</button>
              <button class="btn-secondary" @click="starte('copy')">📋 Copy/Paste ({{ offen.length }} {{ offen.length === 1 ? 'Prompt' : 'Prompts' }})</button>
            </div>
          </div>
          <div v-else-if="!modus" class="zeile">
            <span class="ok">✓ Alle Schritte sind geprüft.</span>
            <button class="btn-secondary" @click="verwerfen">Neu prüfen</button>
          </div>

          <div v-if="modus && laufend" class="lauf">
            <div class="zeile"><strong>Schritt {{ position }} von {{ geplant.length }}: {{ laufend.titel }}</strong>
              <button class="btn-secondary rechts" @click="beende">Prüfung beenden</button></div>
            <KiStreamView v-if="modus === 'direkt'" :key="laufend.key + laufend.stand" :url="`/api${base}/stream`"
                          :body="{ ...koerper, schritt: laufend, confirmed: true, prompt_zusatz: zusatz }"
                          @done="onDone" @error="onStreamFehler" />
            <template v-else>
              <PromptAustausch v-model="antwort" :prompt="prompt" :nummeriert="false" platzhalter="{ … }" />
              <button class="btn-primary" :disabled="!antwort.trim() || busy" @click="auswerten">{{ position < geplant.length ? 'Auswerten und weiter' : 'Auswerten' }}</button>
            </template>
          </div>
        </template>

        <!-- Der Pfad -->
        <h5>1. Befunde: Kann ein Dritter sie nachstellen?</h5>
        <p v-if="!plan.befunde.length" class="warn">Dieser Beweisfrage ist kein Befund zugeordnet.</p>
        <article v-for="b in plan.befunde" :key="b.id" class="karte" :class="'u-' + (kiBefund(b.id)?.urteil || 'offen')">
          <header><strong>{{ b.nr }} {{ b.titel }}</strong>
            <span v-if="kiBefund(b.id)" class="urteil">{{ NACHSTELLBAR[kiBefund(b.id).urteil] }}</span>
            <button class="btn-link rechts" @click="emit('oeffnen', 'befund', b.id)">✏ bearbeiten</button></header>
          <div class="angaben">
            <span v-for="a in b.angaben" :key="a.feld" :class="a.ok ? 'ok' : a.pflicht ? 'fehlt' : 'muted'">
              {{ a.ok ? '✓' : a.pflicht ? '✗' : '○' }} {{ a.label }}<template v-if="a.wert">: {{ a.wert }}</template><template v-else-if="!a.pflicht"> nicht angegeben</template></span>
          </div>
          <template v-if="kiBefund(b.id)">
            <p v-if="kiBefund(b.id).grund" class="warn">{{ kiBefund(b.id).grund }}</p>
            <ul v-if="kiBefund(b.id).fehlt.length"><li v-for="(f, i) in kiBefund(b.id).fehlt" :key="i">
              <strong>Fehlt:</strong> {{ f.was }}<template v-if="f.warum"> — {{ f.warum }}</template>
              <div v-if="f.vorschlag" class="vorschlag">→ {{ f.vorschlag }}</div>
              <KorrekturBox v-if="f.korrektur" :projekt="projekt" :korrektur="f.korrektur" :problem="[f.was, f.warum].filter(Boolean).join(' — ')"
                            :vorschlag="f.vorschlag" :anbieter="provider" @uebernommen="onUebernommen" /></li></ul>
            <p v-for="(a, i) in kiBefund(b.id).abweichung" :key="'a' + i" class="muted">Mögliche Abweichung: {{ a }}</p>
            <details v-if="kiBefund(b.id).dokumentiert.length"><summary>Dokumentierte Schritte ({{ kiBefund(b.id).dokumentiert.length }})</summary>
              <ol><li v-for="(d, i) in kiBefund(b.id).dokumentiert" :key="i">{{ d }}</li></ol></details>
          </template>
        </article>

        <template v-if="mitBeurteilung">
          <h5>2. Beurteilungen: Trägt der Weg bis zur Kausalität?</h5>
          <article v-for="u in kiBeurteilungen" :key="u.id" class="karte">
            <header><strong>{{ u.nr }} {{ u.titel }}</strong>
              <button class="btn-link rechts" @click="emit('oeffnen', 'beurteilung', u.id)">✏ bearbeiten</button></header>
            <div v-for="s in u.stufen" :key="s.stufe" class="stufe" :class="'u-' + s.urteil">
              <strong>{{ s.label }}</strong> <span class="urteil">{{ TRAEGT[s.urteil] }}</span>
              <small v-if="s.befunde.length" class="muted">Befunde: {{ s.befunde.join(', ') }}</small>
              <div v-if="s.grund" class="warn">{{ s.grund }}</div>
              <div v-if="s.begruendung">{{ s.begruendung }}</div>
              <div v-if="s.vorschlag" class="vorschlag">→ {{ s.vorschlag }}</div>
              <KorrekturBox v-if="s.korrektur" :projekt="projekt" :korrektur="s.korrektur" :problem="[s.grund, s.begruendung].filter(Boolean).join(' ')"
                            :vorschlag="s.vorschlag" :anbieter="provider" @uebernommen="onUebernommen" />
            </div>
            <div v-if="u.andere_ursachen.length"><strong>Nicht ausgeschlossene andere Ursachen</strong>
              <ul><li v-for="(a, i) in u.andere_ursachen" :key="i">{{ a.ursache }}
                <div v-if="a.ausschliessen" class="vorschlag">→ Ausschließen durch: {{ a.ausschliessen }}</div></li></ul></div>
          </article>

          <h5>3. Antwort auf die Beweisfrage</h5>
          <article v-if="kiAntwort" class="karte" :class="'u-' + kiAntwort.urteil">
            <header><span class="urteil">{{ TRAEGT[kiAntwort.urteil] }}</span>
              <button class="btn-link rechts" @click="emit('oeffnen', 'frage', frageId!)">✏ bearbeiten</button></header>
            <p v-if="kiAntwort.grund" class="warn">{{ kiAntwort.grund }}</p>
            <p v-if="kiAntwort.begruendung">{{ kiAntwort.begruendung }}</p>
            <p v-for="(x, i) in kiAntwort.unbeantwortet" :key="'u' + i"><strong>Unbeantwortet:</strong> {{ x }}</p>
            <p v-for="(x, i) in kiAntwort.widersprueche" :key="'w' + i"><strong>Widerspruch:</strong> {{ x }}</p>
            <p v-if="kiAntwort.vorschlag" class="vorschlag">→ {{ kiAntwort.vorschlag }}</p>
            <KorrekturBox v-if="kiAntwort.korrektur" :projekt="projekt" :korrektur="kiAntwort.korrektur" :problem="[kiAntwort.grund, kiAntwort.begruendung, ...kiAntwort.unbeantwortet, ...kiAntwort.widersprueche].filter(Boolean).join(' ')"
                            :vorschlag="kiAntwort.vorschlag" :anbieter="provider" @uebernommen="onUebernommen" />
            <p v-if="kiAntwort.bezug.length" class="muted">Bezug: {{ kiAntwort.bezug.join(', ') }}</p>
          </article>
          <template v-if="plan.vorpruefung.length">
            <h5>Formale Lücken im Pfad (ohne KI)</h5>
            <LogikHinweise :hinweise="plan.vorpruefung" :projekt="projekt" :anbieter="provider"
                           @uebernommen="onUebernommen" @oeffnen="(a, id) => emit('oeffnen', a, id)" />
          </template>
          <p v-else class="ok">✓ Keine formalen Lücken in Beurteilungen und Antwort.</p>
        </template>

        <p v-for="(h, i) in laufHinweise" :key="i" class="warn">⚠ {{ h }}</p>
        <p v-if="ergebnisse.length" class="muted">{{ KI_VORBEHALT }}</p>
      </template>
    </template>
  </section>
</template>

<script lang="ts">
import { reactive } from 'vue'
/** Ergebnisse je Projekt, Frage und Schritt — überleben den Wechsel ins Formular und zurück. */
const ABLAGE = reactive<Record<string, Record<string, any>>>({})
</script>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import apiClient from '../../api/client'
import { KI_VORBEHALT } from '../../utils/aktionen'
import FehlerHinweis from '../shared/FehlerHinweis.vue'
import KiStreamView from '../shared/KiStreamView.vue'
import PromptAustausch from '../shared/PromptAustausch.vue'
import PromptZusatzFeld from '../shared/PromptZusatzFeld.vue'
import KorrekturBox from './KorrekturBox.vue'
import LogikHinweise from './LogikHinweise.vue'

type Schritt = { key: string; art: string; ids: number[]; titel: string; stand: string }
const SYMBOL: Record<string, string> = { offen: '○', geprueft: '✓', veraltet: '↻' }
const NACHSTELLBAR: Record<string, string> = { ja: 'nachstellbar', teilweise: 'teilweise nachstellbar', nein: 'nicht nachstellbar', offen: 'ohne Urteil' }
const TRAEGT: Record<string, string> = { ja: 'trägt', teilweise: 'trägt teilweise', nein: 'trägt nicht', offen: 'ohne Urteil' }

const props = withDefaults(defineProps<{ projekt: string; fragen?: any[]; startFrage?: number | null }>(),
  { fragen: () => [], startFrage: null })
const emit = defineEmits<{ oeffnen: [art: 'befund' | 'beurteilung' | 'frage', id: number]; korrigiert: [ergebnis: any] }>()

const base = computed(() => `/gutachten/gerichts/${encodeURIComponent(props.projekt)}/nachvollzug`)
const frageId = ref<number | null>(props.startFrage ?? props.fragen[0]?.id ?? null)
const mitBeurteilung = ref(true)
const plan = ref<any>(null)
const error = ref('')
const antwortVorschau = ref('')
const provider = ref<'' | 'on_prem' | 'cloud'>('')
const bestaetigt = ref(false)
const zusatz = ref('')
const modus = ref<'' | 'direkt' | 'copy'>('')
const geplant = ref<Schritt[]>([])
const position = ref(0)
const prompt = ref('')
const antwort = ref('')
const busy = ref(false)

const fehler = (e: any, fallback: string) => e?.response?.data?.error || fallback
const kurz = (t: string) => { const s = String(t || '').replace(/<[^>]+>/g, ' ').trim(); return s.length > 90 ? s.slice(0, 90) + '…' : s }
const koerper = computed(() => ({ beweisfrage_id: frageId.value, mit_beurteilung: mitBeurteilung.value }))
const ablageKey = computed(() => `${props.projekt}|${frageId.value}`)
const ablage = computed<Record<string, any>>(() => ABLAGE[ablageKey.value] || {})
const laufend = computed<Schritt | undefined>(() => geplant.value[position.value - 1])

const zustand = (s: Schritt) => { const e = ablage.value[s.key]; return !e ? 'offen' : e.stand === s.stand ? 'geprueft' : 'veraltet' }
const offen = computed<Schritt[]>(() => (plan.value?.schritte || []).filter((s: Schritt) => zustand(s) !== 'geprueft'))
const ergebnisse = computed<any[]>(() => (plan.value?.schritte || []).map((s: Schritt) => ablage.value[s.key]).filter(Boolean))
const startText = computed(() => ergebnisse.value.length ? `Offene Schritte prüfen (${offen.value.length})` : 'Prüfen lassen')
const kiBefund = (id: number) => ergebnisse.value.flatMap(e => e.befunde || []).find((b: any) => b.id === id)
const kiBeurteilungen = computed(() => ergebnisse.value.map(e => e.beurteilung).filter(Boolean))
const kiAntwort = computed(() => ergebnisse.value.find(e => e.antwort)?.antwort)
const laufHinweise = computed(() => {
  const alle = (k: string) => [...new Set(ergebnisse.value.flatMap(e => e[k] || []))] as string[]
  const out: string[] = []
  if (alle('ausgelassen').length) out.push(`Die KI hat nichts gesagt zu: ${alle('ausgelassen').join(', ')}.`)
  if (alle('unbekannt').length) out.push(`Die KI nannte Nummern, die nicht zur Grundlage gehören: ${alle('unbekannt').join(', ')} — Bezug entfernt.`)
  if (alle('gekuerzt').length) out.push(`Wegen der Länge nur gekürzt geprüft: ${alle('gekuerzt').join(', ')}.`)
  return out
})

async function ladePlan() {
  if (frageId.value == null) { plan.value = null; return }
  const key = `${ablageKey.value}|${mitBeurteilung.value}`
  try {
    const d = (await apiClient.post(`${base.value}/plan`, koerper.value)).data
    if (key === `${ablageKey.value}|${mitBeurteilung.value}`) plan.value = d   // überholte Antwort verwerfen
  } catch (e) { plan.value = null; error.value = fehler(e, 'Prüfung konnte nicht vorbereitet werden') }
}
watch([frageId, mitBeurteilung], () => { error.value = ''; antwortVorschau.value = ''; ladePlan() })
onMounted(async () => {
  ladePlan()
  try { provider.value = (await apiClient.get('/ai/provider-status')).data?.provider === 'cloud' ? 'cloud' : 'on_prem' }
  catch { provider.value = '' }
})

async function starte(m: 'direkt' | 'copy') {
  error.value = ''; antwortVorschau.value = ''
  await ladePlan()                       // Stand beim Start, nicht beim Öffnen
  if (!offen.value.length) return
  geplant.value = [...offen.value]; position.value = 1; modus.value = m
  if (m === 'copy') await ladePrompt()
}
async function ladePrompt() {
  busy.value = true; prompt.value = ''; antwort.value = ''
  try { prompt.value = (await apiClient.post(`${base.value}/prompt`, { ...koerper.value, schritt: laufend.value, prompt_zusatz: zusatz.value })).data.prompt }
  catch (e) { error.value = fehler(e, 'Prompt konnte nicht geladen werden'); await beende() } finally { busy.value = false }
}
async function beende() { modus.value = ''; geplant.value = []; position.value = 0; await ladePlan() }
async function weiter() {
  if (position.value >= geplant.value.length) return beende()
  position.value++
  if (modus.value === 'copy') await ladePrompt()
}
function onUebernommen(d: any) { emit('korrigiert', d); if (!modus.value) ladePlan() }
function merke(e: any) {
  const s = laufend.value
  if (s) ABLAGE[ablageKey.value] = { ...ablage.value, [s.key]: e }
}
function verwerfen() { ABLAGE[ablageKey.value] = {} }

// Ein unlesbarer Schritt hält die übrigen nicht auf: Er bleibt offen und wird genannt.
async function onDone(p: any) {
  if (p?.ergebnis) merke(p.ergebnis)
  else {
    error.value = [error.value, `${laufend.value?.titel}: ${p?.fehler || p?.error || 'Die KI lieferte kein Ergebnis.'}`].filter(Boolean).join(' · ')
    antwortVorschau.value = p?.antwort_vorschau || antwortVorschau.value
  }
  await weiter()
}
async function onStreamFehler(m: string) { error.value = m; await beende() }
async function auswerten() {
  busy.value = true; error.value = ''
  try {
    merke((await apiClient.post(`${base.value}/parse`, { ...koerper.value, schritt: laufend.value, antwort: antwort.value })).data)
  } catch (e) { error.value = fehler(e, 'Antwort konnte nicht gelesen werden'); busy.value = false; return }
  busy.value = false
  await weiter()
}
</script>

<style scoped>
.nv { display: flex; flex-direction: column; gap: 10px; font-size: 13px; }
.nv p { margin: 0; }
h4, h5 { margin: 0; color: #1565c0; }
h5 { margin-top: 10px; font-size: 14px; }
.zeile { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
.zeile select { display: block; max-width: 640px; }
.chk { display: flex; gap: 6px; align-items: center; }
.rechts { margin-left: auto; }
.btn-link { background: none; border: none; padding: 0; color: #1565c0; font-size: 13px; cursor: pointer; }
.start, .lauf { border: 1px solid #e0e0e0; border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; gap: 8px; }
.schritte { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 6px; }
.schritte li { background: #eceff1; border-radius: 12px; padding: 2px 10px; }
.schritte .s-geprueft { background: #e8f5e9; color: #2e7d32; }
.schritte .s-veraltet { background: #fff3e0; color: #e65100; }
.karte { border: 1px solid #e0e0e0; border-left: 4px solid #90a4ae; border-radius: 6px; padding: 8px 12px; display: flex; flex-direction: column; gap: 6px; }
.karte header { display: flex; gap: 10px; align-items: center; }
.stufe { border-left: 4px solid #90a4ae; background: #fafafa; padding: 6px 10px; }
.u-ja { border-left-color: #2e7d32; }
.u-teilweise { border-left-color: #f9a825; }
.u-nein { border-left-color: #c62828; }
.urteil { font-size: 11px; font-weight: 700; background: #eceff1; border-radius: 8px; padding: 1px 8px; }
.angaben { display: flex; flex-wrap: wrap; gap: 4px 14px; }
ul, ol { margin: 0; padding-left: 20px; }
.muted { color: #607d8b; }
.warn { color: #e65100; }
.ok { color: #2e7d32; }
.fehlt { color: #c62828; font-weight: 600; }
.vorschlag { color: #1565c0; }
pre { white-space: pre-wrap; font-size: 12px; max-height: 260px; overflow: auto; }
</style>
