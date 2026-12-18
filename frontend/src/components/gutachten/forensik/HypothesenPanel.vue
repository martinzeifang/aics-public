<template>
  <div class="fo">
    <h4>🌳 Hypothesen</h4>
    <p class="einleitung">
      Je Beweisfrage die konkurrierenden Erklärungen, etwa „Datenverlust durch das Update“ gegen
      „Datenverlust durch einen Bedienfehler“. Ordnen Sie jeder Hypothese die Spuren zu, die sie stützen
      oder ihr widersprechen. Eine verworfene Hypothese braucht eine Begründung, denn sie belegt in der
      Beurteilung, dass andere Ursachen geprüft wurden (ISO/IEC 27042).
    </p>
    <FehlerHinweis v-if="error" :text="error" @close="error = ''" />

    <section class="karte">
      <div class="kopf">Neue Hypothese</div>
      <div class="raster">
        <label class="feld">Beweisfrage
          <select v-model="neu.beweisfrage_id">
            <option :value="null">— übergreifend —</option>
            <option v-for="f in beweisfragen" :key="f.id" :value="f.id">{{ f.nr }} {{ kurz(f.frage_text, 60) }}</option>
          </select>
        </label>
        <label class="feld breit">Erklärung
          <input v-model="neu.hypothese_text" placeholder="z. B. Die Daten wurden durch das Update vom 02.03. gelöscht." />
        </label>
      </div>
      <div class="zeile ende">
        <button class="btn-primary" :disabled="!neu.hypothese_text.trim()" @click="anlegen">Hypothese anlegen</button>
      </div>
    </section>

    <p v-if="!hypothesen.length" class="leer">Noch keine Hypothesen.</p>
    <section v-for="gr in gruppen" :key="gr.key" class="karte">
      <div class="kopf">{{ gr.titel }} <span class="zaehler">({{ gr.liste.length }})</span>
        <span v-if="gr.frage" class="rechts hinweis" style="max-width: 60%">{{ kurz(gr.frage, 140) }}</span></div>
      <article v-for="h in gr.liste" :key="h.id" :class="['hyp', 'hyp-' + h.status]">
        <div class="zeile">
          <select :value="h.status" aria-label="Status" @change="status(h, ($event.target as HTMLSelectElement).value)">
            <option value="offen">offen</option>
            <option value="akzeptiert">gestützt</option>
            <option value="verworfen">verworfen</option>
          </select>
          <input class="hyp-text" :value="h.hypothese_text" aria-label="Hypothese"
                 @change="speichere(h, { hypothese_text: ($event.target as HTMLInputElement).value })" />
          <button class="btn-link" title="Löschen" @click="loesche(h)">🗑</button>
        </div>
        <p v-if="h.beurteilung_id" class="hinweis">an Beurteilung {{ beurteilungNr(h.beurteilung_id) }}</p>
        <div class="spalten">
          <div v-for="seite in SEITEN" :key="seite.feld">
            <strong :class="seite.css">{{ seite.titel }}</strong>
            <div>
              <span v-for="sid in h[seite.feld]" :key="sid" :class="['chip', seite.css]" :title="spurText(sid, true)">
                {{ spurText(sid) }}<button :aria-label="'entfernen'" @click="setzeSpuren(h, seite.feld, h[seite.feld].filter((x: number) => x !== sid))">✕</button>
              </span>
              <select class="spur-wahl" :value="0" :aria-label="seite.titel + ' hinzufügen'"
                      @change="hinzu(h, seite.feld, $event)">
                <option :value="0">+ Spur …</option>
                <option v-for="s in waehlbar(h)" :key="s.id" :value="s.id">{{ spurText(s.id) }}</option>
              </select>
            </div>
          </div>
        </div>
        <label class="feld breit">Begründung{{ h.status === 'verworfen' ? ' (Pflicht bei „verworfen“)' : '' }}
          <textarea :value="h.begruendung" rows="2"
                    :class="{ fehlt: h.status === 'verworfen' && !h.begruendung?.trim() }"
                    @change="speichere(h, { begruendung: ($event.target as HTMLTextAreaElement).value })" />
        </label>
      </article>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import apiClient from '../../../api/client'
import FehlerHinweis from '../../shared/FehlerHinweis.vue'
import { zeitAnzeige } from './spurArten'

const props = defineProps<{ projekt: string; beweisfragen: any[]; beurteilungen: any[] }>()
const SEITEN = [
  { feld: 'spuren_dafuer', titel: 'Spuren dafür', css: 'dafuer' },
  { feld: 'spuren_dagegen', titel: 'Spuren dagegen', css: 'dagegen' },
] as const
const error = ref('')
const hypothesen = ref<any[]>([])
const spuren = ref<any[]>([])
const neu = reactive({ beweisfrage_id: null as number | null, hypothese_text: '' })
const g = computed(() => `/gutachten/gerichts/${encodeURIComponent(props.projekt)}`)
const fehler = (e: any, fb: string) => e?.response?.data?.error || fb
const kurz = (t: string, n: number) => (t || '').length > n ? t.slice(0, n - 1) + '…' : (t || '')

