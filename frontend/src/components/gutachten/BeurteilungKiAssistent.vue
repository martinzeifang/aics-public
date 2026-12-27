<!--
  #2311/#2312 — KI-Assistent an einer Beurteilung bzw. Beweisfrage.

  Drei Zwecke, ein Ablauf: bestätigen → Vorschlag → der Sachverständige
  überarbeitet und übernimmt ihn ins FORMULARFELD. Gespeichert wird hier nichts;
  das tut erst „Speichern“ an der Beurteilung.

  Gerichtsgutachten: Rechtliche Anknüpfungspunkte haben bewusst keinen Weg in
  das Gutachten (§§ 404a, 407a ZPO) — sie stehen nur hier im Dialog.
  Logikprüfung: Die formale Vorprüfung läuft sofort und ohne KI.
-->
<template>
  <ModalRahmen :titel="TITEL[zweck]" breite="voll" :hintergrund-schliesst="false" @close="emit('close')">
    <template #inhalt>
      <FehlerHinweis :text="error" @close="error = ''" />
      <p v-if="rtHinweis" class="warn">⚠ {{ rtHinweis }}</p>
      <details v-if="antwortVorschau" class="roh"><summary>Antwort der KI ansehen</summary><pre>{{ antwortVorschau }}</pre></details>

      <div class="ki-hinweis">
        <template v-if="zweck === 'kausalitaet'">Die KI leitet aus Soll, Ist und den verknüpften Befunden eine
          <strong>technische</strong> Ursache-Wirkungs-Kette ab. Was die Befunde nicht tragen, nennt sie als offen.</template>
        <template v-else-if="zweck === 'rechtlich' && privat">Vorschlag für eine rechtliche Einordnung im
          <strong>Privatgutachten</strong>. Der Text trägt immer den Hinweis, dass er keine Rechtsdienstleistung (RDG) ist.</template>
        <template v-else-if="zweck === 'rechtlich'"><strong>Gerichtsgutachten:</strong> Rechtsfragen beantwortet das Gericht
          (§§ 404a, 407a ZPO). Übernehmen lässt sich deshalb nur eine Würdigung aus informationstechnischer Sicht. Rechtliche
          Anknüpfungspunkte sehen nur Sie.</template>
        <template v-else>Geprüft wird {{ umfang === 'beweisfrage' ? 'die Kette Frage → Befunde → Beurteilungen → Antwort (gespeicherter Stand)'
          : 'die Kette Norm → Soll → Ist → Kausalität → Würdigung gegen die verknüpften Befunde' }}.
          Einfache Korrekturen übernehmen Sie mit einem Klick; fehlt etwas, formuliert die KI sie mit Ihrer Angabe.
          {{ imFormular ? 'Übernommenes steht im Formular, gespeichert wird erst mit der Beurteilung.' : 'Übernommenes wird sofort gespeichert.' }}</template>
      </div>
      <p v-if="zweck !== 'logik' || umfang === 'beurteilung'" class="muted">
        Verknüpfte Befunde: {{ befundNrn || 'keine — ohne Befunde bleibt der Vorschlag ohne Grundlage' }}</p>

      <section v-if="zweck === 'logik' && vorpruefung" class="block">
        <h4>Formale Prüfung (ohne KI)</h4>
        <p v-if="!vorpruefung.length" class="ok">✓ Keine formalen Lücken gefunden.</p>
        <LogikHinweise v-else :hinweise="vorpruefung" v-bind="hinweisProps" @uebernommen="onUebernommen" @oeffnen="(a, id) => emit('oeffnen', a, id)" />
      </section>

      <section v-if="zweck === 'logik' && step === 'wahl' && letzter" class="block">
        <h4>Letzte KI-Prüfung · {{ datum(letzter.am) }}</h4>
        <p :class="letzter.ergebnis.schluessig ? 'ok' : 'warn'">{{ urteil(letzter.ergebnis) }}</p>
        <p v-if="letzter.unveraendert" class="muted">Der geprüfte Stand ist seither <strong>unverändert</strong>. Ein neuer Lauf
          prüft denselben Text; Ihre Entscheidungen unten gelten weiter.</p>
        <p v-else class="muted">Seither geändert — ein neuer Lauf prüft den aktuellen Stand und meldet Entschiedenes nicht wieder.</p>
        <details :open="letzter.unveraendert">
          <summary>{{ letzter.ergebnis.hinweise?.length || 0 }} Hinweise dieses Laufs</summary>
          <LogikHinweise :hinweise="letzter.ergebnis.hinweise || []" v-bind="hinweisProps" @uebernommen="onUebernommen" @oeffnen="(a, id) => emit('oeffnen', a, id)" />
        </details>
      </section>

      <section v-if="step === 'wahl'" class="wege">
        <div class="weg">
          <h4>⚡ Direkt mit KI</h4>
          <p v-if="provider === 'cloud'" class="warn">Der KI-Anbieter ist ein <strong>Cloud-Dienst</strong> — der Text verlässt die Organisation.</p>
          <p v-else-if="provider === 'on_prem'" class="muted">Der KI-Anbieter läuft lokal.</p>
          <label class="chk"><input type="checkbox" v-model="bestaetigt" /> Übermittlung an den KI-Provider bestätigen.</label>
          <PromptZusatzFeld v-model="zusatz" modul="gutachten" :projekt="projekt" :bereich="'beurteilung-' + zweck" />
          <button class="btn-primary" :disabled="!bestaetigt" @click="startDirekt">{{ zweck !== 'logik' ? 'Vorschlag erzeugen'
            : letzter?.unveraendert ? 'Trotzdem neu prüfen' : 'Logik prüfen lassen' }}</button>
        </div>
        <div class="weg">
          <h4>📋 Copy/Paste</h4>
          <p class="muted">Prompt in einem freigegebenen KI-Werkzeug ausführen, Antwort einfügen.</p>
          <button class="btn-secondary" :disabled="busy" @click="startCopy">Prompt anzeigen</button>
        </div>
      </section>

      <KiStreamView v-else-if="step === 'direkt'" :url="`/api${base}/stream`"
                    :body="{ ...koerper, confirmed: true, prompt_zusatz: zusatz }"
                    @done="onDone" @error="onStreamFehler" />

      <section v-else-if="step === 'copy'" class="block">
        <PromptAustausch v-model="antwort" :prompt="prompt" :nummeriert="false" platzhalter="{ … }" />
        <div class="rechts"><button class="btn-primary" :disabled="!antwort.trim() || busy" @click="auswerten">Vorschlag anzeigen</button></div>
      </section>

      <section v-else-if="step === 'ergebnis' && ergebnis" class="block">
        <p v-if="unbekannt.length" class="warn">⚠ Die KI nannte Nummern, die nicht zur Grundlage gehören: {{ unbekannt.join(', ') }} — Bezug entfernt.</p>

        <template v-if="zweck === 'logik'">
          <h4>Prüfung durch die KI</h4>
          <p :class="ergebnis.schluessig ? 'ok' : 'warn'">{{ urteil(ergebnis) }}</p>
          <p v-if="ergebnis.gesamt">{{ ergebnis.gesamt }}</p>
          <p v-if="!ergebnis.hinweise.length" class="muted">Die KI meldet keine Lücken oder Widersprüche. Das ersetzt Ihre Prüfung nicht.</p>
          <LogikHinweise v-if="wesentliche.length" :hinweise="wesentliche" v-bind="hinweisProps" @uebernommen="onUebernommen" @oeffnen="(a, id) => emit('oeffnen', a, id)" />
          <details v-if="redaktionelle.length" :open="!wesentliche.length">
            <summary>{{ redaktionelle.length }} redaktionelle Anmerkung(en) — optional, halten die Prüfung nicht offen</summary>
            <LogikHinweise :hinweise="redaktionelle" v-bind="hinweisProps" @uebernommen="onUebernommen" @oeffnen="(a, id) => emit('oeffnen', a, id)" />
          </details>
          <details v-if="ergebnis.unterdrueckt?.length" class="muted">
            <summary>{{ ergebnis.unterdrueckt.length }} Punkt(e) nicht erneut gezeigt — bereits entschieden</summary>
            <ul><li v-for="(u, i) in ergebnis.unterdrueckt" :key="i">{{ u.stelle }}: {{ u.beschreibung }} <em>({{ u.grund }})</em></li></ul>
          </details>
          <p v-if="ergebnis.verlauf === false" class="muted">Die Beurteilung ist noch nicht gespeichert — Entscheidungen
            zu den Hinweisen lassen sich erst nach dem Speichern festhalten.</p>
        </template>

        <template v-else>
          <div class="ki-hinweis">🤖 <strong>Vorschlag der KI</strong> — prüfen und überarbeiten. „Übernehmen“ setzt den Text ins
            Formular; gespeichert wird erst mit der Beurteilung.</div>
          <RichEditor v-model="text" min-height="160px" />
          <div v-if="ergebnis.lint?.length" class="warn">
            <strong>Sprachprüfung des KI-Vorschlags:</strong>
            <ul><li v-for="(h, i) in ergebnis.lint" :key="i">„{{ h.term }}“ → {{ h.vorschlag }}</li></ul>
          </div>
          <div v-if="ergebnis.offen?.length">
            <h4>Offen / nicht belegt</h4>
            <ul><li v-for="(o, i) in ergebnis.offen" :key="i">{{ o }}</li></ul>
          </div>
          <div v-if="ergebnis.anknuepfungspunkte?.length">
            <h4>{{ privat ? 'Rechtsgrundlagen' : 'Rechtliche Anknüpfungspunkte — nur für Sie, nicht Teil des Gutachtens' }}</h4>
            <ul>
              <li v-for="(p, i) in ergebnis.anknuepfungspunkte" :key="i">
                <strong>{{ p.rechtsgrundlage || '—' }}</strong> {{ p.fundstelle }}
                <span :class="p.fundstelle_belegt ? 'ok' : 'warn'">{{ p.fundstelle_belegt ? '✓ im hinterlegten Rechtstext gefunden' : '⚠ nicht belegt — bitte nachschlagen' }}</span>
                <div v-if="p.anforderung">Anforderung: {{ p.anforderung }}</div>
                <div v-if="p.tatsache">Tatsache: {{ p.tatsache }}</div>
                <div v-if="p.befunde.length" class="muted">Befunde: {{ p.befunde.join(', ') }}</div>
              </li>
            </ul>
            <label v-if="ergebnis.anknuepfungspunkte_uebernehmbar" class="chk">
              <input type="checkbox" v-model="mitGrundlagen" /> Rechtsgrundlagen als Liste mit übernehmen</label>
          </div>
        </template>
      </section>
    </template>

    <template #fuss>
      <button v-if="step !== 'wahl'" class="btn-secondary" @click="zurueck">← Zurück</button>
      <button class="btn-secondary" @click="emit('close')">Schließen</button>
      <button v-if="step === 'ergebnis' && zweck !== 'logik'" class="btn-primary" @click="uebernehmen">
        {{ feldBelegt ? 'Übernehmen (ersetzt den Feldinhalt)' : 'Übernehmen' }}</button>
    </template>
  </ModalRahmen>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import apiClient from '../../api/client'
