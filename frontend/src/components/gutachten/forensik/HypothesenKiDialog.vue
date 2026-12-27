<template>
  <section class="karte ki">
    <div class="kopf">🤖 Hypothesen vorschlagen lassen
      <button class="btn-link rechts" @click="emit('close')">schließen</button></div>
    <p class="einleitung">
      Die KI liest die Spuren und schlägt konkurrierende Erklärungen vor — je Hypothese einen möglichen
      Ablauf (Pfad), die Spuren dafür und dagegen und die <strong>Beweise, die noch fehlen</strong>, um sie zu
      stützen oder zu widerlegen. Es wird nichts gespeichert, bis Sie einen Vorschlag einzeln übernehmen.
      Rechtsfragen (Schuld, Vorsatz) beantwortet die KI nicht.
    </p>
    <FehlerHinweis v-if="error" :text="error" @close="error = ''" />

    <!-- 1. Grundlage -->
    <template v-if="schritt === 'wahl'">
      <div class="raster">
        <label class="feld">Beweisfrage
          <select v-model="beweisfrageId">
            <option :value="null">— alle Spuren —</option>
            <option v-for="f in beweisfragen" :key="f.id" :value="f.id">{{ f.nr }} {{ kurz(f.frage_text, 70) }}</option>
          </select>
        </label>
      </div>
      <p class="hinweis">{{ grundlage.length }} Spur(en) gehen in den Vorschlag
        <template v-if="beweisfrageId"> (dieser Beweisfrage zugeordnet oder noch ohne Zuordnung)</template>.
        <button class="btn-link" @click="auswahlOffen = !auswahlOffen">{{ auswahlOffen ? 'Auswahl schließen' : 'einzeln wählen …' }}</button>
      </p>
      <div v-if="auswahlOffen" class="auswahl">
        <label v-for="s in kandidaten" :key="s.id" class="spur-zeile">
          <input v-model="gewaehlt" type="checkbox" :value="s.id" /> {{ spurText(s) }}
        </label>
      </div>
      <p v-if="!grundlage.length" class="leer">Keine Spuren — erst Spuren erfassen oder einen Bericht einlesen.</p>
      <!-- #1834: eigene Hinweise; eingesetzt wird serverseitig (ki_engine bzw. Prompt-Middleware). -->
      <PromptZusatzFeld v-model="zusatz" :disabled="busy" />
      <div class="zeile">
        <button class="btn-primary" :disabled="!grundlage.length" @click="schritt = 'direkt'">⚡ Direkt mit KI</button>
        <button class="btn-secondary" :disabled="!grundlage.length || busy" @click="startCopy">📋 Prompt kopieren (Copy/Paste)</button>
      </div>
    </template>

    <!-- 2a. Direkt -->
    <template v-else-if="schritt === 'direkt'">
      <KiStreamView :url="`/api${base}/hypothesen/ki/stream`" :body="{ ...body, confirmed: true }"
                    :confirm-egress="true" :egress-context="$t('gutachten.forensik.hki.egress')" egress-modul="gutachten"
                    @done="onDone" @error="(m: string) => { error = m; schritt = 'wahl' }" />
    </template>

    <!-- 2b. Copy/Paste -->
    <template v-else-if="schritt === 'copy'">
      <PromptAustausch v-model="antwort" :prompt="prompt" :nummeriert="false"
                       prompt-titel="Prompt" antwort-titel="KI-Antwort (JSON)" platzhalter='{"hypothesen": [ … ]}' />
      <div class="zeile ende">
        <button class="btn-link" @click="schritt = 'wahl'">zurück</button>
        <button class="btn-primary" :disabled="busy || !antwort.trim()" @click="parseCopy">Vorschläge anzeigen</button>
      </div>
    </template>

    <!-- 3. Vorschau -->
    <template v-else>
      <div v-if="warnungen.length" class="warnung"><strong>Hinweise</strong>
        <ul><li v-for="(w, i) in warnungen" :key="i">{{ w }}</li></ul></div>
      <p v-if="!vorschlaege.length" class="leer">Die Antwort enthielt keine Hypothese.
        <span v-if="antwortVorschau" class="hinweis">Anfang der Antwort: {{ kurz(antwortVorschau, 300) }}</span></p>
      <article v-for="(v, i) in vorschlaege" :key="i" :class="['hyp', v._erledigt ? 'uebernommen' : '']">
        <div class="zeile">
          <span :class="['typ', 'typ-' + v.typ]">{{ TYP_LABEL[v.typ] || v.typ }}</span>
          <input v-model="v.hypothese" class="hyp-text" :aria-label="$t('gutachten.forensik.hki.hypothese')" :disabled="v._erledigt" />
        </div>
        <HypothesePfad :pfad="v.pfad" :spur-text="spurKurz" />
        <div class="spalten">
          <div><strong class="dafuer">Spuren dafür</strong>
            <div><span v-for="sid in v.spuren_dafuer" :key="sid" class="chip dafuer" :title="spurKurz(sid)">{{ spurKurz(sid) }}</span>
              <span v-if="!v.spuren_dafuer.length" class="hinweis">—</span></div></div>
          <div><strong class="dagegen">Spuren dagegen</strong>
            <div><span v-for="sid in v.spuren_dagegen" :key="sid" class="chip dagegen" :title="spurKurz(sid)">{{ spurKurz(sid) }}</span>
              <span v-if="!v.spuren_dagegen.length" class="hinweis">—</span></div></div>
        </div>
        <label class="feld breit">Begründung
          <textarea v-model="v.begruendung" rows="2" :disabled="v._erledigt" /></label>
        <FehlendeBeweise :liste="v.fehlende_beweise" />
        <div v-if="v.pruefschritte?.length" class="hinweis">Prüfschritte: {{ v.pruefschritte.join(' · ') }}</div>
        <div class="zeile ende">
          <button v-if="!v._erledigt" class="btn-link" @click="vorschlaege.splice(i, 1)">verwerfen</button>
          <button class="btn-primary" :disabled="v._erledigt || busy || !v.hypothese.trim()" @click="uebernehmen(v)">
            {{ v._erledigt ? '✓ übernommen' : 'Als Hypothese übernehmen' }}</button>
        </div>
      </article>
      <div class="zeile ende"><button class="btn-secondary" @click="schritt = 'wahl'">neu vorschlagen lassen</button></div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import apiClient from '../../../api/client'
