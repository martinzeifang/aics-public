<template>
  <ModuleShell
    class="rb-view"
    :title="$t('nav.risikobewertung.label')"
    :subtitle="$t('risikobewertung.risikobewertungView.multiFrameworkRisikoEditorMitSTRIDEH')"
    module-name="risikobewertung"
    :tabs="rb.selectedProjektObj ? tabs : []"
    v-model="activeTab"
  >
    <FehlerHinweis :text="rb.error" @close="rb.error = ''" />

    <!-- #1569: Firmen-Übersicht (Produkte + Risiko-Cockpit) -->
    <FirmaOverview
      v-if="rb.selectedFirma && !rb.selectedProjektObj && !creatingProjekt"
      modul="risikobewertung"
      :firma="rb.selectedFirma"
      :projekte="firmaProjekte"
      v-model:tab="rb.firmaTab"
      @open="(n: string) => { rb.selectedProjekt = n }"
    />

    <!-- Empty state: kein Projekt gewählt -->
    <div v-else-if="!rb.selectedProjektObj && !creatingProjekt" class="empty-state">
      <h3>{{ rb.projekte.length === 0 ? $t('risikobewertung.risikobewertungView.nochKeinProjekt') : $t('risikobewertung.risikobewertungView.projektWahlen') }}</h3>
      <p v-if="rb.projekte.length === 0">
        {{ $t('risikobewertung.risikobewertungView.legeEinNeuesProjektAnOderWahleLinksE') }}
      </p>
      <p v-else>{{ $t('risikobewertung.risikobewertungView.wahleEinProjektAusDerSidebarUmRisike') }}</p>
      <button class="btn-primary" @click="startNewProjekt">{{ $t('risikobewertung.risikobewertungView.neuesProjekt') }}</button>
    </div>

    <!-- Neues-Projekt-Form -->
    <div v-else-if="creatingProjekt" class="form-card">
      <h3>{{ $t('risikobewertung.risikobewertungView.neuesRisikobewertungsProjekt') }}</h3>
      <div class="form-row">
        <label>{{ $t('common.projektname') }}</label>
        <input v-model="newProjektForm.name" :placeholder="$t('risikobewertung.risikobewertungView.zBMeinProduktRisikoanalyse')" />
      </div>
      <!-- Issue #428/#429: Firma wählen → unternehmen vorbelegen -->
      <div class="form-row">
        <label>{{ $t('common.firma') }}</label>
        <select v-model="newProjektForm.unternehmen" @change="onFirmaChanged">
          <option value="">{{ $t('common.ohneFirma') }}</option>
          <option v-for="k in firmenStore.firmen" :key="k.name" :value="k.name">
            {{ k.name }}<span v-if="k.company"> ({{ k.company }})</span>
          </option>
        </select>
        <small class="hint">
          {{ $t('risikobewertung.risikobewertungView.proFirmaSindMehrereRisikobewertungsP', { v0: existingForFirmaCount }) }}
        </small>
      </div>
      <div class="form-row">
        <label>{{ $t('risikobewertung.risikobewertungView.frameworkWahlen') }}</label>
        <select v-model="newProjektForm.framework">
          <option v-for="fw in rb.frameworks" :key="fw.id" :value="fw.id">{{ fw.label }}</option>
        </select>
        <small class="hint">{{ $t('risikobewertung.risikobewertungView.dasFrameworkLegtDieBewertungslogikUn') }}</small>
      </div>
      <div class="form-row">
        <label>{{ $t('common.description') }}</label>
        <textarea v-model="newProjektForm.beschreibung" rows="3"></textarea>
      </div>
      <div class="form-actions">
        <button class="btn-secondary" @click="creatingProjekt = false">{{ $t('common.cancel') }}</button>
        <button class="btn-primary" @click="onCreateProjekt" :disabled="rb.loading">
          {{ rb.loading ? $t('risikobewertung.risikobewertungView.ladt') : $t('risikobewertung.risikobewertungView.projektAnlegen') }}
        </button>
      </div>
    </div>

    <!-- Hauptansicht mit gewähltem Projekt -->
    <template v-if="rb.selectedProjektObj">
      <!-- Tab: Dashboard -->
      <!-- #1501: bewusst KEIN geteiltes ModuleDashboard. Die Risikobewertung ist die
           Risiko-QUELLE selbst (Risikomatrix, Framework, Einzelrisiken) — nicht ein
           Reifegrad-/Bereiche-/Dokumente-Modul wie CRA/NIS2/AI-Act/DSGVO/WiBA. Das
           generische Schema (Reifegrad-Gauge + Bereichskarten + Dokumente-Soll-Ist)
           passt fachlich nicht; daher eigenes, risikozentrisches Dashboard. -->
      <div v-if="activeTab === 'dashboard'" class="tab-content">
        <div class="dashboard">
          <div class="dash-card framework-info">
            <div class="dash-label">{{ $t('common.projekt') }}</div>
            <div class="dash-value">{{ rb.selectedProjektObj.name }}</div>
            <div class="dash-sub">{{ $t('risikobewertung.risikobewertungView.framework') }} <strong>{{ frameworkLabel(rb.selectedProjektObj.framework) }}</strong>
              <button class="fw-change-btn" @click="openFwChange">{{ $t('risikobewertung.risikobewertungView.andern') }}</button></div>
          </div>
          <div class="dash-card">
            <div class="dash-label">{{ $t('risikobewertung.risikobewertungView.risikenGesamt') }}</div>
            <div class="dash-value">{{ rb.stats.total }}</div>
          </div>
          <div class="dash-card critical">
            <div class="dash-label">{{ $t('common.kritisch') }}</div>
            <div class="dash-value">{{ rb.stats.kritisch }}</div>
          </div>
          <div class="dash-card high">
            <div class="dash-label">{{ $t('common.hoch') }}</div>
            <div class="dash-value">{{ rb.stats.hoch }}</div>
          </div>
          <div class="dash-card resolved">
            <div class="dash-label">{{ $t('risikobewertung.risikobewertungView.gelost') }}</div>
            <div class="dash-value">{{ rb.stats.resolved }}</div>
          </div>
        </div>
        <!-- #1569: Risiko-Cockpit nur auf Firmenebene -->
        <button v-if="firmaDesProjekts" class="btn-secondary cockpit-link"
                @click="rb.openFirma(firmaDesProjekts, 'cockpit')">
          {{ $t('risikobewertung.risikobewertungView.risikoCockpitDerFirmaV0', { v0: firmaDesProjekts }) }}
        </button>
      </div>


      <!-- Tab: Risiken -->
      <div v-if="activeTab === 'risiken'" class="tab-content">
        <!-- Toolbar -->
        <div class="toolbar">
          <input v-model="searchQuery" :placeholder="$t('risikobewertung.risikobewertungView.risikenDurchsuchen')" class="search" />
          <select v-model="filterStatus" class="filter">
            <option value="all">{{ $t('common.alle') }}</option>
            <option value="open">{{ $t('common.offen') }}</option>
            <option value="resolved">{{ $t('risikobewertung.risikobewertungView.gelost') }}</option>
          </select>
          <ZuPruefenFilter v-model="nurZuPruefen" :anzahl="zuPruefenAnzahl" />
          <select v-model="filterLevel" class="filter">
            <option value="all">{{ $t('risikobewertung.risikobewertungView.alleLevel') }}</option>
            <option value="kritisch">{{ $t('common.kritisch') }}</option>
            <option value="hoch">{{ $t('common.hoch') }}</option>
            <option value="mittel">{{ $t('common.mittel') }}</option>
            <option value="niedrig">{{ $t('common.niedrig') }}</option>
          </select>
          <button class="btn-primary" @click="startNewRisiko">{{ $t('risikobewertung.risikobewertungView.neuesRisiko') }}</button>
          <button class="btn-secondary" @click="assistentOpen = true">{{ $t('risikobewertung.risikobewertungView.risikenAssistent') }}</button>
          <!-- Die sieben projektweiten Handlungen stehen seit #1851 in der
               Projekt-Leiste — in allen sechs Modulen an derselben Stelle und
               aus jedem Tab erreichbar. Vorher lagen sie hier und waren nur
               aus dem Risiken-Tab zu erreichen; das Audit-Log gab es
               ausschließlich hier. -->
          <div class="export-group">
            <ImportButton
              v-if="rb.selectedProjekt"
              variant="secondary"
              :endpoint="`/risikobewertung/projekte/${encodeURIComponent(rb.selectedProjekt)}/risiken/import`"
              label="⬆️ Import"
              @imported="onImported"
            />
          </div>
        </div>

        <!-- Risiko-Liste -->
        <div class="risk-list">
          <!-- #2062 -->
          <div v-if="visibleRisiken.length > 0" class="tabelle-scroll">
          <table>
            <thead>
              <tr>
                <th>Nr</th>
                <th>{{ $t('common.name') }}</th>
                <th>{{ $t('common.framework') }}</th>
                <th>{{ $t('risikobewertung.risikobewertungView.risikowert') }}</th>
                <th>{{ $t('risikobewertung.risikobewertungView.level') }}</th>
                <th>{{ $t('common.status') }}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="r in visibleRisiken"
                :key="r.id"
                :class="{ resolved: r.is_resolved }"
                @click="editRisiko(r)"
              >
                <td>{{ r.nr }}</td>
                <td class="name-cell">
                  {{ r.risk_name || r.name }}<NeubewertungBadge :text="r.bewertung_text"
                    modul="risikobewertung" :projekt="rb.selectedProjekt"
                    objekt-pfad="risiken" :objekt-id="r.id"
                    @bestaetigt="rb.selectedProjekt && rb.fetchRisikenForProjekt(rb.selectedProjekt)" />
                  <small v-if="r.beschreibung" class="desc">{{ r.beschreibung.substring(0, 80) }}{{ r.beschreibung.length > 80 ? '…' : '' }}</small>
                </td>
                <td>{{ r.framework }}</td>
                <td>{{ r.risikowert ?? '—' }}</td>
                <td>
                  <span class="level-badge" :style="{ background: r.farbe || '#888' }">
                    {{ r.risiko_label || '—' }}
                  </span>
                </td>
                <td>
                  <!-- #1668: Akzeptanz als eigener Status, unterscheidbar von „Gelöst" -->
                  <span v-if="r.behandlung === 'akzeptiert'" class="status-pill akzeptiert"
                        :title="akzTooltip(r)">{{ $t('risikobewertung.risikobewertungView.akzeptiert') }}</span>
                  <span v-else :class="['status-pill', r.is_resolved ? 'resolved' : 'open']">
                    {{ r.is_resolved ? $t('risikobewertung.risikobewertungView.gelost2') : $t('risikobewertung.risikobewertungView.offen') }}
                  </span>
                </td>
                <td class="action-cell">
                  <button class="btn-small" @click.stop="onCreateIssue(r)" :title="$t('risikobewertung.risikobewertungView.gitHubGitLabIssueAusDiesemRisikoErst')">🐙</button>
                  <button class="btn-small" @click.stop="editRisiko(r)">✎</button>
                  <button class="btn-danger-small" @click.stop="onDeleteRisiko(r)">🗑</button>
                </td>
              </tr>
            </tbody>
          </table>
          </div>
          <div v-else-if="rb.risiken.length === 0" class="empty">
            {{ $t('risikobewertung.risikobewertungView.nochKeineRisikenKlickeNeuesRisiko') }}
          </div>
          <div v-else class="empty">{{ $t('risikobewertung.risikobewertungView.keineRisikenZumFilter') }}</div>
        </div>
      </div>

      <!-- Tab: Bericht — geteiltes Berichts-Center (Sprint #35) + Zusatzformate -->
      <div v-if="activeTab === 'berichte'" class="tab-content">
        <ReportCenterPanel
          v-if="rb.selectedProjekt"
          :api-base="`/risikobewertung/projekte/${encodeURIComponent(rb.selectedProjekt)}`"
          :title="$t('risikobewertung.risikobewertungView.risikobewertungsBerichtsCenter')"
        />
        <!-- Zusatzformate (XLSX/JSON/MD) deckt das Berichts-Center nicht ab -->
        <ExportPanel
          module="risikobewertung"
          :projekt-name="rb.selectedProjekt || ''"
          :formats="['xlsx', 'json', 'md']"
        />
      </div>
    </template>

    <!-- Projekt-Leiste (ModuleShell #project-bar) -->
    <template v-if="rb.selectedProjektObj" #project-bar>
      <h3 class="project-name">{{ rb.selectedProjektObj.name }}
        <span class="project-company">{{ $t('risikobewertung.risikobewertungView.frameworkV0', { v0: frameworkLabel(rb.selectedProjektObj.framework) }) }}</span>
        <button class="fw-change-btn" @click="openFwChange" :title="$t('risikobewertung.risikobewertungView.frameworkNachtraglichAndernAlleRisik')">{{ $t('risikobewertung.risikobewertungView.andern') }}</button>
      </h3>
      <!-- #17 Stufe 1: Rück-Verknüpfung zum CRA-Projekt (Nachweis AI1-01) -->
      <a
        v-if="rb.selectedProjektObj.linked_cra_projekt"
        class="cra-link-badge"
        :href="`#/cra?projekt=${encodeURIComponent(rb.selectedProjektObj.linked_cra_projekt)}`"
        :title="`Diese Risikoanalyse ist als CRA-Risikoabschätzung mit dem Projekt „${rb.selectedProjektObj.linked_cra_projekt}“ verknüpft`"
      >{{ $t('risikobewertung.risikobewertungView.verknupftMitCRAProjektV0', { v0: rb.selectedProjektObj.linked_cra_projekt }) }}</a>
      <!-- Issue #436: Firma wechseln -->
      <FirmaSelector
        :model-value="(rb.selectedProjektObj as any).unternehmen || ''"
        :saving="reassignSaving"
        :success-text="reassignMsg.ok"
        :error-text="reassignMsg.err"
        @save="onReassignFirma"
      />
      <ProjektWerkzeugleiste
        ref="werkzeugleiste"
        api-base="/risikobewertung"
        :projekt-name="rb.selectedProjekt || ''"
        :mass-adapter="rbAdapter"
        :objekt-wort="$t('geteilt.projektWerkzeugleiste.risiken')"
        :wert-wort="$t('geteilt.projektWerkzeugleiste.risikowerte')"
        @reload="onMassRefresh"
      >
        <template #eigene>
          <button class="btn-danger-mini" @click="confirmDeleteProjekt"
                  :title="$t('common.projektLoschen2')">{{ $t('common.projektLoschen') }}</button>
        </template>
      </ProjektWerkzeugleiste>
    </template>

    <!-- #918: Repository pro Projekt (analog CRA), inkl. Token -->
    <template v-if="rb.selectedProjektObj && rb.selectedProjekt" #repo-config>
      <RepoConfigPanel
        api-base="/risikobewertung"
        :projekt-name="rb.selectedProjekt"
      />
    </template>

    <template #modals>
      <!-- #1577: Framework nachträglich ändern → alle Risiken zur Neubewertung -->
      <div v-if="fwChange.open && rb.selectedProjektObj" class="modal-overlay" @mousedown.self="fwChange.open = false">
        <div class="modal-content fw-modal">
          <div class="modal-header">
            <h3>{{ $t('risikobewertung.risikobewertungView.frameworkAndernV0', { v0: rb.selectedProjektObj.name }) }}</h3>
            <button class="btn-close" @click="fwChange.open = false">✕</button>
          </div>
          <div class="modal-body">
            <template v-if="!fwChange.done">
              <p>{{ $t('risikobewertung.risikobewertungView.aktuell') }} <strong>{{ frameworkLabel(rb.selectedProjektObj.framework) }}</strong></p>
              <label class="fw-lbl">{{ $t('risikobewertung.risikobewertungView.neuesFramework') }}</label>
              <select v-model="fwChange.neu" @change="loadFwPreview">
                <option v-for="fw in rb.frameworks" :key="fw.id" :value="fw.id"
                        :disabled="fw.id === rb.selectedProjektObj.framework">{{ fw.label }}</option>
              </select>
              <div v-if="fwChange.preview" class="fw-impact">
                <strong>{{ $t('risikobewertung.risikobewertungView.wasPassiert') }}</strong>
                <ul>
                  <li>{{ $t('common.alle') }} <strong>{{ fwChange.preview.risiken }}</strong> {{ $t('risikobewertung.risikobewertungView.risikenWerdenAufV0Umgestellt', { v0: frameworkLabel(fwChange.neu) }) }}</li>
                  <li>{{ $t('risikobewertung.risikobewertungView.dieBewertungsfelderSindFrameworkSpez', { v0: fwChange.preview.bewertet }) }} <strong>{{ $t('risikobewertung.risikobewertungView.zuruckgesetzt') }}</strong>.</li>
                  <li>{{ $t('risikobewertung.risikobewertungView.dieBisherigeBewertungBleibtNachvollz') }}</li>
                  <li>{{ $t('risikobewertung.risikobewertungView.jedesRisikoWirdAls') }} <strong>{{ $t('risikobewertung.risikobewertungView.neubewertungErforderlich') }}</strong> {{ $t('risikobewertung.risikobewertungView.markiert') }}</li>
                </ul>
                <div v-for="(w, i) in fwChange.preview.warnungen" :key="i" class="fw-warn">⚠️ {{ w }}</div>
              </div>
              <label v-if="fwChange.preview" class="fw-confirm">
                <input type="checkbox" v-model="fwChange.confirm" />
                {{ $t('risikobewertung.risikobewertungView.ichHabeVerstandenDassAlleRisikenNeuB') }}
              </label>
              <FehlerHinweis :text="fwChange.error" @close="fwChange.error = ''" />
            </template>
            <template v-else>
              <p class="fw-ok">{{ $t('risikobewertung.risikobewertungView.frameworkAufV0GeandertV1RisikenSindZ', { v0: frameworkLabel(fwChange.neu), v1: fwChange.done.risiken }) }}</p>
              <p>{{ $t('risikobewertung.risikobewertungView.jetztNeuBewerten') }}</p>
              <div class="fw-next">
                <button class="btn-primary" :title="PROJEKT_AKTIONEN.massenAuto.titel"
                        @click="fwChange.open = false; werkzeugleiste?.oeffneMassenAuto()">
                  {{ PROJEKT_AKTIONEN.massenAuto.text }}</button>
                <button class="btn-secondary" :title="PROJEKT_AKTIONEN.massenPrompt.titel"
                        @click="fwChange.open = false; werkzeugleiste?.oeffneMassenPrompt()">
                  {{ PROJEKT_AKTIONEN.massenPrompt.text }}</button>
              </div>
            </template>
          </div>
          <div class="modal-footer">
            <template v-if="!fwChange.done">
              <button class="btn-secondary" @click="fwChange.open = false">{{ $t('common.cancel') }}</button>
              <button class="btn-primary" :disabled="!fwChange.preview || !fwChange.confirm || fwChange.busy" @click="doFwChange">
                {{ fwChange.busy ? $t('risikobewertung.risikobewertungView.andere') : $t('risikobewertung.risikobewertungView.frameworkAndern') }}</button>
            </template>
            <button v-else class="btn-secondary" @click="fwChange.open = false">{{ $t('risikobewertung.risikobewertungView.spater') }}</button>
          </div>
        </div>
      </div>

      <!-- #1528/#1573: dieselbe Massenbewertung wie in CRA/NIS2/AI Act/DSGVO/WiBA -->

      <!-- Risiken-Assistent (5-Step-Wizard) -->
      <RisikoAssistent
        :open="assistentOpen"
        :projekt-name="rb.selectedProjekt"
        @close="assistentOpen = false"
        @applied="onAssistentApplied"
      />

      <!-- Risiko-Editor -->
      <RisikoEditor
        v-if="editorOpen"
        :risiko="editingRisiko"
        :projekt-name="rb.selectedProjekt || ''"
        :default-framework="rb.selectedProjektObj?.framework"
        :fixed-framework="!!rb.selectedProjektObj"
        @saved="onRisikoSaved"
        @aktualisiert="onRisikoAktualisiert"
        @deleted="onRisikoDeleted"
        @cancel="editorOpen = false"
      />

      <!-- Audit-Log und die Neubewertungs-Übersicht stecken seit #1851 in der
           geteilten Werkzeugleiste (`AuditLogModal`, `IssueNeubewertungModal`)
           — dieselbe Ansicht in allen sechs Modulen. Das Audit-Log zeigt dort
           beide Quellen: den Revisionspfad (wer hat gehandelt) **und** das
           Änderungsprotokoll dieses Moduls (vorher/nachher je Risiko), das
           hier allein stand.

           Der Knopf „🌐 Live-Status holen" der alten Übersicht entfällt: Er
           fragte GitHub live ab (GitLab nur im Nebenzweig) — das tut jetzt
           „🔄 Issue-Status abgleichen" für beide Anbieter, und zwei Wege zum
           selben Stand wären zwei Wahrheiten. -->
    </template>
  </ModuleShell>
</template>

<script setup lang="ts">
import { safeUrl } from '../../utils/safeUrl'
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useRisikobewertungStore, type Risiko } from '../../stores/risikobewertung'
import { useFirmenStore } from '../../stores/firmen'
import apiClient from '../../api/client'
import RisikoEditor from './RisikoEditor.vue'
import NeubewertungBadge from '../../components/shared/NeubewertungBadge.vue'
import ZuPruefenFilter from '../../components/shared/ZuPruefenFilter.vue'  // #2185
import { useZuPruefen } from '../../composables/useZuPruefen'
import { risikoAdapter } from '../../utils/massAdapters'
import RisikoAssistent from './RisikoAssistent.vue'
import RepoConfigPanel from '../../components/RepoConfigPanel.vue'
import FirmaOverview from '../shared/FirmaOverview.vue'
import ModuleShell from '../../components/shared/ModuleShell.vue'
import ExportPanel from '../../components/shared/ExportPanel.vue'
import ReportCenterPanel from '../../components/shared/ReportCenterPanel.vue'
import ImportButton from '../../components/shared/ImportButton.vue'
import FirmaSelector from '../../components/shared/FirmaSelector.vue'
import FehlerHinweis from '../../components/shared/FehlerHinweis.vue'
import ProjektWerkzeugleiste from '../../components/shared/ProjektWerkzeugleiste.vue'
import { PROJEKT_AKTIONEN } from '../../utils/aktionen'
import { t } from '../../i18n'

const rb = useRisikobewertungStore()
const firmenStore = useFirmenStore()
const route = useRoute()

const tabs = [
  { id: 'dashboard', label: t('common.dashboard') },
  { id: 'risiken', label: t('risikobewertung.risikobewertungView.risiken') },
  { id: 'berichte', label: t('common.berichte') },
]
const activeTab = ref<string>('dashboard')

// #1569: Firmen-Ebene — Produktprojekte der gewählten Firma + Firma des Projekts.
const firmaProjekte = computed(() => {
  const counts = new Map<string, number>()
  for (const r of rb.risiken) if (r.projekt) counts.set(r.projekt, (counts.get(r.projekt) ?? 0) + 1)
  return rb.projekte
    .filter((p: any) => (p.unternehmen || '') === rb.selectedFirma)
    .map((p: any) => ({
      name: p.name, produkt: p.produkt || '', sub: frameworkLabel(p.framework),
      count: counts.get(p.name) ?? p.risiken_count ?? 0,
    }))
    .sort((a, b) => (a.produkt || a.name).localeCompare(b.produkt || b.name))
})
const firmaDesProjekts = computed(() => ((rb.selectedProjektObj as any)?.unternehmen || '') as string)

const onImported = async () => {
  if (rb.selectedProjekt) await rb.fetchRisikenForProjekt(rb.selectedProjekt)
}

const creatingProjekt = ref(false)
const newProjektForm = ref({ name: '', framework: t('common.sTRIDE'), beschreibung: '', unternehmen: '' })

const editorOpen = ref(false)
const editingRisiko = ref<Risiko | null>(null)
// #1851: Die Werkzeugleiste hält ihre Dialoge selbst; dieser Ref ist nur da,
// damit der Framework-Wechsel die Massenbewertung als Folgeschritt öffnen kann.
const werkzeugleiste = ref<InstanceType<typeof ProjektWerkzeugleiste> | null>(null)
// #1577: Framework nachträglich ändern
const fwChange = ref<{ open: boolean; neu: string; preview: any; confirm: boolean; busy: boolean; error: string; done: any }>(
  { open: false, neu: '', preview: null, confirm: false, busy: false, error: '', done: null })
function openFwChange() {
  fwChange.value = { open: true, neu: '', preview: null, confirm: false, busy: false, error: '', done: null }
}
async function loadFwPreview() {
  fwChange.value.preview = null; fwChange.value.confirm = false; fwChange.value.error = ''
  if (!rb.selectedProjekt || !fwChange.value.neu) return
  try {
    fwChange.value.preview = (await apiClient.post(
      `/risikobewertung/projekte/${encodeURIComponent(rb.selectedProjekt)}/framework`,
      { framework: fwChange.value.neu, dry_run: true })).data
  } catch (e: any) { fwChange.value.error = e?.response?.data?.error || t('risikobewertung.risikobewertungView.vorschauFehlgeschlagen') }
}
async function doFwChange() {
  if (!rb.selectedProjekt) return
  fwChange.value.busy = true; fwChange.value.error = ''
  try {
    const res = await apiClient.post(`/risikobewertung/projekte/${encodeURIComponent(rb.selectedProjekt)}/framework`,
      { framework: fwChange.value.neu, confirm: true })
    fwChange.value.done = res.data
    await rb.fetchProjekte()
    await rb.fetchRisikenForProjekt(rb.selectedProjekt)
  } catch (e: any) { fwChange.value.error = e?.response?.data?.error || t('risikobewertung.risikobewertungView.frameworkWechselFehlgeschlagen') }
  finally { fwChange.value.busy = false }
}
const rbAdapter = computed(() => risikoAdapter(rb.selectedProjekt || '', rb.risiken))
const assistentOpen = ref(false)

const onAssistentApplied = async (count: number) => {
  if (rb.selectedProjekt) await rb.fetchRisikenForProjekt(rb.selectedProjekt)
}

const onMassRefresh = () => {
  if (rb.selectedProjekt) {
    rb.fetchRisikenForProjekt(rb.selectedProjekt)
  }
}

const searchQuery = ref('')
const filterStatus = ref<'all' | 'open' | 'resolved'>('all')
// #2185: Filter „nur fachlich zu prüfen" (ungeprüfte KI-Bewertung, #1765).
const { nurZuPruefen, anzahl: zuPruefenAnzahl, istZuPruefen } =
  useZuPruefen('risikobewertung', computed(() => rb.selectedProjekt), 'risk')

// #1668: Tooltip für akzeptierte Risiken (Kategorie + Begründung)
const AKZ_KAT: Record<string, string> = {
  nicht_anwendbar: t('risikobewertung.risikobewertungView.nichtAnwendbar'), restrisiko: t('risikobewertung.risikobewertungView.restrisikoNachMassnahmen'),
  kompensierend: t('risikobewertung.risikobewertungView.kompensierendeMassnahme'),
}
function akzTooltip(r: any): string {
  const kat = AKZ_KAT[r.akzeptanz_kategorie] || r.akzeptanz_kategorie || ''
  const von = r.akzeptanz_von ? ` · akzeptiert von ${r.akzeptanz_von}` : ''
  return `Als Risiko akzeptiert${kat ? ' (' + kat + ')' : ''}${von}${r.akzeptanz_grund ? ': ' + r.akzeptanz_grund : ''}`
}
const filterLevel = ref<'all' | 'kritisch' | 'hoch' | 'mittel' | 'niedrig'>('all')

const frameworkLabel = (id: string): string => {
  return rb.frameworks.find(f => f.id === id)?.label || id
}

const visibleRisiken = computed(() => {
  let list = rb.risiken
  if (filterStatus.value === 'open') list = list.filter(r => !r.is_resolved)
  if (filterStatus.value === 'resolved') list = list.filter(r => r.is_resolved)
  if (nurZuPruefen.value) list = list.filter(r => istZuPruefen(r.id))
  if (filterLevel.value !== 'all') {
    list = list.filter(r => (r.risiko_label || '').toLowerCase().includes(filterLevel.value))
  }
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    list = list.filter(r =>
      (r.risk_name || r.name || '').toLowerCase().includes(q) ||
      (r.beschreibung || '').toLowerCase().includes(q),
    )
  }
  return list
})

