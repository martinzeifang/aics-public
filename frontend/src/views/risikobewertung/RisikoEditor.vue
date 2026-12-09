<template>
  <div class="modal-overlay" @mousedown.self="onCancel">
    <div class="modal-content">
      <div class="modal-header">
        <h3>{{ risiko?.id ? `Risiko #${risiko.nr || ''} bearbeiten` : $t('risikobewertung.risikoEditor.neuesRisiko') }}</h3>
        <button class="btn-close" @click="onCancel">✕</button>
      </div>

      <div class="modal-body">
        <div class="form-row">
          <label>{{ $t('risikobewertung.risikoEditor.risikoName') }}</label>
          <input v-model="form.risk_name" :placeholder="$t('risikobewertung.risikoEditor.zBUnbefugterZugriffAufAdminKonten')" />
        </div>

        <div class="form-row">
          <label>{{ $t('common.description') }}</label>
          <textarea v-model="form.beschreibung" rows="3"
                    :placeholder="$t('risikobewertung.risikoEditor.welcheBedrohungWelcherAssetWelcherMo')"></textarea>
        </div>

        <div class="form-row" v-if="!fixedFramework">
          <label>{{ $t('common.framework') }}</label>
          <select v-model="form.framework" @change="onFrameworkChanged">
            <option v-for="fw in store.frameworks" :key="fw.id" :value="fw.id">
              {{ fw.label }}
            </option>
          </select>
          <small v-if="frameworkInfo" class="hint-text">
            <details>
              <summary>{{ $t('risikobewertung.risikoEditor.frameworkDetails') }}</summary>
              <pre>{{ frameworkInfo.description }}</pre>
            </details>
          </small>
        </div>

        <!-- Dynamische Framework-Felder, gruppiert -->
        <fieldset v-for="(fields, gruppe) in groupedFields" :key="String(gruppe)" class="framework-fields">
          <legend>{{ gruppe || $t('risikobewertung.risikoEditor.bewertung') }}</legend>
          <div v-for="f in fields" :key="f.key" class="form-row">
            <label>{{ f.label }}</label>
            <select v-if="f.typ === 'combo' || f.typ === 'select'" v-model="form.felder[f.key]" @change="recalc">
              <option value="">{{ $t('risikobewertung.risikoEditor.bitteWahlen') }}</option>
              <option v-for="opt in (f.optionen || [])" :key="opt" :value="opt">{{ opt }}</option>
            </select>
            <input v-else-if="f.typ === 'number'" v-model.number="form.felder[f.key]" type="number" @input="recalc" />
            <input v-else v-model="form.felder[f.key]" @input="recalc" />
          </div>
        </fieldset>

        <!-- Live-Score-Anzeige -->
        <div v-if="liveScore" class="score-preview" :style="{ borderLeftColor: liveScore.farbe }">
          <div class="score-row">
            <span class="score-label">{{ $t('risikobewertung.risikoEditor.risikowert') }}</span>
            <span class="score-value">{{ liveScore.risikowert ?? '—' }}</span>
          </div>
          <div class="score-row">
            <span class="score-label">{{ $t('risikobewertung.risikoEditor.risikoLevel') }}</span>
            <span class="score-badge" :style="{ background: liveScore.farbe, color: 'white' }">
              {{ liveScore.risiko_label }}
            </span>
          </div>
          <details v-if="liveScore.detail_text">
            <summary>{{ $t('risikobewertung.risikoEditor.berechnungsDetails') }}</summary>
            <pre>{{ liveScore.detail_text }}</pre>
          </details>
        </div>

        <div class="form-row">
          <label>{{ $t('risikobewertung.risikoEditor.bemerkungenBewertungsText') }}</label>
          <textarea v-model="form.bewertung_text" rows="10" class="bewertung-textarea"
                    :placeholder="$t('risikobewertung.risikoEditor.notizenZurBewertungKontextQuellenIss')"></textarea>
          <!-- #1765: Herkunfts-/Prüfhinweis am Bewertungs-Text, nicht im Dokument. -->
          <KiHerkunftBadge
            v-if="risiko?.id && projektName"
            modul="risikobewertung"
            :projekt="projektName"
            art="risk"
            :objekt-id="risiko.id"
          />
        </div>

        <!-- Resolved-Status (nur beim Bearbeiten) — kompakt -->
        <div v-if="risiko?.id" class="resolved-row">
          <label class="resolved-toggle">
            <input type="checkbox" v-model="form.is_resolved" />
            <span>{{ $t('risikobewertung.risikoEditor.risikoGelost') }}</span>
          </label>
          <input v-if="form.is_resolved"
                 v-model="form.resolved_reason"
                 class="resolved-reason"
                 :placeholder="$t('risikobewertung.risikoEditor.begrundungWieMitigiert')" />
        </div>

        <!-- #1674: Formale Risikobehandlung inkl. CRA-konformer Akzeptanz -->
        <fieldset v-if="risiko?.id" class="akz-section">
          <legend>{{ $t('risikobewertung.risikoEditor.risikobehandlungCRANachweis') }}</legend>
          <div class="akz-row">
            <label class="akz-field akz-behandlung">{{ $t('risikobewertung.risikoEditor.behandlung') }}
              <select v-model="akzForm.behandlung">
                <option value="offen">{{ $t('cra.pflichtDokuPanel.offen') }}</option>
                <option value="reduziert">{{ $t('risikobewertung.risikoEditor.reduziertBehoben') }}</option>
                <option value="akzeptiert">{{ $t('risikobewertung.risikoEditor.akzeptiertRestrisiko') }}</option>
                <option value="vermieden">vermieden</option>
                <option value="uebertragen">{{ $t('risikobewertung.risikoEditor.ubertragen') }}</option>
              </select>
            </label>
            <span v-if="risiko.behandlung === 'akzeptiert'" class="akz-badge"
                  :title="risiko.akzeptanz_grund">✓ akzeptiert ({{ risiko.akzeptanz_kategorie }})</span>
          </div>
          <div v-if="akzForm.behandlung === 'akzeptiert'" class="akz-grid">
            <label class="akz-field akz-span">{{ $t('risikobewertung.risikoEditor.begrundungskategorie') }}
              <select v-model="akzForm.kategorie">
                <option value="nicht_anwendbar">{{ $t('risikobewertung.risikoEditor.nichtAnwendbarRisikobasiert') }}</option>
                <option value="restrisiko">{{ $t('risikobewertung.risikoEditor.restrisikoNachMassnahmen') }}</option>
                <option value="kompensierend">{{ $t('risikobewertung.risikoEditor.kompensierendeMassnahme') }}</option>
              </select>
            </label>
            <label class="akz-field akz-span">{{ $t('common.begruendung') }}
              <textarea v-model="akzForm.grund" rows="2" :placeholder="$t('risikobewertung.risikoEditor.warumIstDasRestrisikoVertretbar')"></textarea>
            </label>
            <label class="akz-field">{{ $t('risikobewertung.risikoEditor.akzeptiertVon') }}
              <input v-model="akzForm.von" placeholder="Rolle/Person" />
            </label>
            <label class="akz-field">{{ $t('common.rechtsgrundlage') }}
              <input v-model="akzForm.rechtsgrundlage" :placeholder="$t('risikobewertung.risikoEditor.zBCRAAnnexI')" />
            </label>
          </div>
          <div class="akz-actions">
            <button class="btn-secondary" :disabled="akzBusy || (akzForm.behandlung === 'akzeptiert' && !akzForm.grund.trim())"
                    @click="onBehandlung">{{ akzBusy ? '⏳ …' : $t('risikobewertung.risikoEditor.behandlungSpeichern') }}</button>
          </div>
        </fieldset>

        <!-- #1848: der geteilte KI-Baustein. Er bringt zwei Dinge mit, die hier
             fehlten: die Markierung „⚠️ Neubewertung erforderlich" (sie stand
             in `bewertung_text`, wurde aber nirgends angezeigt) und das
             Hinweis-Feld mit den gespeicherten Projekt-Hinweisen am
             Prompt-Modal (#1835).

             „Neubewertung mit Issue-Feedback" bleibt bewusst modul-eigen und
             steht im Slot: Dieses Modul hat dafür einen eigenen, reicheren Weg
             (`…/re-assessment/stream`, dazu Risikoveränderung, Begründung,
             Empfehlungen, CRA-Bezug und einen Copy/Paste-Zweig). Der
             gemeinsame Weg würde `use_issue_feedback` an `ollama/stream`
             schicken — und **dieser Endpunkt liest das Feld nicht**. Der Knopf
             hätte gestartet, sauber durchgelaufen und das Feedback
             weggelassen. Nur der **Name** kommt aus dem Katalog. -->
        <KiBewertungsBlock
          v-if="risiko?.id"
          :adapter="kiAdapter"
          :projekt-name="projektName"
          :objekt="risiko"
          :objekt-id="risiko.id"
          :objekt-titel="`${risiko.nr ? `#${risiko.nr} ` : ''}${risiko.risk_name || ''}`"
          :issues="linkedIssues"
          :freitext="form.bewertung_text"
          :mit-herkunft-badge="false"
          @gespeichert="onKiErgebnis"
          @fehler="(m: string) => (error = m)"
        >
          <template #knoepfe>
            <button class="btn-secondary" type="button" :disabled="!!busy"
                    :title="OBJEKT_AKTIONEN.kiNeubewertung.titel"
                    @click="onShowReAssessment">
              {{ OBJEKT_AKTIONEN.kiNeubewertung.text }}
            </button>
          </template>
        </KiBewertungsBlock>

        <!-- #1847: der geteilte Issue-Baustein (vorher #1685 als Eigenbau).
             Neu dabei: „Issue anlegen" (das ging hier gar nicht — nur
             Verknüpfen per URL), „Status abgleichen" (fehlte ebenfalls) und
             `safeUrl` an den Links, das hier als einziger der fünf Masken
             fehlte. -->
        <IssueVerknuepfung
          v-if="risiko?.id"
          ref="issueBlock"
          api-base="/risikobewertung"
          :projekt-name="projektName"
          objekt-pfad="risiken"
          :objekt-id="risiko.id"
          :objekt-titel="risiko.nr ? `#${risiko.nr}` : String(risiko.id)"
          text-ziel="die Bewertung"
          @geaendert="onIssueAenderung"
          @uebernommen="onIssueUebernahme"
        />

        <!-- #1564: Herkunft — Anforderungen/Controls aus CRA, NIS2, DSGVO, AI Act -->
        <fieldset v-if="risiko?.id && reqLinks.length" class="cra-map-section">
          <legend>{{ $t('risikobewertung.risikoEditor.ausgewiesenFurAnforderungenControls') }}</legend>
          <p class="cra-map-hint">
            {{ $t('risikobewertung.risikoEditor.diesesRisikoWurdeAnFolgendenStellenF') }}
          </p>
          <ul class="req-link-list">
            <li v-for="l in reqLinks" :key="`${l.modul}-${l.object_kind}-${l.object_id}`">
              <span class="req-link-mod">{{ l.modul_label }}</span>
              {{ kindLabel(l.object_kind) }} <strong>{{ l.object_id }}</strong>
              <span class="req-link-proj">{{ $t('risikobewertung.risikoEditor.projektV0', { v0: l.projekt }) }}</span>
            </li>
          </ul>
        </fieldset>

        <!-- #17 Stufe 2: CRA-Anforderungen verknüpfen (nur wenn Projekt mit CRA verknüpft) -->
        <fieldset v-if="risiko?.id && linkedCraProjekt" class="cra-map-section">
          <legend>{{ $t('risikobewertung.risikoEditor.cRAAnforderungenNachweis') }}</legend>
          <p class="cra-map-hint">
            {{ $t('risikobewertung.risikoEditor.verknupfeDiesesRisikoMitDenCRAAnford') }}
            <strong>{{ linkedCraProjekt }}</strong>{{ $t('risikobewertung.risikoEditor.aufDieEsEinzahltDieZuordnungIst') }} <em>{{ $t('risikobewertung.risikoEditor.reinInformativ') }}</em> {{ $t('risikobewertung.risikoEditor.abdeckungsNachweisAI1UndBlendetKeine') }}
          </p>
          <div v-if="craReqLoading" class="cra-map-loading">{{ $t('risikobewertung.risikoEditor.ladeAnforderungen') }}</div>
          <div v-else-if="craRequirements.length === 0" class="cra-map-hint">
            {{ $t('risikobewertung.risikoEditor.keineCRAAnforderungenGefunden') }}
          </div>
          <div v-else class="cra-req-list">
            <label v-for="r in craRequirements" :key="r.id" class="cra-req-item">
              <input type="checkbox" :value="r.id" v-model="selectedCraReqs" />
              <span class="cra-req-id">{{ r.id }}</span>
              <span class="cra-req-title">{{ r.titel || r.title }}</span>
            </label>
          </div>
          <div class="cra-map-foot">
            <button class="btn-secondary" @click="saveCraMapping"
                    :disabled="craMapSaving || craReqLoading">
              {{ craMapSaving ? $t('risikobewertung.risikoEditor.speichert') : $t('risikobewertung.risikoEditor.zuordnungSpeichern') }}
            </button>
            <span v-if="craMapMsg" :class="['cra-map-msg', craMapMsgKind]">{{ craMapMsg }}</span>
          </div>
        </fieldset>

        <FehlerHinweis :text="error" @close="error = ''" />
      </div>

      <div class="modal-footer">
        <button v-if="risiko?.id" class="btn-danger-outline" @click="onDelete">{{ $t('common.delete') }}</button>
        <span class="spacer"></span>
        <button class="btn-secondary" @click="onCancel">{{ $t('common.cancel') }}</button>
        <button class="btn-primary" @click="onSave" :disabled="saving">
          {{ saving ? $t('risikobewertung.risikoEditor.speichert') : $t('risikobewertung.risikoEditor.speichern') }}
        </button>
      </div>
    </div>

    <!-- Das Prompt-Modal und das Issue-Import-Modal stecken seit #1847/#1848
         in den geteilten Bausteinen oben.

         Dabei entfällt eine Fähigkeit bewusst: das „📡 Auto-Holen" eines
         Issue-Inhalts über eine **eingetippte** URL. Der gemeinsame Baustein
         lädt stattdessen aus den **verknüpften** Issues — Verknüpfen ist jetzt
         ein Klick im selben Abschnitt, und die Verknüpfung bleibt erhalten,
         statt einen Text einmalig zu holen. Für die Neubewertung unten gibt es
         das Auto-Holen weiter, dort ist die URL der Gegenstand der Handlung.
    -->

    <!-- Re-Assessment-Modal -->
    <div v-if="reAssessmentModal.open" class="modal-overlay nested" @mousedown.self="reAssessmentModal.open = false">
      <div class="modal-content prompt-modal" style="width: min(820px, 96vw)">
        <div class="modal-header">
          <h3>{{ OBJEKT_AKTIONEN.kiNeubewertung.text }}</h3>
          <button class="btn-close" @click="reAssessmentModal.open = false">✕</button>
        </div>
        <div class="modal-body">
          <!-- Schritt 1: Modus wählen -->
          <div v-if="reAssessmentModal.step === 'mode'">
            <p class="hint">{{ $t('risikobewertung.risikoEditor.wieSollDieNeubewertungErfolgen') }}</p>
            <div class="re-mode-cards">
              <button class="re-mode-card" @click="reAssessmentModal.step = 'context-local'">
                <div class="re-mode-icon">⚡</div>
                <div class="re-mode-title">{{ $t('risikobewertung.risikoEditor.automatischKIAPI') }}</div>
                <div class="re-mode-desc">
                  {{ $t('risikobewertung.risikoEditor.direkterAufrufAnOllamaCloudProviderB') }}
                </div>
              </button>
              <button class="re-mode-card" @click="reAssessmentModal.step = 'context-prompt'">
                <div class="re-mode-icon">📝</div>
                <div class="re-mode-title">{{ $t('risikobewertung.risikoEditor.manuellPromptJSON') }}</div>
                <div class="re-mode-desc">
                  {{ $t('risikobewertung.risikoEditor.promptGenerierenInChatGPTClaudeEinfu') }}
                </div>
              </button>
            </div>
          </div>

          <!-- Schritt 2: Issue-Kontext -->
          <div v-else>
            <p class="hint">
              <strong>{{ reAssessmentModal.step === 'context-local' ? $t('risikobewertung.risikoEditor.automatisch') : $t('risikobewertung.risikoEditor.manuell') }}</strong> {{ $t('risikobewertung.risikoEditor.issueBodyAuditFeedbackUntenEinfugen') }}
              <a href="#" @click.prevent="reAssessmentModal.step = 'mode'">{{ $t('risikobewertung.risikoEditor.modusAndern') }}</a>
            </p>
            <div class="issue-url-row">
              <input v-model="reAssessmentModal.url"
                     :placeholder="$t('risikobewertung.risikoEditor.optionalIssueURLFurAutoFetchHttpsGit')"
                     class="issue-url-input" />
              <button class="btn-secondary" @click="onReAssessmentFetchUrl"
                      :disabled="!reAssessmentModal.url || reAssessmentModal.fetching">
                {{ reAssessmentModal.fetching ? $t('risikobewertung.risikoEditor.lade') : $t('risikobewertung.risikoEditor.autoHolen') }}
              </button>
            </div>
            <textarea v-model="reAssessmentModal.context" rows="8"
                      :placeholder="$t('risikobewertung.risikoEditor.issueBodyNeueFindingsAuditFeedback')"></textarea>

            <div v-if="reAssessmentModal.prompt" class="re-prompt">
              <!-- #1068: KI-Antwort einfügen + übernehmen; seit #1867 über den
                   geteilten Baustein, also mit Kopier- und Einfüge-Knopf. -->
              <PromptAustausch v-model="reAssessmentModal.response"
                               :prompt="reAssessmentModal.prompt"
                               prompt-titel="Re-Assessment-Prompt" :prompt-zeilen="8"
                               :antwort-titel="$t('geteilt.promptAustausch.kIAntwortEinfugen')" :antwort-zeilen="6"
                               :nummeriert="false"
                               platzhalter='JSON-Antwort der KI hier einfügen, z.B. {"felder": {…}, "bewertung": "…"}' />
            </div>

            <!-- #1421: Auto-Neubewertung — geteiltes Live-Fenster + Ergebnis-Zusammenfassung -->
            <div v-if="reAssessmentModal.running" style="margin-top: 12px;">
              <!-- #1836/E2: Der Schwesterknopf („Automatische Bewertung") lässt
                   die Übermittlung bestätigen, dieser Weg nicht — dieselbe
                   Handlung, zwei Maßstäbe. Jetzt beide gleich. -->
              <!-- #1834/#1836/E6: eigene Hinweise auch für die Neubewertung. -->
              <PromptZusatzFeld v-model="reAssessZusatz" modul="risikobewertung"
                                :projekt="projektName" bereich="bewertung" />
              <KiStreamView :url="reAssessStreamUrl"
                            :body="{ issue_context: reAssessmentModal.context, prompt_zusatz: reAssessZusatz }"
                            :confirm-egress="true" egress-modul="risikobewertung"
                            egress-context="risikobewertung.neubewertung"
                            :pipeline="true" @done="onReAssessDone" @error="onReAssessError">
                <template #result="{ payload }">
                  <div class="auto-result-score">
                    <span class="ars-label">{{ $t('common.risiko') }}</span>
                    <span class="ars-value">{{ payload.risiko_label || '—' }}<span class="ars-max"> ({{ payload.risikowert ?? '–' }})</span></span>
                  </div>
                  <div v-if="payload.risiko_veraenderung" class="auto-result-block">
                    <h4>{{ $t('risikobewertung.risikoEditor.risikoVeranderung') }}</h4>
                    <p class="auto-result-text">{{ reAssessChangeLabel(payload.risiko_veraenderung) }}<span v-if="payload.begruendung_veraenderung"> — {{ payload.begruendung_veraenderung }}</span></p>
                  </div>
                  <!-- „als gelöst" ist IMMER möglich — der Mensch entscheidet
                       (#1526/#1773). Schlägt die KI es vor, wird es grün
                       hervorgehoben; sonst bleibt der Knopf trotzdem da. -->
                  <div class="auto-result-block loesung-vorschlag" :class="{ 'kein-vorschlag': !payload.loesung_vorschlag }">
                    <h4 v-if="payload.loesung_vorschlag">🤖 {{ $t('risikobewertung.risikoEditor.kiVorschlagGeloest') }}</h4>
                    <p class="auto-result-text">
                      <template v-if="payload.loesung_vorschlag">{{ $t('risikobewertung.risikoEditor.kiSchlaegtGeloestVor') }}<span v-if="payload.loesung_begruendung"> — {{ payload.loesung_begruendung }}</span></template>
                      <template v-else>{{ $t('risikobewertung.risikoEditor.risikoAlsGeloestMarkieren') }}</template>
                    </p>
                    <button v-if="!loesungBestaetigt" class="btn-primary" :disabled="loesungBusy"
                            @click="bestaetigeLoesungVorschlag(payload.loesung_begruendung)">
                      {{ loesungBusy ? $t('common.lade') : $t('risikobewertung.risikoEditor.alsGeloestBestaetigen') }}
                    </button>
                    <p v-else class="hint ok">✓ {{ $t('risikobewertung.risikoEditor.alsGeloestBestaetigt') }}</p>
                  </div>
                  <div v-if="payload.bewertung_text" class="auto-result-block">
                    <h4>{{ $t('risikobewertung.risikoEditor.begrundungDerKI') }}</h4>
                    <p class="auto-result-text">{{ payload.bewertung_text }}</p>
                  </div>
                  <div v-if="payload.empfehlungen && payload.empfehlungen.length" class="auto-result-block">
                    <h4>{{ $t('common.empfohleneMassnahmen') }}</h4>
                    <ul class="auto-result-list">
                      <li v-for="(e, i) in payload.empfehlungen" :key="i">{{ e }}</li>
                    </ul>
                  </div>
                  <div v-if="payload.cra_referenz" class="auto-result-block">
                    <h4>{{ $t('risikobewertung.risikoEditor.normbezug') }}</h4>
                    <p class="auto-result-text">{{ payload.cra_referenz }}</p>
                  </div>
                  <p class="llm-disclaimer">{{ $t('risikobewertung.risikoEditor.kIGeneriert') }}<span v-if="payload.provider"> ({{ payload.provider === 'cloud' ? $t('risikobewertung.risikoEditor.cloud') : $t('risikobewertung.risikoEditor.lokal') }})</span> {{ $t('risikobewertung.risikoEditor.fachlichZuPrufenDieNeubewertungWurde') }}</p>
                </template>
              </KiStreamView>
            </div>
            <FehlerHinweis :text="reAssessmentModal.error"
                           @close="reAssessmentModal.error = ''" />
          </div>
        </div>
        <div class="modal-footer">
          <button class="btn-secondary" @click="reAssessmentModal.open = false">{{ $t('common.close') }}</button>

          <template v-if="reAssessmentModal.step === 'context-local'">
            <button v-if="!reAssessmentModal.running" class="btn-primary" @click="onRunReAssessmentLocal"
                    :disabled="!reAssessmentModal.context">
              {{ $t('risikobewertung.risikoEditor.neubewertungStarten') }}
            </button>
            <button v-else-if="reAssessmentModal.done" class="btn-primary" @click="reAssessmentModal.open = false">
              {{ $t('risikobewertung.risikoEditor.verstandenUbernehmen') }}
            </button>
            <span v-else class="muted">{{ $t('risikobewertung.risikoEditor.lauft') }}</span>
          </template>
          <template v-else-if="reAssessmentModal.step === 'context-prompt'">
            <button v-if="!reAssessmentModal.prompt" class="btn-primary" @click="onGenerateReAssessment"
                    :disabled="!reAssessmentModal.context || busy === 're-assessment'">
              {{ busy === 're-assessment' ? $t('risikobewertung.risikoEditor.ladt') : $t('risikobewertung.risikoEditor.promptGenerieren') }}
            </button>
            <button v-if="reAssessmentModal.prompt" class="btn-secondary" @click="copyReAssessment">
              {{ $t('common.kopieren') }}
            </button>
            <button v-if="reAssessmentModal.prompt" class="btn-primary" @click="onApplyReAssessment"
                    :disabled="!reAssessmentModal.response || busy === 're-assessment'">
              {{ busy === 're-assessment' ? $t('risikobewertung.risikoEditor.ubernehme') : $t('risikobewertung.risikoEditor.antwortUbernehmen') }}
            </button>
          </template>
        </div>
      </div>
    </div>

  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted } from 'vue'
