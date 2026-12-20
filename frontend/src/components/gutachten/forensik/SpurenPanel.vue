<template>
  <div class="fo">
    <h4>📥 Untersuchungsberichte &amp; Spuren</h4>
    <p class="einleitung">
      Ein Untersuchungsbericht (z. B. FIA) wird beim Einlesen als <strong>Asservat</strong> mit SHA-256
      aufgenommen. Seine einzelnen Feststellungen werden zu <strong>Spuren</strong>: was, wann, wo, woraus,
      womit, mit welchem Vorbehalt. Aus geprüften Spuren entstehen Befunde. Gespeichert wird erst, was Sie
      übernehmen.
    </p>
    <FehlerHinweis v-if="error" :text="error" @close="error = ''" />

    <!-- 1. Bericht einlesen -->
    <section class="karte">
      <div class="kopf">Bericht einlesen
        <span class="rechts zaehler">PDF · DOCX · JSON · CSV</span>
      </div>
      <div class="zeile">
        <input id="fo-datei" ref="dateiFeld" type="file" accept=".pdf,.docx,.txt,.md,.json,.csv"
               @change="onDatei" />
        <span class="hinweis">oder vorhandenes Dokument:</span>
        <select v-model="dokWahl" style="min-width: 240px">
          <option :value="0">— Dokument wählen —</option>
          <option v-for="d in dokumente" :key="d.id" :value="d.id">{{ d.dateiname }}</option>
        </select>
        <button class="btn-primary" :disabled="busy || (!datei && !dokWahl)" @click="einlesen">
          {{ busy ? 'liest …' : 'Einlesen' }}
        </button>
      </div>
      <p class="hinweis">
        JSON und CSV werden ohne KI gelesen (Spaltennamen wie <code>timestamp</code>, <code>title</code>,
        <code>source</code>, <code>user</code> oder deutsch). PDF und DOCX liest die KI. Sie prüfen jede Spur,
        bevor sie übernommen wird.
      </p>
    </section>

    <!-- 2. PDF: Weg wählen / lesen lassen -->
    <section v-if="imp && imp.format === 'pdf'" class="karte">
      <div class="kopf">„{{ imp.dateiname }}“ lesen lassen
        <span class="rechts zaehler">{{ imp.teile }} Teil(e) · Asservat #{{ imp.asset_id }}</span>
      </div>
      <template v-if="pdfWeg === ''">
        <!-- #1834: eigene Hinweise; eingesetzt wird serverseitig. -->
        <PromptZusatzFeld v-model="zusatz" :disabled="busy" />
        <div class="zeile">
          <button class="btn-primary" @click="startDirekt">⚡ Direkt mit KI</button>
          <button class="btn-secondary" @click="startCopy">📋 Prompt kopieren (Copy/Paste)</button>
          <button class="btn-link" @click="verwerfenImport()">abbrechen</button>
        </div>
      </template>
      <template v-else-if="pdfWeg === 'direkt'">
        <p class="hinweis">Teil {{ aktTeil }} von {{ imp.teile }}</p>
        <KiStreamView :key="'sp' + aktTeil" :url="`/api${base}/spuren/ki/stream`"
                      :body="{ dok_id: imp.dok_id, teil: aktTeil, confirmed: true, prompt_zusatz: zusatz }"
                      :confirm-egress="true" egress-context="Untersuchungsbericht → Spuren" egress-modul="gutachten"
                      @done="onTeilDone" @error="(m: string) => { error = m }" />
      </template>
      <template v-else>
        <div class="zeile" v-if="imp.teile > 1">
          <button v-for="n in imp.teile" :key="n" :class="aktTeil === n ? 'btn-primary' : 'btn-secondary'"
                  @click="ladePrompt(n)">Teil {{ n }}{{ antworten[n - 1]?.trim() ? ' ✓' : '' }}</button>
        </div>
        <PromptAustausch v-model="antworten[aktTeil - 1]" :prompt="prompt" :nummeriert="false"
                         :prompt-titel="`Prompt (Teil ${aktTeil})`" :antwort-titel="`KI-Antwort (JSON) für Teil ${aktTeil}`"
                         platzhalter='{"spuren": [ … ]}' />
        <div class="zeile ende">
          <button class="btn-primary" :disabled="busy || !antworten.some(a => a?.trim())" @click="parseCopy">
            Spuren anzeigen</button>
        </div>
      </template>
    </section>

    <!-- 3. Vorschau: prüfen, bearbeiten, übernehmen -->
    <section v-if="vorschau.length || (imp && imp.format !== 'pdf')" class="karte">
      <div class="kopf">Vorschau — {{ vorschau.length }} Spur(en) aus „{{ imp?.dateiname }}“
        <span class="rechts">
          <button class="btn-link" @click="vorschau.forEach(v => v._wahl = true)">alle</button>
          <button class="btn-link" @click="vorschau.forEach(v => v._wahl = false)">keine</button>
        </span>
      </div>
      <div v-if="warnungen.length" class="warnung"><strong>Hinweise beim Lesen</strong>
        <ul><li v-for="(w, i) in warnungen" :key="i">{{ w }}</li></ul></div>
      <p v-if="!vorschau.length" class="leer">In der Datei wurden keine Spuren erkannt.
        <span v-if="antwortVorschau"><br />Antwort der KI (Anfang): <code>{{ antwortVorschau.slice(0, 300) }}</code></span></p>
      <div v-else class="tbl-rahmen tabelle-scroll">
        <table class="tbl">
          <thead><tr><th></th><th>Zeitpunkt</th><th>Art</th><th>Spur</th><th>Akteur / Quelle</th><th>Vorbehalt</th><th></th></tr></thead>
          <tbody>
            <template v-for="(v, i) in vorschau" :key="i">
              <tr :class="{ gewaehlt: v._wahl }">
                <td><input type="checkbox" v-model="v._wahl" :aria-label="`Spur ${i + 1} übernehmen`" /></td>
                <td class="zeit">{{ zeitAnzeige(v) }}</td>
                <td><span :class="['art', 'art-' + v.art]">{{ SPUR_ARTEN[v.art] || v.art }}</span></td>
                <td class="text">{{ v.titel }}<small v-if="v.beschreibung && v.beschreibung !== v.titel">{{ v.beschreibung }}</small></td>
                <td>{{ [v.akteur, v.quelle].filter(Boolean).join(' · ') || '—' }}</td>
                <td class="vorbehalt">{{ [v.vorbehalt, v.konfidenz && 'Konfidenz ' + v.konfidenz].filter(Boolean).join('; ') }}</td>
                <td class="aktion"><button class="btn-link" @click="v._offen = !v._offen">{{ v._offen ? 'zu' : '✏ bearbeiten' }}</button></td>
              </tr>
              <tr v-if="v._offen"><td colspan="7"><SpurFormular :model-value="v" :beweisfragen="beweisfragen" /></td></tr>
            </template>
          </tbody>
        </table>
      </div>
      <div class="zeile ende">
        <label class="zeile hinweis">Beweisfrage für alle gewählten:
          <select v-model="vorschauFrage">
            <option :value="null">— nicht festlegen —</option>
            <option v-for="f in beweisfragen" :key="f.id" :value="f.id">{{ f.nr }}</option>
          </select>
        </label>
        <button class="btn-secondary" @click="verwerfenImport()">Vorschau verwerfen</button>
        <button class="btn-primary" :disabled="busy || !gewaehltVorschau.length" @click="uebernehmen">
          {{ gewaehltVorschau.length }} Spur(en) übernehmen</button>
      </div>
    </section>

    <!-- 4. Spurenliste -->
    <section class="karte">
      <div class="kopf">Spuren dieses Gutachtens <span class="zaehler">({{ spuren.length }})</span>
        <span class="rechts">
          <select v-model="filterArt" :aria-label="$t('gutachten.forensik.artFiltern')">
            <option value="">alle Arten</option>
            <option v-for="(l, k) in SPUR_ARTEN" :key="k" :value="k">{{ l }}</option>
          </select>
          <select v-model="filterFrage" :aria-label="$t('gutachten.forensik.beweisfrageFiltern')">
            <option :value="0">alle Beweisfragen</option>
            <option v-for="f in beweisfragen" :key="f.id" :value="f.id">{{ f.nr }}</option>
          </select>
          <label class="zeile"><input type="checkbox" v-model="nurOffen" /> nur ohne Befund</label>
          <button class="btn-link" @click="neueSpur">➕ eigene Spur</button>
        </span>
      </div>
      <div v-if="neu" class="karte">
        <SpurFormular :model-value="neu" :beweisfragen="beweisfragen" />
        <div class="zeile ende">
          <button class="btn-secondary" @click="neu = null">Abbrechen</button>
          <button class="btn-primary" :disabled="!neu.titel?.trim()" @click="speichereNeu">Spur speichern</button>
        </div>
      </div>
      <p v-if="!gefiltert.length" class="leer">
        {{ spuren.length ? 'Keine Spur passt zum Filter.' : 'Noch keine Spuren. Lesen Sie oben einen Untersuchungsbericht ein oder erfassen Sie eine eigene Spur.' }}
      </p>
      <div v-else class="tbl-rahmen tabelle-scroll">
        <table class="tbl">
          <thead><tr><th></th><th>Zeitpunkt</th><th>Art</th><th>Spur</th><th>Akteur / Quelle</th>
            <th>Fundstelle</th><th>Befund</th><th></th></tr></thead>
          <tbody>
            <template v-for="s in gefiltert" :key="s.id">
              <tr :class="{ verworfen: s.status === 'verworfen', gewaehlt: auswahl.includes(s.id) }">
                <td><input type="checkbox" :value="s.id" v-model="auswahl" :disabled="s.status === 'verworfen'"
                           :aria-label="`Spur ${s.id} auswählen`" /></td>
                <td class="zeit">{{ zeitAnzeige(s) }}</td>
                <td><span :class="['art', 'art-' + s.art]">{{ SPUR_ARTEN[s.art] || s.art }}</span></td>
                <td class="text">{{ s.titel }}
                  <small v-if="s.beschreibung && s.beschreibung !== s.titel">{{ s.beschreibung }}</small>
                  <small v-if="s.vorbehalt || s.konfidenz" class="vorbehalt">⚠ {{ [s.vorbehalt, s.konfidenz && 'Konfidenz ' + s.konfidenz].filter(Boolean).join('; ') }}</small>
                  <small v-if="s.status === 'verworfen'">verworfen: {{ s.status_grund }}</small>
                </td>
                <td>{{ [s.akteur, s.quelle].filter(Boolean).join(' · ') || '—' }}</td>
                <td>{{ s.fundstelle || '—' }}<small v-if="s.herkunft" class="hinweis" style="display:block">{{ HERKUNFT[s.herkunft] || s.herkunft }}</small></td>
                <td>{{ befundNr(s.befund_id) }}</td>
                <td class="aktion">
                  <button class="btn-link" :title="'Bearbeiten'" @click="bearbeite(s)">✏</button>
                  <button v-if="s.status !== 'verworfen'" class="btn-link" :title="$t('gutachten.forensik.nichtVerwertbar')" @click="verwerfe(s)">⊘</button>
                  <button v-else class="btn-link" :title="$t('gutachten.forensik.wiederAufnehmen')" @click="aendere(s.id, { status: 'offen', status_grund: '' })">↺</button>
                  <button class="btn-link" :disabled="!!s.befund_id" :title="s.befund_id ? 'Grundlage eines Befundes — nicht löschbar' : 'Löschen'" @click="loesche(s)">🗑</button>
                </td>
              </tr>
              <tr v-if="edit && edit.id === s.id"><td colspan="8">
                <SpurFormular :model-value="edit" :beweisfragen="beweisfragen" />
                <div class="zeile ende">
                  <button class="btn-secondary" @click="edit = null">Abbrechen</button>
                  <button class="btn-primary" @click="speichereEdit">Speichern</button>
                </div>
              </td></tr>
            </template>
          </tbody>
        </table>
      </div>
      <div class="zeile ende" v-if="spuren.length">
        <span class="hinweis">{{ auswahl.length }} ausgewählt</span>
        <button class="btn-primary" :disabled="!auswahl.length || busy" @click="entwurf">🔍 Befund aus Auswahl bilden</button>
      </div>
    </section>

    <!-- 5. Befund-Entwurf bearbeiten -->
    <section v-if="befund" class="karte" id="fo-befund-entwurf">
      <div class="kopf">Befund-Entwurf aus {{ befund.spur_ids.length }} Spur(en)
        <span class="rechts hinweis">Wird erst mit „Als Befund speichern“ angelegt.</span></div>
      <label class="feld breit">Titel <input v-model="befund.titel" /></label>
      <BeweisfrageZuordnung :fragen="beweisfragen" :kapitel="4" v-model:haupt="befund.beweisfrage_id"
                            v-model:weitere="befund.weitere_beweisfrage_ids" />
      <label class="feld breit">Beschreibung
        <RichEditor v-model="befund.beschreibung_text" min-height="160px" /></label>
      <div class="raster">
        <label class="feld">Methode <input v-model="befund.methode" /></label>
        <label class="feld">Werkzeug <input v-model="befund.werkzeug_name" /></label>
        <label class="feld">Version <input v-model="befund.werkzeug_version" /></label>
        <label class="feld">Erhebungsdatum <input v-model="befund.erhebung_datum" type="date" /></label>
      </div>
      <p class="hinweis" v-if="befund.asset_ids?.length">Verknüpfte Asservate: {{ befund.asset_ids.map((a: number) => '#' + a).join(', ') }}</p>
      <div class="zeile ende">
        <button class="btn-secondary" @click="befund = null">Verwerfen</button>
        <button class="btn-primary" :disabled="busy || !befund.titel?.trim()" @click="befundSpeichern">Als Befund speichern</button>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import apiClient from '../../../api/client'