// Issue #436: Firma des Projekts nachtraeglich aendern
const reassignSaving = ref(false)
const reassignMsg = ref<{ ok: string; err: string }>({ ok: '', err: '' })
const onReassignFirma = async (newFirma: string) => {
  if (!rb.selectedProjekt) return
  reassignSaving.value = true
  reassignMsg.value = { ok: '', err: '' }
  try {
    await rb.updateProjekt(rb.selectedProjekt, { unternehmen: newFirma } as any)
    await rb.fetchProjekte()
    reassignMsg.value.ok = newFirma
      ? `✓ Firma geändert auf „${newFirma}"`
      : t('common.firmenzuordnungEntfernt')
    setTimeout(() => { reassignMsg.value = { ok: '', err: '' } }, 4000)
  } catch (e: any) {
    reassignMsg.value.err = e?.response?.data?.error || t('common.fehlerBeimSpeichern')
  } finally {
    reassignSaving.value = false
  }
}

const startNewProjekt = () => {
  newProjektForm.value = { name: '', framework: t('common.sTRIDE'), beschreibung: '', unternehmen: '' }
  creatingProjekt.value = true
  if (firmenStore.firmen.length === 0) {
    firmenStore.fetchFirmen()
  }
}

// Issue #433: Wenn ein Firma gewaehlt wird, Anzahl existierender
// RB-Projekte fuer diese Firma zaehlen + Name-Vorschlag generieren.
const existingForFirmaCount = computed(() => {
  const k = newProjektForm.value.unternehmen
  if (!k) return 0
  return rb.projekte.filter((p: any) => (p.unternehmen || p.company) === k).length
})