import ModalRahmen from '../shared/ModalRahmen.vue'
import FehlerHinweis from '../shared/FehlerHinweis.vue'
import KiStreamView from '../shared/KiStreamView.vue'
import PromptAustausch from '../shared/PromptAustausch.vue'
import PromptZusatzFeld from '../shared/PromptZusatzFeld.vue'
import RichEditor from '../RichEditor.vue'
import LogikHinweise from './LogikHinweise.vue'

type Zweck = 'kausalitaet' | 'rechtlich' | 'logik'
const TITEL: Record<Zweck, string> = {
  kausalitaet: '🔗 Kausalität aus Soll und Ist ableiten',
  rechtlich: '⚖ Rechtliche Einordnung vorschlagen',
  logik: '🧠 Gesamtlogik prüfen',
}

const props = withDefaults(defineProps<{
  projekt: string
  zweck: Zweck
  umfang?: 'beurteilung' | 'beweisfrage'
  /** Beurteilung, wie sie im Formular steht (auch ungespeichert) */
  entwurf?: any
  /** true = Eintrag aus der Liste: geprüft und geändert wird der gespeicherte Stand */
  gespeichert?: boolean
  beweisfrageId?: number | null
  befunde?: any[]
  privat?: boolean
}>(), { umfang: 'beurteilung', entwurf: () => ({}), beweisfrageId: null, befunde: () => [], privat: false, gespeichert: false })
const emit = defineEmits<{ close: []; uebernehmen: [html: string]; korrigiert: [ergebnis: any]; oeffnen: [art: any, id: number] }>()
const imFormular = computed(() => props.umfang === 'beurteilung' && !props.gespeichert)
const hinweisProps = computed(() => ({ projekt: props.projekt, entwurf: imFormular.value ? props.entwurf : null, anbieter: provider.value }))