import FehlerHinweis from '../../shared/FehlerHinweis.vue'
import KiStreamView from '../../shared/KiStreamView.vue'
import PromptAustausch from '../../shared/PromptAustausch.vue'
import PromptZusatzFeld from '../../shared/PromptZusatzFeld.vue'
import RichEditor from '../../RichEditor.vue'
import BeweisfrageZuordnung from '../BeweisfrageZuordnung.vue'
import SpurFormular from './SpurFormular.vue'
import { HERKUNFT, SPUR_ARTEN, zeitAnzeige } from './spurArten'

const props = defineProps<{ projekt: string; beweisfragen: any[]; befunde: any[] }>()
const emit = defineEmits<{ (e: 'befunde-geaendert'): void }>()

const base = computed(() => `/gutachten/gerichts/${encodeURIComponent(props.projekt)}`)
const fehler = (e: any, fb: string) => e?.response?.data?.error || fb
const error = ref('')
const busy = ref(false)

const dokumente = ref<any[]>([])
const spuren = ref<any[]>([])
const datei = ref<File | null>(null)
const dateiFeld = ref<HTMLInputElement | null>(null)
const dokWahl = ref(0)

const imp = ref<any>(null)
const vorschau = ref<any[]>([])
const warnungen = ref<string[]>([])
const antwortVorschau = ref('')
const vorschauFrage = ref<number | null>(null)
const pdfWeg = ref<'' | 'direkt' | 'copy'>('')
const aktTeil = ref(1)
const gesammelt = ref<any[][]>([])
const prompt = ref('')
const zusatz = ref('')
const antworten = ref<string[]>([])
const kiProvider = ref('')