const onFirmaChanged = () => {
  const k = newProjektForm.value.unternehmen
  if (!k) return
  // Falls Name leer ist, einen Default vorschlagen
  if (!newProjektForm.value.name.trim()) {
    const count = rb.projekte.filter((p: any) => (p.unternehmen || p.company) === k).length
    newProjektForm.value.name = count === 0
      ? `${k} – Risikoanalyse`
      : `${k} – Risikoanalyse ${count + 1}`
  }
}

const confirmDeleteProjekt = async () => {
  if (!rb.selectedProjekt) return
  if (!confirm(`RB-Projekt "${rb.selectedProjekt}" wirklich löschen?\n\nAlle Risiken gehen verloren.`)) return
  await rb.deleteProjekt(rb.selectedProjekt)
}

const onCreateProjekt = async () => {
  if (!newProjektForm.value.name.trim()) {
    rb.error = t('common.projektnameIstPflicht')
    return
  }
  const result = await rb.createProjekt({
    name: newProjektForm.value.name.trim(),
    framework: newProjektForm.value.framework,
    beschreibung: newProjektForm.value.beschreibung,
    unternehmen: newProjektForm.value.unternehmen || '',
  } as any)
  if (result) {
    rb.selectedProjekt = result.name
    creatingProjekt.value = false
    await rb.fetchRisikenForProjekt(result.name)
  }
}