const base = computed(() => `/gutachten/gerichts/${encodeURIComponent(props.projekt)}/beurteilung-ki/${props.zweck}`)
const step = ref<'wahl' | 'direkt' | 'copy' | 'ergebnis'>('wahl')
const error = ref('')
const busy = ref(false)
const provider = ref<'' | 'on_prem' | 'cloud'>('')
const bestaetigt = ref(false)
const zusatz = ref('')
const prompt = ref('')
const antwort = ref('')
const antwortVorschau = ref('')
const ergebnis = ref<any>(null)
const rtHinweis = ref('')
const vorpruefung = ref<any[] | null>(null)
const letzter = ref<any>(null)
const text = ref('')
const mitGrundlagen = ref(false)

const koerper = computed(() => props.umfang === 'beweisfrage'
  ? { umfang: 'beweisfrage', beweisfrage_id: props.beweisfrageId }
  : { umfang: 'beurteilung', beurteilung_id: props.gespeichert ? props.entwurf.id : undefined,
      ziel_id: props.entwurf.id || undefined, nr: props.entwurf.nr, titel: props.entwurf.titel, norm_referenz: props.entwurf.norm_referenz,
      soll_text: props.entwurf.soll_text, ist_text: props.entwurf.ist_text,
      kausalitaet_text: props.entwurf.kausalitaet_text, bewertung_text: props.entwurf.bewertung_text,
      befund_ids: props.entwurf.befund_ids || [] })