import PromptAustausch from '../../components/shared/PromptAustausch.vue'
import { kopiere } from '../../utils/zwischenablage'
import PromptZusatzFeld from '../../components/shared/PromptZusatzFeld.vue'
import { useRisikobewertungStore, type Risiko, type FrameworkField } from '../../stores/risikobewertung'
import KiStreamView from '../../components/shared/KiStreamView.vue'
import KiHerkunftBadge from '../../components/shared/KiHerkunftBadge.vue'
import { useKiHerkunftStore } from '../../stores/kiHerkunft'
import FehlerHinweis from '../../components/shared/FehlerHinweis.vue'
// #1847/#1848: KI-Bewertung und Issue-Verknüpfung aus den geteilten Bausteinen.
import IssueVerknuepfung from '../../components/shared/IssueVerknuepfung.vue'
import KiBewertungsBlock from '../../components/shared/KiBewertungsBlock.vue'
import { risikoKiAdapter } from '../../utils/kiBewertung'
import { OBJEKT_AKTIONEN } from '../../utils/aktionen'
import { t } from '../../i18n'

const props = defineProps<{
  risiko: Risiko | null
  projektName: string
  defaultFramework?: string
  /** Wenn true, kann Framework nicht geändert werden (kommt aus Projekt). */
  fixedFramework?: boolean
}>()