const startNewRisiko = () => {
  editingRisiko.value = null
  editorOpen.value = true
}

const editRisiko = (r: Risiko) => {
  editingRisiko.value = r
  editorOpen.value = true
}

const onRisikoSaved = (r: Risiko) => {
  editorOpen.value = false
  if (rb.selectedProjekt) {
    rb.fetchRisikenForProjekt(rb.selectedProjekt)
  }
}

// Neubewertung: Liste frischen, aber den Editor OFFEN lassen (#gelöst-Block
// muss sichtbar bleiben). Kein editorOpen=false hier — das ist der Unterschied.
const onRisikoAktualisiert = (_r: Risiko) => {
  if (rb.selectedProjekt) {
    rb.fetchRisikenForProjekt(rb.selectedProjekt)
  }
}

const onRisikoDeleted = (riskId: number) => {
  editorOpen.value = false
  rb.risiken = rb.risiken.filter(r => r.id !== riskId)
}

const onDeleteRisiko = async (r: Risiko) => {
  if (!r.id || !rb.selectedProjekt) return
  if (!confirm(`Risiko "${r.risk_name || r.name}" wirklich löschen?`)) return
  await rb.deleteRisiko(r.id, rb.selectedProjekt)
}


// #786: Issue aus einem einzelnen Risiko erstellen
const issuesBusy = ref(false)
const onCreateIssue = async (r: Risiko) => {
  if (!r.id || !rb.selectedProjekt) return
  issuesBusy.value = true
  try {
    const { default: api } = await import('../../api/client')
    const res = await api.post(
      `/risikobewertung/projekte/${encodeURIComponent(rb.selectedProjekt)}/risiken/${r.id}/issue`,
      {}, { timeout: 30_000 },
    )
    const url = res.data?.url
    if (url && confirm(`Issue erstellt: ${url}\n\nJetzt öffnen?`)) window.open(url, '_blank', 'noopener')
  } catch (e: any) {
    alert(e?.response?.data?.error || t('risikobewertung.risikobewertungView.issueKonnteNichtErstelltWerdenRepoKo'))
  } finally { issuesBusy.value = false }
}

