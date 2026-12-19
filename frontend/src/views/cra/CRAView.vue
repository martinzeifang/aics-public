<template>
  <ModuleShell
    class="cra-view"
    :title="$t('cra.cRAView.cRACyberResilienceAct')"
    :subtitle="$t('cra.cRAView.verordnungEUAnforderungenOWASPProact')"
    module-name="cra"
    :tabs="store.selectedProjektObj ? tabs : []"
    :groups="store.selectedProjektObj ? navGroups : []"
    persist-key="cra"
    v-model="activeTab"
  >
    <HelpDialog
      :open="helpOpen"
      :title="$t('cra.cRAView.cRAErlauterungDerKapitel')"
      subtitle="Verordnung (EU) 2024/2847 — Cyber Resilience Act"
      header-bg="#1565c0"
      :kapitel="store.constants?.kapitel"
      :bewertung-skala="store.constants?.bewertung_skala"
      @close="helpOpen = false"
    />

    <FehlerHinweis :text="store.error" @close="store.error = ''" />

    <!-- #1965: Nach dem Speichern einer Bewertung unter der Erfüllungsschwelle
         ohne begründete Abweichung. Der Editor ist dann schon zu, also gehört
         die Meldung hierher. Warnung, nicht Fehler — gespeichert wurde. -->
    <FehlerHinweis :text="store.gateHinweis" art="warnung" @close="store.gateHinweis = ''" />

    <!-- #1569: Firmen-Übersicht (Produkte + Risiko-Cockpit), analog AI-Act-Organisation -->
    <FirmaOverview
      v-if="store.selectedFirma && !store.selectedProjektObj && !creating"
      modul="cra"
      :firma="store.selectedFirma"
      :projekte="firmaProjekte"
      v-model:tab="store.firmaTab"
      @open="openProdukt"
    />

    <div v-else-if="!store.selectedProjektObj && !creating" class="empty-state">
      <h3>{{ store.projekte.length === 0 ? $t('cra.cRAView.nochKeinCRAProjekt') : $t('cra.cRAView.projektWahlen') }}</h3>
      <p>{{ $t('cra.cRAView.wahleLinksEinProjektOderLegeEinNeues') }}</p>
      <button class="btn-primary" @click="startNew">{{ $t('cra.cRAView.neuesCRAProjekt') }}</button>
    </div>

    <div v-else-if="creating" class="form-card">
      <h3>{{ $t('cra.cRAView.neuesCRAProjekt2') }}</h3>
      <div class="form-row">
        <label>{{ $t('common.projektname') }}</label>
        <input v-model="newForm.name" :placeholder="$t('cra.cRAView.zBMeinProduktCRAReadiness')" />
      </div>
      <!-- Issue #427/#429: Firmen-Dropdown statt Freitext -->
      <div class="form-row">
        <label>{{ $t('common.firma') }}</label>
        <select v-model="newForm.unternehmen">
          <option value="">{{ $t('common.ohneFirma') }}</option>
          <option v-for="k in firmenStore.firmen" :key="k.name" :value="k.name">
            {{ k.name }}<span v-if="k.company"> ({{ k.company }})</span>
          </option>
        </select>
        <small class="hint">{{ $t('cra.cRAView.verknupftDasProjektMitEinemFirmenAus') }}</small>
      </div>
      <div class="form-row">
        <label>{{ $t('common.produkt') }}</label>
        <input v-model="newForm.produkt" />
      </div>
      <div class="form-row">
        <label>{{ $t('cra.cRAView.produktklasse') }}</label>
        <select v-model="newForm.produktklasse">
          <option value="default">{{ $t('cra.cRAView.standardproduktNichtGelistet') }}</option>
          <option value="important_i">{{ $t('cra.cRAView.wichtigesProduktKlasseIAnhangIII') }}</option>
          <option value="important_ii">{{ $t('cra.cRAView.wichtigesProduktKlasseIIAnhangIII') }}</option>
          <!-- #1919: Hier standen zwei Einträge, 'critical_i' und
               'critical_ii'. Anhang IV ist nicht in Klassen gegliedert — es
               ist eine Liste von drei Positionen. Die beiden Schlüssel kannte
               der Anforderungskatalog nicht; ein so erfasstes Produkt fiel
               dort auf 'default' zurück, der Nachweis nannte es
               "Standardprodukt" und Modul A galt als zulässig. -->
          <option value="critical">{{ $t('cra.cRAView.kritischesProduktAnhangIV') }}</option>
        </select>
      </div>
      <div class="form-row">
        <label>{{ $t('common.description') }}</label>
        <textarea v-model="newForm.beschreibung" rows="3"></textarea>
      </div>
      <div class="form-actions">
        <button class="btn-secondary" @click="creating = false">{{ $t('common.cancel') }}</button>
        <button class="btn-primary" @click="onCreate">{{ $t('common.anlegen') }}</button>
      </div>
    </div>

    <!-- Projekt-Leiste (ModuleShell #project-bar) -->
    <template v-if="store.selectedProjektObj" #project-bar>
      <h3 class="project-name">{{ store.selectedProjektObj?.name }}
        <span v-if="store.selectedProjektObj?.produkt" class="project-company">— {{ store.selectedProjektObj.produkt }}</span>
      </h3>
      <FirmaSelector
        :model-value="(store.selectedProjektObj as any)?.unternehmen || ''"
        :saving="reassignSaving"
        :success-text="reassignMsg.ok"
        :error-text="reassignMsg.err"
        @save="onReassignFirma"
      />
      <!-- #1851: die sieben projektweiten Handlungen aus der geteilten
           Werkzeugleiste. Die Massenbewertung ist mitgewandert — sie gilt dem
           Projekt und war vorher nur aus dem Anforderungs-Tab erreichbar. -->
      <ProjektWerkzeugleiste
        api-base="/cra"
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

    <!-- #862: Pro-Projekt-Repository-Konfiguration (für Issue-Anlage/Sync) -->
    <template v-if="store.selectedProjektObj && store.selectedProjekt" #repo-config>
      <RepoConfigPanel
        :api-base="'/cra'"
        :projekt-name="store.selectedProjekt"
      />
    </template>

    <template v-if="store.selectedProjektObj">
      <!-- Tab: Dashboard (F5e) — einheitlich (#1250) -->
      <div v-if="activeTab === 'dashboard'" class="tab-content">
        <ModuleDashboard
          :gesamt="{ percent: store.reifegrad?.gesamt?.prozent ?? 0, ampel: store.reifegrad?.gesamt?.ampel }"
          :gesamt-stats="dashboardStats"
          :bereiche="dashboardBereiche"
          :offene-punkte="dashboardLuecken"
          :schwelle="dashboardSchwelle"
          :dok-fertig="dokFertig"
          :dok-gesamt="dokGesamt"
          :risiko="risiko"
          :risiko-loading="risikoLoading"
          :extra-kpis="dashboardKpis"
          @open-bereich="(id) => { activeTab = 'requirements'; filterKapitel = id }"
          @open-luecken="activeTab = 'requirements'"
          @open-punkt="editAnforderungById"
          @open-dokumente="activeTab = 'dokumente'"
          @open-risiken="openFirmaCockpit"
          @open-kpi="(id: string) => { if (id === 'releases') activeTab = 'releases' }"
        />

        <!-- OWASP Status (CRA-spezifisch, additiv) -->
        <div class="owasp-status-card">
          <h3>{{ $t('cra.cRAView.oWASPProactiveControls') }}</h3>
          <div class="owasp-bar">
            <div v-for="c in store.owaspControls" :key="c.id"
                 :class="['owasp-segment', { evaluated: c.score > 0 }]"
                 :title="`${c.id}: ${c.title} (${c.score}/5)`"
                 @click="activeTab = 'owasp'">
              <span>{{ c.id.replace('OWASP-PC-', '') }}</span>
            </div>
          </div>
          <div class="owasp-stats">
            {{ owaspEvaluated }} / {{ store.owaspControls.length }} bewertet
            ·
            ø {{ owaspAvg.toFixed(1) }} / 5
          </div>
        </div>
      </div>

      <!-- Tab: Anforderungen (F5f) -->
      <div v-if="activeTab === 'requirements'" class="tab-content">
        <div class="anf-toolbar">
          <input v-model="searchQuery" :placeholder="$t('cra.cRAView.suche')" class="search" />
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
          <button class="btn-secondary" @click="customDialogOpen = true">{{ $t('cra.cRAView.custom') }}</button>
          <button class="btn-secondary" @click="repoScanOpen = true">{{ $t('cra.cRAView.repoScan') }}</button>
          <!-- Die Massenbewertung steht seit #1851 in der Projekt-Leiste, in
               allen sechs Modulen an derselben Stelle. Das Klappmenü hier war
               das einzige im Haus und ließ sich weder mit Escape noch durch
               einen Klick daneben schließen. -->
          <span class="info">{{ visibleAnforderungen.length }} / {{ store.anforderungen.length }}</span>
          <span v-if="linkedRiskProjekt" class="coverage-info"
                :title="`Anforderungen mit mindestens einem verknüpften Risiko aus „${linkedRiskProjekt}“ (rein informativ)`">
            {{ $t('cra.cRAView.v0V1MitRisiko', { v0: coverageSummary.abgedeckt, v1: coverageSummary.gesamt }) }}
          </span>
        </div>

        <div class="anf-list">
          <!-- #2062 -->
          <div v-if="visibleAnforderungen.length > 0" class="tabelle-scroll">
          <table>
            <thead>
              <tr>
                <th>ID</th>
                <th>{{ $t('common.kapitel') }}</th>
                <th>{{ $t('common.titel') }}</th>
                <th>{{ $t('common.bewertung') }}</th>
                <th>{{ $t('common.status') }}</th>
                <th v-if="linkedRiskProjekt" :title="$t('cra.cRAView.anzahlVerknupfterRisikenAusDemRisiko')">{{ $t('cra.cRAView.risiken') }}</th>
                <th>{{ $t('cra.cRAView.gewicht') }}</th>
                <th>{{ $t('common.quelle') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in visibleAnforderungen" :key="r.id" @click="editingReq = r">
                <td><code>{{ r.id }}</code></td>
                <td>{{ r.kapitel }}</td>
                <td class="title-cell">{{ r.titel }}<NeubewertungBadge :text="r.kommentar" modul="cra"
                  :projekt="store.selectedProjekt" objekt-pfad="anforderungen"
                  :objekt-id="r.id" @bestaetigt="reloadProjekt()" /></td>
                <td><span class="score-pill" :style="{ background: scoreColor(r.bewertung) }">{{ r.bewertung }}</span></td>
                <td><span :class="['status-pill', r.status]">{{ statusLabel(r.status) }}</span></td>
                <td v-if="linkedRiskProjekt">
                  <span v-if="(riskCoverage[r.id] || 0) > 0"
                        class="risk-badge"
                        :title="`${riskCoverage[r.id]} verknüpfte(s) Risiko(en) in „${linkedRiskProjekt}“`">
                    {{ riskCoverage[r.id] }}
                  </span>
                  <span v-else class="risk-badge-empty" :title="$t('cra.cRAView.keineVerknupftenRisiken')">–</span>
                </td>
                <td>{{ r.gewichtung }}</td>
                <td><span class="quelle-tag" v-if="r.quelle !== 'standard'">{{ r.quelle }}</span></td>
              </tr>
            </tbody>
          </table>
          </div>
          <div v-else class="empty">{{ $t('common.keineAnforderungenZumFilter') }}</div>
        </div>
      </div>

      <!-- Tab: OWASP (F5g) -->
      <div v-if="activeTab === 'owasp'" class="tab-content">
        <!-- #1573: automatische Massenbewertung wie in allen Modulen -->
        <div class="anf-toolbar">
          <!-- Eigener Objektbestand (OWASP-Kontrollen), deshalb bleibt der
               Knopf in diesem Tab — die **Beschriftung** kommt aus dem
               Katalog, damit sie nicht wieder auseinanderläuft (#1851). -->
          <button class="btn-secondary" @click="autoMassOwaspOpen = true"
                  :disabled="!store.selectedProjekt || !store.owaspControls.length"
                  :title="PROJEKT_AKTIONEN.massenAuto.titel">
            {{ PROJEKT_AKTIONEN.massenAuto.text }}</button>
          <span class="info">{{ owaspEvaluated }} / {{ store.owaspControls.length }} bewertet</span>
        </div>
        <div class="owasp-grid">
          <div v-for="c in store.owaspControls" :key="c.id" class="owasp-card"
               @click="editingOwasp = c">
            <div class="owasp-header">
              <span class="owasp-id">{{ c.id }}</span>
              <span class="score-pill" :style="{ background: scoreColor(c.score) }">{{ c.score }}/5</span>
            </div>
            <h4>{{ c.title }}<NeubewertungBadge :text="c.kommentar" modul="cra"
              :projekt="store.selectedProjekt" objekt-pfad="owasp"
              :objekt-id="c.id" @bestaetigt="reloadProjekt()" /></h4>
            <p class="owasp-desc">{{ truncate(c.description, 150) }}</p>
            <div class="owasp-meta">
              <span class="evidence-count">{{ $t('cra.cRAView.v0Evidence', { v0: (c.evidence || []).length }) }}</span>
              <span v-if="c.cra_articles?.length" class="cra-articles">
                {{ $t('cra.cRAView.cRAV0V1', { v0: c.cra_articles.slice(0, 2).join(', '), v1: c.cra_articles.length > 2 ? '…' : '' }) }}
              </span>
            </div>
          </div>
        </div>
      </div>

      <!-- Tab: Pflicht-Doku (Phase A, #472-#476) -->
      <div v-if="activeTab === 'pflichtdoku'" class="tab-content">
        <PflichtDokuPanel @open-assistenten="activeTab = 'assistenten'"
                          @open-sbom="activeTab = 'sbom'" />
      </div>

      <!-- Tab: SBOM — eigenes Untermenü der Dokumentation (C1 verlinkt hierher) -->
      <div v-if="activeTab === 'sbom'" class="tab-content">
        <SbomPanel @zurueck="activeTab = 'pflichtdoku'" />
      </div>

      <!-- Tab: Dokumente (Sprint #24) -->
      <div v-if="activeTab === 'dokumente'" class="tab-content">
        <DokumenteRegister
          :modul="'cra'"
          :projekt="store.selectedProjekt"
          :auto-open-id="registerAutoOpenId"
          @open-assistent="activeTab = 'assistenten'"
        />
      </div>

      <!-- Tab: Assistenten (S11 / #1081) -->
      <div v-if="activeTab === 'assistenten'" class="tab-content">
        <AssistentenPanel
          v-if="store.selectedProjekt"
          @applied="onAssistentenApplied"
          @open-in-register="onOpenInRegister"
        />
        <div v-else class="action-card">
          <p class="hint">{{ $t('cra.cRAView.bitteZuerstEinCRAProjektAuswahlen') }}</p>
        </div>
      </div>

      <!-- Tab: Meldungen Art. 14 (Milestone #28 / #1192) -->
      <div v-if="activeTab === 'meldungen'" class="tab-content">
        <MeldungPanel v-if="store.selectedProjekt" :projekt="store.selectedProjekt" />
        <div v-else class="action-card">
          <p class="hint">{{ $t('cra.cRAView.bitteZuerstEinCRAProjektAuswahlen') }}</p>
        </div>
      </div>

      <!-- Tab: Konformitätsbewertung (Milestone #28 / #1201) -->
      <div v-if="activeTab === 'konformitaet'" class="tab-content">
        <!-- #1805: Der `goto`-Zuhörer fehlte. Das Panel bietet „→ Im
             Release-Vorgang erfassen" an und feuert `goto`; ohne Handler war
             das ein sichtbarer Knopf, der nichts tat. -->
        <KonformitaetPanel v-if="store.selectedProjekt" :projekt="store.selectedProjekt"
                           @goto="(t: string) => (activeTab = t)" />
        <div v-else class="action-card">
          <p class="hint">{{ $t('cra.cRAView.bitteZuerstEinCRAProjektAuswahlen') }}</p>
        </div>
      </div>

      <!-- Tab: Wirtschaftsakteure Art. 18-22, 24 (Milestone #28 / #1200) -->
      <div v-if="activeTab === 'akteure'" class="tab-content">
        <AkteurePanel v-if="store.selectedProjekt" :projekt="store.selectedProjekt" />
        <div v-else class="action-card">
          <p class="hint">{{ $t('cra.cRAView.bitteZuerstEinCRAProjektAuswahlen') }}</p>
        </div>
      </div>

      <!-- Tab: Korrekturmaßnahmen/Rückruf Art. 13(19)-(22) (Milestone #28 / #1202)
           + Vorgänge der Marktüberwachung Art. 52-56 (#1762). Zwei Register in
           einem Reiter, weil es dieselbe Akte ist: Was der Hersteller von sich
           aus tut und was die Behörde von ihm verlangt, wird im Zweifel
           gemeinsam gelesen. Kein eigener Reiter — die Tab-Zahl bleibt. -->
      <div v-if="activeTab === 'korrektur'" class="tab-content">
        <template v-if="store.selectedProjekt">
          <KorrekturPanel :projekt="store.selectedProjekt" />
          <MarktueberwachungPanel :projekt="store.selectedProjekt" />
        </template>
        <div v-else class="action-card">
          <p class="hint">{{ $t('cra.cRAView.bitteZuerstEinCRAProjektAuswahlen') }}</p>
        </div>
      </div>

      <!-- Tab: Releases — Phase-1-Zeile + Vorgänge je Release (#1612/#1615/#1747) -->
      <div v-if="activeTab === 'releases'" class="tab-content">
        <ReleasesPanel v-if="store.selectedProjekt" :projekt="store.selectedProjekt"
                       :start-version="startVersion"
                       @goto="(t: string) => (activeTab = t)" />
        <div v-else class="action-card">
          <p class="hint">{{ $t('cra.cRAView.bitteZuerstEinCRAProjektAuswahlen') }}</p>
        </div>
      </div>

      <!-- Tab: Traceability + Annex-VII-Matrix Art. 13(1) (Milestone #28 / #1217) -->
      <div v-if="activeTab === 'traceability'" class="tab-content">
        <TraceabilityPanel v-if="store.selectedProjekt" :projekt="store.selectedProjekt" />
        <div v-else class="action-card">
          <p class="hint">{{ $t('cra.cRAView.bitteZuerstEinCRAProjektAuswahlen') }}</p>
        </div>
      </div>

      <!-- Tab: Fragebogen (F5h) -->
      <div v-if="activeTab === 'fragebogen'" class="tab-content">
        <div class="action-card">
          <h3>{{ $t('cra.cRAView.excelFragebogen') }}</h3>
          <p>{{ $t('cra.cRAView.exportiertAlleAnforderungenMitAktuel') }}</p>
          <div class="action-buttons">
            <DownloadButton :endpoint="stripApi(exportUrl('fragebogen'))" class="btn-primary">{{ $t('cra.cRAView.fragebogenHerunterladen') }}</DownloadButton>
            <span class="hint">{{ $t('cra.cRAView.formatXlsxMitFarbcodierungProKapitel') }}</span>
          </div>
        </div>

        <div class="action-card" style="margin-top: 16px;">
          <h3>{{ $t('cra.cRAView.excelFragebogenImportieren') }}</h3>
          <p>{{ $t('cra.cRAView.ladtEinenAusgefulltenFragebogenHochU') }}</p>
          <div class="action-buttons">
            <ImportButton
              v-if="store.selectedProjekt"
              :endpoint="`/cra/projekte/${encodeURIComponent(store.selectedProjekt)}/fragebogen/import`"
              label="⬆️ Fragebogen hochladen"
              @imported="onCraImported"
            />
          </div>
        </div>
      </div>

      <!-- Tab: Risikoanalyse (#882/#883) — Verknüpfung zum Modul Risikobewertung -->
      <div v-if="activeTab === 'risikoanalyse'" class="tab-content">
        <RisikoanalysePanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <div v-else class="action-card">
          <p class="hint">{{ $t('cra.cRAView.bitteZuerstEinCRAProjektAuswahlen') }}</p>
        </div>
      </div>

      <!-- Tab: Bericht (F5h / B2 #1093) -->
      <div v-if="activeTab === 'berichte'" class="tab-content">
        <!-- Sprint #35: einheitliches Berichts-Center (Vorbild SOC) -->
        <ReportCenterPanel
          v-if="store.selectedProjekt"
          :api-base="`/cra/projekte/${encodeURIComponent(store.selectedProjekt)}`"
          :title="$t('cra.cRAView.cRABerichtsCenter')"
        />
      </div>
    </template>

    <template #modals>
    <!-- Editor (shared) -->
    <RequirementEditor
      v-if="editingReq"
      :requirement="editingReq"
      @save="onSaveBewertung"
      @cancel="editingReq = null"
    >
      <template #actions>
        <RequirementActions
          v-if="editingReq?.id"
          :requirement="editingReq"
          :projekt-name="store.selectedProjekt || ''"
          api-base="/cra"
          :default-repo="defaultRepoFromMeta"
          @saved="onActionSaved"
          @error="(msg: string) => store.error = msg"
        />
      </template>
    </RequirementEditor>

    <!-- OWASP-Editor (custom inline) -->
    <div v-if="editingOwasp" class="modal-overlay" @mousedown.self="editingOwasp = null">
      <div class="modal-content owasp-edit-modal">
        <div class="modal-header">
          <h3>{{ editingOwasp.id }}: {{ editingOwasp.title }}</h3>
          <button class="btn-close" @click="editingOwasp = null">✕</button>
        </div>
        <div class="modal-body">
          <p class="hint">{{ editingOwasp.description }}</p>
          <div class="cra-mapping" v-if="editingOwasp.cra_articles?.length">
            <strong>{{ $t('cra.cRAView.cRAMapping') }}</strong> {{ editingOwasp.cra_articles.join(' · ') }}
          </div>
          <div class="evidence-hint">
            <strong>{{ $t('cra.cRAView.hinweise') }}</strong> {{ editingOwasp.evidence_hint }}
          </div>

          <div class="form-row">
            <label>{{ $t('cra.cRAView.score') }}</label>
            <input v-model.number="owaspForm.status" type="range" min="0" max="5" />
            <span class="score-display" :style="{ background: scoreColor(owaspForm.status) }">
              {{ owaspForm.status }}
            </span>
          </div>
          <div class="form-row">
            <label>{{ $t('common.kommentar') }}</label>
            <textarea v-model="owaspForm.kommentar" rows="3"></textarea>
          </div>
          <div class="form-row">
            <label>{{ $t('cra.cRAView.evidenceURLsPfadeKommagetrennt') }}</label>
            <textarea v-model="owaspForm.evidenceText" rows="3"
                      placeholder="https://github.com/.../SECURITY.md"></textarea>
          </div>

          <RequirementActions
            v-if="editingOwasp?.id"
            :requirement="editingOwasp"
            :projekt-name="store.selectedProjekt || ''"
            api-base="/cra"
            object-kind="owasp"
            :default-repo="defaultRepoFromMeta"
            @saved="onOwaspActionSaved"
            @error="(msg: string) => store.error = msg"
          />
        </div>
        <div class="modal-footer">
          <button class="btn-secondary" @click="editingOwasp = null">{{ $t('common.cancel') }}</button>
          <button class="btn-primary" @click="onSaveOwasp">{{ $t('common.save') }}</button>
        </div>
      </div>
    </div>

    <!-- Repo-Scan-Dialog -->
    <div v-if="repoScanOpen" class="modal-overlay" @mousedown.self="repoScanOpen = false">
      <div class="modal-content scan-modal">
        <div class="modal-header">
          <h3>{{ $t('cra.cRAView.fullRepoScan') }}</h3>
          <button class="btn-close" @click="repoScanOpen = false">✕</button>
        </div>
        <div class="modal-body">
          <p class="hint">{{ $t('cra.cRAView.scanntDasRepositoryAufSicherheitsSig') }}</p>
          <div class="form-row">
            <label>{{ $t('cra.cRAView.repositoryAusProjekt') }}</label>
            <input :value="scanRepo || $t('cra.cRAView.keinRepoKonfiguriert')" readonly class="repo-readonly" />
          </div>
          <div v-if="!scanRepo" class="warn">{{ $t('cra.cRAView.keinRepoHinweis') }}</div>
          <div v-else class="form-row">
            <label>{{ $t('cra.cRAView.branch') }}</label>
            <div class="branch-row">
              <select v-model="scanInput.branch" :disabled="branchesLoading">
                <option value="">{{ $t('cra.cRAView.standardBranch') }}{{ branchDefault ? ' (' + branchDefault + ')' : '' }}</option>
                <option v-for="b in branches" :key="b" :value="b">{{ b }}</option>
              </select>
              <button class="btn-small" @click="loadBranches" :disabled="branchesLoading">
                {{ branchesLoading ? $t('cra.cRAView.branchesLaden') : $t('cra.cRAView.branchesNeuLaden') }}
              </button>
            </div>
          </div>
          <FehlerHinweis :text="branchError" @close="branchError = ''" />
          <div v-if="scanLoading" class="info">{{ $t('cra.cRAView.scanLauftKannDauern') }}</div>
          <FehlerHinweis :text="scanError" @close="scanError = ''" />

          <div v-if="store.requirementSuggestions.length > 0 || store.owaspSuggestions.length > 0" class="suggestions">
            <h4>{{ $t('cra.cRAView.vorschlageV0AnforderungenV1OWASP', { v0: store.requirementSuggestions.length, v1: store.owaspSuggestions.length }) }}</h4>
            <div v-for="s in [...store.requirementSuggestions, ...store.owaspSuggestions]"
                 :key="s.field_id" class="suggestion-card">
              <div class="sugg-header">
                <code>{{ s.field_id }}</code>
                <span class="sugg-score" :style="{ background: scoreColor(s.score) }">{{ s.score }}</span>
                <span class="sugg-conf">{{ $t('cra.cRAView.konfidenzV0', { v0: Math.round(s.confidence * 100) }) }}</span>
              </div>
              <p>{{ s.kommentar }}</p>
              <button class="btn-small" @click="acceptSugg(s)">{{ $t('common.uebernehmen') }}</button>
            </div>
          </div>
        </div>
        <div class="modal-footer">
          <button class="btn-secondary" @click="repoScanOpen = false">{{ $t('common.close') }}</button>
          <button class="btn-primary" @click="runScan" :disabled="scanLoading || !scanRepo">
            {{ scanLoading ? $t('cra.cRAView.ladt') : $t('cra.cRAView.scanStarten') }}
          </button>
        </div>
      </div>
    </div>

    <!-- Custom-Anforderungs-Dialog -->
    <!-- #1945: Kopf/Körper/Fuß wie die beiden Nachbardialoge. Der
         Innenabstand steckt in genau diesen Bausteinen (`.modal-content`
         hat keinen), und `.modal-body` bringt den Rollbereich mit — ohne
         ihn wurde der Inhalt an `max-height: 90vh` abgeschnitten und
         „Anlegen" war auf flachen Fenstern nicht erreichbar. -->
    <div v-if="customDialogOpen" class="modal-overlay" @mousedown.self="customDialogOpen = false">
      <div class="modal-content">
        <div class="modal-header">
          <h3>{{ $t('cra.cRAView.neueCustomAnforderung') }}</h3>
          <button class="btn-close" @click="customDialogOpen = false">×</button>
        </div>
        <div class="modal-body">
        <div class="form-row">
          <label>ID *</label>
          <input v-model="customForm.id" placeholder="z.B. AI1-CUSTOM-01" />
        </div>
        <div class="form-row">
          <label>{{ $t('common.kapitel') }}</label>
          <select v-model="customForm.kapitel">
            <option v-for="k in chapters" :key="k" :value="k">{{ k }}</option>
            <option value="IMPL">{{ $t('cra.cRAView.iMPL') }}</option>
          </select>
        </div>
        <div class="form-row">
          <label>{{ $t('cra.cRAView.titel') }}</label>
          <input v-model="customForm.titel" />
        </div>
        <div class="form-row">
          <label>{{ $t('common.description') }}</label>
          <textarea v-model="customForm.beschreibung" rows="3"></textarea>
        </div>
        <div class="form-row">
          <label>{{ $t('cra.cRAView.hinweise2') }}</label>
          <textarea v-model="customForm.hinweise" rows="2"></textarea>
        </div>
        <div class="form-row">
          <label>{{ $t('cra.cRAView.gewichtung') }}</label>
          <input v-model.number="customForm.gewichtung" type="number" min="1" max="3" />
        </div>
        </div>
        <div class="modal-footer">
          <button class="btn-secondary" @click="customDialogOpen = false">{{ $t('common.cancel') }}</button>
          <button class="btn-primary" @click="onSaveCustom">{{ $t('common.anlegen') }}</button>
        </div>
      </div>
    </div>
    </template>

    <!-- Die beiden Anforderungs-Dialoge öffnet die Werkzeugleiste selbst;
         hier bleibt der OWASP-Lauf mit seinem eigenen Adapter. -->
    <AutoMassBewertungModal v-if="autoMassOwaspOpen && store.selectedProjekt" :projekt-name="store.selectedProjekt"
                            :adapter="owaspAdapter"
                            @close="autoMassOwaspOpen = false" @done="reloadProjekt" />
  </ModuleShell>
</template>

<script setup lang="ts">
import DownloadButton from '../../components/shared/DownloadButton.vue'
import NeubewertungBadge from '../../components/shared/NeubewertungBadge.vue'

const stripApi = (u: string): string => u.replace(/^\/api/, '')
import { ref, computed, onMounted, watch, nextTick } from 'vue'
import { useProjektLader } from '../../composables/useProjektLader'
import { useCraStore } from '../../stores/cra'
import { useFirmenStore } from '../../stores/firmen'
import { useRoute } from 'vue-router'
import ModuleDashboard from '../../components/shared/ModuleDashboard.vue'
import type { DashboardStat } from '../../components/shared/ModuleDashboard.vue'
import { useModuleDashboard } from '../../composables/useModuleDashboard'
import RequirementEditor from '../../components/shared/RequirementEditor.vue'
import RequirementActions from '../../components/shared/RequirementActions.vue'
import ZuPruefenFilter from '../../components/shared/ZuPruefenFilter.vue'  // #2185
import { useZuPruefen } from '../../composables/useZuPruefen'
import AutoMassBewertungModal from '../../components/shared/AutoMassBewertungModal.vue'
import ProjektWerkzeugleiste from '../../components/shared/ProjektWerkzeugleiste.vue'
import { PROJEKT_AKTIONEN } from '../../utils/aktionen'
import { requirementAdapter, owaspAutoAdapter } from '../../utils/massAdapters'
import ImportButton from '../../components/shared/ImportButton.vue'
import HelpDialog from '../../components/shared/HelpDialog.vue'
import ModuleShell from '../../components/shared/ModuleShell.vue'
import ReportCenterPanel from '../../components/shared/ReportCenterPanel.vue'
import PflichtDokuPanel from './PflichtDokuPanel.vue'
import SbomPanel from './SbomPanel.vue'
import FirmaSelector from '../../components/shared/FirmaSelector.vue'
import RepoConfigPanel from '../../components/RepoConfigPanel.vue'
import RisikoanalysePanel from './RisikoanalysePanel.vue'
import AssistentenPanel from './AssistentenPanel.vue'
import FirmaOverview from '../shared/FirmaOverview.vue'
import DokumenteRegister from '../shared/DokumenteRegister.vue'
import MeldungPanel from './MeldungPanel.vue'
import KonformitaetPanel from './KonformitaetPanel.vue'
import AkteurePanel from './AkteurePanel.vue'
import KorrekturPanel from './KorrekturPanel.vue'
import MarktueberwachungPanel from './MarktueberwachungPanel.vue'
import TraceabilityPanel from './TraceabilityPanel.vue'
import ReleasesPanel from './ReleasesPanel.vue'
import FehlerHinweis from '../../components/shared/FehlerHinweis.vue'
// `t` ist in dieser Maske schon belegt (lokale Variable/Parameter) —
// deshalb unter anderem Namen. Ein Import überdeckt eine lokale
// Bindung nicht, er kollidiert mit ihr: Der Aufruf trifft die
// Variable, und die ist keine Funktion. Gefunden hat das der
// Typprüfer (#1858), nicht der Build.
import { t as uebersetze } from '../../i18n'

const store = useCraStore()
const firmenStore = useFirmenStore()
const route = useRoute()

// #1250: einheitliches Dashboard — Dokumente-Soll-Ist + Risiko-Kurzübersicht
const { dokFertig, dokGesamt, risiko, risikoLoading, loadAll: loadDashboardExtras } =
  useModuleDashboard('cra')

const tabs = [
  { id: 'dashboard', label: uebersetze('common.dashboard') },
  { id: 'pflichtdoku', label: uebersetze('common.dokumentation') },
  { id: 'sbom', label: uebersetze('cra.cRAView.sbom') },
  { id: 'meldungen', label: uebersetze('cra.cRAView.meldungen') },
  { id: 'konformitaet', label: uebersetze('cra.cRAView.konformitat') },
  { id: 'releases', label: uebersetze('cra.cRAView.releases') },
  { id: 'akteure', label: uebersetze('cra.cRAView.akteure') },
  { id: 'korrektur', label: uebersetze('cra.cRAView.korrekturBehorden') },
  { id: 'traceability', label: uebersetze('cra.cRAView.traceability') },
  { id: 'dokumente', label: uebersetze('common.dokumente') },
  { id: 'requirements', label: uebersetze('common.anforderungen') },
  { id: 'owasp', label: uebersetze('cra.cRAView.oWASPSbD') },
  { id: 'assistenten', label: uebersetze('common.assistenten') },
  { id: 'fragebogen', label: uebersetze('cra.cRAView.fragebogen') },
  { id: 'risikoanalyse', label: uebersetze('cra.cRAView.risikoanalyse') },
  { id: 'berichte', label: uebersetze('common.berichte') },
]

// Gruppierte Navigation (Sprint #34, #1371) — gemeinsame Taxonomie
const navGroups = [
  { id: 'ueberblick', label: uebersetze('common.uberblick'), tabs: [
    { id: 'dashboard', label: uebersetze('common.dashboard') },
  ] },
  { id: 'register', label: uebersetze('common.complianceRegister'), tabs: [
    { id: 'requirements', label: uebersetze('common.anforderungen') },
    { id: 'owasp', label: uebersetze('cra.cRAView.oWASPSbD') },
    { id: 'konformitaet', label: uebersetze('cra.cRAView.konformitat') },
    { id: 'akteure', label: uebersetze('cra.cRAView.akteure') },
    { id: 'traceability', label: uebersetze('cra.cRAView.traceability') },
    { id: 'risikoanalyse', label: uebersetze('cra.cRAView.risikoanalyse') },
  ] },
  // #1747: „Releases" ist Phase 2 — das Tagesgeschäft, nicht das Register.
  // Die Gruppen-Navigation (#1371) hatte die zwei Phasen schon; der Tab stand
  // nur in der falschen. Die Tab-Zahl bleibt dadurch unverändert.
  { id: 'tagesbetrieb', label: uebersetze('common.tagesbetrieb'), tabs: [
    { id: 'releases', label: uebersetze('cra.cRAView.releases') },
    { id: 'meldungen', label: uebersetze('cra.cRAView.meldungen') },
    { id: 'korrektur', label: uebersetze('cra.cRAView.korrekturBehorden') },
  ] },
  { id: 'doku', label: uebersetze('common.dokumentation2'), tabs: [
    { id: 'pflichtdoku', label: uebersetze('common.dokumentation') },
    { id: 'sbom', label: uebersetze('cra.cRAView.sbom') },
    { id: 'dokumente', label: uebersetze('common.dokumente') },
    { id: 'assistenten', label: uebersetze('common.assistenten') },
  ] },
  { id: 'berichte', label: uebersetze('common.berichte2'), tabs: [
    { id: 'fragebogen', label: uebersetze('cra.cRAView.fragebogen') },
    { id: 'berichte', label: uebersetze('common.berichte') },
  ] },
]
const activeTab = ref<string>('dashboard')

// #1747: Deep-Link ?tab=releases&version=… — Sprünge aus Bericht und Dashboard
// sollen im Vorgang landen, nicht nur im Tab.
const startVersion = ref('')

/** #1747: KPI „Releases in Prüfung" — normalisiert auf die Props des geteilten
 *  Dashboards (#1250). Die Kachel ist read-only und führt in den Releases-Tab. */
const dashboardKpis = computed(() => [{
  id: 'releases',
  icon: '🚦',
  title: uebersetze('cra.cRAView.releasesInPrufung'),
  value: store.releasesInPruefung,
  sub: store.releases.length
    ? `${store.releases.length} Vorgang/Vorgänge · zur Freigabe durch Compliance`
    : uebersetze('cra.cRAView.nochKeinReleaseErfasst'),
  tone: store.releasesInPruefung ? 'warn' : 'ok',
}])

// #1569: Firmen-Ebene — das Risiko-Cockpit gibt es nur bei der Firma, nicht je Produkt.
const firmaProjekte = computed(() =>
  store.projekte
    .filter((p: any) => (p.unternehmen || '') === store.selectedFirma)
    .map((p: any) => ({ name: p.name, produkt: p.produkt || '' }))
    .sort((a, b) => (a.produkt || a.name).localeCompare(b.produkt || b.name)),
)
const openProdukt = (name: string) => { store.selectedProjekt = name }  // Watcher lädt
const openFirmaCockpit = () => {
  const firma = ((store.selectedProjektObj as any)?.unternehmen || '') as string
  if (firma) store.openFirma(firma, 'cockpit')
}

const creating = ref(false)
const newForm = ref({ name: '', unternehmen: '', produkt: '', produktklasse: 'default', beschreibung: '' })

const editingReq = ref<any | null>(null)
const editingOwasp = ref<any | null>(null)
const owaspForm = ref({ status: 0, kommentar: '', evidenceText: '' })

// #577: Beim Öffnen Form aus dem Control-State vorbelegen
watch(editingOwasp, (c) => {
  if (!c) return
  const evArr = Array.isArray(c.evidence)
    ? c.evidence.map((e: any) => typeof e === 'string' ? e : (e.url || e.path || ''))
    : []
  owaspForm.value = {
    status: Number(c.status ?? c.score ?? 0),
    kommentar: c.kommentar ?? '',
    evidenceText: evArr.filter(Boolean).join(', '),
  }
})

// Default-Repo aus Projekt-meta_json (für RequirementActions)
const defaultRepoFromMeta = computed(() => {
  try {
    const meta = JSON.parse(store.selectedProjektObj?.meta_json || '{}')
    return meta?.linked_app?.repo?.replace('https://github.com/', '') || ''
  } catch {
    return ''
  }
})

const helpOpen = ref(false)
// #1573: ein Adapter für Sammel-Prompt- und automatische Massenbewertung
const reqAdapter = computed(() => requirementAdapter('/cra', store.selectedProjekt || '', store.anforderungen))
const autoMassOwaspOpen = ref(false)
const owaspAdapter = computed(() => owaspAutoAdapter('/cra', 'owasp', store.selectedProjekt || '',
  store.owaspControls.map(c => ({ id: c.id, title: c.title, score: c.score, kommentar: c.kommentar }))))
const customDialogOpen = ref(false)
const customForm = ref({ id: '', kapitel: 'IMPL', titel: '', beschreibung: '', hinweise: '', gewichtung: 1 })

const repoScanOpen = ref(false)
const scanLoading = ref(false)
const scanError = ref('')
// #2170: kein frei getippter Repo-String mehr — nur der gewählte Branch reist.
const scanInput = ref({ branch: '' })
const branches = ref<string[]>([])
const branchDefault = ref('')
const branchesLoading = ref(false)
const branchError = ref('')

// #2170: Die Quelle ist das im Projekt hinterlegte Repository (vcs_publish.repo),
// nicht das ältere linked_app.repo — dort steht auch Provider/Host/Token, nur so
// passen Repo und Zugang zusammen (GitLab lief sonst nicht).
const scanRepo = computed(() => {
  try {
    const meta = JSON.parse(store.selectedProjektObj?.meta_json || '{}')
    return String(meta?.vcs_publish?.repo || '').trim()
  } catch { return '' }
})

const loadBranches = async () => {
  if (!scanRepo.value) return
  branchesLoading.value = true
  branchError.value = ''
  try {
    const res = await store.fetchRepoBranches()
    branches.value = res.branches || []
    branchDefault.value = res.default || ''
  } catch (e: any) {
    branches.value = []
    branchError.value = e?.message || uebersetze('cra.cRAView.scanFehlgeschlagen')
  } finally {
    branchesLoading.value = false
  }
}

// Beim Öffnen: Branches des Projekt-Repos auslesen (zur Auswahl)
watch(repoScanOpen, (open) => {
  if (!open) return
  scanError.value = ''
  branchError.value = ''
  scanInput.value.branch = ''
  branches.value = []
  branchDefault.value = ''
  if (scanRepo.value) loadBranches()
})

// Projektweiter Abgleich, Übernahme und Stapel-Anlage stecken seit #1851 in
// `ProjektWerkzeugleiste` — eine Stelle für alle sechs Module. Dabei sind die
// `alert()`-Fenster verschwunden: Sie halten den Browser an und mussten
// weggeklickt werden, bevor man das Ergebnis in der Liste ansehen konnte.

const confirmDeleteProjekt = async () => {
  if (!store.selectedProjekt) return
  // #1752: Das Löschen räumt alle 18 projekt-bezogenen Tabellen und entfernt die
  // archivierten Nachweise von der Platte. Der Dialog muss das nennen — vorher
  // verschwieg er genau die Daten, deren Verlust weh tut.
  if (!confirm(
    `CRA-Projekt "${store.selectedProjekt}" wirklich löschen?\n\n` +
    uebersetze('cra.cRAView.geloschtWerdenAlleDatenDiesesProjekt') +
    uebersetze('cra.cRAView.bewertungenOWASPChecksEigeneAnforder') +
    uebersetze('cra.cRAView.schwachstellenUndSBOMN') +
    uebersetze('cra.cRAView.meldungenArtUndKorrekturmassnahmenN') +
    uebersetze('cra.cRAView.supportZeitraumMeldestellePSIRTKonta') +
    uebersetze('cra.cRAView.dieFreigegebenenKonformitatsnachweis') +
    uebersetze('cra.cRAView.werdenMitIhremSHAVonDerPlatteEntfern') +
    uebersetze('cra.cRAView.dieArchiviertenNachweiseSindDerNachw') +
    uebersetze('cra.cRAView.unwiederbringlichVorherHerunterladen'))) return
  await store.deleteProjekt(store.selectedProjekt)
}

const onCraImported = async () => {
  if (!store.selectedProjekt) return
  await store.fetchAnforderungen(store.selectedProjekt)
  await store.fetchReifegrad(store.selectedProjekt)
}

const searchQuery = ref('')
const filterKapitel = ref('')
const filterStatus = ref<'all' | 'pending' | 'partial' | 'complete'>('all')
// #2185: Filter „nur fachlich zu prüfen" (ungeprüfte KI-Bewertung, #1765).
const { nurZuPruefen, anzahl: zuPruefenAnzahl, istZuPruefen } =
  useZuPruefen('cra', computed(() => store.selectedProjekt), 'requirement')

const KAPITEL_TITEL: Record<string, string> = {
  AI1: uebersetze('cra.cRAView.annexIPartI'),
  AI2: uebersetze('cra.cRAView.annexIPartII'),
  ART13: uebersetze('cra.cRAView.artikel'),
  ART14: uebersetze('cra.cRAView.artikel2'),
  IMPL: uebersetze('cra.cRAView.implementation'),
}

const chapterTitle = (k: string): string => KAPITEL_TITEL[k] || k

const chapters = computed(() => {
  const set = new Set<string>()
  for (const a of store.anforderungen) set.add(a.kapitel)
  return Array.from(set).sort()
})

const visibleAnforderungen = computed(() => {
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

// #1250: Modul-Daten → einheitliche Dashboard-Props normalisieren
// #2041: Schlüssel + Werte statt fertiger Sätze — die Komponente übersetzt.
const dashboardStats = computed<DashboardStat[]>(() => [
  { key: 'geteilt.moduleDashboard.statPunkte',
    werte: { v0: store.reifegrad?.gesamt?.punkte_aktuell ?? 0,
             v1: store.reifegrad?.gesamt?.punkte_max ?? 0 } },
  { key: 'geteilt.moduleDashboard.statAnforderungenOwasp',
    werte: { v0: store.anforderungen.length, v1: store.owaspControls.length } },
])
const dashboardBereiche = computed(() =>
  Object.entries(store.reifegrad?.kapitel || {}).map(([kapitel, data]: [string, any]) => ({
    id: kapitel,
    title: chapterTitle(kapitel),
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

const owaspEvaluated = computed(() => store.owaspControls.filter(c => c.score > 0).length)
const owaspAvg = computed(() => {
  const evaluated = store.owaspControls.filter(c => c.score > 0)
  if (evaluated.length === 0) return 0
  return evaluated.reduce((sum, c) => sum + c.score, 0) / evaluated.length
})

const SCORE_COLORS = ['#9e9e9e', '#c62828', '#e65100', '#f57f17', '#558b2f', '#2e7d32']
const scoreColor = (s: number) => SCORE_COLORS[s] || '#9e9e9e'
const statusLabel = (s: string): string => {
  if (s === 'complete') return uebersetze('common.vollstaendig')
  if (s === 'partial') return uebersetze('common.teilweise')
  return uebersetze('common.ausstehend')
}
const truncate = (s: string, n: number): string => (s && s.length > n) ? s.substring(0, n) + '…' : s

const exportUrl = (kind: 'fragebogen'): string => {
  if (!store.selectedProjekt) return '#'
  return `/api/cra/projekte/${encodeURIComponent(store.selectedProjekt)}/${kind}`
}

// ---- Aktionen ----
// Issue #436: Firma des Projekts nachtraeglich aendern
const reassignSaving = ref(false)
const reassignMsg = ref<{ ok: string; err: string }>({ ok: '', err: '' })
const onReassignFirma = async (newFirma: string) => {
  if (!store.selectedProjekt) return
  reassignSaving.value = true
  reassignMsg.value = { ok: '', err: '' }
  try {
    await store.updateProjekt(store.selectedProjekt as string, { unternehmen: newFirma } as any)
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
  newForm.value = { name: '', unternehmen: '', produkt: '', produktklasse: 'default', beschreibung: '' }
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

const editAnforderungById = (id: string) => {
  const r = store.anforderungen.find(a => a.id === id)
  if (r) editingReq.value = r
}

const onSaveBewertung = async (data: any) => {
  if (!editingReq.value) return
  const ok = await store.saveBewertung(editingReq.value.id, data)
  if (ok) {
    editingReq.value = null
    await reloadProjekt()
  }
}

const onSaveOwasp = async () => {
  if (!editingOwasp.value) return
  const evidence = owaspForm.value.evidenceText
    .split(/[\n,]/).map(s => s.trim()).filter(Boolean)
  const ok = await store.updateOwaspControl(editingOwasp.value.id, {
    status: owaspForm.value.status,
    kommentar: owaspForm.value.kommentar,
    evidence,
  })
  if (ok) {
    editingOwasp.value = null
    if (store.selectedProjekt) await store.fetchOwaspControls(store.selectedProjekt)
  }
}

const onSaveCustom = async () => {
  if (!customForm.value.id || !customForm.value.titel) return
  const ok = await store.saveCustomAnforderung(customForm.value)
  if (ok) {
    customDialogOpen.value = false
    customForm.value = { id: '', kapitel: 'IMPL', titel: '', beschreibung: '', hinweise: '', gewichtung: 1 }
    await reloadProjekt()
  }
}

const runScan = async () => {
  if (!scanRepo.value) return
  scanLoading.value = true
  scanError.value = ''
  store.error = null
  // #2170: Repo kommt serverseitig aus vcs_publish; nur der Branch reist mit.
  const result = await store.fullRepoScan(scanInput.value.branch)
  scanLoading.value = false
  if (!result) {
    scanError.value = store.error || uebersetze('cra.cRAView.scanFehlgeschlagen')
  }
}

const acceptSugg = async (s: any) => {
  const isOwasp = s.field_id.startsWith('OWASP-PC-')
  const ok = await store.acceptSuggestion(
    s.field_id, s.score, s.kommentar, isOwasp ? 'owasp' : 'requirement',
  )
  if (ok) {
    await reloadProjekt()
  }
}

/**
 * #2025/#2044: Entprellt und gegen Überholer gesichert. Diese Funktion
 * wurde aus 12 Stellen gerufen und startete je Lauf mehrere
 * parallele Lader — ein Tab-Wechsel, ein gespeicherter Wert und ein
 * geschlossenes Modal in derselben Sekunde ergaben drei vollständige
 * Ladungen. Gemessen: 37 Schwälle an einem Tag, der größte mit 56
 * Anfragen in 4 Sekunden, darin dieselbe Anfrage bis zu 4×.
 */
const _ladeProjekt = async (_projekt: string) => {
  if (!store.selectedProjekt) return
  await Promise.all([
    store.fetchAnforderungen(store.selectedProjekt),
    store.fetchOwaspControls(store.selectedProjekt),
    store.fetchReifegrad(store.selectedProjekt),
    loadRiskCoverage(),
    loadDashboardExtras(store.selectedProjekt),
    // #1747: speist die Dashboard-KPI „Releases in Prüfung".
    store.fetchReleases(),
  ])
}

const _lader = useProjektLader(_ladeProjekt)
const reloadProjekt = () => _lader.nachladen(store.selectedProjekt)

// #1081: Assistenten-Tab hat einen Wizard angewendet (z.B. Klassifikator
// ändert produktklasse, Branchen-Template setzt Pflicht-Doku-Defaults) —
// Projektliste + abgeleitete Daten neu laden.
const onAssistentenApplied = async () => {
  await store.fetchProjekte()
  await reloadProjekt()
}

// #1235: Sprung „Als Dokument speichern" → Dokumente-Register, Dokument öffnen.
const registerAutoOpenId = ref<number | null>(null)
const onOpenInRegister = async (id: number) => {
  registerAutoOpenId.value = null  // Reset, damit der Watcher auch bei gleicher ID feuert
  activeTab.value = 'dokumente'
  await nextTick()
  registerAutoOpenId.value = id
}

// #886: Abdeckung „verknüpfte Risiken" pro Anforderung (rein informativ —
// filtert die Anforderungsliste NICHT). Spalte nur bei verknüpftem RB-Projekt.
const riskCoverage = ref<Record<string, number>>({})
const linkedRiskProjekt = ref<string | null>(null)
const coverageSummary = computed(() => {
  const ids = store.anforderungen.map((a: any) => String(a.id))
  const gesamt = ids.length
  const abgedeckt = ids.filter((id: string) => (riskCoverage.value[id] || 0) > 0).length
  return { abgedeckt, gesamt }
})
const loadRiskCoverage = async () => {
  riskCoverage.value = {}
  linkedRiskProjekt.value = null
  if (!store.selectedProjekt) return
  try {
    const { default: api } = await import('../../api/client')
    const r = await api.get(`/cra/projekte/${encodeURIComponent(store.selectedProjekt)}/risk-coverage`)
    linkedRiskProjekt.value = r.data?.linked_risk_projekt || null
    riskCoverage.value = r.data?.coverage || {}
  } catch {
    /* keine Verknüpfung / Fehler → keine Spalte, Liste bleibt vollständig */
  }
}

// ---- Aktionen-Saved-Handler (von RequirementActions) ----

const onActionSaved = async () => {
  editingReq.value = null
  await reloadProjekt()
}

const onOwaspActionSaved = async () => {
  editingOwasp.value = null
  if (store.selectedProjekt) {
    await store.fetchOwaspControls(store.selectedProjekt)
  }
}

watch(() => store.selectedProjekt, async (n) => {
  if (n) await reloadProjekt()
})

// OWASP-Modal: Form mit aktuellen Werten befüllen wenn Modal öffnet
watch(() => editingOwasp.value, (c) => {
  if (c) {
    owaspForm.value = {
      status: Number(c.score ?? c.status ?? 0),
      kommentar: c.kommentar || '',
      evidenceText: (c.evidence || []).map((e: any) =>
        typeof e === 'string' ? e : (e?.url || e?.path || JSON.stringify(e)),
      ).join('\n'),
    }
  }
})

onMounted(async () => {
  await Promise.all([
    store.fetchProjekte(),
    store.fetchConstants(),
  ])
  // Issue #435: Deep-Link via ?projekt=<name> aus FirmenView
  const proj = (route.query.projekt || '') as string
  if (proj) {
    store.selectedProjekt = proj
  }
  // #1747: ?tab=releases&version=… — Tab und Vorgang aus dem Link übernehmen.
  const tab = (route.query.tab || '') as string
  if (tab && tabs.some(t => t.id === tab)) activeTab.value = tab
  startVersion.value = (route.query.version || '') as string
  if (store.selectedProjekt) await reloadProjekt()
})
</script>

<style scoped>
.cra-view { max-width: 1400px; }

.header { margin-bottom: 16px; padding-bottom: 12px; border-bottom: 1px solid var(--color-border); }
.header { display: flex; align-items: flex-end; gap: 16px; }
.header h2 { margin: 0; font-size: 22px; flex: 1; }
.header p { margin: 2px 0 0; color: #888; font-size: 13px; flex: 2; }
.help-btn {
  background: var(--color-background); color: var(--color-primary);
  border: 1px solid var(--color-border); padding: 6px 14px; border-radius: 4px;
  cursor: pointer; font-size: 14px;
}
.help-btn:hover { background: var(--color-border); }

.alert-error {
  background: #ffebee; color: #c62828; padding: 10px; border-radius: 4px;
  margin-bottom: 12px; border: 1px solid #ef5350;
}

.empty-state, .form-card {
  background: white; padding: 32px; border-radius: 8px; border: 1px solid var(--color-border);
}
.empty-state { text-align: center; }
.empty-state h3 { margin: 0 0 12px; }
.empty-state p { color: #888; margin-bottom: 20px; }
.form-card { max-width: 600px; }
.form-card h3 { margin: 0 0 16px; }

.form-row { margin-bottom: 12px; }
.form-row label { display: block; font-weight: 600; font-size: 13px; margin-bottom: 4px; }
.form-row input,
.form-row select,
.form-row textarea {
  /* #1945: `box-sizing` ist hier Pflicht und nicht Geschmack. Es gibt kein
     globales `border-box`; ohne diese Zeile rechnet der Browser
     100 % + 2×10px Innenabstand + 2×1px Rahmen = 100 % + 22 px, und das Feld
     steht über den rechten Rand hinaus. In einem Container mit Innenabstand
     fällt es kaum auf, in einem ohne sofort. */
  box-sizing: border-box;
  width: 100%; padding: 8px 10px; border: 1px solid var(--color-border);
  border-radius: 4px; font-size: 13px;
}
.form-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 16px; }

.tabs {
  display: flex; gap: 2px; margin-bottom: 16px;
  border-bottom: 2px solid var(--color-border);
}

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

.tab-btn {
  background: none; border: none; padding: 10px 18px;
  font-size: 14px; font-weight: 500; cursor: pointer;
  border-bottom: 3px solid transparent; color: #666;
}

.tab-btn.active {
  color: var(--color-primary); border-bottom-color: var(--color-primary);
  background: #f5f5f5;
}

.tab-content { padding: 8px 0; }

/* Dashboard */
.dashboard {
  display: grid; grid-template-columns: 280px 1fr; gap: 16px; margin-bottom: 16px;
}
.gauge-card {
  background: white; border: 1px solid var(--color-border); border-radius: 8px; padding: 16px;
  display: flex; flex-direction: column; align-items: center;
}
.gauge-stats { margin-top: 12px; text-align: center; font-size: 12px; color: #666; }
.gauge-stats div { margin-bottom: 4px; }

.chapters-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 12px;
}

.owasp-status-card {
  background: white; border: 1px solid var(--color-border); border-radius: 8px;
  padding: 16px; margin-bottom: 16px;
}
.owasp-status-card h3 { margin: 0 0 12px; font-size: 16px; }

.owasp-bar {
  display: flex; gap: 4px; margin-bottom: 8px;
}
.owasp-segment {
  flex: 1; padding: 8px;
  background: #f5f5f5; color: #999;
  text-align: center;
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
  border-radius: 4px;
}
.owasp-segment.evaluated {
  background: var(--color-primary); color: white;
}
.owasp-stats { font-size: 12px; color: #666; }

.luecken-section {
  background: white; border: 1px solid var(--color-border);
  border-radius: 6px; padding: 12px 16px;
}
.luecken-section h3 { margin: 0 0 8px; font-size: 14px; }

.luecken-list { display: flex; flex-direction: column; gap: 4px; }
.luecken-item {
  display: flex; align-items: center; gap: 8px; padding: 6px 10px;
  background: #fff8e1; border-radius: 4px; cursor: pointer; font-size: 12px;
}
.luecken-item:hover { background: #fff3c4; }
.luecken-item code { background: white; padding: 1px 6px; border-radius: 3px; font-size: 11px; }
.luecken-item strong { flex: 1; font-weight: 500; }
.luecken-meta { font-size: 11px; color: #666; }

/* Anforderungen */
.anf-toolbar {
  display: flex; align-items: center; gap: 8px; margin-bottom: 12px; flex-wrap: wrap;
}
.search { flex: 1; min-width: 200px; padding: 6px 10px; border: 1px solid var(--color-border);
  border-radius: 4px; font-size: 13px; }
.filter { padding: 6px 10px; border: 1px solid var(--color-border); border-radius: 4px; font-size: 13px; }
.info { color: #888; font-size: 12px; margin-left: auto; }

.anf-list {
  background: white; border: 1px solid var(--color-border); border-radius: 6px; overflow: hidden;
}
.anf-list table { width: 100%; border-collapse: collapse; font-size: 13px; }
.anf-list th {
  background: #f5f5f5; text-align: left; padding: 10px; font-weight: 600;
  border-bottom: 1px solid var(--color-border);
}
.anf-list tbody tr { cursor: pointer; }
.anf-list tbody tr:hover { background: #f5f5f5; }
.anf-list td { padding: 8px 10px; border-bottom: 1px solid #f0f0f0; }
.title-cell { max-width: 400px; }

.score-pill {
  padding: 2px 10px; border-radius: 3px; color: white; font-size: 11px; font-weight: 600;
}

.status-pill {
  padding: 2px 8px; border-radius: 12px; font-size: 11px; font-weight: 600;
}
.status-pill.pending { background: #f3e5f5; color: #6a1b9a; }
.status-pill.partial { background: #fff3e0; color: #e65100; }
.status-pill.complete { background: #e8f5e9; color: #2e7d32; }

.quelle-tag {
  background: #e8f5e9; color: #2e7d32;
  padding: 2px 8px; border-radius: 3px;
  font-size: 11px; font-weight: 600;
}

/* #886: Badge „verknüpfte Risiken" pro Anforderung */
.risk-badge {
  display: inline-block; min-width: 20px; text-align: center;
  background: #e3f2fd; color: #1565c0; border: 1px solid #90caf9;
  padding: 1px 7px; border-radius: 10px;
  font-size: 11px; font-weight: 700;
}
.risk-badge-empty { color: #bbb; font-size: 12px; }
.coverage-info {
  color: #1565c0; font-size: 12px; font-weight: 600;
  background: #e3f2fd; border: 1px solid #bbdefb;
  padding: 2px 8px; border-radius: 10px; margin-left: 8px;
}

/* OWASP */
.owasp-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px;
}

.owasp-card {
  background: white; border: 1px solid var(--color-border); border-radius: 8px;
  padding: 14px; cursor: pointer; transition: all 0.15s;
}
.owasp-card:hover { box-shadow: 0 2px 8px rgba(0,0,0,0.1); border-color: var(--color-primary); }

.owasp-header {
  display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;
}
.owasp-id {
  background: #1565c0; color: white;
  padding: 3px 8px; border-radius: 3px;
  font-size: 11px; font-weight: 700; font-family: monospace;
}

.owasp-card h4 { margin: 0 0 8px; font-size: 14px; }

.owasp-desc {
  margin: 0 0 8px; font-size: 12px; color: #555; line-height: 1.4;
}

.owasp-meta {
  display: flex; justify-content: space-between; gap: 8px;
  font-size: 11px; color: #666; flex-wrap: wrap;
}

/* Action-Tabs (Fragebogen, Bericht) */
.action-card {
  background: white; padding: 24px; border-radius: 8px; border: 1px solid var(--color-border);
  max-width: 700px;
}
.action-card h3 { margin: 0 0 8px; }
.action-card p { color: #666; margin-bottom: 16px; }
.action-buttons { display: flex; gap: 12px; align-items: center; }
.action-buttons .hint { font-size: 12px; color: #888; }

.report-options {
  display: flex; flex-direction: column; gap: 8px;
  margin-bottom: 16px; padding: 12px;
  background: #f9f9f9; border-radius: 4px;
}
.checkbox-label { display: flex; align-items: center; gap: 8px; cursor: pointer; font-size: 13px; }

/* OWASP-Edit Modal */
.modal-overlay {
  position: fixed; inset: 0; background: rgba(0,0,0,0.5);
  display: flex; align-items: center; justify-content: center; z-index: 1000;
}
.modal-content {
  background: white; border-radius: 8px;
  max-width: 700px; width: 95%; max-height: 90vh;
  display: flex; flex-direction: column;
}
.modal-header {
  display: flex; justify-content: space-between; align-items: center;
  padding: 16px 20px; border-bottom: 1px solid var(--color-border);
}
.modal-header h3 { margin: 0; color: var(--color-primary); font-size: 16px; }
.btn-close { background: none; border: none; font-size: 22px; color: #999; cursor: pointer; }
.modal-body { flex: 1; overflow-y: auto; padding: 16px 20px; }
.modal-footer {
  display: flex; justify-content: flex-end; gap: 8px;
  padding: 12px 20px; border-top: 1px solid var(--color-border);
}
.modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }

.cra-mapping, .evidence-hint {
  background: #f9f9f9; padding: 8px 12px; border-radius: 4px;
  margin-bottom: 12px; font-size: 12px;
}

.score-display {
  display: inline-block; padding: 4px 12px; border-radius: 4px;
  color: white; font-weight: 600; min-width: 40px; text-align: center;
}

.suggestions { margin-top: 16px; }
.suggestions h4 { margin: 0 0 8px; font-size: 13px; }
.suggestion-card {
  background: #f9f9f9; border: 1px solid var(--color-border);
  border-radius: 4px; padding: 10px 12px; margin-bottom: 8px;
}
.sugg-header { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; flex-wrap: wrap; }
.sugg-score { padding: 2px 10px; border-radius: 3px; color: white; font-size: 12px; font-weight: 600; }
.sugg-conf { font-size: 11px; color: #666; }
.suggestion-card p { margin: 0 0 6px; font-size: 12px; color: #333; }

.info {
  background: #fff8e1; color: #e65100; padding: 8px 12px;
  border-radius: 4px; font-size: 13px; border: 1px solid #ffd54f;
  margin: 12px 0;
}

.empty { padding: 40px; text-align: center; color: #888; }

.btn-primary, .btn-secondary, .btn-small {
  padding: 8px 16px; border: none; border-radius: 4px; cursor: pointer; font-size: 13px;
  text-decoration: none; display: inline-block;
}
.btn-primary { background: var(--color-primary); color: white; }
.btn-primary:disabled { opacity: 0.6; }
.btn-secondary { background: #e0e0e0; color: #333; }
.btn-small {
  padding: 5px 10px; background: white;
  border: 1px solid var(--color-border); font-size: 12px;
}

/* OWASP-Editor: KI + Issues Sektionen */
.llm-section, .issues-section {
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 10px 14px;
  margin-top: 16px;
  background: #f9f9f9;
}

.llm-section legend, .issues-section legend {
  padding: 0 6px;
  font-weight: 600;
  font-size: 12px;
  color: var(--color-primary);
  text-transform: uppercase;
}

.llm-buttons {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}

.btn-llm {
  background: white;
  border: 1px solid #b3d4f5;
  color: #1565c0;
  padding: 6px 12px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 12px;
}

.btn-llm:hover:not(:disabled) {
  background: #1565c0;
  color: white;
}

.btn-llm:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.muted {
  color: #888;
  font-size: 12px;
  font-style: italic;
}

.issues-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-bottom: 8px;
}

.issue-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  background: white;
  border-radius: 3px;
  font-size: 12px;
}

.issue-state {
  padding: 2px 8px;
  border-radius: 3px;
  font-size: 10px;
  font-weight: 600;
  text-transform: uppercase;
}

.issue-state.open { background: #e3f2fd; color: #1565c0; }
.issue-state.closed { background: #e8f5e9; color: #2e7d32; }

.issue-link {
  flex: 1;
  color: #333;
  text-decoration: none;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.issue-link:hover { text-decoration: underline; color: var(--color-primary); }

.btn-tiny {
  background: none;
  border: 1px solid #ddd;
  width: 22px;
  height: 22px;
  border-radius: 3px;
  cursor: pointer;
  color: #888;
  font-size: 12px;
}

.btn-tiny:hover { background: #ffebee; color: #c62828; border-color: #c62828; }

.modal-overlay.nested {
  z-index: 1100;
}

.prompt-modal {
  max-width: 800px;
}

.prompt-modal .prompt-text {
  background: #f5f5f5;
  padding: 12px;
  border-radius: 4px;
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  max-height: 50vh;
  overflow-y: auto;
  font-family: monospace;
  border: 1px solid #ddd;
}

.prompt-modal textarea {
  width: 100%;
  padding: 8px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  font-family: monospace;
  font-size: 12px;
  resize: vertical;
}

.preview {
  background: #e8f5e9;
  padding: 10px 14px;
  border-radius: 4px;
  margin-top: 12px;
  font-size: 13px;
  border: 1px solid #81c784;
}

.preview a { color: #2e7d32; }
.preview pre { white-space: pre-wrap; font-size: 12px; max-height: 200px; overflow-y: auto; }

.form-row small {
  display: block;
  font-size: 11px;
  color: #888;
  margin-top: 2px;
}

@media (max-width: 768px) {
  .dashboard { grid-template-columns: 1fr; }
}
</style>