const emit = defineEmits<{
  saved: [risiko: Risiko]
  // Wie 'saved', aber der Eltern-View aktualisiert nur die Liste und SCHLIESST
  // den Editor NICHT — damit nach einer Neubewertung das Ergebnis samt
  // „als gelöst"-Block sichtbar bleibt (sonst schließt sich das Fenster sofort).
  aktualisiert: [risiko: Risiko]
  deleted: [riskId: number]
  cancel: []
}>()

const store = useRisikobewertungStore()

// #1765: Nach einer KI-Bewertung die Herkunfts-Karte nachziehen — sonst
// erschiene der Hinweis „KI-Entwurf, ungeprüft" erst nach einem Neuladen.
const kiHerkunft = useKiHerkunftStore()
const kiHerkunftNachziehen = () => {
  kiHerkunft.reload('risikobewertung', props.projektName, 'risk')
}
const error = ref('')
const saving = ref(false)
const liveScore = ref<any | null>(null)

const form = ref<any>({
  risk_name: '',
  beschreibung: '',
  framework: props.defaultFramework || t('common.sTRIDE'),
  felder: {},
  bewertung_text: '',
  is_resolved: false,
  resolved_reason: '',
})

const frameworkInfo = computed(() =>
  store.frameworks.find(f => f.id === form.value.framework) || null
)