// Abgleich, Übernahme, Stapel-Anlage, Massenbewertung, Neubewertungs-Übersicht
// und Audit-Log stecken seit #1851 in `ProjektWerkzeugleiste` — dieselben
// sieben Knöpfe mit denselben Namen in allen sechs Modulen. Die `alert()`-
// Fenster sind dabei verschwunden: Sie halten den Browser an und mussten
// weggeklickt werden, bevor man das Ergebnis in der Liste ansehen konnte.

// Issue #426: Bei Wechsel auf 'Alle Projekte' (selectedProjekt=null) NICHT
// leeren — das löscht die Sidebar-Counts und macht visuell den Eindruck,
// als seien alle Projekte verschwunden. Stattdessen alle Risiken nachladen.
watch(() => rb.selectedProjekt, async (name) => {
  if (name) {
    await rb.fetchRisikenForProjekt(name)
  } else {
    await rb.fetchRisiken()
  }
}, { immediate: false })

onMounted(async () => {
  await Promise.all([
    rb.fetchFrameworks(),
    rb.fetchProjekte(),
  ])
  // #1398: Deep-Link via ?projekt=<name> (z. B. aus CRA „Verknüpfte Bewertung öffnen")
  const proj = (route.query.projekt || '') as string
  if (proj && rb.projekte.find(p => p.name === proj)) {
    rb.selectedProjekt = proj
  }
  if (rb.selectedProjekt) {
    await rb.fetchRisikenForProjekt(rb.selectedProjekt)
  }
  // Issue #433: Wenn ?neu=<firma> via Deep-Link aus FirmenView → direkt
  // Anlage-Form oeffnen mit dem Firmen vorausgewaehlt.
  const neuFirma = (route.query.neu || '') as string
  if (neuFirma) {
    if (firmenStore.firmen.length === 0) await firmenStore.fetchFirmen()
    newProjektForm.value = {
      name: '',
      framework: t('common.sTRIDE'),
      beschreibung: '',
      unternehmen: neuFirma,
    }
    creatingProjekt.value = true
    onFirmaChanged()
  }
  // Issue #433: ?projekt=<name> Deep-Link → direkt auf das Projekt selektieren
  const projektQuery = (route.query.projekt || '') as string
  if (projektQuery) {
    rb.selectedProjekt = projektQuery
  }
})
</script>