const gruppen = computed(() => {
  const out: { key: string; titel: string; frage: string; liste: any[] }[] = []
  for (const f of props.beweisfragen) {
    const liste = hypothesen.value.filter(h => h.beweisfrage_id === f.id)
    if (liste.length) out.push({ key: 'f' + f.id, titel: `Beweisfrage ${f.nr}`, frage: f.frage_text, liste })
  }
  const rest = hypothesen.value.filter(h => !props.beweisfragen.some((f: any) => f.id === h.beweisfrage_id))
  if (rest.length) out.push({ key: 'rest', titel: 'Übergreifend / an Beurteilungen', frage: '', liste: rest })
  return out
})

function spurText(id: number, lang = false) {
  const s = spuren.value.find(x => x.id === id)
  if (!s) return `Spur #${id}`
  const t = (s.zeitpunkt || s.zeitpunkt_roh) ? `${zeitAnzeige(s)} · ${s.titel}` : s.titel
  return lang ? t + (s.beschreibung ? ` — ${s.beschreibung}` : '') : kurz(t, 60)
}
const waehlbar = (h: any) => spuren.value.filter(s => s.status !== 'verworfen'
  && !h.spuren_dafuer.includes(s.id) && !h.spuren_dagegen.includes(s.id)
  && (!h.beweisfrage_id || !s.beweisfrage_id || s.beweisfrage_id === h.beweisfrage_id))
const beurteilungNr = (id: number) => {
  const b = props.beurteilungen.find((x: any) => x.id === id)
  return b ? `${b.nr || ''} ${b.titel || ''}`.trim() : `#${id}`
}

async function laden() {
  try {
    const [h, s] = await Promise.all([apiClient.get(`${g.value}/hypothesen`), apiClient.get(`${g.value}/spuren`)])
    hypothesen.value = h.data.hypothesen || []
    spuren.value = s.data.spuren || []
  } catch (e) { error.value = fehler(e, 'Hypothesen konnten nicht geladen werden') }
}
onMounted(laden)
watch(() => props.projekt, laden)

async function anlegen() {
  try {
    await apiClient.post('/gutachten/gerichts/hypothesen', { projekt_name: props.projekt, ...neu })
    neu.hypothese_text = ''; await laden()
  } catch (e) { error.value = fehler(e, 'Hypothese konnte nicht angelegt werden') }
}
async function speichere(h: any, daten: any) {
  try { await apiClient.put(`/gutachten/gerichts/hypothesen/${h.id}`, daten); Object.assign(h, daten) }
  catch (e) { error.value = fehler(e, 'Hypothese konnte nicht gespeichert werden') }
}
async function status(h: any, wert: string) {
  await speichere(h, { status: wert })
  if (wert === 'verworfen' && !h.begruendung?.trim())
    error.value = 'Bitte begründen, warum die Hypothese verworfen wird.'
}
function setzeSpuren(h: any, feld: string, ids: number[]) { speichere(h, { [feld]: ids }) }
function hinzu(h: any, feld: string, ev: Event) {
  const el = ev.target as HTMLSelectElement
  const id = Number(el.value); el.value = '0'
  if (id) setzeSpuren(h, feld, [...h[feld], id])
}
async function loesche(h: any) {
  if (!window.confirm('Hypothese löschen?')) return
  try { await apiClient.delete(`/gutachten/gerichts/hypothesen/${h.id}`); await laden() }
  catch (e) { error.value = fehler(e, 'Hypothese konnte nicht gelöscht werden') }
}
</script>

<style scoped src="./forensik.css"></style>
<style scoped>
.hyp { border: 1px solid #eef0f3; border-left: 4px solid #90a4ae; border-radius: 6px; padding: 10px 12px;
       display: flex; flex-direction: column; gap: 8px; }
.hyp-akzeptiert { border-left-color: #2e7d32; }
.hyp-verworfen { border-left-color: #c62828; background: #fcfcfc; }
.hyp-verworfen .hyp-text { color: #777; text-decoration: line-through; }
.hyp-text { flex: 1; min-width: 260px; font-weight: 500; }
.spalten { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.spalten strong { font-size: 12px; display: block; margin-bottom: 4px; }
.spalten strong.dafuer { color: #1b5e20; }
.spalten strong.dagegen { color: #b71c1c; }
.spur-wahl { font-size: 12px !important; padding: 2px 6px !important; max-width: 220px; }
textarea.fehlt { border-color: #e57373 !important; background: #fff8f8 !important; }
@media (max-width: 800px) { .spalten { grid-template-columns: 1fr; } }
</style>