const currentFields = computed<FrameworkField[]>(() =>
  store.frameworkFields[form.value.framework] || []
)

const groupedFields = computed(() => {
  const groups: Record<string, FrameworkField[]> = {}
  for (const f of currentFields.value) {
    const g = f.gruppe || t('common.bewertung')
    if (!groups[g]) groups[g] = []
    groups[g].push(f)
  }
  return groups
})

watch(() => props.risiko, (r) => {
  if (r) {
    form.value = {
      risk_name: r.risk_name || r.name || '',
      beschreibung: r.beschreibung || '',
      framework: r.framework || props.defaultFramework || t('common.sTRIDE'),
      felder: { ...(r.felder || {}) },
      bewertung_text: r.bewertung_text || '',
      is_resolved: !!r.is_resolved,
      resolved_reason: r.resolved_reason || '',
    }
    error.value = ''
    if (form.value.framework) {
      store.fetchFrameworkFields(form.value.framework).then(() => recalc())
    }
  } else {
    form.value = {
      risk_name: '',
      beschreibung: '',
      framework: props.defaultFramework || t('common.sTRIDE'),
      felder: {},
      bewertung_text: '',
      is_resolved: false,
      resolved_reason: '',
    }
    if (form.value.framework) {
      store.fetchFrameworkFields(form.value.framework)
    }
  }
}, { immediate: true })

