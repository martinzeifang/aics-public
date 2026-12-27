<!--
  #2272/#2273 — Befund- und Beurteilungs-VORSCHLÄGE aus einem Dokument
  (z. B. Forensik-Bericht) oder aus einem Compliance-Audit.

  Der Ablauf hat genau eine Speicherstelle: „✓ Übernehmen“ an einem einzelnen
  Entwurf, NACHDEM er hier bearbeitet werden konnte. KI-Lauf und Vorschau
  speichern nichts. Die Übernahme hält der Server mit Person fest
  (ki_herkunft, #1773); sie ist die fachliche Prüfung.

  Beurteilungen entstehen erst auf übernommenen Befunden (Schritt 2), ebenfalls
  nur als Vorschlag. Die Würdigung bleibt leer — sie schreibt der
  Sachverständige.
-->
<template>
  <ModalRahmen :titel="titel" breite="voll" :hintergrund-schliesst="false" @close="emit('close')">
    <template #inhalt>
      <FehlerHinweis :text="error" @close="error = ''" />
      <FehlerHinweis v-if="asservatHinweis" art="hinweis" :text="asservatHinweis" />

      <!-- 0. Audit: Quelle wählen -->
      <section v-if="step === 'audit'" class="va-block">
        <label class="lbl">Compliance-Audit
          <select v-model="audit.projekt" @change="ladeAuditFragen">
            <option value="">— wählen —</option>
            <option v-for="a in audit.liste" :key="a.name" :value="a.name">{{ a.name }}</option>
          </select>
        </label>
        <template v-if="audit.projekt">
          <label class="chk"><input type="checkbox" v-model="audit.einheitlich" @change="ladeAuditFragen" />
            Das Audit ist Teil dieses Gutachtenauftrags (einheitlicher Auftrag, keine Vorbefassung)</label>
          <div v-if="!audit.einheitlich && audit.vorbefassung" class="warn-box">
            <strong>Vorbefassung (§ 406 ZPO):</strong> {{ audit.vorbefassung.warning || 'Das Audit wurde in einem getrennten Auftrag erstellt.' }}
            <label class="chk"><input type="checkbox" v-model="audit.akzeptanz" />
              Ich habe die Vorbefassung geprüft und übernehme Ergebnisse dieses Audits bewusst.</label>
          </div>
          <p class="muted">Fragen auswählen, deren Ergebnisse als Anknüpfungstatsachen dienen sollen
            ({{ audit.gewaehlt.length }} von {{ audit.fragen.length }}):
            <button class="btn-link" @click="audit.gewaehlt = audit.fragen.filter(f => f.beantwortet).map(f => f.id)">nur beantwortete</button>
            <button class="btn-link" @click="audit.gewaehlt = []">keine</button></p>
          <div class="fragen-liste">
            <label v-for="f in audit.fragen" :key="f.id" class="chk frage" :class="{ offen: !f.beantwortet }">
              <input type="checkbox" :value="f.id" v-model="audit.gewaehlt" />
              <span><strong>{{ f.nr }}</strong> <small>{{ [f.framework, f.section_ref].filter(Boolean).join(' · ') }}</small>
                — {{ f.frage }}
                <small class="erf" :class="'e-' + (f.erfuellung || 'offen')">{{ f.erfuellung || 'offen' }}</small></span>
            </label>
          </div>
        </template>
      </section>

      <!-- 1. Beweisfrage + Weg -->
      <section v-else-if="step === 'wahl'" class="va-block">
        <p class="muted">Quelle: <strong>{{ quelleText }}</strong>
          <template v-if="teile > 1"> · wird in {{ teile }} Teilen ausgewertet</template></p>
        <BeweisfrageZuordnung v-if="fragen.length" :fragen="fragen" :haupt="haupt" :weitere="weitere"
                              nr="" :kapitel="4" @update:haupt="v => haupt = v" @update:weitere="v => weitere = v" />
        <p class="muted">Die Beweisfrage steuert, welche Tatsachen die KI heraussucht, und wird für
          übernommene Befunde vorbelegt (änderbar).</p>
        <div class="sens" :class="{ cloud: provider === 'cloud' }">
          <strong>Inhalte aus Gutachten sind vertraulich.</strong>
          <span v-if="provider === 'cloud'"> Der KI-Anbieter ist ein <strong>Cloud-Dienst</strong> — der Text verlässt die Organisation.</span>
          <span v-else-if="provider === 'on_prem'"> Der KI-Anbieter läuft <strong>lokal</strong>.</span>
        </div>
        <div class="wege">
          <div class="weg">
            <h4>⚡ Direkt mit KI</h4>
            <label class="chk"><input type="checkbox" v-model="bestaetigt" />
              Ich bestätige die Übermittlung der Quelle an den KI-Provider.</label>
            <PromptZusatzFeld v-model="zusatz" modul="gutachten" :projekt="projekt" bereich="vorschlaege" />
            <button class="btn-primary" :disabled="!bestaetigt" @click="startDirekt">Befunde vorschlagen lassen</button>
          </div>
          <div class="weg">
            <h4>📋 Copy/Paste</h4>
            <p class="muted">Prompt je Teil kopieren, in einem freigegebenen KI-Werkzeug ausführen, Antwort einfügen.</p>
            <button class="btn-secondary" @click="startCopy">Prompts anzeigen</button>
          </div>
        </div>
      </section>

      <!-- 2a. Direkt -->
      <section v-else-if="step === 'direkt'" class="va-block">
        <p class="fortschritt">Teil {{ aktTeil }} von {{ teile }}
          <span v-if="gesammelt.length"> · bisher {{ gesammelt.flat().length }} Vorschläge</span></p>
        <KiStreamView :key="'b' + aktTeil" :url="`/api${base}/befunde/stream`"
                      :body="{ quelle: quelleBody, beweisfrage_id: haupt, teil: aktTeil, confirmed: true, prompt_zusatz: zusatz }"
                      @done="onTeilDone" @error="(m: string) => { error = m }" />
      </section>

      <!-- 2b. Copy/Paste -->
      <section v-else-if="step === 'copy'" class="va-block">
        <div class="teil-tabs" v-if="teile > 1">
          <button v-for="n in teile" :key="n" :class="['teil-tab', { active: aktTeil === n, ok: !!antworten[n - 1]?.trim() }]"
                  @click="ladePrompt(n)">Teil {{ n }}</button>
        </div>
        <PromptAustausch v-model="antworten[aktTeil - 1]" :prompt="prompt"
                         :prompt-titel="`Prompt (Teil ${aktTeil})`" :antwort-titel="`KI-Antwort (JSON) für Teil ${aktTeil}`"
                         :nummeriert="false" platzhalter='{"befunde": [ … ]}' />
        <div class="row-end">
          <button class="btn-primary" :disabled="!antworten.some(a => a?.trim()) || busy" @click="parseCopy">Vorschläge anzeigen</button>
        </div>
      </section>

      <!-- 3. Befund-Vorschläge: einzeln bearbeiten und übernehmen -->
      <section v-else-if="step === 'befunde'" class="va-block">
        <div class="ki-hinweis">🤖 <strong>Vorschläge der KI</strong> — nichts davon ist gespeichert. Jeden Entwurf
          gegen die Quelle prüfen, bearbeiten und einzeln übernehmen. Übernommen wird mit Ihrem Namen.</div>
        <p v-for="w in warnungen" :key="w" class="warn">⚠️ {{ w }}</p>
        <!-- #2275: kompakt zusammengefasst — aber jede beantwortete Audit-Frage muss vorkommen -->
        <div v-if="nichtAbgedeckt.length" class="warn-box">
          <strong>Nicht abgedeckt:</strong> Audit-Frage {{ nichtAbgedeckt.join(', ') }} kommt in keinem
          Vorschlag vor. Bitte einen Vorschlag ergänzen oder die KI erneut laufen lassen.
        </div>
        <p v-else-if="quelle.art === 'audit' && befunde.length" class="ok-hinweis">
          ✓ Alle beantworteten Audit-Fragen sind in den Vorschlägen enthalten.</p>
        <template v-if="!befunde.length">
          <p v-if="verworfen" class="warn">⚠️ Die KI hat {{ roh }} Einträge geliefert, davon war keiner lesbar.</p>
          <p v-else class="muted">Die KI hat keine Befunde vorgeschlagen<template v-if="quelle.art === 'audit'"> —
            sind die ausgewählten Audit-Fragen beantwortet?</template><template v-else>, die für die gewählte
            Beweisfrage erheblich sind</template>.</p>
          <details v-if="antwortVorschau" class="roh">
            <summary>Antwort der KI anzeigen</summary>
            <pre>{{ antwortVorschau }}</pre>
          </details>
          <div class="row-end">
            <button class="btn-secondary" @click="step = 'wahl'">← Zurück und erneut versuchen</button>
          </div>
        </template>
        <article v-for="(v, i) in befunde" :key="i" class="vorschlag" :class="v._status">
          <header>
            <input v-model="v.titel" class="titel" :disabled="v._status !== 'offen'" />
            <span v-if="v._status === 'uebernommen'" class="pill ok">✓ übernommen</span>
            <span v-else-if="v._status === 'verworfen'" class="pill aus">verworfen</span>
          </header>
          <template v-if="v._status === 'offen'">
            <!-- #2276: beim Audit ist die Quelle das eingesehene Dokument, nicht das Audit -->
            <div v-if="quelle.art === 'audit'" class="beleg" :class="{ fehlt: v.beleg_fehlt || !v.dokument_belegt || v.nennt_audit }">
              <span v-if="v.beleg_fehlt">⚠ Keine Quelle: In den Antworten ist kein eingesehenes Dokument genannt — bitte im Text nachtragen</span>
              <span v-else-if="v.dokument_belegt">📄 Quelle: {{ v.dokument }}<template v-if="v.fundstelle">, {{ v.fundstelle }}</template> ✓ in den Antworten genannt</span>
              <span v-else>⚠ Quelle „{{ v.dokument }}“ steht so nicht in den Antworten — prüfen</span>
              <div v-if="v.nennt_audit">⚠ Der Text nennt das Audit oder den Fragebogen — bitte als Sachverhalt umformulieren</div>
              <div v-if="v.audit_fragen?.length" class="intern">fasst Fragen {{ v.audit_fragen.join(', ') }} zusammen (nur hier sichtbar)</div>
            </div>
            <div v-else class="beleg" :class="{ fehlt: !v.zitat_belegt }">
              <span v-if="v.zitat_belegt">✓ Zitat in der Quelle gefunden</span>
              <span v-else-if="v.zitat">⚠ Zitat nicht wörtlich in der Quelle gefunden — besonders sorgfältig prüfen</span>
              <span v-else>⚠ Kein Zitat angegeben — Fundstelle selbst prüfen</span>
              <span v-if="v.fundstelle"> · {{ v.fundstelle }}</span>
              <blockquote v-if="v.zitat">{{ v.zitat }}</blockquote>
            </div>
            <RichEditor v-model="v.beschreibung_text" min-height="120px" />
            <BeweisfrageZuordnung v-if="fragen.length" :fragen="fragen" :haupt="v.beweisfrage_id" :weitere="v.weitere_beweisfrage_ids"
                                  nr="" :kapitel="4" @update:haupt="x => v.beweisfrage_id = x" @update:weitere="x => v.weitere_beweisfrage_ids = x" />
            <div class="aktionen">
              <button class="btn-secondary" @click="v._status = 'verworfen'">✕ Verwerfen</button>
              <button class="btn-primary" :disabled="busy || !v.titel.trim()" @click="uebernehmeBefund(v)">✓ Übernehmen</button>
            </div>
          </template>
          <button v-else-if="v._status === 'verworfen'" class="btn-link" @click="v._status = 'offen'">wieder aufnehmen</button>
        </article>
      </section>

      <!-- 4. Beurteilungen -->
      <section v-else-if="step === 'beurt-wahl'" class="va-block">
        <template v-if="quelle.art === 'befunde'">
          <label v-if="fragen.length" class="lbl">Beweisfrage
            <select v-model="haupt" @change="waehleBefundeDerFrage">
              <option :value="null">— keine bestimmte —</option>
              <option v-for="f in fragen" :key="f.id" :value="f.id">{{ f.nr }}: {{ f.frage_text }}</option>
            </select>
          </label>
          <p v-if="!alleBefunde.length" class="warn">Es gibt noch keine Befunde. Beurteilungen brauchen Befunde als Grundlage.</p>
        </template>
        <p class="muted">Beurteilungs-Vorschläge auf Grundlage dieser Befunde:</p>
        <label v-for="b in befundAuswahlListe" :key="b.id" class="chk">
          <input type="checkbox" :value="b.id" v-model="beurtBefundIds" /> {{ b.nr }} {{ b.titel }}</label>
        <div class="ki-hinweis">Die KI schlägt Soll, Ist und technische Kausalität vor. Die <strong>Würdigung</strong>
          bleibt leer — sie ist Sache des Sachverständigen. Normen nur aus den Normen dieses Gutachtens.</div>
        <div class="wege">
          <div class="weg">
            <h4>⚡ Direkt mit KI</h4>
            <label class="chk"><input type="checkbox" v-model="bestaetigt" /> Übermittlung an den KI-Provider bestätigen.</label>
            <PromptZusatzFeld v-if="quelle.art === 'befunde'" v-model="zusatz" modul="gutachten" :projekt="projekt" bereich="vorschlaege" />
            <button class="btn-primary" :disabled="!bestaetigt || !beurtBefundIds.length" @click="step = 'beurt-direkt'">Beurteilungen vorschlagen lassen</button>
          </div>
          <div class="weg">
            <h4>📋 Copy/Paste</h4>
            <button class="btn-secondary" :disabled="!beurtBefundIds.length" @click="startBeurtCopy">Prompt anzeigen</button>
          </div>
        </div>
      </section>
      <section v-else-if="step === 'beurt-direkt'" class="va-block">
        <KiStreamView :url="`/api${base}/beurteilungen/stream`"
                      :body="{ befund_ids: beurtBefundIds, beweisfrage_id: haupt, confirmed: true, prompt_zusatz: zusatz }"
                      @done="onBeurtDone" @error="(m: string) => { error = m }" />
      </section>
      <section v-else-if="step === 'beurt-copy'" class="va-block">
        <PromptAustausch v-model="beurtAntwort" :prompt="prompt" :nummeriert="false" platzhalter='{"beurteilungen": [ … ]}' />
        <div class="row-end">
          <button class="btn-primary" :disabled="!beurtAntwort.trim() || busy" @click="parseBeurtCopy">Vorschläge anzeigen</button>
        </div>
      </section>
      <section v-else-if="step === 'beurteilungen'" class="va-block">
        <div class="ki-hinweis">🤖 <strong>Vorschläge der KI</strong> — einzeln prüfen, bearbeiten, übernehmen.
          Die Würdigung tragen Sie danach im Beurteilungs-Formular selbst ein.</div>
        <p v-if="!beurteilungen.length" class="muted">Keine Vorschläge.</p>
        <article v-for="(v, i) in beurteilungen" :key="i" class="vorschlag" :class="v._status">
          <header>
            <input v-model="v.titel" class="titel" :disabled="v._status !== 'offen'" />
            <span v-if="v._status === 'uebernommen'" class="pill ok">✓ übernommen</span>
            <span v-else-if="v._status === 'verworfen'" class="pill aus">verworfen</span>
          </header>
          <template v-if="v._status === 'offen'">
            <p v-if="v.unbekannte_befunde?.length" class="warn">⚠ Die KI nannte Befunde, die es nicht gibt:
              {{ v.unbekannte_befunde.join(', ') }} — Bezug entfernt.</p>
            <label class="lbl">Bezug zu Befunden</label>
            <div class="befund-chips">
              <label v-for="b in befundAuswahlListe" :key="b.id" class="chk">
                <input type="checkbox" :value="b.id" v-model="v.befund_ids" /> {{ b.nr }}</label>
            </div>
            <label class="lbl">Norm / Stand der Technik <input v-model="v.norm_referenz" /></label>
            <label class="lbl">Soll</label><RichEditor v-model="v.soll_text" min-height="70px" />
            <label class="lbl">Ist</label><RichEditor v-model="v.ist_text" min-height="70px" />
            <label class="lbl">Technische Kausalität</label><RichEditor v-model="v.kausalitaet_text" min-height="70px" />
            <div class="aktionen">
              <button class="btn-secondary" @click="v._status = 'verworfen'">✕ Verwerfen</button>
              <button class="btn-primary" :disabled="busy || !v.titel.trim()" @click="uebernehmeBeurteilung(v)">✓ Übernehmen</button>
            </div>
          </template>
          <button v-else-if="v._status === 'verworfen'" class="btn-link" @click="v._status = 'offen'">wieder aufnehmen</button>
        </article>
      </section>
    </template>

    <template #fuss>
      <span class="zaehler" v-if="uebernommen.befunde || uebernommen.beurteilungen">
        Übernommen: {{ uebernommen.befunde }} Befund(e), {{ uebernommen.beurteilungen }} Beurteilung(en)</span>
      <button class="btn-secondary" @click="emit('close')">Schließen</button>
      <button v-if="step === 'audit'" class="btn-primary" :disabled="!auditBereit" @click="zurWahl">Weiter</button>
      <button v-if="step === 'befunde' && uebernommeneBefundIds.length" class="btn-primary" @click="zuBeurteilungen">
        Weiter: Beurteilungen vorschlagen →</button>
    </template>
  </ModalRahmen>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import apiClient from '../../api/client'
import ModalRahmen from '../shared/ModalRahmen.vue'
import FehlerHinweis from '../shared/FehlerHinweis.vue'
import KiStreamView from '../shared/KiStreamView.vue'
import PromptAustausch from '../shared/PromptAustausch.vue'
import PromptZusatzFeld from '../shared/PromptZusatzFeld.vue'
import RichEditor from '../RichEditor.vue'
import BeweisfrageZuordnung from './BeweisfrageZuordnung.vue'

/** `befunde` (#2311): Beurteilungen aus Befunden, die schon im Gutachten stehen. */
type Quelle = { art: 'dokument'; dok_id: number; titel: string } | { art: 'audit' } | { art: 'befunde' }

const props = defineProps<{
  projekt: string
  quelle: Quelle
  fragen: any[]
  /** Vorbelegung, z. B. die im Tab gefilterte Beweisfrage. */
  frageId?: number | null
}>()
const emit = defineEmits<{ close: []; saved: [] }>()

const base = computed(() => `/gutachten/gerichts/${encodeURIComponent(props.projekt)}/vorschlaege`)
const titel = computed(() => props.quelle.art === 'dokument'
  ? `🔎 Als Beweis einlesen: ${props.quelle.titel}`
  : props.quelle.art === 'befunde' ? '🧩 Beurteilungen aus Befunden vorschlagen' : '📥 Aus Compliance-Audit übernehmen')

const step = ref<'audit' | 'wahl' | 'direkt' | 'copy' | 'befunde' | 'beurt-wahl' | 'beurt-direkt' | 'beurt-copy' | 'beurteilungen'>(
  props.quelle.art === 'audit' ? 'audit' : props.quelle.art === 'befunde' ? 'beurt-wahl' : 'wahl')
const error = ref('')
const busy = ref(false)
const provider = ref<'' | 'on_prem' | 'cloud'>('')
const kiProvider = ref('')
const bestaetigt = ref(false)
const zusatz = ref('')
const haupt = ref<number | null>(props.frageId ?? null)
const weitere = ref<number[]>([])
const teile = ref(1)
const aktTeil = ref(1)
const prompt = ref('')
const antworten = ref<string[]>([])
const gesammelt = ref<any[][]>([])
const warnungen = ref<string[]>([])
const befunde = ref<any[]>([])
const beurteilungen = ref<any[]>([])
const beurtBefundIds = ref<number[]>([])
const beurtAntwort = ref('')
const asservatHinweis = ref('')
const antwortVorschau = ref('')
const nichtAbgedeckt = ref<number[]>([])
const roh = ref(0)
const verworfen = ref(0)
const uebernommen = reactive({ befunde: 0, beurteilungen: 0 })
const uebernommeneBefunde = ref<{ id: number; nr: string; titel: string }[]>([])
const uebernommeneBefundIds = computed(() => uebernommeneBefunde.value.map(b => b.id))
const alleBefunde = ref<any[]>([])
const befundAuswahlListe = computed(() => props.quelle.art === 'befunde' ? alleBefunde.value : uebernommeneBefunde.value)
// Beweisfrage gewählt → deren Befunde vorauswählen; abwählen/ergänzen bleibt möglich.
function waehleBefundeDerFrage() {
  beurtBefundIds.value = alleBefunde.value
    .filter(b => haupt.value == null || b.beweisfrage_id === haupt.value || (b.weitere_beweisfrage_ids || []).includes(haupt.value))
    .map(b => b.id)
}

const audit = reactive({
  liste: [] as any[], projekt: '', einheitlich: false, akzeptanz: false,
  fragen: [] as any[], gewaehlt: [] as number[], vorbefassung: null as any,
})
const auditBereit = computed(() => !!audit.projekt && audit.gewaehlt.length > 0
  && (audit.einheitlich || audit.akzeptanz))

const quelleBody = computed(() => props.quelle.art === 'dokument'
  ? { art: 'dokument', dok_id: props.quelle.dok_id }
  : props.quelle.art === 'befunde' ? { art: 'befunde' }
  : { art: 'audit', audit_projekt: audit.projekt, frage_ids: audit.gewaehlt,
      einheitlicher_auftrag: audit.einheitlich, befangenheits_akzeptanz: audit.akzeptanz })
const quelleText = computed(() => props.quelle.art === 'dokument' ? props.quelle.titel
  : `Compliance-Audit „${audit.projekt}“, ${audit.gewaehlt.length} Frage(n)`)

const fehler = (e: any, fallback: string) => e?.response?.data?.error || fallback

onMounted(async () => {
  try {
    provider.value = (await apiClient.get('/ai/provider-status')).data?.provider === 'cloud' ? 'cloud' : 'on_prem'
  } catch { provider.value = '' }
  if (props.quelle.art === 'dokument') {
    // „markieren → als Beweis einlesen“: Asservat sofort, damit die Chain of Custody
    // ab hier läuft — auch wenn am Ende kein Befund übernommen wird.
    try {
      const r = await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(props.projekt)}/dokumente/${props.quelle.dok_id}/als-asservat`)
      asservatHinweis.value = r.data.neu
        ? `Als Asservat #${r.data.asset_id} aufgenommen (SHA-256 des Uploads, Vermerk im Verfahrensgang).`
        : `Bereits als Asservat #${r.data.asset_id} erfasst.`
      emit('saved')
    } catch (e) { error.value = fehler(e, 'Asservat konnte nicht angelegt werden'); return }
    await ladeTeile()
  } else if (props.quelle.art === 'befunde') {
    try {
      const d = (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(props.projekt)}/befunde`)).data
      alleBefunde.value = Array.isArray(d) ? d : d.befunde || []
      waehleBefundeDerFrage()
    } catch (e) { error.value = fehler(e, 'Befunde konnten nicht geladen werden') }
  } else {
    try {
      const r = await apiClient.get(`${base.value}/audits`)
      audit.liste = r.data.audits || []
      // Ist das Gutachten aus einem Audit entstanden (#681), ist das die naheliegende Quelle.
      const src = r.data.audit_source?.audit_projekt
      if (src && audit.liste.some((a: any) => a.name === src)) {
        audit.projekt = src
        audit.einheitlich = !!r.data.audit_source?.einheitlicher_auftrag
        await ladeAuditFragen()
      }
    } catch (e) { error.value = fehler(e, 'Audits konnten nicht geladen werden') }
  }
})

let geladenesAudit = ''
async function ladeAuditFragen() {
  if (!audit.projekt) return
  try {
    const r = await apiClient.get(`${base.value}/audits/${encodeURIComponent(audit.projekt)}/fragen`,
      { params: { einheitlicher_auftrag: audit.einheitlich ? 1 : 0 } })
    const neu = geladenesAudit !== audit.projekt
    geladenesAudit = audit.projekt
    audit.fragen = r.data.fragen || []
    audit.vorbefassung = r.data.vorbefassung
    if (neu) audit.gewaehlt = audit.fragen.filter((f: any) => f.beantwortet).map((f: any) => f.id)
  } catch (e) { error.value = fehler(e, 'Audit-Fragen konnten nicht geladen werden') }
}

async function ladeTeile() {
  try {
    const r = await apiClient.post(`${base.value}/befunde/prompt`, { quelle: quelleBody.value, beweisfrage_id: haupt.value, teil: 1 })
    teile.value = r.data.teile || 1
  } catch (e) { error.value = fehler(e, 'Quelle konnte nicht gelesen werden') }
}

async function zurWahl() { error.value = ''; await ladeTeile(); if (!error.value) step.value = 'wahl' }

function startDirekt() {
  error.value = ''; gesammelt.value = []; aktTeil.value = 1
  roh.value = 0; verworfen.value = 0; antwortVorschau.value = ''; nichtAbgedeckt.value = []
  step.value = 'direkt'
}

function onTeilDone(p: any) {
  if (!p?.ok) { error.value = p?.error || `Teil ${aktTeil.value} fehlgeschlagen`; return }
  if (p.provider) kiProvider.value = p.provider
  gesammelt.value.push(p.vorschlaege || [])
  roh.value += p.info?.roh || 0
  nichtAbgedeckt.value.push(...(p.nicht_abgedeckt || []))
  verworfen.value += p.info?.verworfen || 0
  if (p.antwort_vorschau) antwortVorschau.value = antwortVorschau.value || p.antwort_vorschau
  if (aktTeil.value < teile.value) aktTeil.value += 1
  else zeigeBefunde(gesammelt.value.flat())
}

async function ladePrompt(n: number) {
  aktTeil.value = n; error.value = ''
  try {
    prompt.value = (await apiClient.post(`${base.value}/befunde/prompt`,
      { quelle: quelleBody.value, beweisfrage_id: haupt.value, teil: n })).data.prompt
  } catch (e) { error.value = fehler(e, 'Prompt konnte nicht geladen werden') }
}
function startCopy() {
  antworten.value = Array.from({ length: teile.value }, () => '')
  step.value = 'copy'; ladePrompt(1)
}
async function parseCopy() {
  busy.value = true; error.value = ''
  try {
    const r = await apiClient.post(`${base.value}/befunde/parse`, { quelle: quelleBody.value, antworten: antworten.value })
    warnungen.value = r.data.warnungen || []
    nichtAbgedeckt.value = r.data.nicht_abgedeckt || []
    kiProvider.value = 'copy_paste'
    zeigeBefunde(r.data.vorschlaege || [])
  } catch (e) { error.value = fehler(e, 'Antwort konnte nicht gelesen werden') } finally { busy.value = false }
}

function zeigeBefunde(liste: any[]) {
  // gleiche Titel über Teile: der Server führt das bei /parse zusammen; beim Direktlauf hier.
  const map = new Map<string, any>()
  for (const v of liste) {
    const k = String(v.titel || '').toLowerCase().replace(/\W+/g, '').slice(0, 80)
    const cur = map.get(k)
    if (!cur || String(v.beschreibung_text || '').length > String(cur.beschreibung_text || '').length) map.set(k, v)
  }
  befunde.value = [...map.values()].map(v => ({
    ...v, _status: 'offen', beweisfrage_id: haupt.value, weitere_beweisfrage_ids: [...weitere.value],
  }))
  step.value = 'befunde'
}

async function uebernehme(art: 'befund' | 'beurteilung', eintrag: any) {
  const { _status, zitat_belegt, unbekannte_befunde, ...rein } = eintrag
  void _status; void zitat_belegt; void unbekannte_befunde
  const r = await apiClient.post(`${base.value}/uebernehmen`,
    { art, eintrag: rein, quelle: quelleBody.value, provider: kiProvider.value })
  return r.data.id as number
}

async function uebernehmeBefund(v: any) {
  busy.value = true; error.value = ''
  try {
    const id = await uebernehme('befund', v)
    v._status = 'uebernommen'; uebernommen.befunde += 1
    // Nummer kommt vom Server (#2271), nicht aus dem Browser.
    const liste = (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(props.projekt)}/befunde`)).data
    const b = (Array.isArray(liste) ? liste : liste.befunde || []).find((x: any) => x.id === id)
    uebernommeneBefunde.value.push({ id, nr: b?.nr || '', titel: v.titel })
    emit('saved')
  } catch (e) { error.value = fehler(e, 'Übernahme fehlgeschlagen') } finally { busy.value = false }
}

