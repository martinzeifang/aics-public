<!--
  #2314 — eine Korrektur aus der Logik- oder Nachvollziehbarkeitsprüfung.

  Fertiger, belegter Wortlaut: vorher/nachher ansehen und übernehmen. Alles
  andere (offene Angabe, Textstelle nicht gefunden, kein Wortlaut): „Korrektur
  formulieren“ nimmt den Hinweis und die Angabe des Sachverständigen in einen
  Prompt auf; heraus kommt wieder eine Korrektur derselben Form.

  Ob etwas direkt übernehmbar ist, entscheidet der Server (gutachten/korrektur.py).
  Mit Ziel-ID wird genau ein Feld gespeichert, ohne ID geht der Text ins Formular.
-->
<template>
  <div class="kb">
    <p v-if="k.uebernommen" class="ok">✓ {{ k.ziel?.id ? 'Übernommen und gespeichert' : 'Ins Formular übernommen' }} ({{ k.label }})</p>
    <template v-else>
      <FehlerHinweis :text="error" @close="error = ''" />
      <details v-if="vorschau"><summary>Antwort der KI ansehen</summary><pre>{{ vorschau }}</pre></details>
      <template v-if="k.art">
        <strong>Korrektur: {{ k.label }}</strong>
        <div v-if="k.alt" class="alt">− {{ k.alt }}</div>
        <div v-if="!anpassen" class="neu">{{ k.neu ? '+ ' + k.neu : 'Stelle streichen' }}</div>
        <textarea v-else v-model="text" rows="4" :aria-label="'Neuer Wortlaut'"></textarea>
      </template>
      <p v-if="k.hindernis && !anpassen" class="warn">{{ k.art ? 'Nicht direkt übernehmbar: ' : '' }}{{ k.hindernis }}</p>

      <div v-if="!offen" class="zeile">
        <button v-if="k.direkt || anpassen" class="btn-primary" :disabled="busy" @click="uebernehmen">✓ Übernehmen</button>
        <button v-if="k.art && !anpassen" class="btn-secondary" @click="text = k.neu; anpassen = true">✎ Anpassen</button>
        <button v-if="anpassen" class="btn-secondary" @click="anpassen = false">Abbrechen</button>
        <button v-else-if="!k.direkt" class="btn-secondary" @click="oeffnen">🧩 Korrektur formulieren</button>
      </div>

      <div v-else class="formulieren">
        <label v-if="k.optionen?.length">Zu änderndes Feld
          <select v-model.number="wahl"><option v-for="(o, i) in k.optionen" :key="i" :value="i">{{ o.label }}</option></select></label>
        <label>Ihre Angabe dazu (fehlende Tatsache, Quelle, Richtung)
          <textarea v-model="angabe" rows="3" :disabled="!!weg"></textarea></label>
        <template v-if="!weg">
          <p v-if="anbieter === 'cloud'" class="warn">Der KI-Anbieter ist ein <strong>Cloud-Dienst</strong> — der Text verlässt die Organisation.</p>
          <label class="chk"><input type="checkbox" v-model="bestaetigt" /> Übermittlung an den KI-Provider bestätigen.</label>
          <div class="zeile">
            <button class="btn-primary" :disabled="!bestaetigt" @click="error = ''; weg = 'direkt'">⚡ Formulieren lassen</button>
            <button class="btn-secondary" :disabled="busy" @click="ladePrompt">📋 Prompt anzeigen</button>
            <button class="btn-secondary" @click="offen = false">Abbrechen</button>
          </div>
        </template>
        <KiStreamView v-else-if="weg === 'direkt'" :url="`/api${base}/stream`" :body="{ ...koerper, confirmed: true }"
                      @done="onDone" @error="(m: string) => { error = m; weg = '' }" />
        <template v-else>
          <PromptAustausch v-model="antwort" :prompt="prompt" :nummeriert="false" platzhalter="{ … }" />
          <div class="zeile"><button class="btn-primary" :disabled="!antwort.trim() || busy" @click="auswerten">Korrektur anzeigen</button>
            <button class="btn-secondary" @click="weg = ''">Zurück</button></div>
        </template>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import apiClient from '../../api/client'
import FehlerHinweis from '../shared/FehlerHinweis.vue'
import KiStreamView from '../shared/KiStreamView.vue'
import PromptAustausch from '../shared/PromptAustausch.vue'