const onFrameworkChanged = async () => {
  await store.fetchFrameworkFields(form.value.framework)
  // Felder zurücksetzen, weil Framework gewechselt
  form.value.felder = {}
  liveScore.value = null
}

let recalcTimer: number | undefined
const recalc = () => {
  if (recalcTimer) window.clearTimeout(recalcTimer)
  recalcTimer = window.setTimeout(async () => {
    if (!form.value.framework) return
    const result = await store.calculateScore(form.value.framework, form.value.felder)
    if (result) liveScore.value = result
  }, 200)
}

const onSave = async () => {
  error.value = ''
  if (!form.value.risk_name?.trim()) {
    error.value = t('risikobewertung.risikoEditor.risikoNameIstPflicht')
    return
  }
  saving.value = true

  let result: Risiko | null = null
  if (props.risiko?.id) {
    result = await store.updateRisiko(props.projektName, props.risiko.id, form.value)
    // Resolve-Status separat aktualisieren wenn nötig
    if (result && (form.value.is_resolved !== !!props.risiko.is_resolved)) {
      await store.resolveRisiko(props.projektName, props.risiko.id, form.value.is_resolved, form.value.resolved_reason)
    }
  } else {
    result = await store.createRisiko(props.projektName, form.value)
  }
  saving.value = false

  if (result) {
    emit('saved', result)
  } else {
    error.value = store.error || t('risikobewertung.risikoEditor.fehlerBeimSpeichern')
  }
}

const onDelete = async () => {
  if (!props.risiko?.id) return
  if (!confirm(`Risiko "${form.value.risk_name}" wirklich löschen?`)) return
  const ok = await store.deleteRisiko(props.risiko.id, props.projektName)
  if (ok) emit('deleted', props.risiko.id)
}

const onCancel = () => emit('cancel')

// #1674: formale Risikobehandlung / Akzeptanz
const akzBusy = ref(false)
const akzForm = ref({
  behandlung: (props.risiko as any)?.behandlung || 'offen',
  kategorie: (props.risiko as any)?.akzeptanz_kategorie || 'restrisiko',
  grund: (props.risiko as any)?.akzeptanz_grund || '',
  von: (props.risiko as any)?.akzeptanz_von || '',
  rechtsgrundlage: (props.risiko as any)?.rechtsgrundlage || '',
})
const onBehandlung = async () => {
  if (!props.risiko?.id) return
  akzBusy.value = true
  const ok = await store.setBehandlung(props.projektName, props.risiko.id, { ...akzForm.value })
  akzBusy.value = false
  if (ok) emit('saved', props.risiko)
}

// ---- LLM-Aktionen ----
const busy = ref<'' | 'prompt' | 'json' | 'ollama' | 'issue' | 're-assessment'>('')

// #1848: Wertetyp, Endpunkte und Einstiege des geteilten KI-Bausteins.
// `neubewertung` ist im Adapter **aus** — dieses Modul hat dafür einen eigenen,
// reicheren Weg (siehe den Slot-Knopf im Template).
const kiAdapter = computed(() => risikoKiAdapter(props.projektName))

// #1847: Die verknüpften Issues hält der geteilte Baustein. Die Liste wird hier
// nur **gelesen** — für die Transparenz der Neubewertung (#1527) und für die
// Vorbelegung der Issue-URL.
const issueBlock = ref<InstanceType<typeof IssueVerknuepfung> | null>(null)
const linkedIssues = computed<any[]>(() => issueBlock.value?.issues || [])
const reAssessmentModal = ref({
  open: false,
  step: 'mode' as 'mode' | 'context-local' | 'context-prompt',
  context: '',
  prompt: '',
  response: '',  // #1068: KI-Antwort zum manuellen Re-Assessment-Prompt
  url: '',
  fetching: false,
  streamingStatus: '',
  chunks: '',
  bytes: 0,
  error: '',
  done: false,
  running: false,  // #1421 — Auto-Neubewertung läuft (KiStreamView aktiv)
})

// #1421 — Re-Assessment-Auto-Modus nutzt dieselbe geteilte KiStreamView wie die
// normale Auto-Bewertung (Live-Fenster + Ergebnis-Zusammenfassung, auch Cloud).
const reAssessZusatz = ref('')
const reAssessStreamUrl = computed(() =>
  `/api/risikobewertung/projekte/${encodeURIComponent(props.projektName)}/risiken/${props.risiko?.id ?? ''}/re-assessment/stream`)

// #1068: KI-Antwort des manuellen Re-Assessment-Prompts übernehmen (wie der normale Wizard).
const onApplyReAssessment = async () => {
  const raw = reAssessmentModal.value.response
  if (!props.risiko?.id || !props.projektName || !raw.trim()) return
  reAssessmentModal.value.error = ''
  busy.value = 're-assessment'
  const result = await store.parseRiskResponse(props.projektName, props.risiko.id, raw, true)
  busy.value = ''
  if (result) {
    if (result.felder) form.value.felder = result.felder
    if (result.bewertung_text) form.value.bewertung_text = result.bewertung_text
    liveScore.value = {
      risikowert: result.risikowert,
      risiko_label: result.risiko_label,
      detail_text: result.detail_text,
      farbe: SCORE_COLORS_MAP[result.risiko_label] || '#888',
    }
    reAssessmentModal.value.open = false
    emit('saved', { ...props.risiko, ...result } as any)
    kiHerkunftNachziehen()
  } else {
    reAssessmentModal.value.error = store.error || t('risikobewertung.risikoEditor.antwortKonnteNichtGeparsedWerden')
  }
}

const copyToClipboard = async (text: string) => {
  // #1867: Der leere `catch` ließ den Knopf stumm scheitern.
  error.value = await kopiere(text)
    ? ''
    : t('common.konnteNichtKopierenBitteImFe')
}

/**
 * Ergebnis eines KI-Laufs ins Formular und in den Live-Score übernehmen.
 *
 * Das Nachziehen ist hier **Pflicht und nicht Höflichkeit**: Die KI schreibt
 * Felder und Bewertungstext serverseitig. Ein Formular, das noch den alten
 * Stand zeigt, schreibt ihn beim nächsten „Speichern" zurück — die Bewertung
 * wäre still verloren (die Teil-Update-Falle aus #1805/#1771).
 */
const onKiErgebnis = (daten: any) => {
  if (!daten) return
  if (daten.felder) form.value.felder = daten.felder
  if (daten.bewertung_text) form.value.bewertung_text = daten.bewertung_text
  if (daten.risiko_label !== undefined || daten.risikowert !== undefined) {
    liveScore.value = {
      risikowert: daten.risikowert,
      risiko_label: daten.risiko_label,
      detail_text: daten.detail_text,
      farbe: SCORE_COLORS_MAP[daten.risiko_label] || '#888',
    }
  }
  if (props.risiko) emit('saved', { ...props.risiko, ...daten } as any)
  kiHerkunftNachziehen()
}

/**
 * Nach einer Änderung an den Verknüpfungen. Der Abgleich kann
 * „⚠️ Neubewertung erforderlich" in `bewertung_text` geschrieben haben
 * (#1850) — ohne Übernahme in das Formular stünde die Markierung in der
 * Datenbank und nicht auf dem Schirm, und das nächste Speichern löschte sie.
 */