import FehlerHinweis from '../../shared/FehlerHinweis.vue'
import KiStreamView from '../../shared/KiStreamView.vue'
import PromptAustausch from '../../shared/PromptAustausch.vue'
import PromptZusatzFeld from '../../shared/PromptZusatzFeld.vue'
import FehlendeBeweise from './FehlendeBeweise.vue'
import HypothesePfad from './HypothesePfad.vue'
import { zeitAnzeige } from './spurArten'

const props = defineProps<{ projekt: string; beweisfragen: any[]; spuren: any[]; vorgabeFrage?: number | null }>()
const emit = defineEmits<{ close: []; uebernommen: [] }>()

const TYP_LABEL: Record<string, string> = {
  hauptannahme: 'Hauptannahme', alternative: 'Alternative', unverfaenglich: 'Unverfängliche Erklärung',
}
const base = computed(() => `/gutachten/gerichts/${encodeURIComponent(props.projekt)}`)
const schritt = ref<'wahl' | 'direkt' | 'copy' | 'vorschau'>('wahl')
const beweisfrageId = ref<number | null>(props.vorgabeFrage ?? null)
const auswahlOffen = ref(false)
const gewaehlt = ref<number[]>([])
const error = ref('')
const busy = ref(false)
const prompt = ref('')
const antwort = ref('')
const provider = ref('')
const warnungen = ref<string[]>([])
const antwortVorschau = ref('')
const vorschlaege = ref<any[]>([])
const kurz = (t: string, n: number) => (t || '').length > n ? t.slice(0, n - 1) + '…' : (t || '')
const fehler = (e: any, fb: string) => e?.response?.data?.error || fb