const props = withDefaults(defineProps<{
  projekt: string
  /** Korrektur vom Server; wird hier fortgeschrieben (Wortlaut, „übernommen“) */
  korrektur: any
  problem?: string
  vorschlag?: string
  /** Formularstand, wenn die Beurteilung noch nicht gespeichert ist */
  entwurf?: any
  anbieter?: string
}>(), { problem: '', vorschlag: '', entwurf: null, anbieter: '' })
/** Antwort des Servers: ziel, spalte, inhalt, vorher, befund_ids, gespeichert */
const emit = defineEmits<{ uebernommen: [ergebnis: any] }>()

const k = computed(() => props.korrektur)
const base = computed(() => `/gutachten/gerichts/${encodeURIComponent(props.projekt)}/korrektur`)
const offen = ref(false)
const weg = ref<'' | 'direkt' | 'copy'>('')
const wahl = ref(0)
const angabe = ref('')
const bestaetigt = ref(false)
const anpassen = ref(false)
const text = ref('')
const prompt = ref('')
const antwort = ref('')
const vorschau = ref('')
const error = ref('')
const busy = ref(false)
const fehler = (e: any, fallback: string) => e?.response?.data?.error || fallback

const koerper = computed(() => {
  const z = k.value.ziel ? k.value : k.value.optionen?.[wahl.value] || {}
  return { ziel: z.ziel, feld: z.feld, befund_id: k.value.befund_id, entwurf: props.entwurf || undefined,
    problem: props.problem, vorschlag: props.vorschlag, angabe: angabe.value }
})

function oeffnen() { offen.value = true; weg.value = ''; error.value = '' }
function zeige(neu: any) {
  Object.assign(props.korrektur, neu)       // befund_id und optionen bleiben erhalten
  offen.value = false; weg.value = ''; antwort.value = ''
}
function onDone(p: any) {
  if (p?.ergebnis) return zeige(p.ergebnis)
  error.value = p?.fehler || p?.error || 'Die KI lieferte kein Ergebnis.'
  vorschau.value = p?.antwort_vorschau || ''
  weg.value = ''
}
async function ladePrompt() {
  busy.value = true; error.value = ''
  try { prompt.value = (await apiClient.post(`${base.value}/prompt`, koerper.value)).data.prompt; weg.value = 'copy' }
  catch (e) { error.value = fehler(e, 'Prompt konnte nicht geladen werden') } finally { busy.value = false }
}
async function auswerten() {
  busy.value = true; error.value = ''
  try { zeige((await apiClient.post(`${base.value}/parse`, { ...koerper.value, antwort: antwort.value })).data) }
  catch (e) { error.value = fehler(e, 'Antwort konnte nicht gelesen werden') } finally { busy.value = false }
}
async function uebernehmen() {
  busy.value = true; error.value = ''
  try {
    const d = (await apiClient.post(`${base.value}/uebernehmen`, { ...koerper.value, art: k.value.art, alt: k.value.alt,
      neu: anpassen.value ? text.value : k.value.neu, bearbeitet: anpassen.value && text.value !== k.value.neu,
      provider: props.anbieter })).data
    props.korrektur.uebernommen = true
    emit('uebernommen', d)
  } catch (e) { error.value = fehler(e, 'Korrektur konnte nicht übernommen werden') } finally { busy.value = false }
}
</script>

<style scoped>
.kb { border: 1px dashed #90caf9; border-radius: 6px; background: #fff; padding: 6px 10px; margin-top: 4px; display: flex; flex-direction: column; gap: 6px; font-size: 13px; }
.kb p { margin: 0; }
.alt { background: #ffebee; color: #b71c1c; padding: 2px 8px; white-space: pre-wrap; }
.neu { background: #e8f5e9; color: #1b5e20; padding: 2px 8px; white-space: pre-wrap; }
.zeile { display: flex; flex-wrap: wrap; gap: 8px; }
.formulieren, .formulieren label { display: flex; flex-direction: column; gap: 6px; }
.formulieren .chk { flex-direction: row; align-items: center; }
textarea { width: 100%; resize: vertical; }
.warn { color: #e65100; }
.ok { color: #2e7d32; }
pre { white-space: pre-wrap; font-size: 12px; max-height: 260px; overflow: auto; }
</style>