const onIssueAenderung = (ergebnis: any) => {
  if (ergebnis?.bewertung_text) form.value.bewertung_text = ergebnis.bewertung_text
  if (props.risiko) emit('saved', { ...props.risiko, ...(ergebnis || {}) } as any)
}

const onIssueUebernahme = (ergebnis: any) => {
  if (ergebnis?.bewertung_text !== undefined) form.value.bewertung_text = ergebnis.bewertung_text
  if (props.risiko) emit('saved', { ...props.risiko, ...(ergebnis || {}) } as any)
}

const onShowReAssessment = async () => {
  reAssessmentModal.value = {
    open: true, step: 'mode',
    context: '', prompt: '', response: '', url: '', fetching: false,
    streamingStatus: '', chunks: '', bytes: 0, error: '', done: false, running: false,
  }
  // Verknüpfte Issue-URL vorbefüllen (für Auto-Holen-Button)
  if (props.risiko?.id && props.projektName) {
    try {
      const { default: api } = await import('../../api/client')
      const r = await api.get(
        `/risikobewertung/projekte/${encodeURIComponent(props.projektName)}/risiken/${props.risiko.id}/linked-issues`,
      )
      const first = (r.data?.items || [])[0]
      if (first?.url) reAssessmentModal.value.url = first.url
    } catch { /* still ist ok */ }
  }
}

const onReAssessmentFetchUrl = async () => {
  const url = reAssessmentModal.value.url.trim()
  if (!url) return
  reAssessmentModal.value.fetching = true
  reAssessmentModal.value.error = ''
  try {
    const { default: api } = await import('../../api/client')
    const r = await api.post('/risikobewertung/issue-content', { url })
    reAssessmentModal.value.context = r.data.combined || r.data.body || ''
  } catch (e: any) {
    reAssessmentModal.value.error = e?.response?.data?.error || t('risikobewertung.risikoEditor.issueKonnteNichtGeladenWerden')
  } finally {
    reAssessmentModal.value.fetching = false
  }
}

const onGenerateReAssessment = async () => {
  if (!props.risiko?.id || !props.projektName || !reAssessmentModal.value.context) return
  busy.value = 're-assessment'
  const prompt = await store.reAssessmentPrompt(props.projektName, props.risiko.id, reAssessmentModal.value.context)
  busy.value = ''
  if (prompt) {
    reAssessmentModal.value.prompt = prompt
  } else {
    error.value = store.error || t('risikobewertung.risikoEditor.reAssessmentPromptFehlgeschlagen')
  }
}

const onRunReAssessmentLocal = () => {
  if (!props.risiko?.id || !props.projektName || !reAssessmentModal.value.context) return
  reAssessmentModal.value.error = ''
  reAssessmentModal.value.done = false
  reAssessmentModal.value.running = true  // KiStreamView startet (autostart)
  busy.value = 're-assessment'
}

// #1421 — KiStreamView meldet das finale 'done': Ergebnis live anwenden + speichern.
// KI-Vorschlag „gelöst": Der Mensch bestätigt ihn (nie automatisch, #1526/#1773).
// Bestätigen = Behandlung „reduziert" setzen → der Server löst das Risiko auf
// (is_resolved). Die Regel liegt im Server, das Frontend baut sie nicht nach.
const loesungBusy = ref(false)
const loesungBestaetigt = ref(false)
const bestaetigeLoesungVorschlag = async (begruendung?: string) => {
  if (!props.risiko?.id) return
  loesungBusy.value = true
  const grund = String(begruendung || '').trim() || t('risikobewertung.risikoEditor.geloestPerKiVorschlag')
  const ok = await store.setBehandlung(props.projektName, props.risiko.id, { behandlung: 'reduziert', grund })
  loesungBusy.value = false
  if (ok) {
    loesungBestaetigt.value = true
    emit('saved', { ...props.risiko, is_resolved: true, behandlung: 'reduziert' } as any)
  }
}

const onReAssessDone = (d: any) => {
  reAssessmentModal.value.done = true
  busy.value = ''
  loesungBestaetigt.value = false
  if (d.felder) form.value.felder = d.felder
  if (d.bewertung_text) form.value.bewertung_text = d.bewertung_text
  liveScore.value = {
    risikowert: d.risikowert,
    risiko_label: d.risiko_label,
    detail_text: d.detail_text,
    farbe: SCORE_COLORS_MAP[d.risiko_label] || '#888',
  }
  // NICHT 'saved' (das schließt den Editor über onRisikoSaved) — sonst
  // verschwindet das Neubewertungs-Ergebnis mit dem „als gelöst"-Block, bevor
  // der Mensch es sieht. 'aktualisiert' hält das Fenster offen, frischt nur die
  // Liste. Der Editor bleibt offen, bis gelöst bestätigt oder manuell geschlossen.
  emit('aktualisiert', { ...props.risiko, ...d } as any)
  kiHerkunftNachziehen()
}

const onReAssessError = (m: string) => {
  reAssessmentModal.value.done = true
  reAssessmentModal.value.running = false
  reAssessmentModal.value.error = m
  busy.value = ''
}

const reAssessChangeLabel = (v: string): string => ({
  reduziert: t('risikobewertung.risikoEditor.risikoReduziert'),
  unveraendert: t('risikobewertung.risikoEditor.unverandert'),
  erhoeht: t('risikobewertung.risikoEditor.risikoErhoht'),
}[v] || v)

const copyReAssessment = () => copyToClipboard(reAssessmentModal.value.prompt)

const SCORE_COLORS_MAP: Record<string, string> = {
  'Kritisch': '#c62828',
  'Hoch': '#e65100',
  'Mittel': '#f57f17',
  'Niedrig': '#558b2f',
  'Sehr niedrig': '#2e7d32',
  'Akzeptabel': '#2e7d32',
  'Existenzbedrohend': '#b71c1c',
}

// ---- #17 Stufe 2: CRA-Anforderungs-Mapping ----
const linkedCraProjekt = computed<string | null>(
  () => store.selectedProjektObj?.linked_cra_projekt || null,
)
const craRequirements = ref<Array<{ id: string; titel?: string; title?: string }>>([])
const selectedCraReqs = ref<string[]>([])
const craReqLoading = ref(false)
const craMapSaving = ref(false)
const craMapMsg = ref('')
const craMapMsgKind = ref<'ok' | 'err'>('ok')

async function loadCraMapping() {
  craRequirements.value = []
  selectedCraReqs.value = []
  craMapMsg.value = ''
  if (!props.risiko?.id || !linkedCraProjekt.value) return
  craReqLoading.value = true
  try {
    const { default: api } = await import('../../api/client')
    const [reqs, mapping] = await Promise.all([
      api.get(`/cra/projekte/${encodeURIComponent(linkedCraProjekt.value)}/anforderungen`),
      api.get(`/risikobewertung/projekte/${encodeURIComponent(props.projektName)}/risiken/${props.risiko.id}/cra-requirements`),
    ])
    craRequirements.value = Array.isArray(reqs.data) ? reqs.data : []
    selectedCraReqs.value = mapping.data?.anforderungen || []
  } catch {
    craRequirements.value = []
  } finally {
    craReqLoading.value = false
  }
}