const befundNrn = computed(() => (props.befunde || [])
  .filter((b: any) => (props.entwurf.befund_ids || []).includes(b.id)).map((b: any) => b.nr).join(', '))
const unbekannt = computed<string[]>(() => ergebnis.value?.unbekannte_befunde || ergebnis.value?.unbekannte_bezuege || [])
const feldBelegt = computed(() => {
  const h = props.zweck === 'kausalitaet' ? props.entwurf.kausalitaet_text : props.entwurf.bewertung_text
  return !!String(h || '').replace(/<[^>]+>/g, '').trim()
})
const fehler = (e: any, fallback: string) => e?.response?.data?.error || fallback
// #2316: Nur wesentliche Hinweise halten die Prüfung offen.
const wesentliche = computed<any[]>(() => (ergebnis.value?.hinweise || []).filter((h: any) => h.gewicht !== 'redaktionell'))
const redaktionelle = computed<any[]>(() => (ergebnis.value?.hinweise || []).filter((h: any) => h.gewicht === 'redaktionell'))
function urteil(e: any): string {
  const n = (e?.hinweise || []).filter((h: any) => h.gewicht !== 'redaktionell').length
  return e?.schluessig ? '✓ Schlüssig — keine wesentlichen Mängel.' : `⚠ ${n} wesentliche(r) Hinweis(e) offen.`
}
const datum = (s: string) => { const d = new Date(String(s || '').replace(' ', 'T')); return isNaN(+d) ? String(s || '') : d.toLocaleString('de-DE') }

