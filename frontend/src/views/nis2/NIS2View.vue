<template>
  <ModuleShell
    class="nis2-view"
    title="NIS2 – Cybersicherheit"
    :subtitle="$t('nis2.nIS2View.nIS2RichtlinieAnforderungenInKapitel')"
    module-name="nis2"
    :tabs="store.selectedProjektObj ? tabs : []"
    :groups="store.selectedProjektObj ? navGroups : []"
    persist-key="nis2"
    v-model="activeTab"
  >
    <HelpDialog
      :open="helpOpen"
      :title="$t('nis2.nIS2View.nIS2ErlauterungDerKapitel')"
      subtitle="NIS2-Richtlinie (EU 2022/2555)"
      header-bg="#1565c0"
      :kapitel="constants?.kapitel"
      :bewertung-skala="constants?.bewertung_skala"
      @close="helpOpen = false"
    />

    <FehlerHinweis :text="store.error" @close="store.error = ''" />

    <div v-if="!store.selectedProjektObj" class="empty-state">
      <h3>{{ store.projekte.length === 0 ? $t('nis2.nIS2View.nochKeineNIS2Bewertungen') : $t('nis2.nIS2View.firmaWahlen') }}</h3>
      <p v-if="store.projekte.length === 0">
        {{ $t('nis2.nIS2View.nIS2Ist') }} <strong>{{ $t('nis2.nIS2View.firmenbezogen') }}</strong> {{ $t('nis2.nIS2View.proFirmaEineBewertungLegeEineFirmaMi') }}
      </p>
      <p v-else>{{ $t('common.wahleLinksEineFirmaAusDerSid') }}</p>
      <router-link to="/firmen" class="btn-primary">{{ $t('common.zurFirmenverwaltung') }}</router-link>
    </div>

    <template v-if="store.selectedProjektObj">
      <!-- Tab: Dashboard — einheitlich (#1250) -->
      <div v-if="activeTab === 'dashboard'" class="tab-content">
        <ModuleDashboard
          :gesamt="{ percent: store.reifegrad?.gesamt?.prozent ?? 0, ampel: store.reifegrad?.gesamt?.ampel }"
          :gesamt-stats="dashboardStats"
          :bereiche="dashboardBereiche"
          :offene-punkte="dashboardLuecken"
          :schwelle="dashboardSchwelle"
          :fristen-tab="true"
          :dok-fertig="dokFertig"
          :dok-gesamt="dokGesamt"
          :risiko="risiko"
          :risiko-loading="risikoLoading"
          @open-bereich="(id) => { activeTab = 'anforderungen'; filterKapitel = id }"
          @open-luecken="activeTab = 'anforderungen'"
          @open-punkt="(id) => { activeTab = 'anforderungen'; editAnforderungById(id) }"
          @open-fristen="activeTab = 'fristen'"
          @open-dokumente="activeTab = 'dokumente'"
          @open-risiken="activeTab = 'cockpit'"
        />
      </div>

      <!-- Tab: Pflicht-Doku -->
      <div v-if="activeTab === 'pflichtdoku'" class="tab-content">
        <NIS2PflichtDokuPanel @open-assistenten="activeTab = 'assistenten'" />
      </div>

      <!-- Tab: Assistenten (#1095) -->
      <div v-if="activeTab === 'assistenten'" class="tab-content">
        <AssistentenPanel
          v-if="store.selectedProjekt"
          @applied="onAssistentenApplied"
          @open-in-register="onOpenInRegister"
        />
        <div v-else class="cockpit-hint">{{ $t('nis2.nIS2View.bitteZuerstEinNIS2ProjektAuswahlen') }}</div>
      </div>

      <!-- Tab: Dokumente (Sprint #24) -->
      <div v-if="activeTab === 'dokumente'" class="tab-content">
        <DokumenteRegister
          :modul="'nis2'"
          :projekt="store.selectedProjekt"
          :auto-open-id="registerAutoOpenId"
          @open-assistent="activeTab = 'assistenten'"
        />
      </div>

      <!-- Tab: Risiko-Cockpit (#1082) -->
      <div v-if="activeTab === 'cockpit'" class="tab-content">
        <div v-if="cockpitLoading" class="cockpit-hint">{{ $t('nis2.nIS2View.ladtFirmenZuordnung') }}</div>
        <RiskCockpit v-else-if="cockpitFirmenId != null" :firmen-id="cockpitFirmenId" />
        <div v-else class="cockpit-hint warn">
          {{ $t('common.projektKeinerFirmaZugeordnet') }}
        </div>
      </div>

      <!-- Tab: Vorfälle (Art. 23 · #1194) -->
      <div v-if="activeTab === 'incidents'" class="tab-content">
        <IncidentRegisterPanel :projekt-name="store.selectedProjekt" />
      </div>

      <!-- Tab: Scoping (Art. 2/3 + Art. 26 · #1210/#1211) -->
      <div v-if="activeTab === 'scoping'" class="tab-content">
        <ScopingPanel :projekt-name="store.selectedProjekt" />
      </div>

      <!-- Tab: Registrierung (Art. 27 · #1203) -->
      <div v-if="activeTab === 'registrierung'" class="tab-content">
        <RegistrierungPanel :projekt-name="store.selectedProjekt" />
      </div>

      <!-- Tab: Audits (Art. 32 · #1204) -->
      <div v-if="activeTab === 'audits'" class="tab-content">
        <AuditRegisterPanel :projekt-name="store.selectedProjekt" />
      </div>

      <!-- Tab: Governance (Art. 20 · #1212) -->
      <div v-if="activeTab === 'governance'" class="tab-content">
        <GovernancePanel :projekt-name="store.selectedProjekt" />
      </div>

      <!-- Tab: Fristen & Wiedervorlagen (Art. 21(2)f/27(4) · #1213) -->
      <div v-if="activeTab === 'fristen'" class="tab-content">
        <FristenPanel :projekt-name="store.selectedProjekt" />
      </div>

      <!-- Tab: DVO 2024/2690 (#1220 B) -->
      <div v-if="activeTab === 'dvo'" class="tab-content">
        <DvoPanel :projekt-name="store.selectedProjekt" />
      </div>

      <!-- Tab: Bericht (B2 #1093) -->
      <div v-if="activeTab === 'berichte'" class="tab-content">
        <!-- Sprint #35: einheitliches Berichts-Center (Vorbild SOC/CRA) -->
        <ReportCenterPanel
          v-if="store.selectedProjekt"
          :api-base="`/nis2/projekte/${encodeURIComponent(store.selectedProjekt)}`"
          title="NIS2-Berichts-Center"
        />
        <div v-if="store.selectedProjekt" class="report-card import-card">
          <strong>{{ $t('nis2.nIS2View.import') }}</strong> {{ $t('nis2.nIS2View.einZuvorExportierterExcelFragebogenK') }}
          <ImportButton
            variant="secondary"
            :endpoint="`/nis2/projekte/${encodeURIComponent(store.selectedProjekt)}/fragebogen/import`"
            label="⬆️ Excel-Fragebogen importieren"
            @imported="onImported"
          />
        </div>
      </div>

      <!-- Tab: Anforderungen -->
      <div v-if="activeTab === 'anforderungen'" class="tab-content">

      <!-- Anforderungs-Toolbar -->
      <div class="anf-toolbar">
        <input v-model="searchQuery" :placeholder="$t('common.anforderungenDurchsuchen')" class="search" />
        <select v-model="filterKapitel" class="filter">
          <option value="">{{ $t('common.alleKapitel') }}</option>
          <option v-for="k in chapters" :key="k" :value="k">{{ k }}</option>
        </select>
        <select v-model="filterStatus" class="filter">
          <option value="all">{{ $t('common.alle') }}</option>
          <option value="pending">{{ $t('common.ausstehend') }}</option>
          <option value="partial">{{ $t('common.teilweise') }}</option>
          <option value="complete">{{ $t('common.vollstaendig') }}</option>
        </select>
        <ZuPruefenFilter v-model="nurZuPruefen" :anzahl="zuPruefenAnzahl" />
        <!-- Die Massenbewertung steht seit #1851 in der Projekt-Leiste — aus
             jedem Tab erreichbar, nicht nur aus diesem. -->
        <span class="info">{{ visible.length }} / {{ store.anforderungen.length }}</span>

        <div class="export-group">
          <span>{{ $t('common.export') }}</span>
          <DownloadButton :endpoint="stripApi(exportUrl('xlsx'))" class="export-btn">{{ $t('nis2.nIS2View.excel') }}</DownloadButton>
          <DownloadButton :endpoint="stripApi(exportUrl('docx'))" class="export-btn">{{ $t('common.word') }}</DownloadButton>
          <DownloadButton :endpoint="stripApi(exportUrl('pdf'))" class="export-btn">{{ $t('common.pDF2') }}</DownloadButton>
          <ImportButton
            v-if="store.selectedProjekt"
            variant="secondary"
            :endpoint="`/nis2/projekte/${encodeURIComponent(store.selectedProjekt)}/fragebogen/import`"
            label="⬆️ Import"
            @imported="onImported"
          />
          <button class="btn-small" @click="customDialogOpen = true">{{ $t('nis2.nIS2View.custom') }}</button>
        </div>
      </div>

      <!-- Anforderungs-Liste -->
      <div class="anf-list">
        <table v-if="visible.length > 0">
          <thead>
            <tr>
              <th>ID</th>
              <th>{{ $t('common.kapitel') }}</th>
              <th>{{ $t('common.titel') }}</th>
              <th>{{ $t('common.bewertung') }}</th>
              <th>{{ $t('common.status') }}</th>
              <th>{{ $t('common.gewichtung') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in visible" :key="r.id" @click="editAnforderung(r)">
              <td><code>{{ r.id }}</code></td>
              <td>{{ r.kapitel }}</td>
              <td class="title-cell">{{ r.titel }}<NeubewertungBadge :text="r.kommentar" modul="nis2"
                :projekt="store.selectedProjekt" objekt-pfad="anforderungen"
                :objekt-id="r.id" @bestaetigt="reloadProjekt()" /></td>
              <td>
                <span class="score-pill" :style="{ background: scoreColor(r.bewertung) }">
                  {{ r.bewertung }}
                </span>
              </td>
              <td>
                <span :class="['status-pill', r.status]">{{ statusLabel(r.status) }}</span>
              </td>
              <td>{{ r.gewichtung }}</td>
            </tr>
          </tbody>
        </table>
        <div v-else class="empty">{{ $t('common.keineAnforderungenZumFilter') }}</div>
      </div>

      </div>
    </template>

    <!-- Projekt-Leiste (ModuleShell #project-bar) -->
    <template v-if="store.selectedProjektObj" #project-bar>
      <h3 class="project-name">{{ store.selectedProjektObj.name }}</h3>
      <FirmaSelector
        :model-value="(store.selectedProjektObj as any)?.unternehmen || ''"
        :saving="reassignSaving"
        :success-text="reassignMsg.ok"
        :error-text="reassignMsg.err"
        @save="onReassignFirma"
      />
      <!-- #1851: die sieben projektweiten Handlungen aus der geteilten
           Werkzeugleiste — gleich benannt und gleich angeordnet wie in den
           übrigen fünf Modulen. Die Massenbewertung ist mitgewandert: Sie gilt
           dem Projekt und war vorher nur aus dem Anforderungs-Tab erreichbar. -->
      <ProjektWerkzeugleiste
        api-base="/nis2"
        :projekt-name="store.selectedProjekt || ''"
        :mass-adapter="reqAdapter"
        :objekt-wort="$t('geteilt.projektWerkzeugleiste.anforderungen')"
        :wert-wort="$t('geteilt.projektWerkzeugleiste.bewertungenWort')"
        @reload="reloadProjekt"
      >
        <template #eigene>
          <button class="btn-danger-mini" @click="confirmDeleteProjekt"
                  :title="$t('common.projektLoschen2')">{{ $t('common.projektLoschen') }}</button>
        </template>
      </ProjektWerkzeugleiste>
    </template>

    <!-- #862: Repository pro Projekt -->
    <template v-if="store.selectedProjektObj && store.selectedProjekt" #repo-config>
      <RepoConfigPanel :api-base="'/nis2'" :projekt-name="store.selectedProjekt" />
    </template>

    <template #modals>
      <!-- Editor -->
      <RequirementEditor
        v-if="editingReq"
        :requirement="editingReq"
        @save="onSaveBewertung"
        @cancel="editingReq = null"
      >
        <template #actions>
          <RequirementActions
            :requirement="editingReq"
            :projekt-name="store.selectedProjekt || ''"
            api-base="/nis2"
            @saved="onActionSaved"
            @error="(msg: string) => store.error = msg"
          />
        </template>
      </RequirementEditor>

      <!-- Custom-Anforderungs-Dialog -->
      <div v-if="customDialogOpen" class="modal-overlay" @mousedown.self="customDialogOpen = false">
        <div class="modal-content custom-modal">
          <h3>{{ $t('nis2.nIS2View.neueCustomAnforderung') }}</h3>
          <div class="form-row">
            <label>ID *</label>
            <input v-model="customForm.id" placeholder="z.B. NIS-CUSTOM-01" />
          </div>
          <div class="form-row">
            <label>{{ $t('common.kapitel') }}</label>
            <select v-model="customForm.kapitel">
              <option v-for="k in chapters" :key="k" :value="k">{{ k }}</option>
            </select>
          </div>
          <div class="form-row">
            <label>{{ $t('nis2.nIS2View.titel') }}</label>
            <input v-model="customForm.titel" />
          </div>
          <div class="form-row">
            <label>{{ $t('common.description') }}</label>
            <textarea v-model="customForm.beschreibung" rows="3"></textarea>
          </div>
          <div class="form-row">
            <label>{{ $t('nis2.nIS2View.hinweise') }}</label>
            <textarea v-model="customForm.hinweise" rows="2"></textarea>
          </div>
          <div class="form-row">
            <label>{{ $t('nis2.nIS2View.gewichtung') }}</label>
            <input v-model.number="customForm.gewichtung" type="number" min="1" max="3" />
          </div>
          <div class="modal-actions">
            <button class="btn-secondary" @click="customDialogOpen = false">{{ $t('common.cancel') }}</button>
            <button class="btn-primary" @click="onSaveCustom">{{ $t('common.anlegen') }}</button>
          </div>
        </div>
      </div>
    </template>

  </ModuleShell>
</template>

<script setup lang="ts">
import DownloadButton from '../../components/shared/DownloadButton.vue'
import NeubewertungBadge from '../../components/shared/NeubewertungBadge.vue'

const stripApi = (u: string): string => u.replace(/^\/api/, '')
import { ref, computed, nextTick, onMounted, watch } from 'vue'
import { useProjektLader } from '../../composables/useProjektLader'
import { useNis2Store } from '../../stores/nis2'
import { useFirmenStore } from '../../stores/firmen'
import { useRoute } from 'vue-router'
import FirmaSelector from '../../components/shared/FirmaSelector.vue'
import ModuleDashboard from '../../components/shared/ModuleDashboard.vue'
import type { DashboardStat } from '../../components/shared/ModuleDashboard.vue'
import { useModuleDashboard } from '../../composables/useModuleDashboard'
import RequirementEditor from '../../components/shared/RequirementEditor.vue'
import RequirementActions from '../../components/shared/RequirementActions.vue'
import ZuPruefenFilter from '../../components/shared/ZuPruefenFilter.vue'  // #2185
import { useZuPruefen } from '../../composables/useZuPruefen'
import ProjektWerkzeugleiste from '../../components/shared/ProjektWerkzeugleiste.vue'
import { requirementAdapter } from '../../utils/massAdapters'
import ImportButton from '../../components/shared/ImportButton.vue'
import HelpDialog from '../../components/shared/HelpDialog.vue'
import ModuleShell from '../../components/shared/ModuleShell.vue'
import ReportCenterPanel from '../../components/shared/ReportCenterPanel.vue'
import apiClient from '../../api/client'
import NIS2PflichtDokuPanel from './NIS2PflichtDokuPanel.vue'
import RepoConfigPanel from '../../components/RepoConfigPanel.vue'
import AssistentenPanel from './AssistentenPanel.vue'
import IncidentRegisterPanel from './IncidentRegisterPanel.vue'
import ScopingPanel from './ScopingPanel.vue'
import RegistrierungPanel from './RegistrierungPanel.vue'
import AuditRegisterPanel from './AuditRegisterPanel.vue'
import GovernancePanel from './GovernancePanel.vue'
import FristenPanel from './FristenPanel.vue'
import DvoPanel from './DvoPanel.vue'
import DokumenteRegister from '../shared/DokumenteRegister.vue'
import RiskCockpit from '../shared/RiskCockpit.vue'
import FehlerHinweis from '../../components/shared/FehlerHinweis.vue'
// `t` ist in dieser Maske schon belegt (lokale Variable/Parameter) —
// deshalb unter anderem Namen. Ein Import überdeckt eine lokale
// Bindung nicht, er kollidiert mit ihr: Der Aufruf trifft die
// Variable, und die ist keine Funktion. Gefunden hat das der
// Typprüfer (#1858), nicht der Build.
import { t as uebersetze } from '../../i18n'

const store = useNis2Store()

// #1250: einheitliches Dashboard
const { dokFertig, dokGesamt, risiko, risikoLoading, loadAll: loadDashboardExtras } =
  useModuleDashboard('nis2')

const tabs = [
  { id: 'dashboard', label: uebersetze('common.dashboard') },
  { id: 'pflichtdoku', label: uebersetze('common.dokumentation') },
  { id: 'cockpit', label: uebersetze('common.risikoCockpit') },
  { id: 'incidents', label: uebersetze('nis2.nIS2View.vorfalle') },
  { id: 'scoping', label: uebersetze('nis2.nIS2View.scoping') },
  { id: 'registrierung', label: uebersetze('nis2.nIS2View.registrierung') },
  { id: 'audits', label: uebersetze('nis2.nIS2View.audits') },
  { id: 'governance', label: uebersetze('nis2.nIS2View.governance') },
  { id: 'fristen', label: uebersetze('nis2.nIS2View.fristen') },
  { id: 'dvo', label: '📜 DVO 2690' },
  { id: 'anforderungen', label: uebersetze('common.anforderungen') },
  { id: 'assistenten', label: uebersetze('common.assistenten') },
  { id: 'dokumente', label: uebersetze('common.dokumente') },
  { id: 'berichte', label: uebersetze('common.berichte') },
]

// Gruppierte Navigation (Sprint #34, #1373) — gemeinsame Taxonomie
const navGroups = [
  { id: 'ueberblick', label: uebersetze('common.uberblick'), tabs: [
    { id: 'dashboard', label: uebersetze('common.dashboard') },
    { id: 'cockpit', label: uebersetze('common.risikoCockpit') },
  ] },
  { id: 'register', label: uebersetze('common.complianceRegister'), tabs: [
    { id: 'anforderungen', label: uebersetze('common.anforderungen') },
    { id: 'scoping', label: uebersetze('nis2.nIS2View.scoping') },
    { id: 'registrierung', label: uebersetze('nis2.nIS2View.registrierung') },
    { id: 'dvo', label: '📜 DVO 2690' },
    { id: 'governance', label: uebersetze('nis2.nIS2View.governance') },
    { id: 'audits', label: uebersetze('nis2.nIS2View.audits') },
  ] },
  { id: 'tagesbetrieb', label: uebersetze('common.tagesbetrieb'), tabs: [
    { id: 'incidents', label: uebersetze('nis2.nIS2View.vorfalle') },
    { id: 'fristen', label: uebersetze('nis2.nIS2View.fristen') },
  ] },
  { id: 'doku', label: uebersetze('common.dokumentation2'), tabs: [
    { id: 'pflichtdoku', label: uebersetze('common.dokumentation') },
    { id: 'dokumente', label: uebersetze('common.dokumente') },
    { id: 'assistenten', label: uebersetze('common.assistenten') },
  ] },
  { id: 'berichte', label: uebersetze('common.berichte2'), tabs: [
    { id: 'berichte', label: uebersetze('common.berichte') },
  ] },
]
const activeTab = ref<string>('dashboard')
// #1573: ein Adapter für Sammel-Prompt- und automatische Massenbewertung.
// Die Dialoge öffnet seit #1851 die `ProjektWerkzeugleiste`, der Adapter ist
// ihre Prop — ohne ihn blieben die beiden Knöpfe dort aus.
const reqAdapter = computed(() => requirementAdapter('/nis2', store.selectedProjekt || '', store.anforderungen))

// #1095: Der Assistenten-Tab hat einen Wizard angewendet (z.B. Klassifikator,
// Sektor-Template) — Projektliste + Pflicht-Doku-abgeleitete Daten neu laden.
const onAssistentenApplied = async () => {
  await store.fetchProjekte()
  await reloadProjekt()
}

// #1240/#1235: „Als Dokument speichern" → Dokumente-Register, Dokument öffnen.
const registerAutoOpenId = ref<number | null>(null)
const onOpenInRegister = async (id: number) => {
  registerAutoOpenId.value = null  // Reset, damit der Watcher auch bei gleicher ID feuert
  activeTab.value = 'dokumente'
  await nextTick()
  registerAutoOpenId.value = id
}

// Risiko-Cockpit-Tab (#1082): Firmen-Zuordnung des Projekts auflösen.
const cockpitFirmenId = ref<number | null>(null)
const cockpitLoading = ref(false)
const loadCockpitFirma = async () => {
  if (!store.selectedProjekt) {
    cockpitFirmenId.value = null
    return
  }
  cockpitLoading.value = true
  try {
    const res = await apiClient.get(
      `/risk-cockpit/by-projekt/nis2/${encodeURIComponent(store.selectedProjekt)}`,
    )
    cockpitFirmenId.value = res.data?.unassigned ? null : (res.data?.firmen_id ?? null)
  } catch {
    cockpitFirmenId.value = null
  } finally {
    cockpitLoading.value = false
  }
}
const firmenStore = useFirmenStore()
const route = useRoute()
const helpOpen = ref(false)
const constants = ref<any | null>(null)
const loadConstants = async () => {
  if (constants.value) return
  try {
    const res = await apiClient.get('/nis2/constants')
    constants.value = res.data
  } catch { /* ignore */ }
}

// Stapel-Anlage, Abgleich und Übernahme stecken seit #1851 in
// `ProjektWerkzeugleiste`. Zwei NIS2-Eigenheiten sind dabei bewusst entfallen:
// eine zweite Rückfrage vor der Stapel-Anlage (die Leiste fragt selbst) und
// ein pauschaler Text für jeden HTTP-400 — der verdeckte, was der Server
// tatsächlich beanstandet hat. Gemeldet wird jetzt in einer `FehlerHinweis`-
// Leiste statt in `alert()`: Die hält den Browser nicht an und muss nicht
// weggeklickt werden, bevor man das Ergebnis in der Liste ansehen kann.

const confirmDeleteProjekt = async () => {
  if (!store.selectedProjekt) return
  if (!confirm(`NIS2-Projekt "${store.selectedProjekt}" wirklich löschen?\n\nAlle Bewertungen gehen verloren.`)) return
  await store.deleteProjekt(store.selectedProjekt)
}

const onImported = async () => {
  if (!store.selectedProjekt) return
  await store.fetchAnforderungen(store.selectedProjekt)
  await store.fetchReifegrad(store.selectedProjekt)
}

const creating = ref(false)
const newForm = ref({ name: '', unternehmen: '', einrichtungsklasse: '', beschreibung: '' })

const editingReq = ref<any | null>(null)
const customDialogOpen = ref(false)
const customForm = ref({ id: '', kapitel: 'NIS1', titel: '', beschreibung: '', hinweise: '', gewichtung: 1 })

const searchQuery = ref('')
const filterKapitel = ref('')
const filterStatus = ref<'all' | 'pending' | 'partial' | 'complete'>('all')
// #2185: Filter „nur fachlich zu prüfen" (ungeprüfte KI-Bewertung, #1765).
const { nurZuPruefen, anzahl: zuPruefenAnzahl, istZuPruefen } =
  useZuPruefen('nis2', computed(() => store.selectedProjekt), 'requirement')

const chapters = computed(() => {
  const set = new Set<string>()
  for (const a of store.anforderungen) set.add(a.kapitel)
  return Array.from(set).sort()
})

// #1250: Modul-Daten → einheitliche Dashboard-Props
// #2041: Schlüssel + Werte statt fertiger Sätze.
const dashboardStats = computed<DashboardStat[]>(() => [
  { key: 'geteilt.moduleDashboard.statPunkte',
    werte: { v0: store.reifegrad?.gesamt?.punkte_aktuell ?? 0,
             v1: store.reifegrad?.gesamt?.punkte_max ?? 0 } },
  { key: 'geteilt.moduleDashboard.statAnforderungen', werte: { v0: store.anforderungen.length } },
])
const dashboardBereiche = computed(() =>
  Object.entries(store.reifegrad?.kapitel || {}).map(([kapitel, data]: [string, any]) => ({
    id: kapitel,
    percent: data.prozent ?? 0,
    bewertet: data.bewertet ?? 0,
    gesamt: data.gesamt ?? 0,
    ampel: data.ampel,
  })),
)
const dashboardLuecken = computed(() =>
  (store.reifegrad?.luecken || []).map((l: any) => ({
    id: l.id, titel: l.titel, bewertung: l.bewertung,
  })),
)

/** #2066: Die Schwelle, mit der der Server gerechnet hat — nicht geraten. */
const dashboardSchwelle = computed(() => store.reifegrad?.luecken_schwelle ?? 4)

const visible = computed(() => {
  let list = store.anforderungen
  if (filterKapitel.value) list = list.filter(a => a.kapitel === filterKapitel.value)
  if (filterStatus.value !== 'all') list = list.filter(a => a.status === filterStatus.value)
  if (nurZuPruefen.value) list = list.filter(a => istZuPruefen(a.id))
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    list = list.filter(a =>
      a.id.toLowerCase().includes(q) ||
      (a.titel || '').toLowerCase().includes(q) ||
      (a.beschreibung || '').toLowerCase().includes(q),
    )
  }
  return list
})

const SCORE_COLORS = ['#9e9e9e', '#c62828', '#e65100', '#f57f17', '#558b2f', '#2e7d32']
const scoreColor = (s: number) => SCORE_COLORS[s] || '#9e9e9e'

const statusLabel = (s: string): string => {
  if (s === 'complete') return uebersetze('common.vollstaendig')
  if (s === 'partial') return uebersetze('common.teilweise')
  return uebersetze('common.ausstehend')
}

const exportUrl = (fmt: string): string => {
  if (!store.selectedProjekt) return '#'
  return `/api/nis2/projekte/${encodeURIComponent(store.selectedProjekt)}/report?format=${fmt}`
}

// Issue #436: Firma des Projekts nachtraeglich aendern
const reassignSaving = ref(false)
const reassignMsg = ref<{ ok: string; err: string }>({ ok: '', err: '' })
const onReassignFirma = async (newFirma: string) => {
  if (!store.selectedProjekt) return
  reassignSaving.value = true
  reassignMsg.value = { ok: '', err: '' }
  try {
    await store.updateProjekt(store.selectedProjekt, { unternehmen: newFirma } as any)
    await store.fetchProjekte()
    reassignMsg.value.ok = newFirma ? `✓ Firma geändert auf „${newFirma}"` : uebersetze('common.firmenzuordnungEntfernt')
    setTimeout(() => { reassignMsg.value = { ok: '', err: '' } }, 4000)
  } catch (e: any) {
    reassignMsg.value.err = e?.response?.data?.error || uebersetze('common.fehlerBeimSpeichern')
  } finally {
    reassignSaving.value = false
  }
}

const startNew = () => {
  newForm.value = { name: '', unternehmen: '', einrichtungsklasse: '', beschreibung: '' }
  creating.value = true
  if (firmenStore.firmen.length === 0) firmenStore.fetchFirmen()
}

const onCreate = async () => {
  if (!newForm.value.name.trim()) {
    store.error = uebersetze('common.projektnameIstPflicht')
    return
  }
  const result = await store.createProjekt(newForm.value)
  if (result) {
    store.selectedProjekt = result.name
    creating.value = false
    await reloadProjekt()
  }
}

const editAnforderung = (req: any) => {
  editingReq.value = req
}

const editAnforderungById = (id: string) => {
  const r = store.anforderungen.find(a => a.id === id)
  if (r) editingReq.value = r
}

const onActionSaved = async () => {
  editingReq.value = null
  await reloadProjekt()
}

const onSaveBewertung = async (data: any) => {
  if (!editingReq.value || !store.selectedProjekt) return
  const ok = await store.saveBewertung(store.selectedProjekt, editingReq.value.id, data)
  if (ok) {
    editingReq.value = null
    await store.fetchReifegrad(store.selectedProjekt)
    await store.fetchAnforderungen(store.selectedProjekt)
  }
}

const onSaveCustom = async () => {
  if (!customForm.value.id || !customForm.value.titel) {
    store.error = uebersetze('nis2.nIS2View.iDUndTitelSindPflicht')
    return
  }
  const ok = await store.saveCustomAnforderung(customForm.value)
  if (ok) {
    customDialogOpen.value = false
    customForm.value = { id: '', kapitel: 'NIS1', titel: '', beschreibung: '', hinweise: '', gewichtung: 1 }
    if (store.selectedProjekt) await store.fetchAnforderungen(store.selectedProjekt)
  }
}

/**
 * #2025/#2044: Entprellt und gegen Überholer gesichert. Diese Funktion
 * wurde aus 7 Stellen gerufen und startete je Lauf mehrere
 * parallele Lader — ein Tab-Wechsel, ein gespeicherter Wert und ein
 * geschlossenes Modal in derselben Sekunde ergaben drei vollständige
 * Ladungen. Gemessen: 37 Schwälle an einem Tag, der größte mit 56
 * Anfragen in 4 Sekunden, darin dieselbe Anfrage bis zu 4×.
 */
const _ladeProjekt = async (_projekt: string) => {
  if (!store.selectedProjekt) return
  await Promise.all([
    store.fetchAnforderungen(store.selectedProjekt),
    store.fetchReifegrad(store.selectedProjekt),
    loadDashboardExtras(store.selectedProjekt),
  ])
}

const _lader = useProjektLader(_ladeProjekt)
const reloadProjekt = () => _lader.nachladen(store.selectedProjekt)

watch(() => store.selectedProjekt, async (n) => {
  if (n) {
    await reloadProjekt()
    if (activeTab.value === 'cockpit') await loadCockpitFirma()
  } else {
    cockpitFirmenId.value = null
  }
}, { immediate: false })

watch(activeTab, async (t) => {
  if (t === 'cockpit') await loadCockpitFirma()
})

onMounted(async () => {
  await loadConstants()
  await store.fetchProjekte()
  // Issue #434: Deep-Link via ?projekt=<firma> aus FirmenView
  const proj = (route.query.projekt || '') as string
  if (proj) {
    store.selectedProjekt = proj
  }
  if (store.selectedProjekt) await reloadProjekt()
})
</script>

<style scoped>
.nis2-view {
  max-width: 1400px;
}

.header {
  margin-bottom: 16px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--color-border);
}

.header { display: flex; align-items: flex-end; gap: 16px; }
.header h2 { margin: 0; font-size: 22px; flex: 1; }
.header p { margin: 2px 0 0; color: #888; font-size: 13px; flex: 2; }
.help-btn {
  background: var(--color-background); color: var(--color-primary);
  border: 1px solid var(--color-border); padding: 6px 14px; border-radius: 4px;
  cursor: pointer; font-size: 14px;
}
.help-btn:hover { background: var(--color-border); }

.project-bar {
  display: flex; align-items: center; gap: 12px;
  padding: 10px 14px; background: var(--color-background);
  border: 1px solid var(--color-border); border-radius: 6px;
  margin-bottom: 12px;
}
.project-name { margin: 0; font-size: 16px; flex: 1; color: var(--color-text-primary); }
.project-company { font-weight: 400; color: var(--color-text-secondary); font-size: 13px; }
.btn-danger-mini {
  background: #ffebee; color: #c62828; border: 1px solid #ef5350;
  padding: 5px 12px; border-radius: 4px; cursor: pointer; font-size: 12px;
}
.btn-danger-mini:hover { background: #ffcdd2; }

.alert-error {
  background: #ffebee; color: #c62828; padding: 10px; border-radius: 4px; margin-bottom: 12px;
  border: 1px solid #ef5350;
}

.empty-state, .form-card {
  background: white; padding: 32px; border-radius: 8px; border: 1px solid var(--color-border);
}

.empty-state {
  text-align: center;
}

.empty-state h3 { margin: 0 0 12px; }
.empty-state p { color: #888; margin-bottom: 20px; }

.form-card { max-width: 600px; }
.form-card h3 { margin: 0 0 16px; }

.form-row { margin-bottom: 12px; }
.form-row label { display: block; font-weight: 600; font-size: 13px; margin-bottom: 4px; }
.form-row input,
.form-row select,
.form-row textarea {
  width: 100%; padding: 8px 10px; border: 1px solid var(--color-border);
  border-radius: 4px; font-size: 13px;
}

.form-actions {
  display: flex; gap: 8px; justify-content: flex-end; margin-top: 16px;
}

.dashboard {
  display: grid;
  grid-template-columns: 280px 1fr;
  gap: 16px;
  margin-bottom: 16px;
}

.gauge-card {
  background: white;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  padding: 16px;
  display: flex;
  flex-direction: column;
  align-items: center;
}

.gauge-stats {
  margin-top: 12px;
  text-align: center;
  font-size: 12px;
  color: #666;
}

.gauge-stats div { margin-bottom: 4px; }

.chapters-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
  gap: 12px;
}

.luecken-section {
  background: white;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 12px 16px;
  margin-bottom: 16px;
}

.luecken-section h3 {
  margin: 0 0 8px;
  font-size: 14px;
}

.luecken-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.luecken-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  background: #fff8e1;
  border-radius: 4px;
  cursor: pointer;
  font-size: 12px;
  transition: background 0.1s;
}

.luecken-item:hover {
  background: #fff3c4;
}

.luecken-item code {
  background: white;
  padding: 1px 6px;
  border-radius: 3px;
  font-size: 11px;
}

.luecken-item strong {
  flex: 1;
  font-weight: 500;
}

.luecken-meta {
  font-size: 11px;
  color: #666;
}

.anf-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.search { flex: 1; min-width: 200px; padding: 6px 10px; border: 1px solid var(--color-border);
  border-radius: 4px; font-size: 13px; }

.filter { padding: 6px 10px; border: 1px solid var(--color-border); border-radius: 4px; font-size: 13px; }

.info { color: #888; font-size: 12px; }

.export-group {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-left: auto;
  font-size: 12px;
  color: #666;
}

.export-btn {
  padding: 5px 10px;
  background: white;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  font-size: 12px;
  text-decoration: none;
  color: #333;
}

.export-btn:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.anf-list {
  background: white;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  overflow: hidden;
}

.anf-list table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.anf-list th {
  background: #f5f5f5;
  text-align: left;
  padding: 10px;
  font-weight: 600;
  border-bottom: 1px solid var(--color-border);
}

.anf-list tbody tr {
  cursor: pointer;
}

.anf-list tbody tr:hover {
  background: #f5f5f5;
}

.anf-list td {
  padding: 8px 10px;
  border-bottom: 1px solid #f0f0f0;
}

.title-cell {
  max-width: 400px;
}

.score-pill {
  padding: 2px 10px;
  border-radius: 3px;
  color: white;
  font-size: 11px;
  font-weight: 600;
}

.status-pill {
  padding: 2px 8px;
  border-radius: 12px;
  font-size: 11px;
  font-weight: 600;
}

.status-pill.pending { background: #f3e5f5; color: #6a1b9a; }
.status-pill.partial { background: #fff3e0; color: #e65100; }
.status-pill.complete { background: #e8f5e9; color: #2e7d32; }

.empty { padding: 40px; text-align: center; color: #888; }

.btn-primary, .btn-secondary, .btn-small {
  padding: 8px 16px; border: none; border-radius: 4px; cursor: pointer; font-size: 13px;
}

.btn-primary { background: var(--color-primary); color: white; }
.btn-secondary { background: #e0e0e0; color: #333; }
.btn-small {
  padding: 5px 10px;
  background: white;
  border: 1px solid var(--color-border);
  font-size: 12px;
}

.btn-small:hover { border-color: var(--color-primary); }

/* Custom-Modal */
.modal-overlay {
  position: fixed; inset: 0; background: rgba(0,0,0,0.5);
  display: flex; align-items: center; justify-content: center; z-index: 1000;
}

.modal-content {
  background: white; border-radius: 8px; padding: 24px;
  max-width: 500px; width: 90%;
  max-height: 90vh; overflow-y: auto;
}

.custom-modal h3 { margin: 0 0 16px; color: var(--color-primary); }

.modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }

@media (max-width: 768px) {
  .dashboard { grid-template-columns: 1fr; }
}

.tab-content { padding: 16px 0; }
.report-card {
  background: white; border: 1px solid #ddd; border-radius: 8px;
  padding: 24px; box-shadow: 0 1px 3px rgba(0,0,0,0.05);
}
.report-card h3 { margin: 0 0 12px; color: #1565c0; }
.report-card > p { color: #555; line-height: 1.6; }
.report-buttons {
  display: flex; gap: 10px; margin-top: 16px; flex-wrap: wrap;
}
.report-btn {
  padding: 10px 20px; background: #1565c0; color: white;
  border: none; border-radius: 4px; font-size: 14px;
}
.import-hint {
  margin-top: 24px; padding-top: 16px; border-top: 1px dashed #ddd;
  color: #555; font-size: 13px;
}
.import-card { margin-top: 16px; color: #555; font-size: 13px; max-width: 700px; }

.assistenten-intro {
  background: #ede7f6; border-left: 4px solid #7b1fa2; padding: 14px 18px;
  border-radius: 8px; margin-bottom: 16px;
}
.assistenten-intro h3 { margin: 0 0 6px; color: #4a148c; }
.assistenten-intro p { margin: 0; color: #444; font-size: 13px; }

.cockpit-hint {
  background: white; border: 1px solid #ddd; border-radius: 8px;
  padding: 24px; color: #555; font-size: 14px;
}
.cockpit-hint.warn {
  background: #fff3e0; border-color: #ffb74d; color: #e65100;
}
</style>
