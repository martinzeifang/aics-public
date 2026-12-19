<template>
  <div class="konf-panel">
    <div class="panel-header">
      <h3>{{ $t('cra.konformitaetPanel.artAnnexVIIIKonformitatsbewertungDoC') }}</h3>
      <p class="sub">{{ $t('cra.konformitaetPanel.bewertungswegModulABCHEUCCNBKennnumm') }}</p>
    </div>

    <FehlerHinweis :text="store.error" @close="store.error = ''" />

    <div class="form-card">
      <div class="form-row">
        <label>{{ $t('cra.konformitaetPanel.bewertungsweg') }}</label>
        <select v-model="form.bewertungsweg">
          <option v-for="w in store.wege" :key="w" :value="w">{{ wegLabel(w) }}</option>
        </select>
      </div>
      <div class="form-row">
        <label>Nachweis-Checkliste (Modul {{ form.bewertungsweg }})</label>
        <div class="checkliste">
          <label v-for="n in sollNachweise" :key="n" class="check-item">
            <input type="checkbox" v-model="form.checkliste[n]" /> {{ nachweisLabel(n) }}
          </label>
        </div>
      </div>
      <div class="form-row">
        <label>{{ $t('cra.konformitaetPanel.notifiedBodyKennnummer') }}</label>
        <input v-model="form.nb_kennnummer" placeholder="z.B. 0123" />
      </div>
      <div class="form-row" v-if="form.bewertungsweg === 'EUCC'">
        <label>{{ $t('cra.konformitaetPanel.eUCCLevel') }}</label>
        <input v-model="form.eucc_level" placeholder="z.B. EAL4+" />
      </div>
      <div class="form-row">
        <label>{{ $t('cra.konformitaetPanel.cEStatus') }}</label>
        <select v-model="form.ce_status">
          <option v-for="s in store.ceStatus" :key="s" :value="s">{{ ceLabel(s) }}</option>
        </select>
      </div>
      <!-- #1805: Der Haken trägt Freigabe, DoC und CE — und er gilt für das
           PRODUKT, nicht je Release. Ohne diesen Satz suchte der Anwender ihn
           im Release-Vorgang, wo es ihn nie gab. -->
      <div class="form-row">
        <label class="check-item">
          <input type="checkbox" v-model="form.bewertung_abgeschlossen" />
          {{ $t('cra.konformitaetPanel.bewertungswegAbgeschlossen') }}
        </label>
        <p class="hint small">{{ $t('cra.konformitaetPanel.giltFurDasProduktJedesReleaseUbernim') }} <strong>{{ $t('cra.konformitaetPanel.kein') }}</strong> {{ $t('cra.konformitaetPanel.releaseEinreichenOderFreigebenUndKei') }}</p>
      </div>
      <button class="btn-primary" @click="save">{{ $t('common.save') }}</button>
    </div>

    <!-- #1824: Anhang I Teil II Nr. 3 — „regelmäßig und wirksam testen".
         Hier und nicht am Release: Eine Teststrategie wird nicht je Release neu
         gewählt, und eine zweite Eingabestelle wäre die Falle aus #1805. -->
    <div class="form-card tests">
      <h4>{{ $t('cra.konformitaetPanel.sicherheitstestsAnhangITeilIINr') }}</h4>
      <p class="hint">{{ $t('cra.konformitaetPanel.dieVerordnungVerlangtDieSicherheitDe') }}
        <strong>{{ $t('cra.konformitaetPanel.regelmassigUndWirksam') }}</strong> {{ $t('cra.konformitaetPanel.zuTestenUndZuUberprufenDieBerichteDa') }} <em>womit</em> {{ $t('cra.konformitaetPanel.sieDiePflichtBelegen') }}</p>
      <div class="form-row">
        <label>{{ $t('cra.konformitaetPanel.womitWirdDiePflichtBelegt') }}</label>
        <select v-model="testForm.testnachweis_art">
          <option value="">{{ $t('cra.konformitaetPanel.nichtFestgelegt') }}</option>
          <option v-for="a in store.testArten" :key="a.wert" :value="a.wert">
            {{ a.label }}
          </option>
        </select>
      </div>

      <!-- Nur beim Verzicht: Begründung und Wiedervorlage sind dann Pflicht. -->
      <template v-if="testForm.testnachweis_art === 'kein_test'">
        <p class="hint warn">{{ $t('cra.konformitaetPanel.derVerzichtSchliesstDiesenPunkt') }}
          <strong>{{ $t('cra.konformitaetPanel.nicht') }}</strong>{{ $t('cra.konformitaetPanel.anhangNbspITeilNbspIINrNbspIstDannNi') }}</p>
        <div class="form-row">
          <label>{{ $t('cra.konformitaetPanel.begrundungMindestensV0Zeichen', { v0: store.testRegeln.min_begruendung }) }}</label>
          <textarea v-model="testForm.test_verzicht_begruendung" rows="3"
                    :placeholder="$t('cra.konformitaetPanel.warumWirdAufEigeneSicherheitstestsVe')"></textarea>
          <p class="hint small">{{ $t('cra.konformitaetPanel.v0Zeichen', { v0: testForm.test_verzicht_begruendung.trim().length }) }}</p>
        </div>
        <div class="form-row">
          <label>{{ $t('cra.konformitaetPanel.wiedervorlageWannWirdDieEntscheidung') }}</label>
          <input type="date" v-model="testForm.test_verzicht_review" />
          <p class="hint small">{{ $t('cra.konformitaetPanel.einVerzichtOhneAblaufdatumIstEineDau', { v0: reviewVorschlag }) }}</p>
        </div>
      </template>

      <button class="btn-primary" @click="saveTests">{{ $t('cra.konformitaetPanel.sicherheitstestsSpeichern') }}</button>

      <!-- Der gerechnete Stand, nicht eine zweite Rechnung im Browser. -->
      <div v-if="testBefund.art !== undefined" class="tests-stand">
        <h5>{{ $t('cra.konformitaetPanel.stand') }}</h5>
        <p class="hint">
          {{ $t('cra.konformitaetPanel.nachweiseInDerAkte') }} <strong>{{ testBefund.nachweis_count || 0 }}</strong>
          <template v-if="testBefund.juengster">
            {{ $t('cra.konformitaetPanel.jungsterVom') }} <strong>{{ testBefund.juengster }}</strong>
            {{ $t('cra.konformitaetPanel.v0TageAlt', { v0: testBefund.alter_tage }) }}
          </template>
          <template v-if="testBefund.bezug">
            {{ $t('cra.konformitaetPanel.letzteFunktionsanderungV0', { v0: testBefund.bezug }) }}
          </template>
        </p>
        <ul v-if="(testBefund.nachweise || []).length" class="nachweis-liste">
          <li v-for="(n, i) in testBefund.nachweise" :key="i">
            {{ n.quelle }} {{ n.label }}<span v-if="n.datum"> — {{ n.datum }}</span>
            <!-- #2298: geprüfte Fassung je Nachweis; Firmen-Nachweise kennen nur ein Datum -->
            <span v-if="n.ref" class="fassung">
              · {{ $t('cra.konformitaetPanel.gepruefteFassung') }}
              <input v-model="fassungen[n.ref]" class="fassung-feld" maxlength="60"
                     :placeholder="$t('cra.konformitaetPanel.fassungZBeispiel')"
                     :aria-label="$t('cra.konformitaetPanel.gepruefteFassung')" />
              <button v-if="(fassungen[n.ref] ?? '') !== (n.fassung || '')" class="btn-link"
                      @click="saveFassung(n.ref)">{{ $t('cra.konformitaetPanel.fassungSpeichern') }}</button>
            </span>
            <span v-else class="small"> · {{ $t('cra.konformitaetPanel.nurDatum') }}</span>
          </li>
        </ul>
        <p class="hint small">{{ $t('cra.konformitaetPanel.fassungHinweis') }}</p>
        <p v-if="testBefund.fassung_beleg" class="hint ok">
          {{ testBefund.fassung_beleg.art === 'genau'
            ? $t('cra.konformitaetPanel.fassungBelegtGenau', { v0: testBefund.fassung_beleg.fassung })
            : $t('cra.konformitaetPanel.fassungBelegtVorab', { v0: testBefund.fassung_beleg.fassung }) }}
        </p>
        <p v-if="!(testBefund.maengel || []).length" class="hint ok">
          {{ $t('cra.konformitaetPanel.keineFeststellungen') }}
        </p>
        <ul v-else class="mangel-liste">
          <li v-for="m in testBefund.maengel" :key="m.id"
              :class="m.wirkung === 'rot' ? 'rot' : 'bedingt'">
            {{ m.text }} <span class="small">— {{ m.hinweis }}</span>
          </li>
        </ul>
        <p v-if="testBefund.offene_befunde" class="hint small">
          {{ $t('cra.konformitaetPanel.v0SchwereROffeneRBefundEAusTestberic', { v0: testBefund.offene_befunde }) }}
        </p>
      </div>
    </div>

    <!-- #1886/#1887: Das Anhang-V-Formular liegt in einer eigenen Komponente
         und steht auch im Releases-Tab — dort mit gebundener Version. Zwei
         Eingabemasken für dieselbe Erklärung wären die Falle aus #1805: Welche
         gilt, wüsste hinterher niemand. Hier ohne `release`, also auf dem
         Produkt-Datensatz; ein Release-Vorgang erbt diesen Stand bis auf
         Version, Gegenstand und Datum (`NICHT_GEERBTE_DOC_FELDER`). -->
    <KonformitaetserklaerungForm
      ref="docForm"
      :projekt="projekt"
      :bewertung-abgeschlossen="form.bewertung_abgeschlossen"
      @assistent="oeffneAssistent"
      @ausgestellt="load" />

    <!-- #1887: Der Assistent kann sein Ergebnis jetzt in das Formular
         übernehmen — und zwar nur die Prosafelder, die der Server freigibt. -->
    <DocAssistentModal v-if="assistentOffen" :projekt="projekt"
                       :release="assistentRelease"
                       @uebernehmen="(f: any) => docForm?.uebernehmeAusKi(f)"
                       @close="assistentOffen = false" />
    <p class="hint small">
      {{ $t('cra.konformitaetPanel.imTagesgeschaftWirdDieErklarungJeRel') }}
      <button class="btn-link" @click="$emit('goto', 'releases')">
        {{ $t('cra.konformitaetPanel.zuDenReleaseVorgangen') }}
      </button>
    </p>

    <!-- #1671: CE-Kennzeichnung (Modul A: Hersteller bringt selbst an) -->
    <div class="form-card ce">
      <h4>{{ $t('cra.konformitaetPanel.cEKennzeichnung') }}</h4>
      <p class="hint">{{ $t('cra.konformitaetPanel.beiModulASelbstbewertungBringstDuDas') }}</p>
      <div class="ce-logo-row">
        <div class="ce-preview" v-html="CE_SVG"></div>
        <div>
          <button class="btn-secondary" @click="downloadCeLogo">{{ $t('cra.konformitaetPanel.cELogoSVGHerunterladen') }}</button>
          <p class="hint small">{{ $t('cra.konformitaetPanel.referenzdarstellungBeimSkalierenProp') }}</p>
        </div>
      </div>
      <ul class="ce-check">
        <li>{{ $t('cra.konformitaetPanel.eUKonformitatserklarungAusgestelltVo') }}</li>
        <li>{{ $t('cra.konformitaetPanel.cEAmProduktBzwFallsNichtMoglichAufVe') }}</li>
        <li>{{ $t('cra.konformitaetPanel.mindesthoheNbspMmProportionenGewahrt') }}</li>
        <li>{{ $t('cra.konformitaetPanel.beiSoftwareZNbspBImInfoUberDialogUnd') }}</li>
      </ul>
      <div class="form-row">
        <label>{{ $t('cra.konformitaetPanel.angebrachtAm') }}</label>
        <input type="date" v-model="form.ce_angebracht_am" />
      </div>
      <div class="form-row">
        <label>{{ $t('cra.konformitaetPanel.ortDerAnbringung') }}</label>
        <input v-model="form.ce_ort" placeholder="z. B. Info-Dialog, Handbuch S. 1, Verpackung" />
      </div>
      <div class="form-row">
        <label>{{ $t('cra.konformitaetPanel.nachweisBemerkung') }}</label>
        <textarea v-model="form.ce_nachweis" rows="2" :placeholder="$t('cra.konformitaetPanel.belegScreenshotReferenzVerantwortlic')"></textarea>
      </div>
      <button class="btn-primary" @click="save">{{ $t('cra.konformitaetPanel.cEKennzeichnungSpeichern') }}</button>
    </div>

    <!-- #1763: Die wesentliche Änderung war ZWEIMAL gebaut — hier mit eigenem
         Formular und eigener Begründung, und im Release-Vorgang (#1755), wo sie
         seit v8.0.0 wirklich etwas auslöst (Einfrieren des Vorstands, vier
         Neubewertungs-Punkte, rote Ampel). Zwei Eingabestellen für dieselbe
         Frage bedeuten zwei Begründungen und zwei Audit-Spuren; welche im
         Nachweis gilt, wäre nicht mehr zu sagen. Hier steht deshalb nur noch
         der Stand mit dem Weg dorthin. -->
    <div class="form-card release">
      <h4>{{ $t('cra.konformitaetPanel.wesentlicheAnderungArtNr') }}</h4>
      <p class="hint">{{ $t('cra.konformitaetPanel.aktuelleVersion') }} <strong>{{ releaseStore.release.aktuelle_version || 'v1.0' }}</strong></p>
      <p class="hint">
        {{ $t('cra.konformitaetPanel.erfasstWirdDieWesentlicheAnderungImR') }}
      </p>
      <button class="btn-secondary" @click="$emit('goto', 'releases')">
        {{ $t('cra.konformitaetPanel.imReleaseVorgangErfassen') }}
      </button>
      <div v-if="releaseStore.snapshots.length" class="snapshots">
        <h5>{{ $t('cra.konformitaetPanel.eingefroreneVorgangerVersionen') }}</h5>
        <ul>
          <li v-for="s in releaseStore.snapshots" :key="s.id">
            {{ s.version }} — {{ s.grund }} ({{ (s.eingefroren_am || '').slice(0, 10) }})
          </li>
        </ul>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import { useCraKonformitaetStore } from '../../stores/craKonformitaet'
import { useCraReleaseStore } from '../../stores/craRelease'
import { useCraStore } from '../../stores/cra'
import FehlerHinweis from '../../components/shared/FehlerHinweis.vue'
import KonformitaetserklaerungForm from '../../components/cra/KonformitaetserklaerungForm.vue'
import DocAssistentModal from '../../components/cra/DocAssistentModal.vue'
import { t } from '../../i18n'

const props = defineProps<{ projekt: string }>()
const store = useCraKonformitaetStore()
// Nur lesend: Hersteller und Produkt stehen schon in den Projekt-Stammdaten und
// werden für die Erklärung vorbelegt, statt sie zweimal erfassen zu lassen.
defineEmits<{ (e: 'goto', ziel: string): void }>()
const craStore = useCraStore()
const releaseStore = useCraReleaseStore()
// #1763: Formular, Reassess-Haken und `doSubstantialMod` sind hier entfallen —
// die wesentliche Änderung wird im Release-Vorgang erfasst (#1755). Der Store
// behält seine Funktionen; sie werden nur von dieser Ansicht nicht mehr
// aufgerufen.

const form = ref<any>({ bewertungsweg: 'A', checkliste: {}, nb_kennnummer: '',
  eucc_level: '', ce_status: 'offen', bewertung_abgeschlossen: false,
  ce_ort: '', ce_angebracht_am: '', ce_nachweis: '' })
// #1886/#1887: Die Anhang-V-Felder liegen in `KonformitaetserklaerungForm`.
// Sie standen hier und im Releases-Tab wäre eine zweite Maske entstanden —
// die Falle aus #1805. Mit der Komponente ist auch die zweite Pflichtfeld-
// Liste weg: Maßgeblich ist `doc_export.ANHANG_V` im Server.

// Der KI-Assistent für die Erklärung. Er lag bis v8.2.2 im Assistenten-Tab und
// konnte das Formular **nicht erreichen** (#1887) — sein Ergebnis wurde als
// Dokument gespeichert, die Felder blieben leer.
const assistentOffen = ref(false)
const assistentRelease = ref('')
const docForm = ref<any>(null)
function oeffneAssistent(release: string) {
  assistentRelease.value = String(release || '')
  assistentOffen.value = true
}

// #1824: Sicherheitstests. Eigenes Formular und eigener Endpunkt — Person und
// Zeitpunkt des Verzichts stempelt der Server (siehe put_sicherheitstests).
const testForm = ref({ testnachweis_art: '', test_verzicht_begruendung: '',
                       test_verzicht_review: '' })
const testBefund = computed<any>(() => store.testBefund || {})
// #2298: Eingabe je Nachweis, vorbelegt aus dem Befund. Gespeichert wird je
// Zeile über den eigenen Endpunkt — der Server prüft, dass der Nachweis zu
// diesem Projekt gehört.
const fassungen = ref<Record<string, string>>({})
watch(() => testBefund.value.nachweise, (liste: any[] | undefined) => {
  const neu: Record<string, string> = {}
  for (const n of liste || []) if (n.ref) neu[n.ref] = n.fassung || ''
  fassungen.value = neu
}, { immediate: true })
async function saveFassung(ref_: string) {
  await store.saveTestFassung(props.projekt, ref_, fassungen.value[ref_] || '')
}
const reviewVorschlag = computed(() => {
  const d = new Date()
  d.setMonth(d.getMonth() + 12)
  return d.toISOString().slice(0, 10)
})

async function saveTests() {
  if (testForm.value.testnachweis_art === 'kein_test'
      && !testForm.value.test_verzicht_review) {
    // Vorbelegen statt den Anwender raten lassen; verlangt wird es ohnehin
    // serverseitig.
    testForm.value.test_verzicht_review = reviewVorschlag.value
  }
  if (await store.saveSicherheitstests(props.projekt, { ...testForm.value })) {
    loadTestsFromRecord()
  }
}

function loadTestsFromRecord() {
  const r = store.record as any
  testForm.value = {
    testnachweis_art: r?.testnachweis_art || '',
    test_verzicht_begruendung: r?.test_verzicht_begruendung || '',
    test_verzicht_review: (r?.test_verzicht_review || '').slice(0, 10),
  }
}


const sollNachweise = computed(() => store.checkliste[form.value.bewertungsweg] || [])

function wegLabel(w: string) {
  return ({ A: t('cra.konformitaetPanel.modulASelbstbewertung'), 'B+C': t('cra.konformitaetPanel.modulBCBaumusterprufung'),
    H: t('cra.konformitaetPanel.modulHUmfassendesQM'), EUCC: t('cra.konformitaetPanel.eUCCZertifizierung') } as Record<string, string>)[w] || w
}
function ceLabel(s: string) {
  return ({ offen: t('common.offen'),
    in_bewertung: t('cra.konformitaetPanel.inBewertung'),
    bewertung_abgeschlossen: t('cra.konformitaetPanel.bewertungswegAbgeschlossen'),
    doc_ausgestellt: t('cra.konformitaetPanel.doCAusgestellt'),
    ce_angebracht: t('cra.konformitaetPanel.cEAngebracht') } as Record<string, string>)[s] || s
}
function nachweisLabel(n: string) {
  return n.replace(/_/g, ' ')
}

function loadFromRecord() {
  const r = store.record as any
  if (r && r.bewertungsweg) {
    form.value = {
      bewertungsweg: r.bewertungsweg, checkliste: { ...(r.checkliste || {}) },
      nb_kennnummer: r.nb_kennnummer || '', eucc_level: r.eucc_level || '',
      ce_status: r.ce_status || 'offen',
      bewertung_abgeschlossen: !!r.bewertung_abgeschlossen,
      ce_ort: r.ce_ort || '', ce_angebracht_am: (r.ce_angebracht_am || '').slice(0, 10),
      ce_nachweis: r.ce_nachweis || '',
    }
  }
}


// #1671: konformes CE-Logo als SVG herunterladen (Proportionen nach Reg. (EG) 765/2008).
// #1671/#1758: Proportionen nach Verordnung (EG) Nr. 765/2008, Anhang II.
// EINE Quelle: identisch zu `cra/assets/ce_kennzeichen.svg`; ein Test hält
// beide zusammen. Der Mittelbalken des E ist ein eigenes Element — im
// selben Pfad hebt ihn die Füllregel im Überlappungsbereich auf, und in
// der ersten Fassung stand er zudem frei in der Luft (kein E).
const CE_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 228 128" width="228" height="128">
<g fill="#000">
  <path d="M64 8 A56 56 0 1 0 64 120 A56 56 0 0 0 112 92 L96 83 A38 38 0 1 1 96 45 L112 36 A56 56 0 0 0 64 8 Z"/>
  <path d="M172 8 A56 56 0 1 0 172 120 A56 56 0 0 0 220 92 L204 83 A38 38 0 1 1 204 45 L220 36 A56 56 0 0 0 172 8 Z"/>
  <rect x="130" y="55" width="66" height="18"/>
</g>
</svg>`
function downloadCeLogo() {
  const blob = new Blob([CE_SVG], { type: 'image/svg+xml' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = 'CE-Kennzeichen.svg'; a.click()
  setTimeout(() => URL.revokeObjectURL(url), 10000)
}

async function save() {
  await store.save(props.projekt, { ...form.value })
  loadFromRecord()
}

async function load() {
  await store.fetch(props.projekt)
  loadFromRecord()
  loadTestsFromRecord()
  await store.fetchSicherheitstests(props.projekt)
  await releaseStore.fetch(props.projekt)
}

onMounted(async () => { await store.fetchConstants(); await load() })
watch(() => props.projekt, load)
</script>

<style scoped>
.panel-header h3 { color: #1565c0; margin-bottom: 4px; }
.panel-header .sub { color: #607d8b; font-size: 13px; }
.form-card { background: #f5f8fc; border: 1px solid #cfd8e3; border-radius: 8px; padding: 16px; margin: 12px 0; }
.form-row { display: flex; flex-direction: column; margin-bottom: 8px; }
.form-row label { font-size: 12px; color: #455a64; margin-bottom: 2px; }
.checkliste { display: flex; flex-direction: column; gap: 4px; }
.check-item { flex-direction: row; align-items: center; gap: 6px; }
.hint.warn { color: #c62828; }
.hint.ok { color: #2e7d32; }
.btn-primary:disabled { opacity: 0.5; cursor: not-allowed; }
.reassess { margin: 6px 0 0 18px; font-size: 12px; }
.reassess .offen { color: #c62828; font-weight: 600; }
.reassess .ok { color: #2e7d32; }
.snapshots { margin-top: 10px; font-size: 12px; }
.snapshots h5 { margin: 4px 0; color: #455a64; }
/* #1671: CE-Kennzeichnung */
.ce-logo-row { display: flex; gap: 16px; align-items: center; margin: 8px 0; }
.ce-preview { width: 72px; flex: 0 0 72px; }
.ce-preview :deep(svg) { width: 72px; height: auto; }
.ce-check { margin: 8px 0 12px 18px; font-size: 12px; color: #455a64; }
.ce-check li { margin: 2px 0; }
.hint.small { font-size: 11px; }
/* #1753: Anhang-V-Abschnitte in der Erklärung */
/* #1824: Sicherheitstests */
.tests-stand { margin-top: 12px; border-top: 1px solid #cfd8e3; padding-top: 8px; }
.tests-stand h5 { margin: 0 0 4px; color: #455a64; font-size: 13px; }
.nachweis-liste, .mangel-liste { margin: 4px 0 8px 18px; font-size: 12px; }
.nachweis-liste li, .mangel-liste li { margin: 2px 0; }
.fassung-feld { width: 9rem; font-size: 12px; padding: 1px 4px; }
.mangel-liste li.rot { color: #c62828; font-weight: 600; }
.mangel-liste li.bedingt { color: #ef6c00; }
.mangel-liste .small { font-weight: 400; color: #455a64; }
.doc h5 { margin: 14px 0 4px; color: #1565c0; font-size: 13px; }
.doc h5 .small { color: #607d8b; font-weight: 400; font-size: 11px; }
</style>