const filterArt = ref('')
const filterFrage = ref(0)
const nurOffen = ref(false)
const auswahl = ref<number[]>([])
const edit = ref<any>(null)
const neu = ref<any>(null)
const befund = ref<any>(null)

const gewaehltVorschau = computed(() => vorschau.value.filter(v => v._wahl))
const gefiltert = computed(() => spuren.value.filter(s =>
  (!filterArt.value || s.art === filterArt.value)
  && (!filterFrage.value || s.beweisfrage_id === filterFrage.value)
  && (!nurOffen.value || !s.befund_id)))

function befundNr(id: number | null) {
  if (!id) return '—'
  const b = props.befunde.find((x: any) => x.id === id)
  return b ? `${b.nr || ''} ${b.titel || ''}`.trim() : `#${id}`
}

async function laden() {
  try {
    const [d, s] = await Promise.all([
      apiClient.get(`${base.value}/dokumente`), apiClient.get(`${base.value}/spuren`)])
    dokumente.value = d.data.dokumente || []
    spuren.value = s.data.spuren || []
    auswahl.value = auswahl.value.filter(id => spuren.value.some(x => x.id === id))
  } catch (e) { error.value = fehler(e, 'Spuren konnten nicht geladen werden') }
}
onMounted(laden)
watch(() => props.projekt, () => { verwerfenImport(); befund.value = null; laden() })