async function saveCraMapping() {
  if (!props.risiko?.id) return
  craMapSaving.value = true
  craMapMsg.value = ''
  try {
    const { default: api } = await import('../../api/client')
    await api.post(
      `/risikobewertung/projekte/${encodeURIComponent(props.projektName)}/risiken/${props.risiko.id}/cra-requirements`,
      { anforderungen: selectedCraReqs.value },
    )
    craMapMsg.value = 'Zuordnung gespeichert.'
    craMapMsgKind.value = 'ok'
  } catch (e: any) {
    craMapMsg.value = e?.response?.data?.error || t('common.speichernFehlgeschlagen')
    craMapMsgKind.value = 'err'
  } finally {
    craMapSaving.value = false
  }
}

watch(() => props.risiko?.id, loadCraMapping)

// #1564: Herkunft des Risikos über alle Module
const reqLinks = ref<Array<{ modul: string; modul_label: string; object_kind: string; object_id: string; projekt: string }>>([])
const kindLabel = (k: string) => ({ requirement: t('common.anforderung'), owasp: t('risikobewertung.risikoEditor.oWASPControl'), owasp_llm: t('risikobewertung.risikoEditor.oWASPLLM') } as Record<string, string>)[k] || k
async function loadReqLinks() {
  reqLinks.value = []
  if (!props.risiko?.id) return
  try {
    const { default: api } = await import('../../api/client')
    const r = await api.get(`/risikobewertung/projekte/${encodeURIComponent(props.projektName)}/risiken/${props.risiko.id}/req-links`)
    reqLinks.value = r.data?.items || []
  } catch { /* optional */ }
}
watch(() => props.risiko?.id, loadReqLinks, { immediate: true })

// #1685: bestehende Issues an das Risiko verknüpfen (mehrere möglich)

onMounted(async () => {
  await store.fetchFrameworks()
  if (form.value.framework) {
    await store.fetchFrameworkFields(form.value.framework)
    if (props.risiko?.id) recalc()
  }
  await loadCraMapping()
  // Den aktiven KI-Provider holt seit #1848 der geteilte KI-Baustein selbst —
  // er zeigt die Daten-Vorschau und braucht ihn für den Egress-Hinweis.
})
</script>

<style scoped>