// Dieselbe Regel wie serverseitig (hypothesen_ki.spuren_auswahl) — nur für die Anzeige der Zahl;
// welche Spuren in den Prompt gehen, entscheidet der Server.
const kandidaten = computed(() => props.spuren.filter(s => s.status !== 'verworfen'
  && (!beweisfrageId.value || !s.beweisfrage_id || s.beweisfrage_id === beweisfrageId.value)))
const grundlage = computed(() => gewaehlt.value.length
  ? kandidaten.value.filter(s => gewaehlt.value.includes(s.id)) : kandidaten.value)
watch(beweisfrageId, () => { gewaehlt.value = [] })
const zusatz = ref('')
const body = computed(() => ({ beweisfrage_id: beweisfrageId.value, spur_ids: gewaehlt.value,
                                prompt_zusatz: zusatz.value }))

const spurText = (s: any) => ((s.zeitpunkt || s.zeitpunkt_roh) ? `${zeitAnzeige(s)} · ` : '') + kurz(s.titel, 90)
function spurKurz(id: number) {
  const s = props.spuren.find(x => x.id === id)
  return s ? `S${id} ${kurz(spurText(s), 60)}` : `S${id}`
}

function vorschau(p: any) {
  vorschlaege.value = (p.vorschlaege || []).map((v: any) => ({ ...v, _erledigt: false }))
  warnungen.value = p.warnungen || []
  antwortVorschau.value = p.antwort_vorschau || ''
  schritt.value = 'vorschau'
}
function onDone(p: any) { if (p.provider) provider.value = p.provider; vorschau(p) }

async function startCopy() {
  busy.value = true; error.value = ''
  try {
    const r = await apiClient.post(`${base.value}/hypothesen/ki/prompt`, body.value)
    prompt.value = r.data.prompt; warnungen.value = r.data.warnungen || []
    schritt.value = 'copy'
  } catch (e) { error.value = fehler(e, 'Prompt konnte nicht erzeugt werden') }
  finally { busy.value = false }
}
async function parseCopy() {
  busy.value = true; error.value = ''
  try {
    const r = await apiClient.post(`${base.value}/hypothesen/ki/parse`, { antwort: antwort.value })
    provider.value = 'copy-paste'; vorschau(r.data)
  } catch (e) { error.value = fehler(e, 'Antwort konnte nicht gelesen werden') }
  finally { busy.value = false }
}
async function uebernehmen(v: any) {
  busy.value = true; error.value = ''
  try {
    const { _erledigt, ...vorschlag } = v
    await apiClient.post(`${base.value}/hypothesen/ki/uebernehmen`,
      { vorschlag, beweisfrage_id: beweisfrageId.value, provider: provider.value })
    v._erledigt = true
    emit('uebernommen')
  } catch (e) { error.value = fehler(e, 'Hypothese konnte nicht übernommen werden') }
  finally { busy.value = false }
}
</script>

<style scoped src="./forensik.css"></style>
<style scoped>
.ki { border-color: #b39ddb; }
.auswahl { max-height: 220px; overflow-y: auto; border: 1px solid #eef0f3; border-radius: 6px; padding: 6px 10px; }
.spur-zeile { display: block; font-size: 13px; padding: 2px 0; }
.hyp { border: 1px solid #eef0f3; border-left: 4px solid #7e57c2; border-radius: 6px; padding: 10px 12px;
       display: flex; flex-direction: column; gap: 8px; }
.hyp.uebernommen { opacity: .6; border-left-color: #2e7d32; }
.hyp-text { flex: 1; min-width: 260px; font-weight: 500; }
.typ { font-size: 11px; padding: 2px 8px; border-radius: 10px; background: #ede7f6; color: #4527a0; white-space: nowrap; }
.typ-unverfaenglich { background: #e8f5e9; color: #1b5e20; }
.typ-hauptannahme { background: #fff3e0; color: #e65100; }
.spalten { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.spalten strong { font-size: 12px; display: block; margin-bottom: 4px; }
.spalten strong.dafuer { color: #1b5e20; }
.spalten strong.dagegen { color: #b71c1c; }
@media (max-width: 800px) { .spalten { grid-template-columns: 1fr; } }
</style>