function onDatei(ev: Event) {
  datei.value = (ev.target as HTMLInputElement).files?.[0] || null
  if (datei.value) dokWahl.value = 0
}

function vorschauSetzen(liste: any[], warn: string[] = []) {
  vorschau.value = liste.map(v => ({ ...v, _wahl: true, _offen: false }))
  warnungen.value = warn
}

async function einlesen() {
  busy.value = true; error.value = ''
  verwerfenImport(false)
  try {
    let r
    if (datei.value) {
      const fd = new FormData(); fd.append('file', datei.value)
      r = await apiClient.post(`${base.value}/spuren/import`, fd, { headers: { 'Content-Type': 'multipart/form-data' } })
    } else {
      r = await apiClient.post(`${base.value}/spuren/import`, { dok_id: dokWahl.value })
    }
    imp.value = r.data
    if (r.data.format !== 'pdf') vorschauSetzen(r.data.vorschau || [], r.data.warnungen || [])
    datei.value = null; if (dateiFeld.value) dateiFeld.value.value = ''
    await laden()
  } catch (e) { error.value = fehler(e, 'Bericht konnte nicht eingelesen werden') } finally { busy.value = false }
}

function verwerfenImport(alles = true) {
  vorschau.value = []; warnungen.value = []; antwortVorschau.value = ''
  pdfWeg.value = ''; gesammelt.value = []; aktTeil.value = 1; prompt.value = ''; antworten.value = []
  if (alles) imp.value = null
}

