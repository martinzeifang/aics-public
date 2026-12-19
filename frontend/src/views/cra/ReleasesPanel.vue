<template>
  <!--
    #1747: Ein Tab für das CRA-Tagesgeschäft — drei Ebenen in EINER Ansicht.

    Phase 1 (ist das Produkt überhaupt CRA-ready?) steht als eine Zeile oben:
    Hier arbeitet niemand täglich, aber ohne sie ist jeder Release-Nachweis
    bodenlos. Darunter die Vorgänge je Release, darunter der geöffnete Vorgang.
    Kein zweiter Tab, kein Dialog — der Anwender soll den Zusammenhang sehen.
  -->
  <div class="releases-panel">
    <div class="panel-header">
      <h3>{{ $t('cra.releasesPanel.releases') }}</h3>
      <p class="sub">{{ $t('cra.releasesPanel.beiJedemReleaseNachweisenDassDasProd') }}</p>
    </div>

    <!-- ── Ebene 1: Phase 1, eine Zeile ─────────────────────────────────── -->
    <div class="phase1" :class="phase1Ampel">
      <span class="dot" />
      <strong class="p1-label">{{ $t('cra.releasesPanel.cRAReady') }}</strong>
      <span class="p1-text">{{ phase1Text }}</span>
      <span v-if="craReady?.ueberholt" class="p1-warn"
            :title="$t('cra.releasesPanel.dieFeststellungStehtDerHeutigeRechen')">{{ $t('cra.releasesPanel.uberholtHeutigerStandTragtDieFestste') }}</span>
      <span class="p1-spacer" />
      <template v-if="canApprove">
        <button v-if="craReady?.status !== 'bereit'" class="btn-secondary btn-mini"
                :disabled="busy" @click="feststellen">{{ $t('cra.releasesPanel.cRAReadyFeststellen') }}</button>
        <button v-else class="btn-secondary btn-mini" :disabled="busy"
                @click="entzugOffen = !entzugOffen">{{ $t('cra.releasesPanel.feststellungEntziehen') }}</button>
      </template>
      <!-- #1864/B: auf Knopfdruck, kein Automatismus. Lesendes Recht genügt,
           der Lauf schreibt nichts an der Akte. -->
      <button class="btn-secondary btn-mini" :disabled="busy"
              :title="$t('cra.releasesPanel.dieKILiestDieAkteUndNenntWasDerErste')"
              @click="aktenpruefungOffen = true">{{ $t('cra.releasesPanel.aktePrufenLassen') }}</button>
      <button class="btn-link" @click="$emit('goto', 'konformitaet')">{{ $t('cra.releasesPanel.phasePflegen') }}</button>
    </div>
    <div v-if="entzugOffen && canApprove" class="form-card grund-card">
      <label>{{ $t('cra.releasesPanel.begrundungFurDenEntzugPflicht') }}</label>
      <textarea v-model="entzugGrund" rows="2"
                :placeholder="$t('cra.releasesPanel.warumTragtDieFeststellungNichtMehr')"></textarea>
      <div class="actions">
        <button class="btn-secondary" @click="entzugOffen = false">{{ $t('common.cancel') }}</button>
        <button class="btn-primary" :disabled="busy" @click="entziehen">{{ $t('cra.releasesPanel.entzugSpeichern') }}</button>
      </div>
    </div>
    <FehlerHinweis :text="p1Msg" :art="p1Err ? 'fehler' : 'erfolg'" @close="p1Msg = ''" />

    <!-- ── Ebene 2: Vorgänge je Release ─────────────────────────────────── -->
    <div class="form-card">
      <div class="card-head">
        <h4>{{ $t('cra.releasesPanel.releaseVorgange') }}</h4>
        <div class="ver-input">
          <input v-model="version" list="rel-versions" placeholder="z. B. v1.2.0"
                 @keyup.enter="oeffnen(version)" />
          <datalist id="rel-versions">
            <option v-for="v in versions" :key="v" :value="v" />
          </datalist>
          <button class="btn-secondary" :disabled="busy || !version.trim()"
                  @click="oeffnen(version)">{{ $t('cra.releasesPanel.vorgangOffnen') }}</button>
        </div>
      </div>
      <p v-if="versions.length" class="hint-sub">{{ versions.length }} Version(en) aus
        {{ repo }} ({{ provider }})<span v-if="store.aktuelleVersion"> · aktuell
          {{ store.aktuelleVersion }}</span></p>
      <p v-else class="hint-sub muted">{{ $t('cra.releasesPanel.keineVersionshistorieAusDemRepoAbruf') }}</p>

      <ul v-if="store.releases.length" class="rel-list">
        <li v-for="r in store.releases" :key="r.release_version"
            :class="{ active: detail?.vorgang?.release_version === r.release_version }"
            @click="oeffnen(r.release_version)">
          <strong class="rl-ver">{{ r.release_version }}</strong>
          <span class="status-pill" :class="r.freigabe_status">
            {{ statusLabel(r.freigabe_status) }}</span>
          <span v-if="r.wesentliche_aenderung" class="badge">
            {{ $t('cra.releasesPanel.wesentlicheAnderungV0', { v0: r.wesentliche_aenderung }) }}</span>
          <span class="rl-meta">
            <template v-if="r.erstellt_von">{{ $t('cra.releasesPanel.eingereichtVonV0', { v0: r.erstellt_von }) }}</template>
            <template v-if="r.geprueft_von"> {{ $t('cra.releasesPanel.gepruftVonV0', { v0: r.geprueft_von }) }}</template>
            <template v-if="r.freigegeben_am"> · freigegeben {{ tag(r.freigegeben_am) }}</template>
            <template v-else-if="r.eingereicht_am"> · {{ tag(r.eingereicht_am) }}</template>
          </span>
          <button class="btn-link">{{ $t('cra.releasesPanel.offnen') }}</button>
        </li>
      </ul>
      <p v-else class="hint-sub muted">{{ $t('cra.releasesPanel.nochKeinReleaseErfasstObenEineVersio') }}</p>
    </div>

    <p v-if="busy" class="muted">{{ $t('common.loading') }}</p>
    <FehlerHinweis :text="err" @close="err = ''" />

    <!-- ── Ebene 3: der geöffnete Vorgang ───────────────────────────────── -->
    <!-- Für eine Version ohne Vorgang wird NICHTS angelegt, nur angeboten.
         Ein GET, der schreibt, erzeugt aus einem Tippfehler im Link einen
         leeren Entwurf. -->
    <div v-if="detail && !detail.vorgang" class="form-card">
      <h4>{{ $t('cra.releasesPanel.versionV0NochKeinVorgang', { v0: offeneVersion }) }}</h4>
      <p class="hint-sub">
        {{ $t('cra.releasesPanel.furDieseVersionIstNochKeinReleaseVor') }} <strong>{{ ampelLabel(detail.gate.ampel) }}</strong>.
      </p>
      <button v-if="canWrite" class="btn-primary" :disabled="busy" @click="anlegen">
        {{ $t('cra.releasesPanel.vorgangFurV0Anlegen', { v0: offeneVersion }) }}
      </button>
      <p v-else class="hint-sub">{{ $t('cra.releasesPanel.anlegenBrauchtDasRecht') }} <code>cra:write</code>.</p>
    </div>

    <template v-if="detail && detail.vorgang">
      <div class="form-card ampel-card" :class="detail.gate.ampel">
        <div class="ampel-top">
          <span class="dot" />
          <strong>{{ detail.vorgang.release_version }} — {{ ampelLabel(detail.gate.ampel) }}</strong>
          <span class="status-pill" :class="detail.vorgang.freigabe_status">
            {{ statusLabel(detail.vorgang.freigabe_status) }}</span>
          <span class="pct">{{ $t('cra.releasesPanel.reifegradV0', { v0: detail.gate.reifegrad_pct }) }}</span>
        </div>
        <div class="counts">
          <span class="ok">{{ $t('cra.releasesPanel.erfulltV0', { v0: detail.gate.erfuellt }) }}</span>
          <span class="warn">{{ $t('cra.releasesPanel.begrundetAkzeptiertV0', { v0: detail.gate.begruendet_akzeptiert }) }}</span>
          <span :class="detail.gate.offen ? 'bad' : 'ok'">offen {{ detail.gate.offen }}</span>
          <span class="muted">{{ $t('cra.releasesPanel.v0Anforderungen', { v0: detail.gate.gesamt_anforderungen }) }}</span>
        </div>
        <div v-if="detail.vorgang.zurueckweisung_grund" class="rejected">
          {{ $t('cra.releasesPanel.zuruckgewiesen') }}<span v-if="detail.vorgang.geprueft_von"> von
            {{ detail.vorgang.geprueft_von }}</span>: {{ detail.vorgang.zurueckweisung_grund }}
        </div>
        <p v-if="detail.vorgang.gesperrt" class="hint-sub">
          {{ $t('cra.releasesPanel.derVorgangIstImZustandV0GesperrtEing', { v0: statusLabel(detail.vorgang.freigabe_status) }) }}</p>
        <!-- #1805: Woher der Stand kommt. Ein geerbter Haken ohne diese Auskunft
             sieht aus wie eine Eingabe an diesem Release. -->
        <p v-if="geerbt.length" class="hint-sub geerbt">
          {{ $t('cra.releasesPanel.ausDerProduktbewertungUbernommenV0', { v0: geerbt.join(' · ') }) }}
          <button class="btn-link" @click="$emit('goto', 'konformitaet')">
            {{ $t('cra.releasesPanel.dortAndern') }}</button>
        </p>
      </div>

      <!-- #1793: Welcher Art ist dieses Release? -->
      <div class="form-card">
        <h4>{{ $t('cra.releasesPanel.artDesReleases') }}</h4>
        <p class="hint-sub">
          {{ $t('cra.releasesPanel.eineSicherheitsaktualisierungDieDieZ') }} <strong>{{ $t('cra.releasesPanel.nicht') }}</strong>
          {{ $t('cra.releasesPanel.alsWesentlicheAnderungNeueKonformita') }}
        </p>
        <div v-if="canWrite && !detail.vorgang.gesperrt" class="art-wahl">
          <label v-for="a in (detail.arten || [])" :key="a.key" class="art-option"
                 :class="{ gewaehlt: artWahl === a.key }">
            <input v-model="artWahl" type="radio" :value="a.key" />
            <span class="art-label">{{ a.label }}</span>
            <span class="art-erklaerung">{{ a.erklaerung }}</span>
          </label>
          <button class="btn-primary btn-mini"
                  :disabled="busy || !artWahl || artWahl === (detail.vorgang.release_art || '')"
                  @click="speichereArt">{{ $t('cra.releasesPanel.artUbernehmen') }}</button>
        </div>
        <div class="ci-readonly">
          <span class="status-pill" :class="detail.vorgang.release_art ? 'erledigt' : 'offen'">
            {{ artLabel(detail.vorgang.release_art) }}</span>
          <span v-if="detail.vorgang.release_art_von" class="ci-ref">
            {{ detail.vorgang.release_art_von }} · {{ tag(detail.vorgang.release_art_am) }}</span>
        </div>
        <p v-if="artHinweis" class="hint-sub art-hinweis">{{ artHinweis }}</p>
        <FehlerHinweis :text="itemMsg['release_art']" />
      </div>

      <!-- Checkliste, nach den drei Arten getrennt (#1744) -->
      <div v-for="g in gruppen" :key="g.art" class="form-card">
        <h4>{{ g.titel }}</h4>
        <p class="hint-sub">{{ g.erklaerung }}</p>
        <ul class="check-list">
          <li v-for="it in g.items" :key="it.id" :class="{ computed: it.art === 'gerechnet' }">
            <div class="ci-head">
              <span class="badge art" :title="g.titel">{{ g.badge }}</span>
              <span class="ci-label">{{ it.label }}</span>
              <span v-if="!it.pflicht" class="badge soft">freiwillig</span>
              <span class="ci-ref">{{ it.rechtsbezug }}</span>
              <button v-if="it.link" class="btn-link" @click="$emit('goto', it.link)">
                {{ $t('cra.releasesPanel.hierPflegen') }}</button>
            </div>
            <p v-if="it.erklaerung" class="ci-text">{{ it.erklaerung }}</p>

            <!-- gerechnet: Ergebnis, kein Eingabefeld -->
            <div v-if="it.art === 'gerechnet'" class="ci-computed">
              <span class="status-pill" :class="gerechnet(it).pill">
                {{ gerechnet(it).label }}</span>
              <span class="ci-computed-text">{{ gerechnet(it).text }}</span>
              <span class="ci-lock" :title="$t('cra.releasesPanel.dieserPunktWirdAusDenDatenDerAnwendu')">{{ $t('cra.releasesPanel.nichtBedienbar') }}</span>
            </div>

            <!-- Kernfrage Art. 3 Nr. 30 — eigener Endpunkt, ja/nein + Begründung -->
            <div v-else-if="it.id === 'wesentliche_aenderung'" class="ci-form">
              <template v-if="canWrite && !detail.vorgang.gesperrt">
                <select v-model="waForm.wert">
                  <option value="">{{ $t('cra.releasesPanel.unbeantwortet') }}</option>
                  <option value="ja">{{ $t('cra.releasesPanel.jaWesentlicheAnderung') }}</option>
                  <option value="nein">{{ $t('cra.releasesPanel.nein') }}</option>
                </select>
                <textarea v-model="waForm.grund" rows="2"
                          :placeholder="$t('cra.releasesPanel.begrundungAuchFurNeinPflicht')"></textarea>
                <button class="btn-primary btn-mini" :disabled="busy || !waForm.wert"
                        @click="speichereWa">{{ $t('common.save') }}</button>
              </template>
              <div class="ci-readonly">
                <span class="status-pill" :class="detail.vorgang.wesentliche_aenderung ? 'erledigt' : 'offen'">
                  {{ detail.vorgang.wesentliche_aenderung || 'unbeantwortet' }}</span>
                <span v-if="detail.vorgang.wesentliche_aenderung_grund" class="ci-computed-text">
                  {{ detail.vorgang.wesentliche_aenderung_grund }}</span>
              </div>
            </div>

            <!-- Entscheidung / gleichbleibend: Status + Begründung -->
            <div v-else class="ci-form">
              <template v-if="canWrite && !detail.vorgang.gesperrt">
                <select v-model="form[it.id].status">
                  <option v-for="s in STATUS" :key="s" :value="s">{{ standLabel(s) }}</option>
                </select>
                <textarea v-model="form[it.id].begruendung" rows="2"
                          :placeholder="begruendungPflicht.includes(it.id)
                            ? $t('cra.releasesPanel.begrundungPflichtSobaldNichtMehrOffe')
                            : $t('cra.releasesPanel.begrundungBestatigungOptional')"></textarea>
                <button class="btn-primary btn-mini" :disabled="busy"
                        @click="speichereItem(it.id)">{{ $t('common.save') }}</button>
              </template>
              <div class="ci-readonly">
                <span class="status-pill" :class="stand(it.id).status">
                  {{ standLabel(stand(it.id).status) }}</span>
                <span v-if="stand(it.id).begruendung" class="ci-computed-text">
                  {{ stand(it.id).begruendung }}</span>
                <span v-if="stand(it.id).von" class="ci-ref">{{ stand(it.id).von }}
                  · {{ tag(stand(it.id).am) }}</span>
              </div>
            </div>
            <FehlerHinweis :text="itemMsg[it.id]" />
          </li>
        </ul>
      </div>

      <!-- Offene Punkte — unverändert mit den vorhandenen Sprüngen -->
      <div class="form-card">
        <h4 v-if="detail.gate.offene_punkte.length">{{ $t('cra.releasesPanel.offenePunkteHierPflegen') }}</h4>
        <ul v-if="detail.gate.offene_punkte.length" class="offen">
          <li v-for="(o, i) in detail.gate.offene_punkte" :key="i">
            <span class="typ">{{ o.typ }}</span>
            <span class="txt">{{ o.titel }}<em v-if="o.hinweis"> — {{ o.hinweis }}</em>
              <span v-if="o.ungeprueft" class="badge soft">{{ $t('cra.releasesPanel.ungepruft') }}</span>
              <span v-if="o.phase === 'release'" class="badge soft">{{ $t('cra.releasesPanel.releasePflicht') }}</span></span>
            <button v-if="o.link" class="btn-link" @click="$emit('goto', o.link)">
              {{ $t('cra.releasesPanel.hierPflegen') }}</button>
          </li>
        </ul>
        <p v-else class="hint-ok">{{ $t('cra.releasesPanel.keineOffenenPunkteDasReleaseIstBerei') }}</p>
      </div>

      <!-- Aktionen nach Status UND Rolle (#1743) -->
      <div class="form-card">
        <div class="actions">
          <button v-if="canWrite && ['entwurf', 'zurueckgewiesen'].includes(detail.vorgang.freigabe_status)"
                  class="btn-primary" :disabled="busy || einreichHindernisse.length > 0"
                  @click="einreichen">
            {{ $t('cra.releasesPanel.zurPrufungGeben') }}</button>
          <template v-if="detail.vorgang.freigabe_status === 'in_pruefung'">
            <button v-if="canApprove" class="btn-primary"
                    :disabled="busy || freigabeHindernisse.length > 0" @click="freigeben">
              {{ $t('cra.releasesPanel.releaseFreigeben') }}</button>
            <button v-if="canApprove" class="btn-secondary" :disabled="busy"
                    @click="zwOffen = !zwOffen">{{ $t('cra.releasesPanel.zuruckweisen') }}</button>
            <span v-if="!canApprove" class="hint-sub">{{ $t('cra.releasesPanel.wartetAufDiePrufungDurchComplianceBe') }} <code>cra:approve</code>).</span>
          </template>
          <button v-if="canWrite && detail.vorgang.freigabe_status === 'freigegeben'"
                  class="btn-primary" :disabled="busy" @click="veroeffentlichen">
            {{ $t('cra.releasesPanel.alsVeroffentlichtMarkieren') }}</button>
          <!-- #1876: Ein nicht veröffentlichtes Release lässt sich verwerfen.
               Nicht löschen: Dass eine Version erwogen und dann nicht in
               Verkehr gebracht wurde, ist selbst eine Aussage über das
               Produkt. Bei „veröffentlicht" fehlt der Knopf — dort wäre er
               ein Knopf, der nur einen 409 holt. -->
          <button v-if="canWrite && detail.vorgang.freigabe_status !== 'veroeffentlicht'
                        && detail.vorgang.freigabe_status !== 'verworfen'"
                  class="btn-secondary" :disabled="busy" @click="vwOffen = !vwOffen">
            {{ $t('cra.releasesPanel.releaseVerwerfen') }}</button>
          <button v-if="canWrite && detail.vorgang.freigabe_status === 'verworfen'"
                  class="btn-primary" :disabled="busy" @click="wiederaufnehmen">
            {{ $t('cra.releasesPanel.wiederAufnehmen') }}</button>
          <span class="sep" />
          <button v-if="canExport" class="btn-secondary" :disabled="busy" @click="download('pdf')">
            {{ $t('cra.releasesPanel.konformitatsnachweisPDF') }}</button>
          <button v-if="canExport" class="btn-secondary" :disabled="busy" @click="download('docx')">
            {{ $t('cra.releasesPanel.nachweisDOCX') }}</button>
          <button v-if="canExport" class="btn-secondary" :disabled="busy" @click="archivieren">
            {{ $t('cra.releasesPanel.nachweisArchivieren') }}</button>
        </div>
        <!-- #1803: Was der Freigabe entgegensteht, steht VOR dem Klick da.
             Die Anwendung kennt beide Gründe; sie erst nach dem Klick zu
             nennen, lässt den Anwender raten, warum ein sichtbarer Knopf
             nichts tut. -->
        <ul v-if="freigabeHindernisse.length" class="hindernisse">
          <li v-for="h in freigabeHindernisse" :key="h.id">
            <strong>{{ h.text }}</strong>
            <span class="hint-sub"> — {{ h.hinweis }}</span>
            <button v-if="h.ziel" class="btn-link" @click="$emit('goto', h.ziel)">
              {{ $t('cra.releasesPanel.dortPflegen') }}</button>
          </li>
        </ul>
        <!-- #1876: Warum ein Release nicht in Verkehr kam, ist Teil der Akte —
             deshalb Begründungspflicht, wie bei der Zurückweisung und der
             Risikoakzeptanz (#1608). -->
        <div v-if="vwOffen && canWrite" class="grund-card">
          <label>{{ $t('cra.releasesPanel.begrundungPflichtMindZeichen') }}</label>
          <textarea v-model="vwGrund" rows="2"
                    :placeholder="$t('cra.releasesPanel.warumWirdDiesesReleaseNichtVeroffent')"></textarea>
          <p class="hint-sub">
            {{ $t('cra.releasesPanel.derVorgangWirdNichtGeloschtSondernAl') }}
          </p>
          <div class="actions">
            <button class="btn-secondary" @click="vwOffen = false">{{ $t('common.cancel') }}</button>
            <button class="btn-primary" :disabled="busy || vwGrund.trim().length < 10"
                    @click="verwerfen">{{ $t('cra.releasesPanel.releaseVerwerfen2') }}</button>
          </div>
        </div>
        <div v-if="zwOffen && canApprove" class="grund-card">
          <label>{{ $t('cra.releasesPanel.begrundungDerZuruckweisungPflicht') }}</label>
          <textarea v-model="zwGrund" rows="2"
                    :placeholder="$t('cra.releasesPanel.wasFehltDamitDasReleaseFreigegebenWe')"></textarea>
          <div class="actions">
            <button class="btn-secondary" @click="zwOffen = false">{{ $t('common.cancel') }}</button>
            <button class="btn-primary" :disabled="busy" @click="zurueckweisen">
              {{ $t('cra.releasesPanel.zuruckweisungSpeichern') }}</button>
          </div>
        </div>
        <FehlerHinweis :text="msg" :art="msgErr ? 'fehler' : 'erfolg'" @close="msg = ''" />
      </div>

      <!-- #1886: Die EU-Konformitätserklärung gehört ins Tagesgeschäft. Sie
           war nur im Tab „✅ Konformität" erreichbar und schrieb dort auf den
           Produkt-Datensatz; die Version tippte ein Mensch, und genau so
           entstand der Fall aus #1885. Hier dieselbe Komponente mit
           **gebundener** Version — kein zweites Formular (#1805). -->
      <KonformitaetserklaerungForm
        ref="docForm"
        :projekt="props.projekt"
        :release="detail?.vorgang?.release_version || ''"
        :bewertung-abgeschlossen="detail?.vorgang?.bewertung_abgeschlossen !== false"
        @assistent="oeffneDocAssistent"
        @ausgestellt="oeffnen(detail?.vorgang?.release_version || '')" />
      <DocAssistentModal v-if="docAssistentOffen" :projekt="props.projekt"
                         :release="detail?.vorgang?.release_version || ''"
                         @uebernehmen="(f: any) => docForm?.uebernehmeAusKi(f)"
                         @close="docAssistentOffen = false" />

      <!--
        #2038: Der Abschnitt bleibt stehen und unterscheidet DREI Zustände —
        Einträge · nachweislich keine · nicht abrufbar. Vorher nahm `v-if` bei
        einem gescheiterten Abruf die ganze Überschrift aus der Seite, und was
        der Anwender las, war identisch mit dem, was jemand liest, der noch nie
        einen Nachweis archiviert hat. Dies ist der Träger der zehnjährigen
        Aufbewahrung (Art. 13 Abs. 9 und 13) — „gibt es nicht" ist hier die
        teuerste Falschaussage.
      -->
      <div class="form-card">
        <h4>{{ $t('cra.releasesPanel.freigegebeneNachweiseUnveranderlich') }}</h4>
        <p v-if="archivFehler" class="archiv-hinweis warn">
          ⚠️ {{ $t('cra.releasesPanel.archivNichtAbrufbar') }}
        </p>
        <p v-else-if="!archiv.length" class="archiv-hinweis muted">
          {{ $t('cra.releasesPanel.archivLeer') }}
        </p>
        <ul v-else class="archiv">
          <li v-for="a in archiv" :key="a.id">
            <strong>{{ a.version || '—' }}</strong>
            <span class="status-pill" :class="a.ampel">{{ ampelLabel(a.ampel) }}</span>
            <span class="muted ci-ref">{{ tag(a.freigegeben_am) }} · {{ a.freigegeben_von }} ·
              SHA-256 {{ (a.sha256 || '').slice(0, 12) }}…</span>
            <button class="btn-link" @click="downloadArchiv(a.id)">herunterladen</button>
          </li>
        </ul>
      </div>
    </template>
  </div>
  <AktenpruefungModal v-if="aktenpruefungOffen"
                      :projekt="props.projekt"
                      :version="detail?.vorgang?.release_version || ''"
                      @close="aktenpruefungOffen = false" />
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import apiClient from '../../api/client'
import { useCraStore } from '../../stores/cra'
import { useAuthStore } from '../../stores/auth'
import AktenpruefungModal from '../../components/cra/AktenpruefungModal.vue'
import KonformitaetserklaerungForm from '../../components/cra/KonformitaetserklaerungForm.vue'
import DocAssistentModal from '../../components/cra/DocAssistentModal.vue'
import FehlerHinweis from '../../components/shared/FehlerHinweis.vue'
import { t } from '../../i18n'

const props = defineProps<{ projekt: string; startVersion?: string }>()
/** #1864/B: Dialog zum Prüfen der Akte. */
const aktenpruefungOffen = ref(false)
// #1886/#1887: Die Erklärung je Vorgang — dieselbe Komponente wie im
// Konformitäts-Tab, nur mit gebundener Version.
const docAssistentOffen = ref(false)
const docForm = ref<any>(null)
function oeffneDocAssistent() { docAssistentOffen.value = true }
defineEmits<{ (e: 'goto', tab: string): void }>()

const store = useCraStore()
const auth = useAuthStore()

/** Rollentrennung (#1743): Entwicklung schreibt, Compliance gibt frei. */
const canWrite = computed(() => auth.hasPermission('cra:write'))
const canApprove = computed(() => auth.hasPermission('cra:approve'))
const canExport = computed(() => auth.hasPermission('cra:export'))

/**
 * #1803: Die beiden Bedingungen, die `konformitaet_db.freigeben` prüft — hier
 * nur als **Anzeige**. Entschieden wird weiter serverseitig; ein Frontend, das
 * die Regel selbst durchsetzt, wäre die Spiegel-Liste aus #1703/S9 und bei
 * einem Vier-Augen-Prinzip die falsche Stelle.
 *
 * Ohne diese Anzeige sieht der Anwender einen Knopf, klickt und bekommt eine
 * Meldung über den Bewertungsweg — dessen Haken in einem **anderen** Tab sitzt.
 */
/** #1805: Welche Felder dieses Vorgangs stehen in der Produktbewertung? */
const GEERBT_LABEL: Record<string, string> = {
  bewertungsweg: t('cra.releasesPanel.bewertungsweg'),
  bewertung_abgeschlossen: t('cra.releasesPanel.bewertungswegAbgeschlossen'),
  nb_kennnummer: t('cra.releasesPanel.kennnummerDerNotifiziertenStelle'),
  eucc_level: t('cra.releasesPanel.eUCCLevel'),
}
const geerbt = computed<string[]>(() =>
  ((detail.value?.vorgang?.geerbt_vom_produkt || []) as string[])
    .map((f) => GEERBT_LABEL[f] || f))

const freigabeHindernisse = computed(() => {
  const v = detail.value?.vorgang
  if (!v) return []
  const h: { id: string; text: string; hinweis: string; ziel?: string }[] = []
  // Gilt in **beiden** Stufen: Was die Freigabe ausnahmslos verhindert, hält
  // seit #1803 schon die Einreichung auf — sonst wartet eine Prüfperson auf
  // einen Vorgang, den sie nur zurückweisen kann.
  if (!v.bewertung_abgeschlossen) {
    // #1805: Der Hinweis nennt die Beschriftung **wörtlich** so, wie sie im
    // Formular steht („Bewertungsweg abgeschlossen"), und sagt, dass der Haken
    // dem Produkt gehört. Vorher stand hier „Bewertung abgeschlossen" — ein
    // Text, den es in der Oberfläche nicht gibt; wer ihn suchte, fand nichts.
    h.push({ id: 'bewertungsweg',
             text: t('cra.releasesPanel.derBewertungswegIstNichtAlsAbgeschlo'),
             hinweis: t('cra.releasesPanel.hakenBewertungswegAbgeschlossenImTab')
                    + t('cra.releasesPanel.inDerErstenKarteUnterDemCEStatusErGi')
                    + t('cra.releasesPanel.produktJedesReleaseUbernimmtIhnVonDo'),
             ziel: 'konformitaet' })
  }
  if (v.freigabe_status === 'in_pruefung'
      && v.erstellt_von && auth.user?.id && String(v.erstellt_von) === String(auth.user.id)) {
    h.push({ id: 'vier_augen',
             text: t('cra.releasesPanel.eingereichtHastDuSelbst'),
             hinweis: t('cra.releasesPanel.dieFreigabeBrauchtEineZweitePersonVi')
                    + t('cra.releasesPanel.artAbsEinKontoMitCraApproveDasNichtE') })
  }
  return h
})

/** Was dem **Einreichen** entgegensteht (die Vier-Augen-Regel gehört nicht dazu). */
const einreichHindernisse = computed(() =>
  freigabeHindernisse.value.filter((h) => h.id !== 'vier_augen'))

const KONF = '/cra-konformitaet'
const STATUS = ['offen', 'erledigt', 'nicht_anwendbar']

const version = ref('')
const versions = ref<string[]>([])
const repo = ref('')
const provider = ref('')
const detail = ref<any | null>(null)
const archiv = ref<any[]>([])
/** #2038: dritter Zustand — der Abruf ist gescheitert, nicht die Liste leer. */
const archivFehler = ref(false)

/**
 * Das Nachweis-Archiv laden — **eine** Stelle (#2038).
 *
 * Es gab zwei Ladestellen mit zwei verschiedenen Fehlerbehandlungen, und bei
 * der Reparatur habe ich zuerst nur eine davon angefasst; der Wächter hat es
 * gefunden. Zwei Kopien derselben Ladung sind zwei Gelegenheiten, den
 * Fehlerfall unterschiedlich zu behandeln — dieselbe Klasse wie die vier
 * flachen Legacy-Routen in #2032.
 *
 * Verschluckt wurde der Ausfall an **zwei** Punkten je Kopie: im `catch` und in
 * `?.eintraege || []`, das auch eine Antwort ohne den Schlüssel in eine leere
 * Liste verwandelt. Beides gilt jetzt als „nicht abrufbar".
 */
async function ladeArchiv() {
  try {
    const eintraege = (await apiClient.get(`${base()}/nachweis/archiv`)).data?.eintraege
    if (!Array.isArray(eintraege)) throw new Error('Antwort ohne eintraege')
    archiv.value = eintraege
    archivFehler.value = false
  } catch {
    archiv.value = []
    archivFehler.value = true
  }
}
const begruendungPflicht = ref<string[]>([])
const busy = ref(false)
const err = ref('')
const msg = ref('')
const msgErr = ref(false)
const p1Msg = ref('')
const p1Err = ref(false)
const entzugOffen = ref(false)
const entzugGrund = ref('')
const zwOffen = ref(false)
const zwGrund = ref('')
const itemMsg = reactive<Record<string, string>>({})
const form = reactive<Record<string, { status: string; begruendung: string }>>({})
const waForm = reactive({ wert: '', grund: '' })
// #1793: Erklärte Art des Releases. `artHinweis` sagt, was das Übernehmen mit
// der Kernfrage gemacht hat — vorbelegt oder bewusst nicht angerührt.
const artWahl = ref('')
const artHinweis = ref('')

const base = () => `${KONF}/projekte/${encodeURIComponent(props.projekt)}`
const craReady = computed(() => store.craReady)

const ampelLabel = (a: string) =>
  ({ gruen: t('cra.releasesPanel.kONFORM'), bedingt: t('cra.releasesPanel.bEDINGTKONFORM'), rot: t('cra.releasesPanel.nICHTKONFORM') } as any)[a] || a || '—'
const statusLabel = (s: string) => ({
  entwurf: t('common.entwurf'), in_pruefung: t('cra.releasesPanel.inPrufung'), freigegeben: 'freigegeben',
  zurueckgewiesen: t('cra.releasesPanel.zuruckgewiesen'), veroeffentlicht: t('cra.releasesPanel.veroffentlicht'),
  verworfen: 'verworfen',
} as any)[s] || s || '—'
const standLabel = (s: string) => ({
  // #2042: Zwei von drei waren harte deutsche Zeichenketten neben einem
  // `t(...)` — in der englischen Oberfläche stand „offen" neben einem
  // übersetzten Nachbarn.
  offen: t('common.offen'), erledigt: t('common.erledigt'),
  nicht_anwendbar: t('cra.releasesPanel.nichtAnwendbar'),
} as any)[s] || s
const tag = (v?: string | null) => (v || '').slice(0, 10)

// ── Phase 1 in einer Zeile ───────────────────────────────────────────────
const phase1Ampel = computed(() => {
  const r = craReady.value
  if (!r || r.status !== 'bereit') return 'rot'
  return r.ueberholt ? 'bedingt' : 'gruen'
})
const phase1Text = computed(() => {
  const r = craReady.value
  if (!r || r.status === 'offen') return t('cra.releasesPanel.nichtFestgestelltProduktZuerstKonfor')
  if (r.status === 'entzogen') {
    return `Feststellung entzogen${r.am ? ` am ${tag(r.am)}` : ''}` +
      (r.entzug_grund ? ` — ${r.entzug_grund}` : '')
  }
  return `festgestellt${r.am ? ` am ${tag(r.am)}` : ''}${r.von ? ` von ${r.von}` : ''}`
})

// ── Checkliste: vier Arten, vier Gruppen ─────────────────────────────────
const GRUPPEN_META: Record<string, { titel: string; badge: string; erklaerung: string }> = {
  gerechnet: {
    titel: t('cra.releasesPanel.gerechnetErgebnisAusDenDatenDerAnwen'),
    badge: '🔒 gerechnet',
    erklaerung: t('cra.releasesPanel.diesePunkteLeitetDieAnwendungAusIhre') +
      t('cra.releasesPanel.abhakbarEineListeDieSichSelbstAbhake'),
  },
  entscheidung: {
    titel: t('cra.releasesPanel.entscheidungJedesMalZuBeantwortenMit'),
    badge: t('cra.releasesPanel.entscheidung'),
    erklaerung: t('cra.releasesPanel.dasSindDiePunkteDieKeinRechenwegKenn') +
      t('cra.releasesPanel.eineAusdrucklicheAntwortUndEineBegru'),
  },
  gleichbleibend: {
    titel: t('cra.releasesPanel.gleichbleibendJeReleaseNurZuBestatig'),
    badge: t('cra.releasesPanel.unverandert'),
    erklaerung: t('cra.releasesPanel.einmalGesetzteAngabenDieAusIhrerQuel') +
      t('cra.releasesPanel.bestatigungHaltFestDassJemandHingese'),
  },
  // #1755: Erscheint nur bei „wesentliche Änderung: ja". Diese vier Punkte
  // sind der Grund, warum die Frage überhaupt gestellt wird.
  neubewertung: {
    titel: t('cra.releasesPanel.neubewertungAusgelostDurchDieWesentl'),
    badge: t('cra.releasesPanel.neubewertung'),
    erklaerung: t('cra.releasesPanel.eineWesentlicheAnderungArtNrLostDie') +
      t('cra.releasesPanel.konformitatsbewertungErneutAusUndVer') +
      t('cra.releasesPanel.fortzuschreibenOffenePunkteHierMache') +
      t('cra.releasesPanel.keineLuckeInDerAkteSondernEineNichtK'),
  },
}
const gruppen = computed(() => {
  const katalog: any[] = detail.value?.katalog || []
  // Die Neubewertungs-Gruppe wird nur gezeigt, wenn die wesentliche Änderung
  // bejaht wurde — sonst stünden dort vier Punkte, die niemanden betreffen,
  // und die Liste verlöre ihre Aussagekraft.
  const wesentlich = detail.value?.vorgang?.wesentliche_aenderung === 'ja'
  const arten = ['gerechnet', 'entscheidung', 'gleichbleibend']
  if (wesentlich) arten.push('neubewertung')
  return arten
    .map(art => ({ art, ...GRUPPEN_META[art], items: katalog.filter(i => i.art === art) }))
    .filter(g => g.items.length)
})

const stand = (id: string) =>
  (detail.value?.stand || {})[id] || { status: 'offen', begruendung: '', von: '', am: '' }

/**
 * Darstellung eines gerechneten Punktes aus dem Gate — **keine** zweite
 * Rechnung: `quelle` nennt den flachen Schlüssel, unter dem
 * `konformitaet_gate.evaluate` das Ergebnis liefert. `null` heißt dort
 * ausdrücklich „nicht geprüft"; das wird auch so angezeigt und nicht zu 0
 * verharmlost (#1741).
 */
function gerechnet(item: any): { pill: string; label: string; text: string } {
  const g = detail.value?.gate || {}
  const ok = (text: string) => ({ pill: 'erledigt', label: t('cra.releasesPanel.erfullt'), text })
  const bad = (text: string) => ({ pill: 'rot', label: 'offen', text })
  // Drei verschiedene Aussagen, die vorher alle „nicht geprüft" hießen:
  //   • Die Quelle ließ sich nicht lesen  → nicht geprüft (das Gate meldet dazu
  //     einen Punkt mit `ungeprueft`).
  //   • Die Grundlage fehlt (z. B. kein Support-Zeitraum erfasst) → nicht
  //     bestimmbar, mit dem Klartext des offenen Punktes.
  //   • Alles andere ist erfüllt oder offen.
  // „Datenquelle nicht auswertbar" für einen schlicht nicht erfassten Wert zu
  // drucken, behauptet einen technischen Fehler, wo eine Eingabe fehlt.
  const punkte = ([] as any[]).concat(g.release_punkte || [], g.produkt_punkte || [])
  const TYP: Record<string, string> = {
    offene_kritische_schwachstellen: 'schwachstelle', behobene_ohne_advisory: 'advisory',
    sbom_version_fehlt: 'sbom', support_ueberschritten: 'support',
    ueberfaellige_meldungen: 'meldefrist', annex_vollstaendig: 'annex',
    doc_ausgestellt: 'doc',
    bewertungsweg_unzulaessig: 'bewertungsweg',
    // #1761
    fremdkomponenten_unbewertet: 'fremdkomponenten',
    upstream_meldung_offen: 'upstream_meldung',
    // #1774
    komponenten_befund_widerspruch: 'komponenten_befunde',
    // #1793 — fehlte bis v8.0.7: Der Punkt wurde gerechnet, das Panel konnte
    // sein Ergebnis aber nicht anzeigen und meldete „nicht bestimmbar".
    release_art_widersprueche: 'release_art',
    // #1762
    update_zusagen_fehlen: 'update_zusage',
    kaufhinweis_fehlt: 'update_zusage',
    aufbewahrungsfristen_unbestimmbar: 'aufbewahrung',
    marktaufsicht_versaeumt: 'marktaufsicht',
    // #1824
    sicherheitstests_mangel: 'sicherheitstests',
    // #1884
    normen_widerspruch: 'normen_konsistent',
  }
  const typ = TYP[item.quelle] || ''
  const unk = () => {
    const ungeprueft = punkte.find((p: any) => p.ungeprueft && p.typ === typ)
    if (ungeprueft) {
      return { pill: 'fehlt', label: t('cra.releasesPanel.nichtGepruft'),
               text: ungeprueft.hinweis || t('cra.releasesPanel.dieDatenquelleWarNichtAuswertbar') }
    }
    const offen = punkte.find((p: any) => p.typ === typ)
    return { pill: 'fehlt', label: t('cra.releasesPanel.nichtBestimmbar'),
             text: offen ? `${offen.titel}${offen.hinweis ? ' — ' + offen.hinweis : ''}`
                         : t('cra.releasesPanel.grundlageFehltBitteErfassen') }
  }
  const v = g[item.quelle]
  switch (item.quelle) {
    case 'offene_kritische_schwachstellen':
      return v === 0 ? ok('Keine offenen kritischen oder hohen Befunde.')
        : bad(`${v} offene kritische/hohe Schwachstelle(n).`)
    case 'behobene_ohne_advisory':
      if (v == null) return unk()
      return v.length === 0 ? ok('Jede in dieser Version behobene Schwachstelle trägt ein Advisory.')
        : bad(`${v.length} ohne Advisory: ${v.slice(0, 5).join(', ')}`)
    case 'sbom_version_fehlt':
      if (v == null) return unk()
      return v ? bad('Keine SBOM zu dieser Release-Version.') : ok('SBOM zur Version liegt vor.')
    case 'support_ueberschritten':
      if (v == null) return unk()
      return v ? bad('Das zugesagte Support-Ende ist überschritten.')
        : ok('Release liegt im zugesagten Support-Zeitraum.')
    case 'ueberfaellige_meldungen': {
      if (v == null) return unk()
      // Das Gate liefert eine **Liste** der überfälligen Stufen. Der Vergleich
      // gegen 0 traf nie zu, also meldete die Oberfläche bei einer leeren Liste
      // „offen — überfällige Meldefrist(en)" — ein behaupteter Rechtsverstoß,
      // den es nicht gab.
      const n = Array.isArray(v) ? v.length : (Number(v) || 0)
      return n === 0 ? ok('Keine überfällige Meldefrist.')
        : bad(`${n} überfällige Meldefrist(en).`)
    }
    case 'bewertungsweg_unzulaessig':
      // #1759: Mangel-Flag — `true` heißt „unzulässig". Ohne eigenen Zweig
      // fiele der Punkt in `unk()` und zeigte „nicht bestimmbar" statt des
      // Befundes, der die Ampel rot macht.
      if (v == null) return unk()
      return v ? bad('Der Bewertungsweg ist für diese Produktklasse nicht zulässig.')
        : ok('Bewertungsweg für die Produktklasse zulässig.')
    case 'fremdkomponenten_unbewertet': {
      // #1761: Liste der neu aufgenommenen oder angehobenen Fremdkomponenten
      // ohne Bewertung. `null` heißt „keine Komponentenliste zur SBOM" — dann
      // ist die Sorgfaltspflicht nicht belegbar, und `unk()` druckt den Satz
      // des offenen Punktes, der genau das sagt.
      if (v == null) return unk()
      const n = Array.isArray(v) ? v.length : (Number(v) || 0)
      return n === 0 ? ok('Neue und angehobene Fremdkomponenten sind bewertet.')
        : bad(`${n} ohne Bewertung: ${(Array.isArray(v) ? v : []).slice(0, 5).join(', ')}`)
    }
    // #1774: Widerspruch zwischen der Bewertung einer Fremdkomponente und dem
    // eigenen offenen Befund gegen sie. `null` heißt „keine Komponentenliste" —
    // dann ist nichts zu vergleichen, und `unk()` sagt das.
    case 'komponenten_befund_widerspruch': {
      if (v == null) return unk()
      const n = Array.isArray(v) ? v.length : (Number(v) || 0)
      return n === 0
        ? ok('Keine Bewertung widerspricht einem offenen Befund.')
        : bad(`${n} als „nicht relevant“ bewertet trotz offenem Befund: `
              + `${(Array.isArray(v) ? v : []).slice(0, 5).join(', ')}`)
    }
    case 'release_art_widersprueche': {
      if (v == null) return unk()
      // Ohne erklärte Art gibt es nichts abzugleichen. „Keine Widersprüche"
      // wäre hier eine Aussage über eine Erklärung, die niemand abgegeben hat.
      if (!detail.value?.vorgang?.release_art) {
        return { pill: 'fehlt', label: t('cra.releasesPanel.nichtBestimmbar'),
                 text: t('cra.releasesPanel.keineArtErklartOhneErklarungIstKeinA') }
      }
      const offene = punkte.filter((p: any) => p.typ === 'release_art')
      const n = Array.isArray(v) ? v.length : (Number(v) || 0)
      return n === 0
        ? ok('Die erklärte Art passt zu dem, was in der Akte steht.')
        : bad(offene.length ? offene.map((p: any) => p.titel).join(' · ')
                            : `${n} Widerspruch/Widersprüche zur erklärten Art.`)
    }
    case 'upstream_meldung_offen': {
      if (v == null) return unk()
      const n = Array.isArray(v) ? v.length : (Number(v) || 0)
      return n === 0
        ? ok('Eigene Funde in Fremdkomponenten sind deren Herstellern gemeldet.')
        : bad(`${n} ohne dokumentierte Meldung: `
              + `${(Array.isArray(v) ? v : []).slice(0, 5).join(', ')}`)
    }
    // #1762: Mangel-Kennzeichen — true heißt „fehlt", nicht „erfüllt".
    case 'update_zusagen_fehlen':
      if (v == null) return unk()
      return v ? bad('Update-Zusagen nicht vollständig dokumentiert.')
               : ok('Sicherheitsupdates kostenlos und über getrennten Kanal zugesagt.')
    case 'kaufhinweis_fehlt':
      if (v == null) return unk()
      return v ? bad('Kein Hinweis auf das Support-Ende beim Kauf.')
               : ok('Support-Ende ist vor dem Kauf zugänglich.')
    case 'aufbewahrungsfristen_unbestimmbar':
      if (v == null) return unk()
      return v ? bad('Aufbewahrungs-/Update-Fristen nicht bestimmbar — Bezugsdaten fehlen.')
               : ok('Aufbewahrungs- und Update-Fristen sind bestimmbar.')
    case 'marktaufsicht_versaeumt': {
      if (v == null) return unk()
      const n = Number(v) || 0
      return n === 0
        ? ok('Keine versäumte Frist gegenüber der Marktüberwachung.')
        : bad(`${n} versäumte Frist(en) gegenüber der Marktüberwachung.`)
    }
    case 'sicherheitstests_mangel': {
      // #1824: Liste der Mangel-IDs. Ein erklärter Verzicht steht als
      // `verzicht_erklaert` darin — er ist der eine Fall, in dem „offen" kein
      // Versäumnis meldet, sondern eine Entscheidung ausweist. Das muss der
      // Text sagen, sonst sucht der Anwender einen Fehler, den es nicht gibt.
      if (v == null) return unk()
      const ids: string[] = Array.isArray(v) ? v : []
      const st = detail.value?.gate?.release_befunde?.sicherheitstests || {}
      if (!ids.length) {
        // #2298: Belegt über die geprüfte Fassung? Dann sagen, welche.
        const fb = st?.fassung_beleg
        if (fb?.art === 'genau') return ok(t('cra.releasesPanel.testsBelegenFassung', { v0: fb.fassung }))
        if (fb?.art === 'vorab') return ok(t('cra.releasesPanel.testsBelegenVorab', { v0: fb.fassung }))
        return ok(t('cra.releasesPanel.testsBelegenStand'))
      }
      if (ids.includes('verzicht_erklaert') || ids.includes('verzicht_unvollstaendig')) {
        return bad('Auf eigene Sicherheitstests wird bewusst verzichtet'
          + (st?.verzicht?.review ? ` (Wiedervorlage ${st.verzicht.review})` : '')
          + t('cra.releasesPanel.ausgewiesenNichtErfullt'))
      }
      return bad(`${ids.length} Feststellung(en) zum regelmäßigen und wirksamen `
        + `Testen${st?.juengster ? `; jüngster Nachweis ${st.juengster}` : ''}.`)
    }
    case 'normen_widerspruch': {
      // #1884: Liste der Feststellungen zu Anhang V Nr. 6. Leer heißt: Die
      // Erklärung trifft eine Aussage und sie passt zum Bewertungsweg.
      if (v == null) return unk()
      const ids: string[] = Array.isArray(v) ? v : []
      const n = detail.value?.gate?.release_befunde?.normen || {}
      if (!ids.length) {
        return ok(n.keine_harmonisierten
          ? t('cra.releasesPanel.erklartKeineHarmonisiertenNormenAnge')
            + (n.anzahl ? `, ${n.anzahl} Spezifikation(en) genannt.` : '.')
          : `${n.anzahl || 0} Norm(en)/Spezifikation(en) genannt.`)
      }
      if (ids.includes('weg_verlangt_normen')) {
        return bad(`Bewertungsweg ${n.weg || ''} setzt angewandte Normen voraus, `
          + t('cra.releasesPanel.dieErklarungNenntKeine'))
      }
      return bad('Anhang V Nr. 6 trägt keine Aussage — weder „keine harmonisierten '
        + t('cra.releasesPanel.normenAngewandtNochGenannteSpezifika'))
    }
    case 'annex_vollstaendig':
      return v ? ok('Technische Dokumentation vollständig.') : bad('Annex-VII-Bausteine fehlen.')
    case 'doc_ausgestellt':
      return v ? ok('EU-Konformitätserklärung ausgestellt.') : bad('DoC nicht ausgestellt.')
    default:
      return unk()
  }
}

// ── Laden ────────────────────────────────────────────────────────────────
async function loadVersions() {
  try {
    const d = (await apiClient.get(`${base()}/versions`)).data || {}
    versions.value = d.versions || []; repo.value = d.repo || ''; provider.value = d.provider || ''
  } catch { /* optional — Version lässt sich auch tippen */ }
}

async function loadUmfeld() {
  await store.fetchReleases()
  try { await store.fetchCraReady() } catch { /* Phase-1-Zeile bleibt auf dem Listen-Stand */ }
  try {
    const k = await store.fetchReleaseKatalog()
    begruendungPflicht.value = k.begruendung_pflicht || []
  } catch { /* Katalog kommt auch mit dem Detail */ }
  await ladeArchiv()
}

/** Die geöffnete Version — auch dann, wenn es dafür noch keinen Vorgang gibt. */
const offeneVersion = computed(() => version.value)

/** Vorgang ausdrücklich anlegen und danach öffnen. */
async function anlegen() {
  const ver = (version.value || '').trim()
  if (!ver) return
  busy.value = true; err.value = ''
  try {
    await store.releaseAnlegen(ver)
    await store.fetchReleases()
    await oeffnen(ver)
    msg.value = `Vorgang für ${ver} angelegt.`
  } catch (e: any) {
    err.value = e?.response?.data?.error || t('cra.releasesPanel.vorgangKonnteNichtAngelegtWerden')
  } finally { busy.value = false }
}

async function oeffnen(v: string) {
  const ver = (v || '').trim()
  if (!ver) return
  busy.value = true; err.value = ''; msg.value = ''; zwOffen.value = false
  try {
    version.value = ver
    detail.value = await store.fetchReleaseDetail(ver)
    Object.keys(itemMsg).forEach(k => delete itemMsg[k])
    for (const it of detail.value.katalog || []) {
      const s = stand(it.id)
      form[it.id] = { status: s.status || 'offen', begruendung: s.begruendung || '' }
    }
    waForm.wert = detail.value.vorgang?.wesentliche_aenderung || ''
    waForm.grund = detail.value.vorgang?.wesentliche_aenderung_grund || ''
    artWahl.value = detail.value.vorgang?.release_art || ''
    artHinweis.value = ''
  } catch (e: any) {
    detail.value = null
    err.value = e?.response?.data?.error || t('cra.releasesPanel.vorgangKonnteNichtGeladenWerden')
  } finally { busy.value = false }
}

/** Nach jedem Schreibvorgang: Vorgang + Liste neu, damit Status und Ampel stimmen. */
async function nachSchreiben() {
  const v = version.value
  await store.fetchReleases()
  if (v) await oeffnen(v)
}

function fehler(e: any, fallback: string) {
  // Regelverletzungen kommen als 409 mit erklärendem Klartext — den zeigen wir
  // wörtlich. Eine eigene Formulierung wäre kürzer und falscher.
  return e?.response?.data?.error || fallback
}

// ── Schreiben: Checkliste ────────────────────────────────────────────────
async function speichereItem(id: string) {
  busy.value = true; delete itemMsg[id]
  try {
    await store.setReleaseChecklistItem(version.value, id,
      form[id].status, form[id].begruendung)
    detail.value = await store.fetchReleaseDetail(version.value)
  } catch (e: any) { itemMsg[id] = fehler(e, 'Speichern fehlgeschlagen.') }
  finally { busy.value = false }
}

function artLabel(key: string) {
  if (!key) return t('cra.releasesPanel.nichtErklart')
  const a = (detail.value?.arten || []).find((x: any) => x.key === key)
  return a?.label || key
}

/**
 * Art übernehmen — und die Kernfrage **vorbelegen, nicht beantworten**.
 *
 * Der Vorschlag landet im Formular, gespeichert wird er erst mit „Speichern"
 * an der Kernfrage. Eine bereits gegebene Antwort wird nicht überschrieben:
 * Sie ist die Aussage eines Menschen, und eine Einstufung darf sie nicht
 * stillschweigend ersetzen.
 */
async function speichereArt() {
  busy.value = true; delete itemMsg['release_art']; artHinweis.value = ''
  try {
    const res = await store.setReleaseArt(version.value, artWahl.value)
    detail.value = await store.fetchReleaseDetail(version.value)
    const v = res?.vorschlag || {}
    if (v.wert && !waForm.wert) {
      waForm.wert = v.wert
      waForm.grund = v.grund
      artHinweis.value = 'Die Kernfrage unten ist vorbelegt. Begründung prüfen, '
        + t('cra.releasesPanel.erganzenUndSpeichernBisDahinIstSieNi')
    } else if (v.wert) {
      artHinweis.value = 'Die Kernfrage ist bereits beantwortet und bleibt '
        + t('cra.releasesPanel.unverandert2')
    } else {
      artHinweis.value = 'Für ein Funktionsupdate gibt es keinen Vorschlag: Ob es '
        + t('cra.releasesPanel.wesentlichIstHangtDavonAbObSichFunkt')
        + t('cra.releasesPanel.andernDasBeurteiltNurWerDieAnderungK')
    }
  } catch (e: any) { itemMsg['release_art'] = fehler(e, 'Speichern fehlgeschlagen.') }
  finally { busy.value = false }
}

async function speichereWa() {
  busy.value = true; delete itemMsg['wesentliche_aenderung']
  try {
    await store.setWesentlicheAenderung(version.value, waForm.wert, waForm.grund)
    detail.value = await store.fetchReleaseDetail(version.value)
  } catch (e: any) { itemMsg['wesentliche_aenderung'] = fehler(e, 'Speichern fehlgeschlagen.') }
  finally { busy.value = false }
}

// ── Schreiben: Statusmaschine ────────────────────────────────────────────
async function lauf(fn: () => Promise<any>, ok: string) {
  busy.value = true; msg.value = ''; msgErr.value = false
  try {
    await fn()
    msg.value = ok
    await nachSchreiben()
  } catch (e: any) { msg.value = fehler(e, 'Aktion fehlgeschlagen.'); msgErr.value = true }
  finally { busy.value = false }
}

const einreichen = () => lauf(() => store.releaseEinreichen(version.value),
  'Zur Prüfung gegeben — der gerechnete Stand ist eingefroren.')
const freigeben = () => lauf(() => store.releaseFreigeben(version.value),
  'Release freigegeben.')
const veroeffentlichen = () => lauf(() => store.releaseVeroeffentlichen(version.value),
  'Als veröffentlicht vermerkt.')
const vwOffen = ref(false)
const vwGrund = ref('')

async function verwerfen() {
  await lauf(() => store.releaseVerwerfen(version.value, vwGrund.value),
             'Release verworfen — es bleibt in der Akte und ist wieder aufnehmbar.')
  if (!msgErr.value) { vwOffen.value = false; vwGrund.value = '' }
}

const wiederaufnehmen = () => lauf(
  () => store.releaseWiederaufnehmen(version.value),
  'Wieder als Entwurf aufgenommen — die Begründung des Verwerfens bleibt dokumentiert.')

async function zurueckweisen() {
  await lauf(() => store.releaseZurueckweisen(version.value, zwGrund.value), 'Zurückgewiesen.')
  if (!msgErr.value) { zwOffen.value = false; zwGrund.value = '' }
}

// ── Phase 1 schreiben ────────────────────────────────────────────────────
async function feststellen() {
  busy.value = true; p1Msg.value = ''; p1Err.value = false
  try {
    await store.craReadyFeststellen()
    await store.fetchCraReady()
    p1Msg.value = 'CRA-ready festgestellt.'
  } catch (e: any) { p1Msg.value = fehler(e, 'Feststellung fehlgeschlagen.'); p1Err.value = true }
  finally { busy.value = false }
}

async function entziehen() {
  busy.value = true; p1Msg.value = ''; p1Err.value = false
  try {
    await store.craReadyEntziehen(entzugGrund.value)
    await store.fetchCraReady()
    p1Msg.value = 'Feststellung entzogen.'
    entzugOffen.value = false; entzugGrund.value = ''
  } catch (e: any) { p1Msg.value = fehler(e, 'Entzug fehlgeschlagen.'); p1Err.value = true }
  finally { busy.value = false }
}

// ── Nachweis ─────────────────────────────────────────────────────────────
function oeffneBlob(data: Blob) {
  const url = URL.createObjectURL(data)
  window.open(url, '_blank', 'noopener'); setTimeout(() => URL.revokeObjectURL(url), 60000)
}

async function download(fmt: string) {
  try {
    const r = await apiClient.get(`${base()}/nachweis`, {
      params: { version: version.value || undefined, format: fmt }, responseType: 'blob' })
    oeffneBlob(r.data as Blob)
  } catch (e: any) { msg.value = fehler(e, 'Download fehlgeschlagen.'); msgErr.value = true }
}

async function downloadArchiv(id: number) {
  try {
    const r = await apiClient.get(`${base()}/nachweis/archiv/${id}/download`, { responseType: 'blob' })
    oeffneBlob(r.data as Blob)
  } catch { msg.value = 'Download fehlgeschlagen.'; msgErr.value = true }
}

async function archivieren() {
  if (!confirm(`Konformitätsnachweis für „${version.value}“ unveränderlich archivieren?`)) return
  busy.value = true; msg.value = ''; msgErr.value = false
  try {
    const r = await apiClient.post(`${base()}/nachweis/freigeben`, { version: version.value })
    msg.value = `Archiviert (SHA-256 ${String(r.data.sha256).slice(0, 12)}…).`
  } catch (e: any) {
    const d = e?.response?.data
    if (e?.response?.status === 428 && d?.error === 'release_rot') {
      if (confirm(t('cra.releasesPanel.releaseIstNICHTKonformOffenePunkteTr'))) {
        const r = await apiClient.post(`${base()}/nachweis/freigeben`,
          { version: version.value, confirm_rot: true })
        msg.value = `Bedingt archiviert (SHA-256 ${String(r.data.sha256).slice(0, 12)}…).`
      }
    } else { msg.value = fehler(e, 'Archivieren fehlgeschlagen.'); msgErr.value = true }
  } finally {
    busy.value = false
    await ladeArchiv()
  }
}

watch(() => props.projekt, async () => {
  detail.value = null; version.value = ''; err.value = ''; msg.value = ''; p1Msg.value = ''
  await loadVersions()
  await loadUmfeld()
  // Deep-Link ?tab=releases&version=… landet direkt im Vorgang.
  const ziel = (props.startVersion || '').trim()
  if (ziel) await oeffnen(ziel)
}, { immediate: true })

watch(() => props.startVersion, (v) => { if (v && v !== version.value) oeffnen(v) })
</script>

<style scoped>
.panel-header h3 { color: #1565c0; margin-bottom: 4px; }
.panel-header .sub { color: #607d8b; font-size: 13px; margin: 0; max-width: 820px; }
.form-card { background: #f5f8fc; border: 1px solid #cfd8e3; border-radius: 8px; padding: 16px; margin: 12px 0; }
h4 { color: #1565c0; margin: 0 0 6px; font-size: 14px; }
.hint-sub { font-size: 12px; color: #607d8b; margin: 4px 0 0; }
/* #1805: Herkunft des Stands — Hinweis, keine Warnung. */
.hint-sub.geerbt { font-style: italic; }
.hindernisse { margin: 10px 0 0; padding: 10px 12px 10px 28px; list-style: disc;
  background: #fff8e1; border: 1px solid #ffe082; border-radius: 6px; }
.hindernisse li { font-size: 13px; color: #5d4037; margin: 2px 0; }
.hindernisse .hint-sub { display: inline; margin: 0; }
.hindernisse .btn-link { margin-left: 6px; }
.hint-ok { color: #2e7d32; margin: 0; }
.muted { color: #90a4ae; }
/* #2038: Der Fehlerfall des Nachweis-Archivs muss sich vom leeren Archiv
   unterscheiden — sonst wäre der dritte Zustand unsichtbar. */
.archiv-hinweis { font-size: 12px; margin: 4px 0 0; }
.archiv-hinweis.warn { color: #ef6c00; font-weight: 600; }
.archiv-hinweis.muted { color: #90a4ae; font-style: italic; }
.alert { border-radius: 6px; padding: 8px 12px; font-size: 13px; margin: 8px 0 0; }
.alert-error { background: #ffebee; color: #c62828; border: 1px solid #ffcdd2; }
.alert-ok { background: #e8f5e9; color: #2e7d32; border: 1px solid #c8e6c9; }
.alert.inline { margin: 6px 0 0; }
.btn-link { background: none; border: none; color: #1565c0; cursor: pointer; padding: 0; font-size: 13px; }
.btn-mini { padding: 4px 10px; font-size: 12px; }
.actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-top: 8px; }
.actions .sep { flex: 1 1 0; min-width: 0; }
.ver-input { display: flex; gap: 8px; align-items: center; }
.ver-input input { padding: 6px 10px; border: 1px solid #cfd8e3; border-radius: 6px; min-width: 200px; }
.card-head { display: flex; gap: 16px; align-items: center; flex-wrap: wrap; justify-content: space-between; }
.grund-card label { display: block; font-size: 12px; color: #455a64; margin-bottom: 4px; }
textarea, select { width: 100%; max-width: 640px; padding: 6px 10px; border: 1px solid #cfd8e3;
  border-radius: 6px; font-size: 13px; font-family: inherit; box-sizing: border-box; }
select { max-width: 280px; }

/* Phase 1 — genau eine Zeile */
.phase1 {
  display: flex; align-items: center; gap: 10px; flex-wrap: nowrap;
  background: white; border: 1px solid #cfd8e3; border-left: 5px solid #9e9e9e;
  border-radius: 8px; padding: 8px 14px; margin: 12px 0; font-size: 13px; overflow: hidden;
}
.phase1.gruen { border-left-color: #2e7d32; }
.phase1.bedingt { border-left-color: #f57f17; }
.phase1.rot { border-left-color: #c62828; }
.phase1 .dot { width: 11px; height: 11px; border-radius: 50%; background: #9e9e9e; flex: none; }
.phase1.gruen .dot { background: #2e7d32; }
.phase1.bedingt .dot { background: #f57f17; }
.phase1.rot .dot { background: #c62828; }
.p1-label { color: #1a237e; flex: none; }
.p1-text { color: #455a64; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.p1-warn { color: #ef6c00; white-space: nowrap; flex: none; }
.p1-spacer { flex: 1 1 0; min-width: 8px; }
.phase1 button { flex: none; white-space: nowrap; }
.grund-card { margin-top: 0; }

/* Ampel des Vorgangs — wie im bisherigen Release-Check */
.ampel-card { display: flex; flex-direction: column; gap: 8px; border-left: 5px solid #9e9e9e; }
.ampel-card.gruen { border-left-color: #2e7d32; }
.ampel-card.bedingt { border-left-color: #f57f17; }
.ampel-card.rot { border-left-color: #c62828; }
.ampel-top { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.ampel-top strong { font-size: 15px; color: #1a237e; }
.ampel-top .pct { color: #607d8b; font-size: 13px; }
.ampel-card .dot { width: 13px; height: 13px; border-radius: 50%; background: #9e9e9e; }
.ampel-card.gruen .dot { background: #2e7d32; }
.ampel-card.bedingt .dot { background: #f57f17; }
.ampel-card.rot .dot { background: #c62828; }
.counts { display: flex; gap: 10px; flex-wrap: wrap; font-size: 12.5px; }
.counts span { padding: 2px 9px; border-radius: 10px; background: #eceff1; color: #455a64; }
.counts .ok { background: #e8f5e9; color: #2e7d32; }
.counts .warn { background: #fff8e1; color: #ef6c00; }
.counts .bad { background: #ffebee; color: #c62828; }
.rejected { background: #ffebee; color: #c62828; border-radius: 6px; padding: 8px 12px; font-size: 13px; }

/* Status-Pillen wie im Dokumenten-Register */
.status-pill { padding: 2px 10px; border-radius: 12px; font-size: 11px; font-weight: 600;
  background: #eceff1; color: #607d8b; white-space: nowrap; }
.status-pill.entwurf, .status-pill.offen, .status-pill.fehlt { background: #eceff1; color: #607d8b; }
.status-pill.in_pruefung { background: #fff8e1; color: #e65100; }
.status-pill.zurueckgewiesen, .status-pill.rot { background: #ffebee; color: #c62828; }
.status-pill.freigegeben, .status-pill.erledigt, .status-pill.gruen { background: #e8f5e9; color: #2e7d32; }
.status-pill.veroeffentlicht, .status-pill.nicht_anwendbar { background: #e3f2fd; color: #1565c0; }
.status-pill.bedingt { background: #fff8e1; color: #ef6c00; }

/* Die drei Arten unterscheiden sich durch Gruppenüberschrift + Badge-Text,
   nicht durch Farbe: Farbe bleibt dem Erfüllungsgrad vorbehalten (#1727). */
.badge { font-size: 10.5px; font-weight: 600; letter-spacing: .3px; padding: 2px 8px;
  border-radius: 4px; background: #eceff1; color: #455a64; border: 1px solid #cfd8e3;
  white-space: nowrap; }
.badge.art { min-width: 104px; text-align: center; }
.badge.soft { font-weight: 500; background: white; }

/* Release-Liste */
ul.rel-list, ul.check-list, ul.offen, ul.archiv { list-style: none; padding: 0; margin: 8px 0 0; }
ul.rel-list li { display: flex; gap: 10px; align-items: center; flex-wrap: wrap;
  padding: 7px 8px; border-bottom: 1px solid #e6ecf3; cursor: pointer; border-radius: 6px; }
ul.rel-list li:last-child { border-bottom: none; }
ul.rel-list li:hover { background: #eaf2fb; }
ul.rel-list li.active { background: #e3f2fd; }
.rl-ver { min-width: 92px; color: #1a237e; }
.rl-meta { font-size: 12px; color: #607d8b; flex: 1; }

/* Checkliste */
ul.check-list li { padding: 10px 0; border-bottom: 1px solid #e6ecf3; }
ul.check-list li:last-child { border-bottom: none; }
ul.check-list li.computed { opacity: .96; }
.ci-head { display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; }
.ci-label { font-weight: 600; color: #263238; font-size: 13px; }
.ci-ref { font-size: 11px; color: #78909c; }
.ci-text { font-size: 12px; color: #546e7a; margin: 4px 0 6px; max-width: 820px; }
.ci-computed { display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap;
  background: white; border: 1px dashed #cfd8e3; border-radius: 6px; padding: 6px 10px; }
.ci-computed-text { font-size: 12.5px; color: #455a64; }
.ci-lock { font-size: 11px; color: #90a4ae; margin-left: auto; white-space: nowrap; }
.ci-form { display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }
.ci-readonly { display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; }

ul.offen li { display: flex; gap: 10px; align-items: baseline; padding: 6px 0;
  border-bottom: 1px solid #e6ecf3; }
ul.offen li:last-child { border-bottom: none; }
ul.offen .typ { font-size: 10.5px; color: #607d8b; min-width: 96px; text-transform: uppercase;
  letter-spacing: .4px; }
ul.offen .txt { flex: 1; }
ul.archiv li { display: flex; gap: 10px; align-items: baseline; padding: 5px 0; }

/* #1793: Wahl der Release-Art — eine Zeile je Art, Erklärung darunter. */
.art-wahl { display: flex; flex-direction: column; gap: .4rem; margin: .5rem 0 .6rem; }
.art-option {
  display: grid; grid-template-columns: auto 1fr; gap: .1rem .5rem;
  align-items: start; padding: .45rem .6rem; border: 1px solid var(--border, #d5dee6);
  border-radius: 6px; cursor: pointer;
}
.art-option.gewaehlt { border-color: #00a3c4; background: rgba(0, 163, 196, .07); }
.art-option input { margin-top: .2rem; }
.art-label { font-weight: 600; }
.art-erklaerung { grid-column: 2; font-size: .82rem; opacity: .8; }
.art-wahl .btn-mini { align-self: flex-start; }
.art-hinweis { margin-top: .4rem; }
</style>
