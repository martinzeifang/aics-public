<template>
  <ModuleShell
    class="dsgvo-view"
    title="DSGVO – Datenschutz-Grundverordnung"
    :subtitle="$t('dsgvo.dSGVOView.verordnungEUAnforderungenInKapitelnB')"
    module-name="dsgvo"
    :tabs="store.selectedProjektObj ? tabs : []"
    :groups="store.selectedProjektObj ? navGroups : []"
    persist-key="dsgvo"
    v-model="activeTab"
  >
    <HelpDialog
      :open="helpOpen"
      :title="$t('dsgvo.dSGVOView.dSGVOErlauterungDerKapitel')"
      subtitle="Verordnung (EU) 2016/679 — Datenschutz-Grundverordnung"
      header-bg="#1565c0"
      :kapitel="store.constants?.kapitel"
      :bewertung-skala="store.constants?.bewertung_skala"
      @close="helpOpen = false"
    />

    <FehlerHinweis :text="store.error" @close="store.error = ''" />

    <div v-if="!store.selectedProjektObj" class="empty-state">
      <h3>{{ store.projekte.length === 0 ? $t('dsgvo.dSGVOView.nochKeineDSGVOBewertungen') : $t('dsgvo.dSGVOView.firmaWahlen') }}</h3>
      <p v-if="store.projekte.length === 0">
        {{ $t('dsgvo.dSGVOView.dSGVOIst') }} <strong>firmenbezogen</strong> {{ $t('dsgvo.dSGVOView.proFirmaEineBewertungLegeEineFirmaMi') }}
      </p>
      <p v-else>{{ $t('common.wahleLinksEineFirmaAusDerSid') }}</p>
      <router-link to="/firmen" class="btn-primary">{{ $t('common.zurFirmenverwaltung') }}</router-link>
    </div>

    <template v-else>
      <!-- Tab: Dashboard — einheitlich (#1250), konsolidiert das frühere DSMS-Cockpit -->
      <div v-if="activeTab === 'dashboard'" class="tab-content">
        <ModuleDashboard
          :gesamt="{ percent: dashboardGesamtPct, ampel: dashboardGesamtAmpel }"
          :gesamt-stats="dashboardStats"
          :bereiche="dashboardBereiche"
          :offene-punkte="dashboardLuecken"
          :schwelle="dashboardSchwelle"
          :fristen-tab="true"
          :fristen="dashboardFristen"
          :dok-fertig="dokFertig"
          :dok-gesamt="dokGesamt"
          :risiko="risiko"
          :risiko-loading="risikoLoading"
          @open-bereich="onOpenBereich"
          @open-luecken="activeTab = 'anforderungen'"
          @open-punkt="(id) => { activeTab = 'anforderungen'; openAnforderung(id) }"
          @open-fristen="(tab) => { if (tab) activeTab = tab }"
          @open-dokumente="activeTab = 'dokumente'"
          @open-risiken="activeTab = 'cockpit'"
        />
      </div>

      <div v-if="activeTab === 'pflichtdoku'" class="tab-content">
        <DSGVOPflichtDokuPanel @open-assistenten="activeTab = 'assistenten'" @open-tab="activeTab = $event" />
      </div>

      <!-- Assistenten-Tab (#1083) -->
      <div v-if="activeTab === 'assistenten'" class="tab-content">
        <div class="assistenten-intro">
          <h3>{{ $t('dsgvo.dSGVOView.dSGVOAssistenten') }}</h3>
          <p>{{ $t('dsgvo.dSGVOView.gefuhrteKIUndAnlegeAssistentenFurDie') }}</p>
        </div>
        <AssistentenKachelGrid
          :wizards="dsgvoWizards"
          grouped
          :modul="'dsgvo'"
          :projekt="store.selectedProjekt"
          @open="onAssistentOpen"
          @open-in-register="activeTab = 'dokumente'"
        />
      </div>

      <!-- Tab: Dokumente (Sprint #24) -->
      <div v-if="activeTab === 'dokumente'" class="tab-content">
        <DokumenteRegister
          :modul="'dsgvo'"
          :projekt="store.selectedProjekt"
          @open-assistent="activeTab = 'assistenten'"
        />
      </div>

      <!-- Risiko-Cockpit-Tab (#1083) -->
      <div v-if="activeTab === 'cockpit'" class="tab-content">
        <div v-if="cockpitLoading" class="cockpit-hint">{{ $t('dsgvo.dSGVOView.ladtFirmenZuordnung') }}</div>
        <RiskCockpit v-else-if="cockpitFirmenId != null" :firmen-id="cockpitFirmenId" />
        <div v-else class="cockpit-hint warn">
          {{ $t('common.projektKeinerFirmaZugeordnet') }}
        </div>
      </div>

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
          <!-- Beide Massenbewertungen stehen seit #1851 in der Projekt-Leiste,
               in allen sechs Modulen an derselben Stelle. -->
          <span class="info">{{ visible.length }} / {{ store.anforderungen.length }}</span>

          <div class="export-group">
            <span>{{ $t('common.export') }}</span>
            <DownloadButton :endpoint="stripApi(exportUrl('xlsx'))" class="export-btn">{{ $t('dsgvo.dSGVOView.excel') }}</DownloadButton>
            <DownloadButton :endpoint="stripApi(exportUrl('docx'))" class="export-btn">{{ $t('common.word') }}</DownloadButton>
            <DownloadButton :endpoint="stripApi(exportUrl('pdf'))" class="export-btn">{{ $t('common.pDF2') }}</DownloadButton>
            <ImportButton
              v-if="store.selectedProjekt"
              variant="secondary"
              :endpoint="`/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt)}/fragebogen/import`"
              label="⬆️ Import"
              @imported="onImported"
            />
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
                <td>
                  <span class="kapitel-tag" :style="{ background: kapitelColor(r.kapitel), color: '#fff' }">
                    {{ r.kapitel }}
                  </span>
                </td>
                <td class="title-cell">{{ r.titel }}<NeubewertungBadge :text="r.kommentar" modul="dsgvo"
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

      <!-- TOM-Tab -->
      <div v-if="activeTab === 'tom'" class="tab-content">
        <div class="generator-card">
          <h3>{{ $t('dsgvo.dSGVOView.tOMEntwurfArtDSGVO') }}</h3>
          <p>{{ $t('dsgvo.dSGVOView.generiertEinenVollstandigenEntwurfDe') }}</p>
          <div class="tom-list">
            <div v-for="t in tomAbschnitte" :key="t.id" class="tom-item">
              <strong>{{ t.id }}</strong> – {{ t.titel }}
              <span class="muted">({{ t.untertitel }})</span>
            </div>
          </div>
          <div v-if="tomDraft" class="ai-draft-info">
            <strong>{{ $t('dsgvo.dSGVOView.kIDraftVorhanden') }}</strong> · {{ Object.keys(tomDraft.payload?.abschnitte || {}).length }} Abschnitte ·
            <span class="muted">{{ $t('dsgvo.dSGVOView.standV0', { v0: formatDate(tomDraft.updated_at) }) }}</span>
            <details class="mt-1">
              <summary>{{ $t('dsgvo.dSGVOView.vorschau') }}</summary>
              <div v-for="(a, id) in (tomDraft.payload?.abschnitte || {})" :key="id" class="ai-section">
                <strong>{{ id }}</strong>
                <ul>
                  <li v-for="m in (a.vorhandene_massnahmen || [])" :key="m">✓ {{ m }}</li>
                  <li v-for="g in (a.luecken || [])" :key="g" class="gap">{{ $t('dsgvo.dSGVOView.luckeV0', { v0: g }) }}</li>
                </ul>
              </div>
            </details>
          </div>
          <div class="action-row">
            <button class="btn-secondary" @click="onTomGeneratePrompt" :disabled="aiBusy">
              {{ aiBusy ? $t('dsgvo.dSGVOView.ladt') : $t('dsgvo.dSGVOView.kIPromptErstellenAusFirmenDokumenten') }}
            </button>
            <!-- #2005: Word-Vorlage für genau diesen Entwurf. Vorausgewählt hat
                 der Server (`vorlage_id` am Berichtstyp `tom_entwurf`), damit
                 Generator und Berichts-Center dieselbe Vorlage meinen. -->
            <!-- #2021: Das Feld versteckte sich, wenn es nichts zu wählen gab —
                 und für `tom_entwurf` gab es auf keiner Instanz eine Vorlage.
                 Damit sah ein vorhandener Mechanismus (#2005) wie ein fehlender
                 aus: Die Meldung aus dem Betrieb lautete „kann keine Vorlage
                 hinterlegt werden". Jetzt sagt der leere Zustand, wo sie
                 hinkommt — die Lehre aus #1817 (dort verlangte WiBA eine
                 Projektauswahl, die getroffen war, und es fehlte der Katalog). -->
            <p v-if="!tomVorlagen.length" class="tom-vorlage-leer">
              {{ $t('geteilt.reportCenterPanel.keineVorlageFuerDenEntwurf') }}
            </p>
            <label v-else class="tom-vorlage">
              <span>{{ $t('geteilt.reportCenterPanel.vorlage') }}</span>
              <select v-model.number="tomVorlageId">
                <option :value="0">{{ $t('geteilt.reportCenterPanel.standardBerichtOhneVorlage') }}</option>
                <option v-for="v in tomVorlagen" :key="v.id" :value="v.id">
                  {{ vorlageLabel(v) }}
                </option>
              </select>
            </label>
            <DownloadButton
              :endpoint="tomExportEndpoint"
              :label="$t('dsgvo.dSGVOView.tOMEntwurfHerunterladenDOCX')"
              variant="primary"
            />
          </div>
        </div>
      </div>

      <!-- Datenschutzerklärung-Tab -->
      <div v-if="activeTab === 'privacy'" class="tab-content">
        <div class="generator-card">
          <h3>{{ $t('dsgvo.dSGVOView.datenschutzerklarung') }}</h3>
          <p>{{ $t('dsgvo.dSGVOView.erstelleEinenEntwurfEinerWebsiteAppD') }} <code>{{ $t('dsgvo.dSGVOView.pLATZHALTER') }}</code> {{ $t('dsgvo.dSGVOView.markiert') }}</p>

          <div class="privacy-form" v-if="privacyFelder">
            <details v-for="grp in privacyGruppen" :key="grp" class="form-group" :open="grp === 'Verantwortlicher'">
              <summary>{{ grp }}</summary>
              <div class="form-grid">
                <div v-for="f in feldsByGruppe(grp)" :key="f.key" class="form-cell">
                  <label>{{ f.label }}<span v-if="f.required" class="req">*</span></label>
                  <textarea v-if="f.key === 'rechtsgrundlage_beschreibung' || f.key === 'drittland_beschreibung' || f.key === 'speicherdauer_sonstiges' || f.key === 'zwecke_sonstiges'"
                            v-model="privacyIntake[f.key]" rows="2"></textarea>
                  <select v-else-if="f.type === 'bool'" v-model="privacyIntake[f.key]">
                    <option :value="undefined">{{ $t('common.wahlen') }}</option>
                    <option :value="true">{{ $t('dsgvo.dSGVOView.ja') }}</option>
                    <option :value="false">{{ $t('common.no') }}</option>
                  </select>
                  <div v-else-if="f.type === 'checklist'" class="checklist">
                    <label v-for="opt in f.optionen" :key="opt[0]" class="check-row">
                      <input type="checkbox" :value="opt[0]"
                             :checked="(privacyIntake[f.key] || []).includes(opt[0])"
                             @change="onZweckToggle(f.key, opt[0], $event)" />
                      {{ opt[1] }}
                    </label>
                  </div>
                  <input v-else v-model="privacyIntake[f.key]" :placeholder="f.tip || ''" />
                  <small v-if="f.tip && f.type !== 'checklist'" class="hint">{{ f.tip }}</small>
                </div>
              </div>
            </details>
          </div>

          <div class="action-row">
            <button class="btn-secondary" @click="onPrivacyGeneratePrompt" :disabled="aiBusy">
              {{ aiBusy ? $t('dsgvo.dSGVOView.ladt') : $t('dsgvo.dSGVOView.kIVorbefullungAusFirmenDokumenten') }}
            </button>
            <button class="btn-secondary" @click="savePrivacyIntake">{{ $t('common.saveIcon') }}</button>
            <DownloadButton
              :endpoint="`/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt || '')}/privacy/export`"
              :label="$t('dsgvo.dSGVOView.datenschutzerklarungHerunterladenDOC')"
              variant="primary"
            />
            <span v-if="privacyMsg" class="hint" :class="{ ok: privacyMsgOk }">{{ privacyMsg }}</span>
          </div>
        </div>
      </div>

      <!-- Schulungs-Tab -->
      <div v-if="activeTab === 'training'" class="tab-content">
        <div class="generator-card">
          <h3>{{ $t('dsgvo.dSGVOView.jahresschulung') }}</h3>
          <p>{{ $t('dsgvo.dSGVOView.generiertEinSchulungsSkriptInklQuizF') }}</p>

          <div class="training-zielgruppen">
            <h4>{{ $t('dsgvo.dSGVOView.zielgruppen') }}</h4>
            <label v-for="(meta, key) in (trainingOutline?.zielgruppen || {})" :key="key" class="check-row">
              <input type="checkbox" :value="key"
                     :checked="trainingZielgruppen.includes(String(key))"
                     @change="onZielgruppeToggle(String(key), $event)" />
              <strong :style="{ color: meta.farbe }">{{ meta.label }}</strong>
              <span class="muted">— {{ meta.beschreibung }}</span>
            </label>
          </div>

          <div class="action-row">
            <button class="btn-primary" @click="downloadTraining" :disabled="trainingBusy">
              {{ trainingBusy ? $t('dsgvo.dSGVOView.ladt') : $t('dsgvo.dSGVOView.schulungHerunterladenDOCX') }}
            </button>
            <span v-if="trainingMsg" class="hint" :class="{ err: trainingErr }">{{ trainingMsg }}</span>
          </div>
        </div>
      </div>

      <div v-if="activeTab === 'tom-katalog'" class="tab-content">
        <TomKatalogPanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>
      <div v-if="activeTab === 'betroffenenrechte'" class="tab-content">
        <BetroffenenrechtePanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>
      <div v-if="activeTab === 'loeschkonzept'" class="tab-content">
        <LoeschkonzeptPanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>
      <div v-if="activeTab === 'transfer'" class="tab-content">
        <TransferPanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>
      <div v-if="activeTab === 'einwilligung'" class="tab-content">
        <EinwilligungPanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>
      <div v-if="activeTab === 'dsgvo-dsb'" class="tab-content">
        <DsbPanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>

      <!-- Datenpannen (#1193) -->
      <div v-if="activeTab === 'datenpannen'" class="tab-content">
        <DatenpannenPanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>

      <!-- LIA-Register (#1205) -->
      <div v-if="activeTab === 'lia'" class="tab-content">
        <LiaPanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>

      <!-- Subprozessoren (#1214) -->
      <div v-if="activeTab === 'subprozessoren'" class="tab-content">
        <SubprozessorenPanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>

      <!-- Zweckänderung (#1215) -->
      <div v-if="activeTab === 'zweckaenderung'" class="tab-content">
        <ZweckaenderungPanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>

      <!-- Joint Controller (#1216) -->
      <div v-if="activeTab === 'joint-controller'" class="tab-content">
        <JointControllerPanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>

      <!-- EU-Vertreter (#1219) -->
      <div v-if="activeTab === 'eu-vertreter'" class="tab-content">
        <EuVertreterPanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>

      <!-- Jährlicher Kontrollplan (Milestone #24) -->
      <div v-if="activeTab === 'kontrollen'" class="tab-content">
        <KontrollenPanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>
      <div v-if="activeTab === 'jahresbericht'" class="tab-content">
        <JahresberichtPanel v-if="store.selectedProjekt" :projekt-name="store.selectedProjekt" />
        <p v-else class="hint">{{ $t('common.bitteZuerstEinDSGVOProjektAu') }}</p>
      </div>
      <div v-if="activeTab === 'berichte'" class="tab-content">
        <!-- Sprint #35 (#1387): einheitliches Berichts-Center (Vorbild SOC/CRA);
             deckt Gesamtbericht + 8 Bereichsberichte als Berichtstypen ab. -->
        <ReportCenterPanel
          v-if="store.selectedProjekt"
          :api-base="`/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt)}`"
          :title="$t('dsgvo.dSGVOView.dSGVOBerichtsCenter')"
        />
      </div>

      <!-- Bericht-Tab (B2 #1093) -->
    </template>

    <!-- Projekt-Leiste (ModuleShell #project-bar) -->
    <template v-if="store.selectedProjektObj" #project-bar>
      <h3 class="project-name">{{ store.selectedProjektObj?.name }}
        <span v-if="store.selectedProjektObj?.unternehmen" class="project-company">— {{ store.selectedProjektObj.unternehmen }}</span>
      </h3>
      <FirmaSelector
        :model-value="(store.selectedProjektObj as any)?.unternehmen || ''"
        :saving="reassignSaving"
        :success-text="reassignMsg.ok"
        :error-text="reassignMsg.err"
        @save="onReassignFirma"
      />
      <!-- #1851: die sieben projektweiten Handlungen aus der geteilten
           Werkzeugleiste. Zwei Abweichungen dieser Maske verschwinden dabei:
           die Reihenfolge (hier stand der Abgleich vor der Stapel-Anlage, in
           den fünf übrigen Modulen umgekehrt) und „🗑️ Löschen" statt
           „🗑️ Projekt löschen" — dieselbe Handlung, zwei Wortlaute. Die
           Massenbewertung ist mitgewandert; sie gilt dem Projekt und war
           vorher nur aus dem Anforderungs-Tab erreichbar. -->
      <ProjektWerkzeugleiste
        api-base="/dsgvo"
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
      <RepoConfigPanel :api-base="'/dsgvo'" :projekt-name="store.selectedProjekt" />
    </template>

    <template #modals>
      <!-- Editor (Details + KI-Bewertung) -->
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
            api-base="/dsgvo"
            @saved="onActionSaved"
            @error="(msg: string) => store.error = msg"
          />
        </template>
      </RequirementEditor>

      <!-- KI-Prompt-Modal -->
      <div v-if="aiPromptModal.open" class="modal-overlay" @mousedown.self="aiPromptModal.open = false">
        <div class="modal-content modal-wide">
          <div class="modal-header">
            <h3>{{ $t('dsgvo.dSGVOView.chatGPTPromptV0', { v0: aiPromptModal.kind === 'tom' ? $t('dsgvo.dSGVOView.tOMEntwurf') : $t('dsgvo.dSGVOView.datenschutzerklarung') }) }}</h3>
            <button class="btn-close" @click="aiPromptModal.open = false">✕</button>
          </div>
          <div class="modal-body">
            <p class="hint">
              <strong>{{ $t('common.firma') }}</strong> {{ aiPromptModal.firma || '—' }} ·
              <strong>{{ $t('dsgvo.dSGVOView.evidenceAuszuge') }}</strong> {{ aiPromptModal.evidence_count }}
            </p>
            <div v-if="aiPromptModal.evidence_count === 0" class="alert alert-warn">
              {{ $t('dsgvo.dSGVOView.keineFirmenDokumenteVorhandenLadeZue') }} <em>{{ $t('dsgvo.dSGVOView.firmenEvidence') }}</em>
              {{ $t('dsgvo.dSGVOView.furV0PDFsDOCXsHochDamitChatGPTKonkre', { v0: aiPromptModal.firma }) }}
            </div>
            <PromptAustausch v-model="aiResponseRaw" :prompt="aiPromptModal.prompt"
                             prompt-titel="Prompt" :prompt-zeilen="14"
                             antwort-titel="ChatGPT-Antwort" :antwort-zeilen="10"
                             :nummeriert="false"
                             :platzhalter="$t('gutachten.gerichtsgutachtenView.chatGPTAntwortHierEinfugen')">
              <template #prompt-aktionen>
                <button class="btn-mini" :disabled="aiPromptModal.running" @click="runDsgvoWizard">{{ $t('common.direktMitKIAusfuhren') }}</button>
              </template>
              <!-- #1366: Direkt über den Provider (lokal/Cloud) ausführen -->
              <template #nach-prompt>
                <div v-if="aiPromptModal.running" class="ki-run">
                  <!-- #1834/#1836/E6: eigene Hinweise auch hier. Die Engine
                       setzt sie serverseitig ein (shared/ki_engine). -->
                  <PromptZusatzFeld v-model="zusatz" modul="dsgvo" bereich="assistent" />
                  <KiStreamView :url="`/api/ai/run-stream`" :confirm-egress="true" :body="{ prompt: aiPromptModal.prompt, prompt_zusatz: zusatz }"
                                @done="onDsgvoRunDone" @error="onDsgvoRunError" />
                </div>
              </template>
            </PromptAustausch>
            <span v-if="aiImportMsg" class="hint" :class="{ ok: aiImportOk, err: !aiImportOk }">{{ aiImportMsg }}</span>
          </div>
          <div class="modal-footer">
            <button class="btn-secondary" @click="aiPromptModal.open = false">{{ $t('common.close') }}</button>
            <button class="btn-primary" @click="onAiImport" :disabled="!aiResponseRaw || aiBusy">
              {{ aiBusy ? $t('dsgvo.dSGVOView.importiere') : $t('dsgvo.dSGVOView.antwortUbernehmen') }}
            </button>
          </div>
        </div>
      </div>
    </template>

  </ModuleShell>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import { useProjektLader } from '../../composables/useProjektLader'
import PromptZusatzFeld from '../../components/shared/PromptZusatzFeld.vue'
import NeubewertungBadge from '../../components/shared/NeubewertungBadge.vue'
import { useDsgvoStore } from '../../stores/dsgvo'
import { useFirmenStore } from '../../stores/firmen'
import { useRoute } from 'vue-router'
import FirmaSelector from '../../components/shared/FirmaSelector.vue'
import RepoConfigPanel from '../../components/RepoConfigPanel.vue'
import ModuleDashboard from '../../components/shared/ModuleDashboard.vue'
import type { DashboardStat } from '../../components/shared/ModuleDashboard.vue'
import { useModuleDashboard } from '../../composables/useModuleDashboard'
import { useDsgvoCockpitStore } from '../../stores/dsgvoCockpit'
import RequirementEditor from '../../components/shared/RequirementEditor.vue'
import RequirementActions from '../../components/shared/RequirementActions.vue'
import ZuPruefenFilter from '../../components/shared/ZuPruefenFilter.vue'  // #2185
import { useZuPruefen } from '../../composables/useZuPruefen'
import ProjektWerkzeugleiste from '../../components/shared/ProjektWerkzeugleiste.vue'
import { requirementAdapter } from '../../utils/massAdapters'
import ImportButton from '../../components/shared/ImportButton.vue'
import DownloadButton from '../../components/shared/DownloadButton.vue'
import HelpDialog from '../../components/shared/HelpDialog.vue'
import ModuleShell from '../../components/shared/ModuleShell.vue'
import ReportCenterPanel from '../../components/shared/ReportCenterPanel.vue'
import apiClient from '../../api/client'
import DSGVOPflichtDokuPanel from './DSGVOPflichtDokuPanel.vue'
import TomKatalogPanel from './TomKatalogPanel.vue'
import BetroffenenrechtePanel from './BetroffenenrechtePanel.vue'
import LoeschkonzeptPanel from './LoeschkonzeptPanel.vue'
import TransferPanel from './TransferPanel.vue'
import EinwilligungPanel from './EinwilligungPanel.vue'
import DsbPanel from './DsbPanel.vue'
import DatenpannenPanel from './DatenpannenPanel.vue'
import LiaPanel from './LiaPanel.vue'
import SubprozessorenPanel from './SubprozessorenPanel.vue'
import ZweckaenderungPanel from './ZweckaenderungPanel.vue'
import JointControllerPanel from './JointControllerPanel.vue'
import EuVertreterPanel from './EuVertreterPanel.vue'
import KontrollenPanel from './KontrollenPanel.vue'
import JahresberichtPanel from './JahresberichtPanel.vue'
import AssistentenKachelGrid from '../../components/assistenten/AssistentenKachelGrid.vue'
import KiStreamView from '../../components/shared/KiStreamView.vue'
import PromptAustausch from '../../components/shared/PromptAustausch.vue'
// #1366: DSGVO-Assistenten-Prompt direkt über den Provider (lokal/Cloud) ausführen.
const runDsgvoWizard = () => { aiPromptModal.value.running = true }
const onDsgvoRunDone = (p: any) => { aiPromptModal.value.running = false; aiResponseRaw.value = (p?.text || '').trim() }
const onDsgvoRunError = () => { aiPromptModal.value.running = false }
import DokumenteRegister from '../shared/DokumenteRegister.vue'
import { buildWizardList, type WizardDescriptor } from '../../components/assistenten/registry'
import RiskCockpit from '../shared/RiskCockpit.vue'
import FehlerHinweis from '../../components/shared/FehlerHinweis.vue'
// `t` ist in dieser Maske schon belegt (lokale Variable/Parameter) —
// deshalb unter anderem Namen. Ein Import überdeckt eine lokale
// Bindung nicht, er kollidiert mit ihr: Der Aufruf trifft die
// Variable, und die ist keine Funktion. Gefunden hat das der
// Typprüfer (#1858), nicht der Build.
import { t as uebersetze } from '../../i18n'
import { vorlageLabel, vorlagenFuerBericht, type VorlagenEintrag } from '../../utils/vorlagen'

const store = useDsgvoStore()
const firmenStore = useFirmenStore()
const route = useRoute()
const stripApi = (u: string): string => u.replace(/^\/api/, '')

// #1250: einheitliches Dashboard + konsolidiertes DSMS-Cockpit
const dsmsStore = useDsgvoCockpitStore()
const { dokFertig, dokGesamt, risiko, risikoLoading, loadAll: loadDashboardExtras } =
  useModuleDashboard('dsgvo')

// #1834: eigene Hinweise des Bearbeiters für diesen Lauf.
const zusatz = ref('')
const helpOpen = ref(false)
const creating = ref(false)

// Abgleich, Übernahme und Stapel-Anlage bedient seit #1851 die geteilte
// `ProjektWerkzeugleiste`. Drei Eigenheiten dieser Maske fallen damit weg: die
// `alert()`-Fenster (sie halten den Browser an, bevor man das Ergebnis in der
// Liste sehen kann), der Bulk-Fehler, der hier als einziges Modul in
// `store.error` landete statt in einer Meldung neben dem Knopf, und das Lesen
// der Zahlen **direkt** unter `created`/`skipped`/`failed` — dort stehen seit
// der Fabrik die Einträge, die Zahlen in `summary`.

const tabs = [
  { id: 'dashboard', label: uebersetze('common.dashboard') },
  { id: 'pflichtdoku', label: uebersetze('common.dokumentation') },
  { id: 'cockpit', label: uebersetze('common.risikoCockpit') },
  { id: 'anforderungen', label: uebersetze('common.anforderungen') },
  { id: 'assistenten', label: uebersetze('common.assistenten') },
  { id: 'dokumente', label: uebersetze('common.dokumente') },
  { id: 'tom-katalog', label: uebersetze('dsgvo.dSGVOView.tOMKatalog') },
  { id: 'betroffenenrechte', label: uebersetze('dsgvo.dSGVOView.betroffenenrechte') },
  { id: 'loeschkonzept', label: uebersetze('dsgvo.dSGVOView.loschkonzept') },
  { id: 'transfer', label: uebersetze('dsgvo.dSGVOView.drittlandtransfer') },
  { id: 'einwilligung', label: uebersetze('dsgvo.dSGVOView.einwilligungen') },
  { id: 'dsgvo-dsb', label: uebersetze('dsgvo.dSGVOView.dSB') },
  { id: 'datenpannen', label: uebersetze('dsgvo.dSGVOView.datenpannen') },
  { id: 'lia', label: uebersetze('dsgvo.dSGVOView.lIARegister') },
  { id: 'subprozessoren', label: uebersetze('dsgvo.dSGVOView.subprozessoren') },
  { id: 'zweckaenderung', label: uebersetze('dsgvo.dSGVOView.zweckanderung') },
  { id: 'joint-controller', label: uebersetze('dsgvo.dSGVOView.jointController') },
  { id: 'eu-vertreter', label: uebersetze('dsgvo.dSGVOView.eUVertreter') },
  { id: 'tom', label: uebersetze('dsgvo.dSGVOView.tOMGenerator') },
  { id: 'privacy', label: uebersetze('dsgvo.dSGVOView.datenschutzerklarung') },
  { id: 'training', label: uebersetze('dsgvo.dSGVOView.schulung') },
  { id: 'kontrollen', label: uebersetze('dsgvo.dSGVOView.kontrollen') },
  { id: 'jahresbericht', label: uebersetze('dsgvo.dSGVOView.jahresbericht') },
  { id: 'berichte', label: uebersetze('common.berichte') },
]

// Gruppierte Navigation (Sprint #34, #1374) — DSGVO hat die meisten Tabs (24),
// daher domänenspezifische Register-Gruppen (je ≤8 Tabs).
const navGroups = [
  { id: 'ueberblick', label: uebersetze('common.uberblick'), tabs: [
    { id: 'dashboard', label: uebersetze('common.dashboard') },
    { id: 'cockpit', label: uebersetze('common.risikoCockpit') },
  ] },
  { id: 'pflichten', label: uebersetze('dsgvo.dSGVOView.pflichtenRechtsgrundlagen'), tabs: [
    { id: 'anforderungen', label: uebersetze('common.anforderungen') },
    { id: 'einwilligung', label: uebersetze('dsgvo.dSGVOView.einwilligungen') },
    { id: 'lia', label: uebersetze('dsgvo.dSGVOView.lIARegister') },
    { id: 'zweckaenderung', label: uebersetze('dsgvo.dSGVOView.zweckanderung') },
    { id: 'transfer', label: uebersetze('dsgvo.dSGVOView.drittlandtransfer') },
    { id: 'subprozessoren', label: uebersetze('dsgvo.dSGVOView.subprozessoren') },
    { id: 'joint-controller', label: uebersetze('dsgvo.dSGVOView.jointController') },
  ] },
  { id: 'schutz', label: uebersetze('dsgvo.dSGVOView.schutzBetroffene'), tabs: [
    { id: 'tom-katalog', label: uebersetze('dsgvo.dSGVOView.tOMKatalog') },
    { id: 'tom', label: uebersetze('dsgvo.dSGVOView.tOMGenerator') },
    { id: 'loeschkonzept', label: uebersetze('dsgvo.dSGVOView.loschkonzept') },
    { id: 'betroffenenrechte', label: uebersetze('dsgvo.dSGVOView.betroffenenrechte') },
    { id: 'privacy', label: uebersetze('dsgvo.dSGVOView.datenschutzerklarung') },
  ] },
  { id: 'tagesbetrieb', label: uebersetze('common.tagesbetrieb'), tabs: [
    { id: 'datenpannen', label: uebersetze('dsgvo.dSGVOView.datenpannen') },
    { id: 'kontrollen', label: uebersetze('dsgvo.dSGVOView.kontrollen') },
  ] },
  { id: 'organisation', label: uebersetze('dsgvo.dSGVOView.organisation'), tabs: [
    { id: 'dsgvo-dsb', label: uebersetze('dsgvo.dSGVOView.dSB') },
    { id: 'eu-vertreter', label: uebersetze('dsgvo.dSGVOView.eUVertreter') },
  ] },
  { id: 'doku', label: uebersetze('common.dokumentation2'), tabs: [
    { id: 'pflichtdoku', label: uebersetze('common.dokumentation') },
    { id: 'dokumente', label: uebersetze('common.dokumente') },
    { id: 'assistenten', label: uebersetze('common.assistenten') },
    { id: 'training', label: uebersetze('dsgvo.dSGVOView.schulung') },
  ] },
  { id: 'berichte', label: uebersetze('common.berichte2'), tabs: [
    { id: 'jahresbericht', label: uebersetze('dsgvo.dSGVOView.jahresbericht') },
    { id: 'berichte', label: uebersetze('common.berichte') },
  ] },
]
const activeTab = ref<string>('dashboard')
// #1573: ein Adapter für Sammel-Prompt- und automatische Massenbewertung
const reqAdapter = computed(() => requirementAdapter('/dsgvo', store.selectedProjekt || '', store.anforderungen))

// Assistenten-Tab (#1083): DSGVO-Wizards als WizardDescriptor-Liste.
const dsgvoWizards: WizardDescriptor[] = buildWizardList([
  {
    id: 'dsgvo-tom-ai',
    title: uebersetze('dsgvo.dSGVOView.tOMEntwurfArt'),
    description: uebersetze('dsgvo.dSGVOView.kIGestutzterEntwurfDerTechnischenUnd'),
    kategorie: 'dokumentation',
    icon: '🔒',
  },
  {
    id: 'dsgvo-privacy-ai',
    title: uebersetze('dsgvo.dSGVOView.datenschutzerklarung2'),
    description: uebersetze('dsgvo.dSGVOView.websiteAppDatenschutzerklarungEntwer'),
    kategorie: 'dokumentation',
    icon: '📜',
  },
  {
    id: 'dsgvo-vvt',
    title: uebersetze('dsgvo.dSGVOView.vVTEintragArt'),
    description: uebersetze('dsgvo.dSGVOView.gefuhrterAnlegeAssistentFurVerarbeit'),
    kategorie: 'dokumentation',
    icon: '🪄',
  },
  {
    id: 'dsgvo-rechtsgrundlage',
    title: 'D6 — Rechtsgrundlage',
    description: uebersetze('dsgvo.dSGVOView.bestimmtAutomatischDiePassendeRechts'),
    kategorie: 'compliance',
    icon: '⚖️',
  },
  {
    id: 'dsgvo-branche',
    title: 'D7 — Branchen-Template',
    description: uebersetze('dsgvo.dSGVOView.legtTOMDefaultsFurDieBrancheAnEComme'),
    kategorie: 'compliance',
    icon: '⚡',
  },
  {
    id: 'dsgvo-datenpanne',
    title: 'D8 — Datenpannen-Meldung',
    description: uebersetze('dsgvo.dSGVOView.generiertMeldungstexteFurDieHMeldung'),
    kategorie: 'compliance',
    icon: '🚨',
  },
  {
    id: 'dsgvo-betroffenenrechte',
    title: 'D9 — Betroffenenrechte',
    description: uebersetze('dsgvo.dSGVOView.antwortTemplatesFurAuskunftsLoschung'),
    kategorie: 'compliance',
    icon: '📝',
  },
  {
    id: 'dsgvo-training',
    title: uebersetze('dsgvo.dSGVOView.jahresschulung'),
    description: uebersetze('dsgvo.dSGVOView.schulungsSkriptInklQuizFurAusgewahlt'),
    kategorie: 'dokumentation',
    icon: '🎓',
  },
])

const onAssistentOpen = (id: string) => {
  switch (id) {
    case 'dsgvo-tom-ai':
      activeTab.value = 'tom'
      break
    case 'dsgvo-privacy-ai':
      activeTab.value = 'privacy'
      break
    case 'dsgvo-training':
      activeTab.value = 'training'
      break
    // VVT + D6/D7/D8/D9 leben im Pflicht-Doku-Panel.
    case 'dsgvo-vvt':
    case 'dsgvo-rechtsgrundlage':
    case 'dsgvo-branche':
    case 'dsgvo-datenpanne':
    case 'dsgvo-betroffenenrechte':
      activeTab.value = 'pflichtdoku'
      break
    default:
      break
  }
}

// Risiko-Cockpit-Tab (#1083): Firmen-Zuordnung des Projekts auflösen.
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
      `/risk-cockpit/by-projekt/dsgvo/${encodeURIComponent(store.selectedProjekt)}`,
    )
    cockpitFirmenId.value = res.data?.unassigned ? null : (res.data?.firmen_id ?? null)
  } catch {
    cockpitFirmenId.value = null
  } finally {
    cockpitLoading.value = false
  }
}

// TOM
const tomAbschnitte = ref<any[]>([])
const loadTom = async () => {
  if (tomAbschnitte.value.length) return
  try {
    const res = await apiClient.get('/dsgvo/tom/abschnitte')
    tomAbschnitte.value = res.data
  } catch { /* ignore */ }
}

// #2005: Word-Vorlagen für den TOM-Entwurf. Beides — die Liste und die
// Vorauswahl — kommt aus dem Berichts-Center-Endpunkt; **kein** neuer
// Endpunkt und keine zweite Rangfolge im Browser (#1703/S9, #1777).
const TOM_ENTWURF_TYP = 'tom_entwurf'
const tomVorlagen = ref<VorlagenEintrag[]>([])
const tomVorlageId = ref(0)
const loadTomVorlagen = async () => {
  if (!store.selectedProjekt) return
  try {
    const res = await apiClient.get(
      `/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt)}/berichte`,
    )
    tomVorlagen.value = vorlagenFuerBericht(res.data?.vorlagen || [], TOM_ENTWURF_TYP)
    const karte = (res.data?.reports || []).find((r: any) => r.key === TOM_ENTWURF_TYP)
    tomVorlageId.value = karte?.vorlage_id || 0
  } catch {
    tomVorlagen.value = []
    tomVorlageId.value = 0
  }
}
const tomExportEndpoint = computed(() => {
  const basis = `/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt || '')}/tom/export`
  return tomVorlageId.value ? `${basis}?template_id=${tomVorlageId.value}` : basis
})

// Privacy intake
const privacyFelder = ref<any[] | null>(null)
const privacyGruppen = ref<string[]>([])
const privacyIntake = ref<Record<string, any>>({})
const privacyMsg = ref('')
const privacyMsgOk = ref(false)
const feldsByGruppe = (grp: string) =>
  (privacyFelder.value || []).filter(f => f.group === grp)
const loadPrivacySchema = async () => {
  if (privacyFelder.value) return
  try {
    const res = await apiClient.get('/dsgvo/privacy/intake-schema')
    privacyFelder.value = res.data.felder
    privacyGruppen.value = res.data.gruppen
  } catch { /* ignore */ }
}
const loadPrivacyIntake = async () => {
  if (!store.selectedProjekt) return
  try {
    const res = await apiClient.get(`/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt)}/privacy/intake`)
    privacyIntake.value = res.data.intake || {}
  } catch { /* ignore */ }
}
const savePrivacyIntake = async () => {
  if (!store.selectedProjekt) return
  try {
    await apiClient.put(`/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt)}/privacy/intake`,
      privacyIntake.value)
    privacyMsgOk.value = true
    privacyMsg.value = '✓ Gespeichert.'
    setTimeout(() => privacyMsg.value = '', 3000)
  } catch (e: any) {
    privacyMsgOk.value = false
    privacyMsg.value = `Fehler: ${e?.response?.data?.error || e.message}`
  }
}
const onZweckToggle = (key: string, value: string, e: Event) => {
  const checked = (e.target as HTMLInputElement).checked
  const arr = (privacyIntake.value[key] || []) as string[]
  if (checked && !arr.includes(value)) arr.push(value)
  else if (!checked && arr.includes(value)) arr.splice(arr.indexOf(value), 1)
  privacyIntake.value[key] = [...arr]
}

// KI-Generator (TOM + Privacy)
const aiBusy = ref(false)
const aiResponseRaw = ref('')
const aiImportMsg = ref('')
const aiImportOk = ref(false)
const aiPromptModal = ref<{
  open: boolean
  kind: 'tom' | 'privacy'
  prompt: string
  firma: string
  evidence_count: number
  /** #1366: läuft gerade ein Direktlauf über den Provider? Setzt
   *  `runDsgvoWizard`; fehlte im Typ (#1858). */
  running: boolean
}>({ open: false, kind: 'tom', prompt: '', firma: '', evidence_count: 0,
     running: false })

const tomDraft = ref<any | null>(null)

const formatDate = (s?: string | null): string => {
  if (!s) return '—'
  try { return new Date(s).toLocaleString('de-DE') } catch { return s }
}

const loadTomDraft = async () => {
  if (!store.selectedProjekt) return
  try {
    const res = await apiClient.get(
      `/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt)}/tom/ai-draft`,
    )
    tomDraft.value = res.data?.draft || null
  } catch { tomDraft.value = null }
}

const onTomGeneratePrompt = async () => {
  if (!store.selectedProjekt) return
  aiBusy.value = true
  aiResponseRaw.value = ''
  aiImportMsg.value = ''
  try {
    const res = await apiClient.post(
      `/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt)}/tom/ai-prompt`,
      {},
    )
    aiPromptModal.value = {
      open: true,
      kind: 'tom',
      prompt: res.data.prompt,
      firma: res.data.firma || '',
      evidence_count: res.data.evidence_count || 0,
      running: false,
    }
  } catch (e: any) {
    aiImportMsg.value = `Fehler: ${e?.response?.data?.error || e.message}`
    aiImportOk.value = false
  } finally {
    aiBusy.value = false
  }
}

const onPrivacyGeneratePrompt = async () => {
  if (!store.selectedProjekt) return
  aiBusy.value = true
  aiResponseRaw.value = ''
  aiImportMsg.value = ''
  try {
    const res = await apiClient.post(
      `/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt)}/privacy/ai-prompt`,
      {},
    )
    aiPromptModal.value = {
      open: true,
      kind: 'privacy',
      prompt: res.data.prompt,
      firma: res.data.firma || '',
      evidence_count: res.data.evidence_count || 0,
      running: false,
    }
  } catch (e: any) {
    aiImportMsg.value = `Fehler: ${e?.response?.data?.error || e.message}`
    aiImportOk.value = false
  } finally {
    aiBusy.value = false
  }
}

const onAiImport = async () => {
  if (!store.selectedProjekt || !aiResponseRaw.value) return
  aiBusy.value = true
  aiImportMsg.value = ''
  try {
    const path = aiPromptModal.value.kind === 'tom'
      ? `/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt)}/tom/ai-import`
      : `/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt)}/privacy/ai-import`
    const res = await apiClient.post(path, { raw: aiResponseRaw.value, merge: true })
    aiImportOk.value = true
    if (aiPromptModal.value.kind === 'tom') {
      aiImportMsg.value = `✓ ${res.data.abschnitte_count} Abschnitte importiert. TOM-DOCX nutzt jetzt KI-Inhalte.`
      await loadTomDraft()
    } else {
      aiImportMsg.value = `✓ ${res.data.fields_set} Felder befüllt (${res.data.missing.length} Pflichtfelder noch leer).`
      await loadPrivacyIntake()
    }
    setTimeout(() => { aiPromptModal.value.open = false; aiResponseRaw.value = '' }, 1800)
  } catch (e: any) {
    aiImportOk.value = false
    aiImportMsg.value = `Fehler: ${e?.response?.data?.error || e.message}`
  } finally {
    aiBusy.value = false
  }
}

// Training
const trainingOutline = ref<any | null>(null)
const trainingZielgruppen = ref<string[]>(['alle'])
const trainingBusy = ref(false)
const trainingMsg = ref('')
const trainingErr = ref(false)
const loadTrainingOutline = async () => {
  if (trainingOutline.value) return
  try {
    const res = await apiClient.get('/dsgvo/training/outline')
    trainingOutline.value = res.data
  } catch { /* ignore */ }
}
const onZielgruppeToggle = (key: string, e: Event) => {
  const checked = (e.target as HTMLInputElement).checked
  if (checked && !trainingZielgruppen.value.includes(key)) {
    trainingZielgruppen.value.push(key)
  } else if (!checked) {
    trainingZielgruppen.value = trainingZielgruppen.value.filter(z => z !== key)
  }
}
const downloadTraining = async () => {
  if (!store.selectedProjekt) return
  trainingBusy.value = true
  trainingMsg.value = ''
  trainingErr.value = false
  try {
    const res = await apiClient.post(
      `/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt)}/training/export`,
      { zielgruppen: trainingZielgruppen.value },
      { responseType: 'blob', timeout: 120000 },
    )
    const blob = res.data as Blob
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `Schulung_${store.selectedProjekt}.docx`
    a.click()
    URL.revokeObjectURL(url)
    trainingMsg.value = '✓ Heruntergeladen.'
    setTimeout(() => trainingMsg.value = '', 3000)
  } catch (e: any) {
    trainingErr.value = true
    trainingMsg.value = `Fehler: ${e?.response?.data?.error || e.message}`
  } finally {
    trainingBusy.value = false
  }
}

// Lazy-load tab data
watch(activeTab, async (t) => {
  if (t === 'tom') { await loadTom(); await loadTomDraft(); await loadTomVorlagen() }
  if (t === 'privacy') { await loadPrivacySchema(); await loadPrivacyIntake() }
  if (t === 'training') await loadTrainingOutline()
  if (t === 'cockpit') await loadCockpitFirma()
})
const newForm = ref({ name: '', unternehmen: '', organisationstyp: 'verantwortlicher', beschreibung: '' })
const editingReq = ref<any | null>(null)
const searchQuery = ref('')
const filterKapitel = ref('')
const filterStatus = ref<'all' | 'pending' | 'partial' | 'complete'>('all')
// #2185: Filter „nur fachlich zu prüfen" (ungeprüfte KI-Bewertung, #1765).
const { nurZuPruefen, anzahl: zuPruefenAnzahl, istZuPruefen } =
  useZuPruefen('dsgvo', computed(() => store.selectedProjekt), 'requirement')

const onImported = async () => {
  if (!store.selectedProjekt) return
  await store.fetchAnforderungen(store.selectedProjekt)
  await store.fetchReifegrad(store.selectedProjekt)
}

const chapters = computed(() => {
  const set = new Set<string>()
  for (const a of store.anforderungen) set.add(a.kapitel)
  return Array.from(set).sort()
})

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

const kapitelColor = (id: string): string => {
  return store.constants?.kapitel?.[id]?.farbe || '#1565c0'
}
const kapitelTitle = (id: string): string => {
  return store.constants?.kapitel?.[id]?.titel || id
}

// ChapterCard braucht bewertet/gesamt — pro Kapitel aus den Anforderungen ableiten.
const kapitelCounts = (kap: string): { bewertet: number; gesamt: number } => {
  const inKap = store.anforderungen.filter(a => a.kapitel === kap)
  return {
    gesamt: inKap.length,
    bewertet: inKap.filter(a => a.status === 'complete').length,
  }
}

// #1250: einheitliches Dashboard — DSMS-Cockpit (Bereiche/Fristen/Reifegrad)
// in den Dashboard-Tab konsolidiert; Bereichskarten = DSMS-Bereiche.
const STATUS_AMPEL: Record<string, string | undefined> = {
  gruen: 'gruen', gelb: 'orange', rot: 'rot', leer: undefined,
}
const dashboardGesamtPct = computed(() => dsmsStore.cockpit?.gesamt_reifegrad ?? 0)
const dashboardGesamtAmpel = computed(() => {
  const p = dashboardGesamtPct.value
  return p >= 70 ? 'gruen' : p >= 40 ? 'orange' : 'rot'
})
// #2041: Schlüssel + Werte statt fertiger Sätze.
const dashboardStats = computed<DashboardStat[]>(() => [
  { key: 'geteilt.moduleDashboard.statDsmsBereiche',
    werte: { v0: dsmsStore.cockpit?.areas.length ?? 0 } },
  { key: 'geteilt.moduleDashboard.statAnforderungenBewertet',
    werte: { v0: store.reifegrad?.bewertete_count ?? 0,
             v1: store.reifegrad?.gesamt_count ?? 0 } },
])
const dashboardBereiche = computed(() =>
  (dsmsStore.cockpit?.areas || []).map(a => ({
    id: a.key,
    title: a.label,
    percent: a.reifegrad_pct,
    bewertet: 0,
    gesamt: 0,
    ampel: STATUS_AMPEL[a.status],
  })),
)
const dashboardFristen = computed(() =>
  (dsmsStore.cockpit?.offene_aufgaben || []).map(t => ({
    text: `${t.area_label}: ${t.text}`,
    due: t.due,
    overdue: t.overdue,
    tab: t.tab,
  })),
)
const dashboardLuecken = computed(() =>
  store.anforderungen
    .filter(a => Number(a.bewertung ?? 0) < 5)
    .map(a => ({ id: a.id, titel: a.titel, bewertung: Number(a.bewertung ?? 0) }))
    .sort((x, y) => x.bewertung - y.bewertung),
)

/** #2066: Die Schwelle, mit der der Server gerechnet hat — nicht geraten. */
const dashboardSchwelle = computed(() => store.reifegrad?.luecken_schwelle ?? 4)
const openAnforderung = (id: string) => {
  const r = store.anforderungen.find(a => a.id === id)
  if (r) editingReq.value = r
}
// DSMS-Bereichskarte → passenden Detail-Tab öffnen (key ist meist die tab-id).
const onOpenBereich = (key: string) => {
  const area = dsmsStore.cockpit?.areas.find(a => a.key === key)
  if (area?.tab) activeTab.value = area.tab
}

const SCORE_COLORS = ['#9e9e9e', '#c62828', '#e65100', '#f57f17', '#558b2f', '#2e7d32']
const scoreColor = (s: number) => SCORE_COLORS[s] || '#9e9e9e'
const statusLabel = (s: string): string => {
  if (s === 'complete') return uebersetze('common.vollstaendig')
  if (s === 'partial') return uebersetze('common.teilweise')
  return uebersetze('common.ausstehend')
}

const exportUrl = (fmt: string): string => {
  if (!store.selectedProjekt) return '#'
  return `/api/dsgvo/projekte/${encodeURIComponent(store.selectedProjekt)}/report?format=${fmt}`
}

const confirmDeleteProjekt = async () => {
  if (!store.selectedProjekt) return
  if (!confirm(`DSGVO-Projekt "${store.selectedProjekt}" wirklich löschen?\n\nAlle Bewertungen, Intake-Daten und KI-Drafts gehen verloren.`)) return
  await store.deleteProjekt(store.selectedProjekt)
}

const startNew = () => {
  newForm.value = { name: '', unternehmen: '', organisationstyp: 'verantwortlicher', beschreibung: '' }
  creating.value = true
  if (firmenStore.firmen.length === 0) firmenStore.fetchFirmen()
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

/**
 * #2025/#2044: Entprellt und gegen Überholer gesichert. Diese Funktion
 * wurde aus 6 Stellen gerufen und startete je Lauf mehrere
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
    dsmsStore.fetchCockpit(store.selectedProjekt),
    loadDashboardExtras(store.selectedProjekt),
  ])
}

const _lader = useProjektLader(_ladeProjekt)
const reloadProjekt = () => _lader.nachladen(store.selectedProjekt)

watch(() => store.selectedProjekt, async (n) => {
  cockpitFirmenId.value = null
  if (n) {
    await reloadProjekt()
    if (activeTab.value === 'cockpit') await loadCockpitFirma()
    // #2005: Die Vorlagen-Auswahl hängt am Mandanten des Projekts — eine
    // Kundenvorlage gilt nur für ihren Mandanten (#1778). Beim Projektwechsel
    // stünde sonst die Auswahl des vorigen da.
    if (activeTab.value === 'tom') { await loadTomDraft(); await loadTomVorlagen() }
  }
}, { immediate: false })

onMounted(async () => {
  await store.fetchConstants()
  await store.fetchProjekte()
  // Issue #434: Deep-Link via ?projekt=<firma> aus FirmenView
  const proj = (route.query.projekt || '') as string
  if (proj) {
    store.selectedProjekt = proj
  } else if (!store.selectedProjekt && store.projekte.length > 0) {
    store.selectedProjekt = store.projekte[0].name
  }
  if (store.selectedProjekt) await reloadProjekt()
})

</script>

<style scoped>
.dsgvo-view { max-width: 1400px; }

.alert-error {
  background: #ffebee; color: #c62828; padding: 10px; border-radius: 4px;
  margin-bottom: 12px; border: 1px solid #ef5350;
}

.empty-state {
  background: var(--color-surface); padding: 32px; border-radius: 8px;
  border: 1px solid var(--color-border); text-align: center;
}
.empty-state h3 { margin: 0 0 12px; }
.empty-state p { color: var(--color-text-secondary); margin-bottom: 20px; }

.project-name { margin: 0; font-size: 16px; flex: 1; color: var(--color-text-primary); }
.project-company { font-weight: 400; color: var(--color-text-secondary); font-size: 13px; }

.btn-danger-mini {
  background: #ffebee; color: #c62828; border: 1px solid #ef5350;
  padding: 5px 12px; border-radius: 4px; cursor: pointer; font-size: 12px;
}
.btn-danger-mini:hover { background: #ffcdd2; }

.tab-content { padding: 8px 0; }

.dashboard {
  display: grid;
  grid-template-columns: 280px 1fr;
  gap: 16px;
  margin-bottom: 16px;
}
.gauge-card {
  background: var(--color-surface); border: 1px solid var(--color-border);
  padding: 16px; border-radius: 8px;
  display: flex; flex-direction: column; align-items: center;
}
.gauge-stats { margin-top: 12px; font-size: 13px; color: var(--color-text-secondary); text-align: center; }
.chapters-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 12px;
}

.anf-toolbar {
  display: flex; gap: 8px; align-items: center; flex-wrap: wrap;
  background: var(--color-surface); padding: 10px; border-radius: 6px;
  border: 1px solid var(--color-border); margin-bottom: 8px;
}
.search { flex: 1; min-width: 200px; padding: 6px 10px; border: 1px solid var(--color-border); border-radius: 4px; }
.filter { padding: 6px 8px; border: 1px solid var(--color-border); border-radius: 4px; font-size: 13px; }
.info { font-size: 12px; color: var(--color-text-secondary); }
.export-group { display: flex; gap: 6px; align-items: center; margin-left: auto; }
.export-group span { font-size: 12px; color: var(--color-text-secondary); }
.export-btn { font-size: 12px; }

.anf-list { background: var(--color-surface); border: 1px solid var(--color-border); border-radius: 6px; overflow: hidden; }
.anf-list table { width: 100%; border-collapse: collapse; }
.anf-list th {
  background: var(--color-background); text-align: left;
  padding: 8px 10px; font-size: 12px; font-weight: 600; border-bottom: 1px solid var(--color-border);
}
.anf-list td {
  padding: 8px 10px; border-bottom: 1px solid var(--color-border); font-size: 13px;
}
.anf-list tbody tr { cursor: pointer; }
.anf-list tbody tr:hover { background: var(--color-background); }
.title-cell { max-width: 500px; }
code { background: var(--color-background); padding: 2px 6px; border-radius: 3px; font-size: 12px; }
.kapitel-tag {
  font-family: monospace; font-size: 11px;
  padding: 2px 8px; border-radius: 3px; font-weight: 600;
}
.score-pill {
  display: inline-block; min-width: 26px; padding: 2px 8px;
  border-radius: 12px; color: #fff; text-align: center; font-weight: 700;
}
.status-pill { font-size: 12px; padding: 2px 10px; border-radius: 12px; font-weight: 600; }
.status-pill.pending { background: #ffebee; color: #c62828; }
.status-pill.partial { background: #fff3e0; color: #e65100; }
.status-pill.complete { background: #e8f5e9; color: #2e7d32; }
.empty { padding: 32px; text-align: center; color: var(--color-text-secondary); }

.btn-primary {
  background: var(--color-primary); color: #fff; border: none;
  padding: 8px 16px; border-radius: 4px; cursor: pointer; font-weight: 500;
  text-decoration: none; display: inline-block;
}
.btn-primary:hover { background: var(--color-primary-dark); }
.btn-secondary {
  background: var(--color-background); color: var(--color-primary);
  border: 1px solid var(--color-border);
  padding: 8px 16px; border-radius: 4px; cursor: pointer;
}
.btn-secondary:hover { background: var(--color-border); }

.generator-card {
  background: var(--color-surface); border: 1px solid var(--color-border);
  padding: 24px; border-radius: 8px;
}
.generator-card h3 { margin: 0 0 8px; }
.generator-card > p { color: var(--color-text-secondary); margin: 0 0 16px; }

.tom-list { margin: 12px 0; }
.tom-item { padding: 6px 12px; background: var(--color-background); margin-bottom: 4px; border-radius: 4px; }
.muted { color: var(--color-text-secondary); font-size: 13px; }

.privacy-form { margin: 16px 0; }
.form-group { background: var(--color-background); border-radius: 6px; padding: 8px 14px; margin-bottom: 8px; }
.form-group summary { font-weight: 600; cursor: pointer; padding: 4px 0; }
.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; padding-top: 12px; }
.form-cell { display: flex; flex-direction: column; gap: 4px; }
.form-cell label { font-size: 13px; font-weight: 600; }
.form-cell label .req { color: #c62828; }
.form-cell input, .form-cell select, .form-cell textarea {
  padding: 6px 10px; border: 1px solid var(--color-border); border-radius: 4px; font-size: 13px;
  background: var(--color-surface); color: var(--color-text-primary);
}
.form-cell .hint { font-size: 11px; color: var(--color-text-secondary); }
.checklist { display: flex; flex-direction: column; gap: 4px; }
.check-row { display: flex; align-items: center; gap: 8px; font-size: 14px; cursor: pointer; padding: 4px 0; }
.check-row input[type="checkbox"] { margin: 0; }

.training-zielgruppen { margin-bottom: 16px; }
.training-zielgruppen h4 { margin: 0 0 8px; }

.action-row {
  display: flex; gap: 12px; align-items: center; flex-wrap: wrap;
  padding-top: 16px; border-top: 1px solid var(--color-border); margin-top: 16px;
}
.hint.ok { color: var(--color-success); }
.hint.err { color: var(--color-error); }

/* #2005: Vorlagen-Auswahl am TOM-Generator */
.tom-vorlage { display: flex; flex-direction: column; gap: 3px; font-size: 12px; }
.tom-vorlage select {
.tom-vorlage-leer { font-size: 11px; color: #90a4ae; font-style: italic; margin: 4px 0 0; }
  padding: 5px 8px; border: 1px solid var(--color-border); border-radius: 6px;
  max-width: 320px;
}

.assistenten-intro {
  background: var(--color-surface); border: 1px solid var(--color-border);
  padding: 16px 20px; border-radius: 8px; margin-bottom: 16px;
}
.assistenten-intro h3 { margin: 0 0 6px; }
.assistenten-intro p { margin: 0; color: var(--color-text-secondary); font-size: 13px; }

.cockpit-hint {
  background: var(--color-surface); border: 1px solid var(--color-border);
  padding: 24px; border-radius: 8px; color: var(--color-text-secondary);
  text-align: center;
}
.cockpit-hint.warn {
  background: #fff3e0; border-color: #ff9800; color: #e65100;
}

/* KI-Prompt-Modal */
.modal-overlay {
  position: fixed; inset: 0; background: rgba(0,0,0,0.5);
  display: flex; align-items: center; justify-content: center; z-index: 1000;
}
.modal-content {
  background: white; border-radius: 8px;
  max-width: 700px; width: 95%; max-height: 90vh;
  display: flex; flex-direction: column;
}
.modal-content.modal-wide { max-width: 860px; }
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
.prompt-textarea {
  width: 100%; padding: 8px; border: 1px solid var(--color-border);
  border-radius: 4px; font-family: monospace; font-size: 12px; resize: vertical;
}
.btn-mini {
  background: white; border: 1px solid var(--color-border);
  padding: 4px 10px; border-radius: 4px; cursor: pointer; font-size: 12px;
  margin-bottom: 8px;
}
.alert-warn {
  background: #fff3e0; color: #e65100; padding: 10px; border-radius: 4px;
  margin-bottom: 12px; border: 1px solid #ff9800; font-size: 13px;
}
.hint { font-size: 12px; color: var(--color-text-secondary); }
.gap { color: #e65100; }
</style>