function startDirekt() { gesammelt.value = []; aktTeil.value = 1; pdfWeg.value = 'direkt' }
function onTeilDone(p: any) {
  if (p.provider) kiProvider.value = p.provider
  gesammelt.value.push(p.vorschau || [])
  warnungen.value.push(...(p.warnungen || []).map((w: string) => `Teil ${aktTeil.value}: ${w}`))
  if (p.antwort_vorschau) antwortVorschau.value = antwortVorschau.value || p.antwort_vorschau
  if (aktTeil.value < (imp.value?.teile || 1)) { aktTeil.value += 1; return }
  const w = [...warnungen.value]
  vorschauSetzen(gesammelt.value.flat(), w)
  pdfWeg.value = ''
  if (!vorschau.value.length) imp.value = { ...imp.value, format: 'pdf-leer' }
}

async function ladePrompt(n: number) {
  aktTeil.value = n
  try {
    prompt.value = (await apiClient.post(`${base.value}/spuren/ki/prompt`, { dok_id: imp.value.dok_id, teil: n, prompt_zusatz: zusatz.value })).data.prompt
  } catch (e) { error.value = fehler(e, 'Prompt konnte nicht erzeugt werden') }
}
function startCopy() {
  antworten.value = Array.from({ length: imp.value?.teile || 1 }, () => '')
  pdfWeg.value = 'copy'; kiProvider.value = 'copy_paste'; ladePrompt(1)
}
async function parseCopy() {
  busy.value = true; error.value = ''
  try {
    const r = await apiClient.post(`${base.value}/spuren/ki/parse`, { antworten: antworten.value })
    vorschauSetzen(r.data.vorschau || [], r.data.warnungen || [])
    pdfWeg.value = ''
  } catch (e) { error.value = fehler(e, 'Antwort konnte nicht gelesen werden') } finally { busy.value = false }
}

