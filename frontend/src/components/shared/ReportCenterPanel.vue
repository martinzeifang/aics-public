<!--
  ReportCenterPanel (Sprint #35, #1381) — einheitliches Berichts-Center für alle
  Module (Vorbild SOC, #1350). Gleiche Optik/UX überall:
  - optionaler Zeitraum-Picker (Presets 30/90 Tage · Quartal · Jahr · Custom)
  - Berichtstyp-Karten mit 📝 Word / 📄 PDF je Typ
  - Historie erzeugter Berichte (Download)

  Backend-Vertrag (über :mod:`shared.reports.api`):
    GET  {apiBase}/berichte                       → { reports:[{key,titel,norm,beschreibung}], runs:[…], zeitraum:bool }
    GET  {apiBase}/berichte/<typ>?format&von&bis  → Datei (Ad-hoc-Download)
    POST {apiBase}/berichte/<typ>/generate        → { ok, id, dateiname }  (speichert + protokolliert)
    GET  {apiBase}/berichte/runs/<id>/download    → Datei (aus Historie)

  Props:
    apiBase   — z. B. '/cra/projekte/<p>' (projektbezogen) oder global
    title     — Überschrift (Default 'Berichts-Center')
-->
<template>
  <div class="report-center">
    <div class="rc-head">
      <h3>📑 {{ title }}</h3>
      <button v-if="kiSummary" class="rc-summary-btn" @click="openSummary">
        {{ $t('geteilt.reportCenterPanel.kIManagementZusammenfassung') }}
      </button>
      <button class="rc-refresh" :disabled="loading" @click="load">{{ $t('common.aktualisieren') }}</button>
    </div>
    <FehlerHinweis :text="error" @close="error = ''" />

    <!-- #1393: KI-Management-Zusammenfassung (mit Datenübermittlungs-Bestätigung #1380) -->
    <div v-if="summary.open" class="rc-modal-overlay" @mousedown.self="summary.open = false">
      <div class="rc-modal">
        <div class="rc-modal-head">
          <h4>{{ $t('geteilt.reportCenterPanel.kIManagementZusammenfassung') }}</h4>
          <button class="rc-modal-close" @click="summary.open = false">✕</button>
        </div>
        <div class="rc-modal-body">
          <DataPreviewWarning
            v-if="!summary.confirmed"
            :fields="[{ label: 'Projekt', value: projektHint }, { label: 'Daten', value: 'Reifegrad-Kennzahlen + offene Punkte' }]"
            :provider="aiProvider"
            @confirm="summary.confirmed = true"
          />
          <!-- #1834: Schwerpunkt und Adressat der Zusammenfassung vorgeben -->
          <PromptZusatzFeld v-if="!summary.confirmed" v-model="summaryZusatz"
                            :modul="hinweisModul" :projekt="hinweisProjekt"
                            bereich="bericht"
                            :beispiel="$t('geteilt.reportCenterPanel.zBAdressatIstDieGeschaftsfuhrungBitt')" />
          <template v-else>
            <!-- #1836/E2: Die Daten-Vorschau oben IST die Zustimmung. Sie wird
               jetzt mitgesendet (`confirmed`), damit der serverseitige
               Riegel greift und ein Revisionseintrag entsteht — vorher
               war sie eine Anzeige ohne Wirkung (#1840). Kein zweites
               Tor: für denselben Vorgang eines zu viel. -->
            <KiStreamView :url="`/api${apiBase}/berichte/ki-summary/stream`"
                          :body="{ prompt_zusatz: summaryZusatz }"
                          :confirm-egress="true" :egress-vorbestaetigt="true"
                          egress-context="berichte.ki-summary" />
            <p class="llm-note">{{ KI_VORBEHALT }}</p>
          </template>
        </div>
      </div>
    </div>

    <!-- Zeitraum -->
    <div v-if="zeitraum" class="rc-zeitraum">
      <label>{{ $t('geteilt.reportCenterPanel.zeitraum') }}
        <select v-model="preset" @change="applyPreset">
          <option value="30">{{ $t('geteilt.reportCenterPanel.letzteTage') }}</option>
          <option value="90">{{ $t('geteilt.reportCenterPanel.letzteTage2') }}</option>
          <option value="quartal">{{ $t('geteilt.reportCenterPanel.letztesQuartal') }}</option>
          <option value="jahr">{{ $t('geteilt.reportCenterPanel.letztesJahr') }}</option>
          <option value="custom">{{ $t('geteilt.reportCenterPanel.benutzerdefiniert') }}</option>
        </select>
      </label>
      <label>{{ $t('geteilt.reportCenterPanel.von') }} <input type="date" v-model="von" @change="preset = 'custom'" /></label>
      <label>{{ $t('geteilt.reportCenterPanel.bis') }} <input type="date" v-model="bis" @change="preset = 'custom'" /></label>
    </div>

    <!-- Eigene Word-Vorlagen (#1735/#1777). Die Auswahl steht an der Karte, nicht
         hier: Eine Vorlage gilt für EINEN Bericht, und ein modulweiter Standard
         hat bis v8.0.3 alle Karten gekapert. -->
    <div class="rc-vorlage">
      <span v-if="vorlagen.length" class="rc-vorlage-hint">
        {{ $t('geteilt.reportCenterPanel.v0EigeneWordVorlageV1VerfugbarAuswah', { v0: vorlagen.length, v1: vorlagen.length === 1 ? '' : 'n' }) }}
        <template v-if="firmenId"> {{ $t('geteilt.reportCenterPanel.mandantenVorlagenGehenHausVorlagenVo') }}</template>
      </span>
      <!-- #2021: Hatte das Modul gar keine Vorlage, fehlte dieser Hinweis
           ganz — zusammen mit dem versteckten Auswahlfeld je Karte sah der
           Vorlagen-Weg damit aus, als gäbe es ihn nicht. -->
      <span v-else class="rc-vorlage-hint leer">
        {{ $t('geteilt.reportCenterPanel.keineVorlageFuerDiesenBericht') }}
      </span>
    </div>

    <!-- Berichtstypen -->
    <div v-if="reports.length" class="rc-cards">
      <div v-for="r in reports" :key="r.key" class="rc-card">
        <div class="rc-card-title">{{ r.titel }}</div>
        <div v-if="r.norm" class="rc-card-norm">{{ r.norm }}</div>
        <p v-if="r.beschreibung" class="rc-card-desc">{{ r.beschreibung }}</p>
        <!-- #1777: Vorlage je Bericht. Vorausgewählt hat der Server (damit
             Oberfläche und Export dieselbe Vorlage meinen). -->
        <!-- #2021: Ohne passende Vorlage verschwand das Feld, und der
             Anwender konnte nicht sehen, dass es den Weg gibt. Der leere
             Zustand nennt ihn jetzt. -->
        <p v-if="!vorlagenFuer(r).length" class="rc-card-vorlage-leer">
          {{ $t('geteilt.reportCenterPanel.keineVorlageFuerDiesenBericht') }}
        </p>
        <label v-else class="rc-card-vorlage">
          <span>{{ $t('geteilt.reportCenterPanel.vorlage') }}</span>
          <select v-model="gewaehlt[r.key]">
            <option :value="0">{{ $t('geteilt.reportCenterPanel.standardBerichtOhneVorlage') }}</option>
            <option v-for="v in vorlagenFuer(r)" :key="v.id" :value="v.id">
              {{ vorlageLabel(v) }}
            </option>
          </select>
        </label>
        <p v-if="r.vorgeschrieben" class="rc-card-pflicht">
          {{ $t('geteilt.reportCenterPanel.aufbauRechtlichVorgegebenEineVorlage') }}
        </p>
        <div class="rc-card-actions">
          <button class="primary" :disabled="busy === r.key + ':docx'" @click="download(r.key, 'docx')">
            {{ busy === r.key + ':docx' ? '⏳ …' : $t('geteilt.reportCenterPanel.word') }}
          </button>
          <button :disabled="busy === r.key + ':pdf'" @click="download(r.key, 'pdf')">
            {{ busy === r.key + ':pdf' ? '⏳ …' : $t('geteilt.reportCenterPanel.pDF') }}
          </button>
          <button class="rc-save" :disabled="busy === r.key + ':gen'" :title="$t('geteilt.reportCenterPanel.erzeugenInDerHistorieAblegen')"
                  @click="generate(r.key)">
            {{ busy === r.key + ':gen' ? '⏳ …' : $t('geteilt.reportCenterPanel.ablegen') }}
          </button>
          <!-- #2232: unterschreiben direkt vor dem Download — dasselbe PDF wie „PDF". -->
          <UnterschreibenKnopf :pdf-laden="() => pdfBlob(r.key)" klasse=""
                               :titel="titelFor(r.key) + ' — ' + hinweisProjekt"
                               :dateiname="titelFor(r.key) + '_' + hinweisProjekt"
                               :herkunft-modul="hinweisModul" :herkunft-id="'bericht:' + r.key"
                               :projekt-name="hinweisProjekt"
                               :stufe="r.vorgeschrieben ? 'AES' : 'SES'"
                               :beschriftung="$t('signatur.aktion.unterschreiben')" />
        </div>
      </div>
    </div>
    <p v-else-if="!loading" class="rc-empty">{{ $t('geteilt.reportCenterPanel.keineBerichtstypenVerfugbar') }}</p>

    <!-- Historie -->
    <div class="rc-history">
      <h4>{{ $t('geteilt.reportCenterPanel.erzeugteBerichte') }} <span class="rc-count">({{ runs.length }})</span></h4>
      <!-- #2062 -->
      <div v-if="runs.length" class="tabelle-scroll">
      <table class="rc-table">
        <thead><tr><th>{{ $t('common.date') }}</th><th>{{ $t('common.typ') }}</th><th>{{ $t('geteilt.reportCenterPanel.vorlage') }}</th><th>{{ $t('geteilt.reportCenterPanel.zeitraum') }}</th><th>{{ $t('common.format') }}</th><th>{{ $t('common.status') }}</th><th></th></tr></thead>
        <tbody>
          <tr v-for="run in runs" :key="run.id">
            <td>{{ (run.created_at || '').slice(0, 16) }}</td>
            <td>{{ titelFor(run.typ) }}</td>
            <!-- #1735: ohne diese Spalte ist nicht nachvollziehbar, warum zwei
                 Berichte desselben Typs verschieden aussehen. -->
            <td class="rc-vorlage-cell">{{ run.vorlage || '—' }}</td>
            <td>{{ run.von }}<template v-if="run.bis"> – {{ run.bis }}</template></td>
            <td>{{ (run.format || '').toUpperCase() }}</td>
            <td><span :class="['rc-status', run.status]">{{ run.status === 'failed' ? $t('geteilt.reportCenterPanel.fehler') : $t('common.ok') }}</span></td>
            <td>
              <button v-if="run.status !== 'failed' && run.dateiname" class="rc-dl"
                      @click="downloadRun(run.id, run.dateiname)">⬇️</button>
            </td>
          </tr>
        </tbody>
      </table>
      </div>
      <p v-else class="rc-empty">{{ $t('geteilt.reportCenterPanel.nochKeineBerichteAbgelegtAblegenErze') }}</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import FehlerHinweis from './FehlerHinweis.vue'
import { ref, computed, onMounted } from 'vue'
import UnterschreibenKnopf from '../signatur/UnterschreibenKnopf.vue'
import { PDF_LAUF_MS } from '../../utils/langlauf'
import apiClient from '../../api/client'
import { KI_VORBEHALT } from '../../utils/aktionen'
import DataPreviewWarning from './DataPreviewWarning.vue'
import KiStreamView from './KiStreamView.vue'
import PromptZusatzFeld from './PromptZusatzFeld.vue'
import { t } from '../../i18n'
import { vorlageLabel, vorlagenFuerBericht, type VorlagenEintrag } from '../../utils/vorlagen'

interface ReportType {
  key: string; titel: string; norm?: string; beschreibung?: string
  /** Aufbau folgt dem Rechtstext (Erklärung, Nachweis) — #1777. */
  vorgeschrieben?: boolean
  /** Vom Server vorausgewählte Vorlage (0 = Standard-Bericht). */
  vorlage_id?: number
}
interface ReportRun {
  id: number; typ: string; von?: string; bis?: string; format?: string
  status?: string; dateiname?: string; created_at?: string; vorlage?: string
}
// #2005: Form, Filter und Beschriftung liegen in `utils/vorlagen` — dieselbe
// Auswahl steht jetzt auch am TOM-Generator, und zwei Fassungen desselben
// Filters wären die Spiegel-Liste aus #1731/#1735.
type Vorlage = VorlagenEintrag

const props = withDefaults(defineProps<{ apiBase: string; title?: string }>(), {
  title: t('geteilt.reportCenterPanel.berichtsCenter'),
})

const loading = ref(false)
const error = ref('')
const busy = ref('')
const reports = ref<ReportType[]>([])
const runs = ref<ReportRun[]>([])
const zeitraum = ref(false)

// #1735/#1777: eigene Word-Vorlagen. 0 = programmatischer Standard-Bericht.
// Die Wahl steht je Berichtstyp; die Vorauswahl rechnet der Server.
const vorlagen = ref<Vorlage[]>([])
const gewaehlt = ref<Record<string, number>>({})
const firmenId = ref<number | null>(null)

/** Welche Vorlagen kommen für diese Karte in Frage? */
function vorlagenFuer(r: ReportType): Vorlage[] {
  return vorlagenFuerBericht(vorlagen.value, r.key)
}

const preset = ref('90')
const von = ref('')
const bis = ref('')

// #1393: KI-Management-Zusammenfassung
const kiSummary = ref(false)
const aiProvider = ref<'on_prem' | 'cloud'>('on_prem')
const summary = ref<{ open: boolean; confirmed: boolean }>({ open: false, confirmed: false })
// #1834: eigener Hinweis für die KI-Zusammenfassung (Schwerpunkt, Adressat)
const summaryZusatz = ref('')
// #1835: `apiBase` ist `/<modul>/projekte/<name>` — daraus kommen Modul und
// Projekt für die gespeicherten Hinweise. Geraten wird nichts: Das
// Berichts-Center bekommt immer den Modul-Basispfad, keinen
// Geschwister-Blueprint wie `cra-konformitaet`.
const hinweisModul = computed(() => (props.apiBase || '').replace(/^\//, '').split('/')[0] || '')
const hinweisProjekt = computed(() =>
  decodeURIComponent((props.apiBase || '').split('/projekte/')[1] || ''))
const projektHint = computed(() => props.apiBase.split('/projekte/')[1] || '—')

function _isoDay(d: Date) { return d.toISOString().slice(0, 10) }

function applyPreset() {
  if (preset.value === 'custom') return
  const today = new Date()
  if (preset.value === '30' || preset.value === '90') {
    const from = new Date(); from.setDate(today.getDate() - parseInt(preset.value, 10))
    von.value = _isoDay(from); bis.value = _isoDay(today)
  } else if (preset.value === 'quartal') {
    const q = Math.floor(today.getMonth() / 3)
    const prevQ = q === 0 ? 3 : q - 1
    const year = q === 0 ? today.getFullYear() - 1 : today.getFullYear()
    von.value = _isoDay(new Date(year, prevQ * 3, 1))
    bis.value = _isoDay(new Date(year, prevQ * 3 + 3, 0))
  } else if (preset.value === 'jahr') {
    const y = today.getFullYear() - 1
    von.value = `${y}-01-01`; bis.value = `${y}-12-31`
  }
}

function titelFor(typ: string) { return reports.value.find(r => r.key === typ)?.titel || typ }

function _zeitraumQuery(): string {
  if (!zeitraum.value || !von.value || !bis.value) return ''
  return `&von=${von.value}&bis=${bis.value}`
}

function _vorlageQuery(typ: string): string {
  const tid = gewaehlt.value[typ] || 0
  return tid ? `&template_id=${tid}` : ''
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res = await apiClient.get(`${props.apiBase}/berichte`)
    reports.value = res.data?.reports || []
    runs.value = res.data?.runs || []
    zeitraum.value = !!res.data?.zeitraum
    kiSummary.value = !!res.data?.ki_summary
    vorlagen.value = res.data?.vorlagen || []
    firmenId.value = res.data?.firmen_id ?? null
    // Die Vorauswahl kommt vom Server (``vorlage_id`` je Bericht, #1777). Vorher
    // rechnete das Frontend sie selbst — und eine als Standard markierte Vorlage
    // galt für jeden Berichtstyp, bis hin zur EU-Konformitätserklärung. Eine
    // bereits getroffene Wahl des Anwenders bleibt stehen.
    for (const r of reports.value) {
      if (gewaehlt.value[r.key] === undefined) {
        gewaehlt.value[r.key] = r.vorlage_id || 0
      }
    }
    if (zeitraum.value && !von.value) applyPreset()
    if (kiSummary.value) {
      try {
        const p = await apiClient.get('/ai/provider-status')
        aiProvider.value = p.data?.provider === 'cloud' ? 'cloud' : 'on_prem'
      } catch { /* default on_prem */ }
    }
  } catch (e: any) {
    error.value = e?.response?.data?.error || t('geteilt.reportCenterPanel.berichtsCenterKonnteNichtGeladenWerd')
  } finally {
    loading.value = false
  }
}

// Bei Blob-Antworten steckt eine Fehlermeldung als JSON IM Blob — auslesen,
// damit der Nutzer die echte Ursache sieht (z. B. „PDF-Konverter nicht verfügbar").
async function _blobError(e: any, fallback: string): Promise<string> {
  const d = e?.response?.data
  try {
    if (d instanceof Blob) {
      const txt = await d.text()
      try { return JSON.parse(txt)?.error || fallback } catch { return txt?.slice(0, 200) || fallback }
    }
  } catch { /* ignore */ }
  return e?.response?.data?.error || fallback
}

async function _blobDownload(url: string, fallbackName: string) {
  const res = await apiClient.get(url, { responseType: 'blob', timeout: PDF_LAUF_MS })
  const cd = res.headers?.['content-disposition'] || ''
  const m = /filename\*?=(?:UTF-8'')?["']?([^"';]+)/i.exec(cd)
  const name = m ? decodeURIComponent(m[1]) : fallbackName
  const blobUrl = URL.createObjectURL(res.data)
  const a = document.createElement('a')
  a.href = blobUrl; a.download = name; document.body.appendChild(a); a.click()
  a.remove(); URL.revokeObjectURL(blobUrl)
}

/** Das PDF eines Berichts als Blob — derselbe Weg wie „PDF" (für das Unterschreiben, #2232). */
async function pdfBlob(typ: string): Promise<Blob> {
  const res = await apiClient.get(
    `${props.apiBase}/berichte/${encodeURIComponent(typ)}?format=pdf${_zeitraumQuery()}${_vorlageQuery(typ)}`,
    { responseType: 'blob', timeout: PDF_LAUF_MS })
  return res.data as Blob
}

async function download(typ: string, fmt: 'docx' | 'pdf') {
  busy.value = `${typ}:${fmt}`
  error.value = ''
  try {
    await _blobDownload(
      `${props.apiBase}/berichte/${encodeURIComponent(typ)}?format=${fmt}${_zeitraumQuery()}${_vorlageQuery(typ)}`,
      `${typ}.${fmt}`)
  } catch (e: any) {
    error.value = await _blobError(e, 'Download fehlgeschlagen')
  } finally {
    busy.value = ''
  }
}

async function generate(typ: string) {
  busy.value = `${typ}:gen`
  error.value = ''
  try {
    const body: any = { format: 'docx' }
    if (zeitraum.value) { body.von = von.value; body.bis = bis.value }
    if (gewaehlt.value[typ]) body.template_id = gewaehlt.value[typ]
    await apiClient.post(`${props.apiBase}/berichte/${encodeURIComponent(typ)}/generate`, body)
    await load()
  } catch (e: any) {
    error.value = e?.response?.data?.error || t('geteilt.reportCenterPanel.berichtKonnteNichtAbgelegtWerden')
  } finally {
    busy.value = ''
  }
}

async function downloadRun(id: number, name: string) {
  try {
    await _blobDownload(`${props.apiBase}/berichte/runs/${id}/download`, name)
  } catch (e: any) {
    error.value = await _blobError(e, 'Download fehlgeschlagen')
  }
}

function openSummary() {
  summary.value = { open: true, confirmed: false }
}

onMounted(load)
</script>

<style scoped>
.report-center { max-width: 1000px; }
.rc-head { display: flex; align-items: center; gap: 12px; }
.rc-head h3 { margin: 0; flex: 1; }
.rc-refresh { background: #eceff1; border: 1px solid #cfd8dc; border-radius: 6px; padding: 5px 12px; cursor: pointer; }
.rc-error { background: #ffebee; border: 1px solid #ef9a9a; color: #c62828; padding: 8px 12px; border-radius: 6px; }

.rc-zeitraum { display: flex; gap: 16px; flex-wrap: wrap; align-items: flex-end;
  background: #e3f2fd; border-radius: 8px; padding: 10px 14px; margin: 12px 0; }
.rc-zeitraum label { display: flex; flex-direction: column; font-size: 12px; color: #1565c0; gap: 3px; }
.rc-zeitraum select, .rc-zeitraum input { padding: 5px 8px; border: 1px solid #b3d4f5; border-radius: 6px; }

/* #1735: eigene Word-Vorlage */
.rc-vorlage { display: flex; gap: 12px; flex-wrap: wrap; align-items: flex-end;
  background: #f1f8e9; border-radius: 8px; padding: 10px 14px; margin: 12px 0; }
.rc-vorlage label { display: flex; flex-direction: column; font-size: 12px; color: #33691e; gap: 3px; }
.rc-vorlage select { padding: 5px 8px; border: 1px solid #c5e1a5; border-radius: 6px; max-width: 420px; }
.rc-vorlage-hint { font-size: 12px; color: #558b2f; padding-bottom: 6px; }

/* #1777: Vorlagen-Auswahl und Pflichthinweis an der Karte */
.rc-card-vorlage { display: flex; flex-direction: column; gap: 3px; margin: 8px 0 4px;
  font-size: 12px; color: #33691e; }
.rc-card-vorlage select { padding: 4px 6px; border: 1px solid #c5e1a5; border-radius: 6px;
.rc-card-vorlage-leer { font-size: 11px; color: #90a4ae; font-style: italic; margin: 4px 0 0; }
.rc-vorlage-hint.leer { color: #90a4ae; font-style: italic; }
  max-width: 100%; }
.rc-card-pflicht { font-size: 11px; color: #6d4c41; background: #fff8e1;
  border: 1px solid #ffe082; border-radius: 6px; padding: 5px 8px; margin: 4px 0; }
.rc-vorlage-cell { font-size: 12px; color: #455a64; max-width: 180px; overflow-wrap: anywhere; }

.rc-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 12px; margin: 12px 0; }
.rc-card { border: 1px solid var(--color-border, #e0e0e0); border-radius: 8px; padding: 12px 14px; background: #fff;
  display: flex; flex-direction: column; }
.rc-card-title { font-weight: 600; color: #0d47a1; }
.rc-card-norm { font-size: 11px; color: #78909c; margin-top: 2px; }
.rc-card-desc { font-size: 12.5px; color: #455a64; margin: 6px 0 10px; flex: 1; line-height: 1.4; }
.rc-card-actions { display: flex; gap: 6px; flex-wrap: wrap; }
.rc-card-actions button { padding: 6px 12px; border-radius: 6px; border: 1px solid #cfd8dc; background: #fff; cursor: pointer; font-size: 13px; }
.rc-card-actions button.primary { background: var(--color-primary, #1565c0); color: #fff; border-color: var(--color-primary, #1565c0); }
.rc-card-actions button.rc-save { margin-left: auto; }
.rc-card-actions button:disabled { opacity: 0.5; cursor: not-allowed; }

.rc-history { margin-top: 18px; }
.rc-history h4 { margin: 0 0 8px; }
.rc-count { color: #90a4ae; font-weight: 400; }
.rc-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.rc-table th, .rc-table td { text-align: left; padding: 6px 10px; border-bottom: 1px solid #eee; }
.rc-table th { color: #607d8b; font-weight: 600; }
.rc-status.failed { color: #c62828; }
.rc-status.finished { color: #2e7d32; }
.rc-dl { background: none; border: none; cursor: pointer; font-size: 15px; }
.rc-empty { color: #90a4ae; font-size: 13px; }

/* #1393: KI-Management-Zusammenfassung */
.rc-summary-btn { background: #e3f2fd; border: 1px solid #b3d4f5; color: #1565c0;
  border-radius: 6px; padding: 6px 12px; cursor: pointer; font-size: 13px; }
.rc-summary-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.rc-modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.45);
  display: flex; align-items: center; justify-content: center; z-index: 1100; padding: 1rem; }
.rc-modal { background: #fff; border-radius: 10px; width: min(640px, 100%); max-height: 88vh;
  overflow-y: auto; box-shadow: 0 10px 40px rgba(0,0,0,0.25); }
.rc-modal-head { display: flex; align-items: center; justify-content: space-between;
  padding: 0.8rem 1.1rem; border-bottom: 1px solid #e0e0e0; }
.rc-modal-head h4 { margin: 0; color: #1565c0; }
.rc-modal-close { background: none; border: none; font-size: 1.1rem; cursor: pointer; color: #757575; }
.rc-modal-body { padding: 1rem 1.1rem; display: flex; flex-direction: column; gap: 0.7rem; }
.rc-summary-text { white-space: pre-wrap; line-height: 1.55; color: #263238; margin: 0; }
.llm-note { font-size: 0.8rem; color: #e65100; margin: 0; }
</style>
