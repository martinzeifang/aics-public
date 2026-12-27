<template>
  <div class="fo">
    <h4>🕒 Zeitleiste</h4>
    <p class="einleitung">
      Alle Spuren mit Zeitpunkt und die Dateisystem-Zeitstempel (MACB) in einer Reihenfolge. Die
      Zeitleiste wird bei jedem Öffnen aus den Spuren gerechnet. Ändern Sie eine Spur, ändert sich die
      Zeitleiste mit. Zeiten ohne Zeitzone werden nicht als UTC behandelt, sondern gekennzeichnet.
    </p>
    <FehlerHinweis v-if="error" :text="error" @close="error = ''" />
    <p v-if="daten.ohne_zeitzone" class="warnung">
      {{ daten.ohne_zeitzone }} Eintrag/Einträge ohne Zeitzone. Ihre Einordnung zu UTC-Zeiten ist
      unsicher; bitte die Zeitzone der Quelle klären.</p>
    <p v-if="daten.ereignisse_ohne_zeit" class="hinweis">
      {{ daten.ereignisse_ohne_zeit }} Ereignis(se) ohne lesbaren Zeitpunkt stehen nur in der Spurenliste.</p>

    <section class="karte">
      <div class="kopf">Ereignisse <span class="zaehler">({{ gefiltert.length }})</span>
        <span class="rechts">
          <label class="zeile"><input type="checkbox" v-model="mitMacb" /> MACB-Zeitstempel</label>
          <input v-model="suche" :placeholder="$t('gutachten.forensik.zeitleisteSuche')" :aria-label="$t('gutachten.forensik.zeitleisteDurchsuchen')" />
        </span>
      </div>
      <p v-if="!gefiltert.length" class="leer">Noch keine datierten Spuren. Spuren entstehen im Reiter
        „📥 Spuren &amp; Berichte“.</p>
      <ol v-else class="zl">
        <template v-for="(e, i) in gefiltert" :key="i">
          <li v-if="i === 0 || tag(e) !== tag(gefiltert[i - 1])" class="zl-tag">{{ tag(e) }}</li>
          <li :class="['zl-e', 'zl-' + e.art]">
            <span class="zl-zeit">{{ uhr(e) }}</span>
            <span :class="['art', 'art-' + e.art]">{{ e.art === 'macb' ? 'MACB' : (SPUR_ARTEN[e.art] || e.art) }}</span>
            <span class="zl-text">
              <strong>{{ e.titel }}</strong>
              <small>{{ [e.akteur, e.quelle, e.fundstelle && 'Fundstelle ' + e.fundstelle].filter(Boolean).join(' · ') }}</small>
              <small v-if="e.vorbehalt" class="vorbehalt">⚠ {{ e.vorbehalt }}</small>
              <small v-if="!e.mit_zeitzone" class="vorbehalt">ohne Zeitzone: „{{ e.zeitpunkt_roh }}“</small>
            </span>
            <span v-if="e.befund_id" class="chip dafuer" :title="$t('gutachten.forensik.grundlageBefund')">Befund</span>
            <button v-if="e.herkunft === 'macb'" class="btn-link" :title="$t('gutachten.forensik.macbLoeschen')" @click="loescheMacb(e.macb_id)">🗑</button>
          </li>
        </template>
      </ol>
    </section>

    <section class="karte">
      <div class="kopf">MACB-Zeitstempel einer Datei erfassen</div>
      <p class="hinweis">Modified · Accessed · Changed (Metadaten) · Born. Sind drei oder mehr Stempel
        identisch, wird ein Timestomping-Verdacht angezeigt.</p>
      <div class="raster">
        <label class="feld breit">Pfad <input v-model="macb.datei_pfad" placeholder="C:\Users\…\datei.docx" /></label>
        <label class="feld">M (geändert) <input v-model="macb.modified_at" placeholder="2026-03-02T08:15:00Z" /></label>
        <label class="feld">A (zugegriffen) <input v-model="macb.accessed_at" /></label>
        <label class="feld">C (Metadaten) <input v-model="macb.changed_at" /></label>
        <label class="feld">B (erzeugt) <input v-model="macb.born_at" /></label>
      </div>
      <div class="zeile ende">
        <button class="btn-primary" :disabled="!macb.datei_pfad.trim()" @click="speichereMacb">Hinzufügen</button>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import apiClient from '../../../api/client'
import FehlerHinweis from '../../shared/FehlerHinweis.vue'
import { SPUR_ARTEN } from './spurArten'

const props = defineProps<{ projekt: string }>()
const g = computed(() => `/gutachten/gerichts/${encodeURIComponent(props.projekt)}`)
const error = ref('')
const daten = ref<any>({ eintraege: [], ohne_zeitzone: 0, ereignisse_ohne_zeit: 0 })
const mitMacb = ref(true)
const suche = ref('')
const leer = () => ({ datei_pfad: '', modified_at: '', accessed_at: '', changed_at: '', born_at: '' })
const macb = reactive(leer())

const gefiltert = computed(() => {
  const q = suche.value.trim().toLowerCase()
  return (daten.value.eintraege || []).filter((e: any) =>
    (mitMacb.value || e.herkunft !== 'macb')
    && (!q || [e.titel, e.akteur, e.quelle, e.fundstelle].join(' ').toLowerCase().includes(q)))
})
const tag = (e: any) => String(e.zeitpunkt || '').slice(0, 10)
const uhr = (e: any) => {
  const z = String(e.zeitpunkt || '')
  return z.length > 10 ? z.slice(11, 19) + (z.endsWith('Z') ? ' UTC' : '') : '—'
}

async function laden() {
  try { daten.value = (await apiClient.get(`${g.value}/zeitleiste`)).data }
  catch (e: any) { error.value = e?.response?.data?.error || 'Zeitleiste konnte nicht geladen werden' }
}
onMounted(laden)
watch(() => props.projekt, laden)

async function speichereMacb() {
  try {
    await apiClient.post(`${g.value}/macb`, { ...macb })
    Object.assign(macb, leer()); await laden()
  } catch (e: any) { error.value = e?.response?.data?.error || 'MACB-Eintrag konnte nicht gespeichert werden' }
}
async function loescheMacb(id: number) {
  if (!window.confirm('MACB-Eintrag löschen?')) return
  try { await apiClient.delete(`/gutachten/gerichts/macb/${id}`); await laden() }
  catch (e: any) { error.value = e?.response?.data?.error || 'MACB-Eintrag konnte nicht gelöscht werden' }
}
</script>

<style scoped src="./forensik.css"></style>
<style scoped>
.zl { list-style: none; margin: 0; padding: 0 0 0 4px; border-left: 2px solid #cfd8dc; }
.zl-tag { font-weight: 600; font-size: 13px; color: #37474f; margin: 12px 0 4px -6px; padding-left: 14px;
          position: relative; }
.zl-tag::before { content: ''; position: absolute; left: -1px; top: 5px; width: 10px; height: 10px;
                  border-radius: 50%; background: #546e7a; }
.zl-tag:first-child { margin-top: 0; }
.zl-e { display: flex; gap: 10px; align-items: flex-start; padding: 6px 8px 6px 14px; border-radius: 6px; }
.zl-e:hover { background: #f7faff; }
.zl-zeit { font-variant-numeric: tabular-nums; color: #455a64; white-space: nowrap; min-width: 96px; font-size: 13px; }
.zl-text { flex: 1; display: flex; flex-direction: column; gap: 2px; }
.zl-text small { color: #666; font-size: 12px; }
.zl-macb .zl-text strong { font-weight: 500; font-family: ui-monospace, monospace; font-size: 12px; }
</style>