function fuerServer(v: any) {
  // Der Zeitpunkt wird aus der (ggf. bearbeiteten) Originalangabe neu bestimmt.
  const { _wahl, _offen, mit_zeitzone, ...rest } = v
  void _wahl; void _offen; void mit_zeitzone
  return { ...rest, zeitpunkt: '' }
}

async function uebernehmen() {
  busy.value = true; error.value = ''
  try {
    const herkunft = imp.value.format === 'json' ? 'json' : imp.value.format === 'csv' ? 'csv' : 'pdf-ki'
    const liste = gewaehltVorschau.value.map(v => fuerServer({
      ...v, beweisfrage_id: vorschauFrage.value ?? v.beweisfrage_id ?? null }))
    await apiClient.post(`${base.value}/spuren`, {
      spuren: liste, dok_id: imp.value.dok_id, asset_id: imp.value.asset_id, herkunft, provider: kiProvider.value })
    verwerfenImport()
    await laden()
  } catch (e) { error.value = fehler(e, 'Spuren konnten nicht übernommen werden') } finally { busy.value = false }
}

function neueSpur() {
  neu.value = { art: 'feststellung', titel: '', beschreibung: '', zeitpunkt_roh: '', akteur: '', quelle: '',
                fundstelle: '', werkzeug_name: '', werkzeug_version: '', konfidenz: '', vorbehalt: '',
                hash_wert: '', beweisfrage_id: null }
}
async function speichereNeu() {
  try {
    await apiClient.post(`${base.value}/spuren`, { spuren: [fuerServer(neu.value)], herkunft: 'manuell' })
    neu.value = null; await laden()
  } catch (e) { error.value = fehler(e, 'Spur konnte nicht gespeichert werden') }
}

function bearbeite(s: any) { edit.value = edit.value?.id === s.id ? null : { ...s } }
async function aendere(id: number, daten: any) {
  try { await apiClient.put(`${base.value}/spuren/${id}`, daten); await laden() }
  catch (e) { error.value = fehler(e, 'Spur konnte nicht geändert werden') }
}
async function speichereEdit() {
  const { id, ...rest } = edit.value
  await aendere(id, fuerServer(rest)); edit.value = null
}
async function verwerfe(s: any) {
  const grund = window.prompt('Warum ist diese Spur nicht verwertbar? (wird festgehalten)')
  if (grund === null) return
  if (!grund.trim()) { error.value = 'Bitte eine Begründung angeben.'; return }
  await aendere(s.id, { status: 'verworfen', status_grund: grund.trim() })
  auswahl.value = auswahl.value.filter(x => x !== s.id)
}
async function loesche(s: any) {
  if (!window.confirm(`Spur „${s.titel}“ löschen?`)) return
  try { await apiClient.delete(`${base.value}/spuren/${s.id}`); await laden() }
  catch (e) { error.value = fehler(e, 'Spur konnte nicht gelöscht werden') }
}

async function entwurf() {
  busy.value = true; error.value = ''
  try {
    const r = await apiClient.post(`${base.value}/spuren/befund-entwurf`, { ids: auswahl.value })
    befund.value = { ...r.data, weitere_beweisfrage_ids: [] }
    await nextTick()
    document.getElementById('fo-befund-entwurf')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  } catch (e) { error.value = fehler(e, 'Entwurf konnte nicht gebildet werden') } finally { busy.value = false }
}
async function befundSpeichern() {
  busy.value = true; error.value = ''
  try {
    const { spur_ids, ...b } = befund.value
    await apiClient.post(`${base.value}/spuren/befund`, { spur_ids, befund: b })
    befund.value = null; auswahl.value = []
    await laden()
    emit('befunde-geaendert')
  } catch (e) { error.value = fehler(e, 'Befund konnte nicht gespeichert werden') } finally { busy.value = false }
}
</script>

<style scoped src="./forensik.css"></style>