.loesung-vorschlag { border: 1px solid #bfe3c6; background: #f3fbf5; border-radius: 6px; padding: 8px 10px; margin-top: 8px; }
.loesung-vorschlag.kein-vorschlag { border-color: #cdd7e0; background: #f6f8fa; }
.loesung-vorschlag h4 { color: #1d7a37; margin: 0 0 4px; }
.hint.ok { color: #1d7a37; font-weight: 600; }
.issue-url-input:focus {
  border-color: var(--primary, #1565c0);
  outline: none;
  box-shadow: 0 0 0 3px rgba(21,101,192,0.12);
}

.ollama-modal { width: min(720px, 96vw); }
/* #1407 — Ergebnis-Zusammenfassung (Parität mit CRA) */
.auto-result-score { display: flex; align-items: baseline; gap: 10px; margin: 10px 0 14px; }
.auto-result-score .ars-label { font-size: 12px; color: #607d8b; text-transform: uppercase; letter-spacing: .04em; }
.auto-result-score .ars-value { font-size: 22px; font-weight: 700; color: #1565c0; }
.auto-result-score .ars-max { font-size: 14px; font-weight: 600; color: #90a4ae; }
.auto-result-block { margin-bottom: 12px; }
.auto-result-block h4 { margin: 0 0 4px; font-size: 13px; color: #37474f; }
.auto-result-text { margin: 0; white-space: pre-wrap; line-height: 1.5; color: #263238; }
.auto-result-list { margin: 0; padding-left: 20px; line-height: 1.5; color: #263238; }
.auto-result-list li { margin-bottom: 3px; }
.llm-disclaimer { margin: 10px 0 0; font-size: 12px; color: #78909c; font-style: italic; }
.re-mode-cards {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  margin-top: 12px;
}
.re-mode-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  text-align: left;
  padding: 16px;
  border: 1px solid var(--border-color, #e0e0e0);
  border-radius: 8px;
  background: white;
  cursor: pointer;
  font: inherit;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.re-mode-card:hover {
  border-color: var(--primary, #1565c0);
  box-shadow: 0 2px 8px rgba(21,101,192,0.12);
}
.re-mode-icon { font-size: 28px; margin-bottom: 6px; }
.re-mode-title { font-size: 15px; font-weight: 600; color: var(--primary, #1565c0); margin-bottom: 6px; }
.re-mode-desc { font-size: 12px; color: var(--text-muted, #666); }
@media (max-width: 600px) { .re-mode-cards { grid-template-columns: 1fr; } }

.ollama-status {
  display: flex; align-items: center; gap: 10px;
  font-size: 15px; margin-bottom: 8px;
}
.ollama-meter {
  font-size: 12px; color: var(--text-muted, #757575); margin-bottom: 12px;
}
.phase-pipeline {
  display: flex; gap: 4px; margin-bottom: 16px; flex-wrap: wrap;
  background: #f5f7fa; border-radius: 8px; padding: 8px;
}
.phase-step {
  display: flex; align-items: center; gap: 6px;
  padding: 4px 10px; border-radius: 6px;
  font-size: 12px; color: #757575;
  background: white; border: 1px solid #e0e0e0;
}
.phase-step.active { color: #1565c0; border-color: #1565c0; font-weight: 600; background: #e3f2fd; }
.phase-step.done { color: #2e7d32; border-color: #c8e6c9; background: #f1f8e9; }
.phase-icon { font-size: 14px; }
.ollama-stats {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(80px, 1fr));
  gap: 8px; margin: 12px 0;
}
.ollama-stats .stat {
  display: flex; flex-direction: column; align-items: center;
  padding: 8px; background: #fafafa; border: 1px solid #eee;
  border-radius: 6px;
}
.ollama-stats .stat-label { font-size: 11px; color: #757575; text-transform: uppercase; }
.ollama-stats .stat-value { font-size: 16px; font-weight: 600; color: #1565c0; margin-top: 2px; }
.ollama-chunks {
  max-height: 280px; overflow: auto;
  background: #fafafa; border: 1px solid #e0e0e0;
  border-radius: 6px; padding: 10px;
  font-family: 'SF Mono', Consolas, monospace; font-size: 12px;
  white-space: pre-wrap; word-break: break-word;
}
.spinner {
  width: 14px; height: 14px; border-radius: 50%;
  border: 2px solid #1565c0; border-top-color: transparent;
  animation: spin 0.8s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }

.modal-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1100;
}

.modal-content {
  background: white;
  border-radius: 8px;
  max-width: 720px;
  width: 90%;
  max-height: 90vh;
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

.modal-header h3 {
  margin: 0;
  color: var(--color-primary);
}

.btn-close {
  background: none;
  border: none;
  font-size: 22px;
  color: #999;
  cursor: pointer;
}

.modal-body {
  flex: 1;
  overflow-y: auto;
  padding: 16px 20px;
}

.modal-footer {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 20px;
  border-top: 1px solid var(--color-border);
}

.spacer {
  flex: 1;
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
  padding: 7px 10px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  font-size: 13px;
  font-family: inherit;
}

.form-row textarea {
  resize: vertical;
  min-height: 60px;
  line-height: 1.5;
}

.form-row .bewertung-textarea {
  min-height: 200px;
  font-family: 'Segoe UI', system-ui, sans-serif;
}

.checkbox-label {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 500;
  cursor: pointer;
}

.framework-fields {
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 10px 14px;
  margin-bottom: 12px;
}

.framework-fields legend {
  padding: 0 6px;
  font-weight: 600;
  font-size: 12px;
  color: var(--color-primary);
  text-transform: uppercase;
}

.score-preview {
  background: #f5f5f5;
  padding: 12px 16px;
  border-radius: 6px;
  border-left: 4px solid #888;
  margin: 16px 0;
}

.score-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
}

.score-label {
  font-size: 12px;
  color: #666;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

.score-value {
  font-size: 24px;
  font-weight: 700;
  color: var(--color-primary);
}

.score-badge {
  padding: 4px 12px;
  border-radius: 4px;
  font-weight: 600;
  font-size: 13px;
}

.score-preview details {
  margin-top: 8px;
  font-size: 12px;
}

.score-preview pre {
  background: white;
  padding: 8px;
  border-radius: 4px;
  font-size: 11px;
  overflow-x: auto;
  white-space: pre-wrap;
}

.hint-text {
  display: block;
  margin-top: 4px;
  font-size: 11px;
  color: #888;
}

.hint-text pre {
  background: #f5f5f5;
  padding: 8px;
  border-radius: 4px;
  font-size: 11px;
  white-space: pre-wrap;
  max-height: 200px;
  overflow-y: auto;
}

.resolved-row {
  display: flex; align-items: center; gap: 12px;
  margin: 8px 0 4px;
  padding: 6px 10px;
  background: #fff8e1; border: 1px solid #ffe082; border-radius: 6px;
}
.resolved-toggle {
  display: inline-flex; align-items: center; gap: 6px;
  font-size: 13px; font-weight: 500; white-space: nowrap;
  cursor: pointer;
}
.resolved-toggle input { width: auto; margin: 0; }
.resolved-reason {
  flex: 1; padding: 4px 8px; font-size: 13px;
  border: 1px solid var(--color-border, #d0d4dc); border-radius: 4px;
}

.alert {
  padding: 10px 14px;
  border-radius: 4px;
  margin: 12px 0;
  font-size: 13px;
}

.alert-error {
  background: #ffebee;
  color: #c62828;
  border: 1px solid #ef5350;
}

.btn-primary,
.btn-secondary,
.btn-danger-outline {
  padding: 8px 16px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 13px;
  border: none;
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

.btn-danger-outline {
  background: white;
  color: #d32f2f;
  border: 1px solid #d32f2f;
}

.btn-danger-outline:hover {
  background: #ffebee;
}

/* #1683 — Risikobehandlung (CRA-Nachweis): kompaktes, ausgerichtetes Layout */
.akz-section {
  background: #fbf7f0;
  border-color: #e4c9a0;
}
.akz-section legend {
  color: #a86b1a;
}
.akz-row {
  display: flex;
  align-items: flex-end;
  gap: 12px;
  flex-wrap: wrap;
}
.akz-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-weight: 600;
  font-size: 13px;
}
.akz-behandlung { min-width: 220px; }
.akz-field select,
.akz-field input,
.akz-field textarea {
  width: 100%;
  padding: 7px 10px;
  border: 1px solid var(--color-border, #e0e0e0);
  border-radius: 4px;
  font-size: 13px;
  font-family: inherit;
  font-weight: 400;
}
.akz-field textarea {
  resize: vertical;
  min-height: 52px;
  line-height: 1.5;
}
.akz-badge {
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  margin-bottom: 2px;
  background: #e8f5e9;
  color: #2e7d32;
  border: 1px solid #c8e6c9;
  border-radius: 12px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}
.akz-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px 12px;
  margin-top: 12px;
}
.akz-grid .akz-span { grid-column: 1 / -1; }
.akz-actions {
  margin-top: 12px;
}
.akz-actions .btn-secondary {
  background: white;
  border: 1px solid #e4c9a0;
  color: #a86b1a;
  font-size: 12px;
  padding: 6px 14px;
}
.akz-actions .btn-secondary:hover:not(:disabled) {
  background: #a86b1a;
  color: white;
}
.akz-actions .btn-secondary:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
@media (max-width: 600px) { .akz-grid { grid-template-columns: 1fr; } }

.issuelink-section legend { color: #2e7d32; }
.il-link:hover { text-decoration: underline; }
.il-state.open { background: #e8f5e9; color: #2e7d32; }
.il-remove:hover:not(:disabled) { background: #ffebee; }
.il-btn:hover:not(:disabled) { background: #2e7d32; color: white; }





.llm-buttons .btn-secondary:hover:not(:disabled) {
  background: #1565c0;
  color: white;
}



/* Nested-Modal (über dem Risiko-Editor) */
.modal-overlay.nested {
  z-index: 1200;
}

.prompt-modal {
  max-width: 800px;
}

.prompt-modal .modal-body {
  padding: 12px 20px;
}

.prompt-modal .hint {
  color: #666;
  font-size: 13px;
  margin: 0 0 12px;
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

.preview h4 {
  margin: 0 0 6px;
  color: #2e7d32;
  font-size: 13px;
}

.preview pre {
  background: white;
  padding: 6px;
  border-radius: 3px;
  font-size: 11px;
  max-height: 200px;
  overflow-y: auto;
}

.re-prompt {
  margin-top: 12px;
}

.re-prompt h4 {
  margin: 0 0 6px;
  font-size: 13px;
}

/* #17 Stufe 2: CRA-Anforderungs-Mapping */
.cra-map-section {
  border: 1px solid #90caf9;
  background: #f3f9ff;
  border-radius: 6px;
  padding: 10px 14px;
  margin-bottom: 12px;
}
.cra-map-section legend {
  padding: 0 6px;
  font-weight: 600;
  font-size: 12px;
  color: #1565c0;
  text-transform: uppercase;
}
.cra-map-hint { font-size: 12px; color: #555; margin: 0 0 8px; line-height: 1.5; }
.cra-map-loading { font-size: 12px; color: #888; }
.cra-req-list {
  max-height: 220px; overflow-y: auto;
  border: 1px solid #d0d7de; border-radius: 6px;
  background: white; padding: 4px;
}
.cra-req-item {
  display: flex; align-items: baseline; gap: 8px;
  padding: 4px 6px; font-size: 12px; cursor: pointer; border-radius: 4px;
}
.cra-req-item:hover { background: #e3f2fd; }
.cra-req-item input { width: auto; margin: 0; }
.cra-req-id { font-weight: 600; color: #1565c0; white-space: nowrap; }
.cra-req-title { color: #333; }
.cra-map-foot { display: flex; align-items: center; gap: 12px; margin-top: 10px; }
.cra-map-msg { font-size: 12px; }
.cra-map-msg.ok { color: #2e7d32; }
.cra-map-msg.err { color: #c62828; }
.req-link-list { margin: 4px 0 0; padding-left: 18px; font-size: 13px; }
.req-link-mod { display: inline-block; background: #e3f2fd; color: #1565c0; border-radius: 10px; padding: 0 8px; font-size: 11px; font-weight: 600; margin-right: 4px; }
.req-link-proj { color: #777; font-size: 12px; }
</style>