onMounted(async () => {
  try {
    provider.value = (await apiClient.get('/ai/provider-status')).data?.provider === 'cloud' ? 'cloud' : 'on_prem'
  } catch { provider.value = '' }
  if (props.zweck === 'logik') await ladeVorpruefung()
})
async function ladeVorpruefung() {
  try {
    const d = (await apiClient.post(`${base.value}/vorpruefung`, koerper.value)).data
    vorpruefung.value = d.vorpruefung
    letzter.value = d.letzter_lauf || null
  }
  catch (e) { error.value = fehler(e, 'Formale Prüfung fehlgeschlagen') }
}
async function onUebernommen(d: any) {
  emit('korrigiert', d)
  await nextTick()                 // Formularstand ist jetzt der neue
  await ladeVorpruefung()
}

function startDirekt() { error.value = ''; antwortVorschau.value = ''; step.value = 'direkt' }
function zurueck() { step.value = 'wahl'; rtHinweis.value = ''; error.value = ''; antwortVorschau.value = '' }
function zeige(e: any) {
  ergebnis.value = e
  rtHinweis.value = e.rechtstexte_hinweis || ''
  text.value = e.html || ''
  mitGrundlagen.value = false
  step.value = 'ergebnis'
}
// Der Fehlertext lebt außerhalb des Streams (#1839): Der Schrittwechsel baut ihn ab.
function onStreamFehler(m: string) { error.value = m; step.value = 'wahl' }
function onDone(p: any) {
  if (p?.ergebnis) return zeige(p.ergebnis)
  error.value = p?.fehler || p?.error || 'Die KI lieferte kein Ergebnis.'
  antwortVorschau.value = p?.antwort_vorschau || ''
  step.value = 'wahl'
}
async function startCopy() {
  busy.value = true; error.value = ''
  try {
    const d = (await apiClient.post(`${base.value}/prompt`, { ...koerper.value, prompt_zusatz: zusatz.value })).data
    prompt.value = d.prompt; rtHinweis.value = d.rechtstexte_hinweis || ''
    antwort.value = ''; step.value = 'copy'
  } catch (e) { error.value = fehler(e, 'Prompt konnte nicht geladen werden') } finally { busy.value = false }
}
async function auswerten() {
  busy.value = true; error.value = ''
  try { zeige((await apiClient.post(`${base.value}/parse`, { ...koerper.value, antwort: antwort.value })).data) }
  catch (e) { error.value = fehler(e, 'Antwort konnte nicht gelesen werden') } finally { busy.value = false }
}

// Modelltext ist Daten, kein Markup.
const esc = (s: string) => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
function uebernehmen() {
  let html = text.value
  if (mitGrundlagen.value && ergebnis.value.anknuepfungspunkte_uebernehmbar) {
    html += '<ul>' + ergebnis.value.anknuepfungspunkte.map((p: any) =>
      `<li><p>${esc([[p.rechtsgrundlage, p.fundstelle].filter(Boolean).join(', '), p.anforderung, p.tatsache]
        .filter(Boolean).join(' — '))}</p></li>`).join('') + '</ul>'
  }
  emit('uebernehmen', html)
}
</script>

<style scoped>
.ki-hinweis { background: #e3f2fd; border: 1px solid #bbdefb; border-radius: 8px; padding: 8px 12px; font-size: 13px; margin-bottom: 8px; }
.block { display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; }
ul { margin: 4px 0; padding-left: 20px; font-size: 13px; }
h4 { margin: 8px 0 4px; color: #1565c0; }
.wege { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; }
.weg { border: 1px solid #e0e0e0; border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; gap: 8px; }
.muted { color: #607d8b; font-size: 13px; margin: 0; }
.warn { color: #e65100; font-size: 13px; margin: 0; }
.ok { color: #2e7d32; font-size: 13px; margin: 0; }
.chk { font-size: 13px; display: flex; gap: 6px; align-items: flex-start; }
.rechts { display: flex; justify-content: flex-end; }
.roh pre { white-space: pre-wrap; font-size: 12px; max-height: 260px; overflow: auto; }
</style>