<style scoped>
.rb-view {
  max-width: 1400px;
}

.project-name { margin: 0; font-size: 16px; flex: 1; color: var(--color-text-primary); }
.project-company { font-weight: 400; color: var(--color-text-secondary); font-size: 13px; }
.fw-change-btn { margin-left: 6px; background: none; border: 1px solid #b3d4f5; color: #1565c0; border-radius: 4px;
  padding: 1px 7px; font-size: 11px; cursor: pointer; }
.fw-change-btn:hover { background: #e3f2fd; }
.fw-modal { width: min(640px, 96vw); }
.fw-lbl { display: block; font-weight: 600; font-size: 13px; margin: 8px 0 4px; }
.fw-modal select { width: 100%; padding: 6px 8px; }
.fw-impact { margin-top: 12px; background: #fff8e1; border: 1px solid #ffe082; border-radius: 6px; padding: 10px 12px; font-size: 13px; }
.fw-impact ul { margin: 6px 0 0; padding-left: 18px; }
.fw-warn { margin-top: 8px; color: #b26a00; font-size: 12px; }
.fw-confirm { display: flex; gap: 6px; align-items: center; margin-top: 12px; font-size: 13px; }
.fw-ok { color: #2e7d32; font-weight: 600; }
.fw-next { display: flex; gap: 8px; flex-wrap: wrap; }
.cra-link-badge {
  display: inline-flex; align-items: center; gap: 4px;
  background: #e3f2fd; color: #1565c0; border: 1px solid #90caf9;
  border-radius: 12px; padding: 3px 10px; font-size: 12px;
  text-decoration: none; white-space: nowrap;
}
.cra-link-badge:hover { background: #bbdefb; }
.btn-danger-mini {
  background: #ffebee; color: #c62828; border: 1px solid #ef5350;
  padding: 5px 12px; border-radius: 4px; cursor: pointer; font-size: 12px;
}
.btn-danger-mini:hover { background: #ffcdd2; }

.alert-error {
  background: #ffebee;
  color: #c62828;
  border: 1px solid #ef5350;
  padding: 10px;
  border-radius: 4px;
  margin-bottom: 12px;
}

.empty-state,
.form-card {
  background: white;
  padding: 32px;
  border-radius: 8px;
  border: 1px solid var(--color-border);
  text-align: center;
}

.form-card {
  text-align: left;
  max-width: 600px;
}

.empty-state h3,
.form-card h3 {
  margin: 0 0 12px;
}

.empty-state p {
  color: #888;
  margin-bottom: 20px;
}

.form-row {
  margin-bottom: 12px;
}

.form-row label {
  display: block;
  font-weight: 600;
  font-size: 13px;
  margin-bottom: 4px;
}

.form-row input,
.form-row select,
.form-row textarea {
  width: 100%;
  padding: 8px 10px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  font-size: 13px;
}

.hint {
  font-size: 12px;
  color: #888;
}

.form-actions {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
  margin-top: 16px;
}

.tab-content { padding: 8px 0; }

/* Dashboard */
.dashboard {
  display: grid;
  grid-template-columns: 2fr repeat(4, 1fr);
  gap: 12px;
  margin-bottom: 16px;
}

.dash-card {
  background: white;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 12px 16px;
}

.dash-card.framework-info {
  background: #e3f2fd;
  border-color: var(--color-primary);
}

.dash-card.critical {
  border-left: 4px solid #d32f2f;
}

.dash-card.high {
  border-left: 4px solid #ff9800;
}

.dash-card.resolved {
  border-left: 4px solid #2e7d32;
}

.dash-label {
  font-size: 11px;
  text-transform: uppercase;
  color: #888;
  letter-spacing: 0.5px;
}

.dash-value {
  font-size: 24px;
  font-weight: 700;
  color: var(--color-primary);
}

.dash-sub {
  font-size: 11px;
  color: #666;
  margin-top: 4px;
}

/* Toolbar */
.toolbar {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
  align-items: center;
  flex-wrap: wrap;
}

.search,
.filter {
  padding: 6px 10px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  font-size: 13px;
}

.search {
  flex: 1;
  min-width: 200px;
}

.export-group {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-left: auto;
}

/* Risk-Liste */
.risk-list {
  background: white;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  overflow: hidden;
}

.risk-list table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.risk-list th {
  background: #f5f5f5;
  text-align: left;
  padding: 10px;
  font-weight: 600;
  border-bottom: 1px solid var(--color-border);
}

.risk-list tbody tr {
  cursor: pointer;
  transition: background 0.1s;
}

.risk-list tbody tr:hover {
  background: #f5f5f5;
}

.risk-list tbody tr.resolved {
  opacity: 0.5;
}

.risk-list td {
  padding: 8px 10px;
  border-bottom: 1px solid #f0f0f0;
}

.name-cell {
  display: flex;
  flex-direction: column;
}

.name-cell .desc {
  color: #888;
  font-size: 11px;
  margin-top: 2px;
}

.level-badge {
  padding: 2px 10px;
  border-radius: 3px;
  color: white;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.status-pill {
  padding: 2px 8px;
  border-radius: 12px;
  font-size: 11px;
  font-weight: 600;
}

.status-pill.open {
  background: #fff3e0;
  color: #e65100;
}

.status-pill.resolved {
  background: #e8f5e9;
  color: #2e7d32;
}

/* #1668: akzeptiertes Restrisiko — eigener Status */
.status-pill.akzeptiert {
  background: #e3f2fd;
  color: #1565c0;
  cursor: help;
}

.action-cell {
  display: flex;
  gap: 4px;
}

.btn-small,
.btn-danger-small {
  padding: 3px 8px;
  border: 1px solid var(--color-border);
  background: white;
  border-radius: 3px;
  cursor: pointer;
  font-size: 12px;
}

.btn-danger-small {
  color: #d32f2f;
  border-color: #d32f2f;
}

.empty {
  padding: 40px;
  text-align: center;
  color: #888;
}

.btn-primary,
.btn-secondary {
  padding: 8px 16px;
  border: none;
  border-radius: 4px;
  cursor: pointer;
  font-size: 13px;
}

.btn-primary {
  background: var(--color-primary);
  color: white;
}

.btn-primary:disabled {
  opacity: 0.6;
}

.btn-secondary {
  background: #e0e0e0;
  color: #333;
}

.muted {
  color: #888;
  font-size: 12px;
}

/* Audit-Modal */
.modal-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}

.modal-content {
  background: white;
  border-radius: 8px;
  max-width: 800px;
  width: 90%;
  max-height: 85vh;
  display: flex;
  flex-direction: column;
}

.modal-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 16px 20px;
  border-bottom: 1px solid var(--color-border);
}

.modal-body {
  padding: 16px 20px;
  overflow-y: auto;
}

.modal-footer {
  padding: 12px 20px;
  border-top: 1px solid var(--color-border);
}

.btn-close {
  background: none;
  border: none;
  font-size: 22px;
  color: #999;
  cursor: pointer;
}

.audit-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.audit-table th {
  background: #f5f5f5;
  padding: 6px 10px;
  text-align: left;
  border-bottom: 1px solid var(--color-border);
}

.audit-table td {
  padding: 5px 10px;
  border-bottom: 1px solid #f0f0f0;
}
.cockpit-link { margin-top: 14px; }
</style>