function zuBeurteilungen() {
  beurtBefundIds.value = [...uebernommeneBefundIds.value]
  bestaetigt.value = false
  step.value = 'beurt-wahl'
}

function zeigeBeurteilungen(liste: any[]) {
  beurteilungen.value = liste.map(v => ({
    ...v, _status: 'offen', beweisfrage_id: haupt.value, weitere_beweisfrage_ids: [...weitere.value],
  }))
  step.value = 'beurteilungen'
}
function onBeurtDone(p: any) {
  if (!p?.ok) { error.value = p?.error || 'KI-Lauf fehlgeschlagen'; return }
  if (p.provider) kiProvider.value = p.provider
  zeigeBeurteilungen(p.vorschlaege || [])
}
async function startBeurtCopy() {
  error.value = ''
  try {
    prompt.value = (await apiClient.post(`${base.value}/beurteilungen/prompt`,
      { befund_ids: beurtBefundIds.value, beweisfrage_id: haupt.value, prompt_zusatz: zusatz.value })).data.prompt
    beurtAntwort.value = ''; step.value = 'beurt-copy'
  } catch (e) { error.value = fehler(e, 'Prompt konnte nicht geladen werden') }
}
async function parseBeurtCopy() {
  busy.value = true; error.value = ''
  try {
    const r = await apiClient.post(`${base.value}/beurteilungen/parse`,
      { befund_ids: beurtBefundIds.value, antwort: beurtAntwort.value })
    kiProvider.value = 'copy_paste'
    zeigeBeurteilungen(r.data.vorschlaege || [])
  } catch (e) { error.value = fehler(e, 'Antwort konnte nicht gelesen werden') } finally { busy.value = false }
}
// Ohne gewählte Beweisfrage folgt die Beurteilung der Frage ihrer Befunde —
// sonst stünde sie zu keiner Frage und fehlte dort in Filter und Logikprüfung.
function frageAusBefunden(v: any) {
  if (props.quelle.art !== 'befunde' || v.beweisfrage_id != null) return {}
  const ids = [...new Set(alleBefunde.value.filter(b => v.befund_ids.includes(b.id) && b.beweisfrage_id != null)
    .map(b => b.beweisfrage_id as number))]
  return ids.length ? { beweisfrage_id: ids[0], weitere_beweisfrage_ids: ids.slice(1) } : {}
}
async function uebernehmeBeurteilung(v: any) {
  busy.value = true; error.value = ''
  try {
    await uebernehme('beurteilung', { ...v, ...frageAusBefunden(v) })
    v._status = 'uebernommen'; uebernommen.beurteilungen += 1
    emit('saved')
  } catch (e) { error.value = fehler(e, 'Übernahme fehlgeschlagen') } finally { busy.value = false }
}
</script>

<style scoped>
.va-block { display: flex; flex-direction: column; gap: .7rem; }
.muted { color: #607d8b; font-size: 13px; margin: 0; }
.warn { color: #e65100; margin: 0; font-size: 13px; }
.lbl { font-size: 13px; font-weight: 600; color: #37474f; display: flex; flex-direction: column; gap: 3px; }
.chk { font-size: 13px; display: flex; gap: 6px; align-items: flex-start; }
.sens { background: #e8f5e9; border: 1px solid #c8e6c9; border-radius: 8px; padding: 8px 12px; font-size: 13px; }
.sens.cloud { background: #fff3e0; border-color: #ffcc80; }
.warn-box { background: #fff8e1; border: 1px solid #ffe082; border-radius: 8px; padding: 8px 12px; font-size: 13px;
  display: flex; flex-direction: column; gap: 6px; }
.ki-hinweis { background: #e3f2fd; border: 1px solid #bbdefb; border-radius: 8px; padding: 8px 12px; font-size: 13px; }
.wege { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; }
.weg { border: 1px solid #e0e0e0; border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; gap: 8px; }
.weg h4 { margin: 0; color: #1565c0; }
.fortschritt { margin: 0; font-weight: 600; color: #37474f; }
.teil-tabs { display: flex; flex-wrap: wrap; gap: 4px; }
.teil-tab { border: 1px solid #cfd8dc; background: #fff; border-radius: 6px; padding: 3px 10px; cursor: pointer; font-size: 12px; }
.teil-tab.active { border-color: #1565c0; color: #1565c0; font-weight: 700; }
.teil-tab.ok::after { content: ' ✓'; color: #2e7d32; }
.row-end, .aktionen { display: flex; justify-content: flex-end; gap: 8px; }
.btn-link { background: none; border: none; color: #1565c0; cursor: pointer; font-size: 12px; }
.fragen-liste { max-height: 45vh; overflow-y: auto; border: 1px solid #eceff1; border-radius: 6px; padding: 6px; }
.frage { padding: 3px 0; border-bottom: 1px solid #f5f5f5; }
.frage.offen { color: #90a4ae; }
.erf { margin-left: 6px; padding: 0 6px; border-radius: 8px; background: #eceff1; }
.e-erfuellt { background: #e8f5e9; color: #2e7d32; }
.e-teilweise { background: #fff8e1; color: #f57f17; }
.e-nicht_erfuellt { background: #ffebee; color: #c62828; }
.vorschlag { border: 1px solid #cfd8dc; border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; gap: 8px; }
.vorschlag.uebernommen { border-color: #a5d6a7; background: #f1f8e9; }
.vorschlag.verworfen { opacity: .55; }
.vorschlag header { display: flex; gap: 8px; align-items: center; }
.titel { flex: 1; font-weight: 600; font-size: 14px; padding: 4px 6px; }
.pill { font-size: 12px; padding: 2px 8px; border-radius: 10px; white-space: nowrap; }
.pill.ok { background: #c8e6c9; color: #1b5e20; }
.pill.aus { background: #eceff1; color: #546e7a; }
.beleg { font-size: 12px; color: #2e7d32; }
.beleg.fehlt { color: #e65100; }
.beleg blockquote { margin: 4px 0 0; padding: 4px 8px; border-left: 3px solid #b0bec5; color: #37474f;
  background: #fafafa; font-family: Consolas, monospace; white-space: pre-wrap; }
.befund-chips { display: flex; flex-wrap: wrap; gap: 4px 12px; }
.beleg .intern { color: #78909c; font-style: italic; }
.ok-hinweis { color: #2e7d32; font-size: 13px; margin: 0; }
.roh pre { white-space: pre-wrap; font-size: 12px; background: #fafafa; border: 1px solid #eceff1;
  border-radius: 6px; padding: 8px; max-height: 260px; overflow: auto; }
.zaehler { margin-right: auto; font-size: 13px; color: #2e7d32; align-self: center; }
</style>
