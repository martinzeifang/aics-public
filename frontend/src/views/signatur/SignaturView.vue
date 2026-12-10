<template>
  <div class="signatur-view">
    <header class="sv-kopf">
      <div>
        <h1>{{ $t('signatur.titel') }}</h1>
        <p class="sv-untertitel">{{ $t('signatur.untertitel') }}</p>
      </div>
      <!-- #2217: Wer einrichten darf, findet den Weg von hier aus. -->
      <router-link v-if="darfVerwalten" to="/admin/signatur" class="btn-sekundaer sv-einrichten"
                   data-testid="sv-einrichten">
        {{ $t('signatur.aktion.einrichten') }}
      </router-link>
    </header>

    <!-- Im offenen Detail stehen die Meldungen im Dialog — hier lägen sie hinter dem Overlay. -->
    <template v-if="!detail">
      <FehlerHinweis :text="store.fehler" art="fehler" @close="store.fehler = ''" />
      <FehlerHinweis :text="erfolg" art="erfolg" @close="erfolg = ''" />
    </template>

    <section class="sv-aktionen">
      <button class="btn-primary" @click="zeigeNeu = !zeigeNeu">
        + {{ $t('signatur.neu') }}
      </button>
      <button class="btn-sekundaer" @click="zeigeVerify = !zeigeVerify">
        🔎 {{ $t('signatur.verifikation.titel') }}
      </button>
      <!-- #2228: „Meine Unterschrift" — einmal wählen, in jedem Dokument verwenden. -->
      <template v-if="darfSignieren">
        <button class="btn-sekundaer" data-testid="sv-meine" @click="zeigeMeine = true">
          ✍️ {{ $t('signatur.unterschreiben.meineVerwalten') }}
        </button>
        <img v-if="meine?.vorhanden" :src="'data:image/png;base64,' + meine.png_b64" alt=""
             class="sv-meine-bild" data-testid="sv-meine-bild" />
        <button v-if="meine?.vorhanden" class="btn-klein btn-gefahr" data-testid="sv-meine-loeschen"
                @click="meineLoeschen">
          {{ $t('signatur.unterschreiben.meineLoeschen') }}
        </button>
      </template>
    </section>

    <!-- Neuer Vorgang -->
    <section v-if="zeigeNeu" class="sv-form">
      <div class="sv-feld">
        <label>{{ $t('signatur.hochladen') }}</label>
        <input type="file" accept="application/pdf" @change="neuDatei = dateiVon($event)" />
      </div>
      <div class="sv-feld">
        <label>{{ $t('signatur.titelFeld') }}</label>
        <input v-model="neuTitel" type="text" />
      </div>
      <div class="sv-feld">
        <label>{{ $t('signatur.stufe') }}</label>
        <!-- Nur, was ein verfügbarer Anbieter kann (Katalog vom Server) — sonst
             entstünde ein Vorgang, der sich nie signieren lässt. -->
        <select v-model="neuStufe" data-testid="sv-stufe">
          <option v-for="s in STUFEN" :key="s" :value="s" :disabled="!stufeMoeglich(s)">
            {{ $t('signatur.stufen.' + s) }}{{ stufeMoeglich(s) ? '' : ' — ' + $t('signatur.stufeNichtEingerichtet') }}
          </option>
        </select>
        <p v-if="eineStufeFehlt" class="sv-hinweis" data-testid="sv-stufe-hinweis">
          {{ $t('signatur.stufeHinweis') }}
        </p>
      </div>
      <div class="sv-feld">
        <label>{{ $t('signatur.anbieter') }}</label>
        <select v-model="neuAnbieter" data-testid="sv-anbieter">
          <option value="">{{ $t('signatur.anbieterAuto') }}</option>
          <option v-for="a in anbieterFuerStufe" :key="a.name" :value="a.name">
            {{ a.anzeigename || a.name }}
          </option>
        </select>
      </div>
      <div class="sv-form-aktionen">
        <button class="btn-primary" :disabled="!neuDatei || !neuTitel || !stufeMoeglich(neuStufe)"
                @click="anlegen">
          {{ $t('signatur.anlegen') }}
        </button>
        <button class="btn-sekundaer" @click="zeigeNeu = false">
          {{ $t('signatur.abbrechen') }}
        </button>
      </div>
    </section>

    <!-- Liste -->
    <section class="sv-liste">
      <p v-if="!store.vorgaenge.length" class="sv-leer">{{ $t('signatur.liste.leer') }}</p>
      <table v-else class="sv-tabelle">
        <thead>
          <tr>
            <th>{{ $t('signatur.liste.titel') }}</th>
            <th>{{ $t('signatur.liste.stufe') }}</th>
            <th>{{ $t('signatur.liste.status') }}</th>
            <th>{{ $t('signatur.liste.anbieter') }}</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="v in store.vorgaenge" :key="v.id" :data-vorgang="v.id">
            <td>{{ v.titel || '—' }}</td>
            <td>{{ v.stufe }}</td>
            <td><span :class="['sv-status', 'st-' + v.status]">
              {{ $t('signatur.status.' + v.status) }}</span></td>
            <td>{{ anbieterName(v.anbieter) }}</td>
            <td class="sv-zeilen-aktionen">
              <button class="btn-klein" :data-testid="'sv-details-' + v.id" @click="detailOeffnen(v.id)">
                {{ $t('signatur.aktion.details') }}
              </button>
              <!-- #2231: sichtbar unterschreiben (Platzierung) — der Hauptweg beim lokalen Anbieter. -->
              <button v-if="darfSignieren && v.anbieter === 'lokal'
                            && ['entwurf','vorbereitet','ausstehend'].includes(v.status)"
                      class="btn-klein btn-primary" :data-testid="'sv-unterschreiben-' + v.id"
                      @click="unterschreibenId = v.id">
                {{ $t('signatur.aktion.unterschreiben') }}
              </button>
              <button v-if="v.status === 'entwurf' && v.anbieter === 'lokal'"
                      class="btn-klein" @click="signierenLokal(v.id)">
                {{ $t('signatur.aktion.signierenLokal') }}
              </button>
              <button v-if="v.status === 'entwurf' && v.anbieter !== 'lokal'"
                      class="btn-klein" @click="externFragen(v.id, v.anbieter)">
                {{ $t('signatur.aktion.externStarten') }}
              </button>
              <button v-if="istOffenExtern(v)" class="btn-klein" @click="statusAbrufen(v.id)">
                {{ $t('signatur.aktion.statusAbrufen') }}
              </button>
              <!-- #2219: über apiClient (mit Token) statt <a href> — der nackte Link bekam 401. -->
              <button v-if="v.signiert_sha256" class="btn-klein" :data-testid="'sv-ansehen-' + v.id"
                      @click="unterschreibenId = v.id">
                {{ $t('signatur.aktion.ansehen') }}
              </button>
              <button v-if="v.signiert_sha256" class="btn-klein" :data-testid="'sv-dokument-' + v.id"
                      @click="store.ladeDokument(v.id)">
                {{ $t('signatur.aktion.dokument') }}
              </button>
              <button v-if="['entwurf','vorbereitet','ausstehend'].includes(v.status)"
                      class="btn-klein btn-gefahr" @click="verwerfenFragen(v.id)">
                {{ $t('signatur.aktion.verwerfen') }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- Verifikation -->
    <section v-if="zeigeVerify" class="sv-verify">
      <h2>{{ $t('signatur.verifikation.titel') }}</h2>
      <input type="file" accept="application/pdf" @change="verifyDatei = dateiVon($event)" />
      <button class="btn-primary" :disabled="!verifyDatei" @click="verifizieren">
        {{ $t('signatur.verifikation.pruefen') }}
      </button>
      <div v-if="verifyErgebnis" class="sv-verify-ergebnis">
        <p><b>{{ $t('signatur.verifikation.stufe') }}:</b> {{ verifyErgebnis.stufe }}</p>
        <p :class="verifyErgebnis.intakt ? 'ok' : 'nok'">
          <b>{{ $t('signatur.verifikation.intakt') }}:</b>
          {{ verifyErgebnis.intakt ? $t('signatur.verifikation.intaktJa')
             : $t('signatur.verifikation.intaktNein') }}
        </p>
        <p><b>{{ $t('signatur.verifikation.vertrauen') }}:</b>
          {{ verifyErgebnis.vertrauenswuerdig ? $t('signatur.verifikation.vertrauenJa')
             : $t('signatur.verifikation.vertrauenNein') }}</p>
        <p v-if="verifyErgebnis.qtsp">
          <b>{{ $t('signatur.verifikation.qtsp') }}:</b>
          {{ verifyErgebnis.qtsp.anbieter }} ({{ verifyErgebnis.qtsp.land }})</p>
        <ul v-if="verifyErgebnis.hinweise.length">
          <li v-for="(h, i) in verifyErgebnis.hinweise" :key="i">{{ h }}</li>
        </ul>
      </div>
    </section>

    <UnterschreibenDialog v-if="unterschreibenId" :vorgang-id="unterschreibenId"
                          @close="unterschreibenSchliessen" @fertig="store.ladeVorgaenge()" />
    <UnterschriftWaehlen v-if="zeigeMeine" @close="zeigeMeine = false" @gewaehlt="meineGewaehlt" />

    <!-- Egress-Bestätigung (externer Anbieter) -->
    <ModalRahmen v-if="egressDialog" :titel="$t('signatur.egress.titel')"
                 breite="schmal" @close="egressDialog = null">
      <template #inhalt>
        <p>{{ $t('signatur.egress.text') }}</p>
      </template>
      <template #fuss>
        <button class="btn-sekundaer" @click="egressDialog = null">
          {{ $t('signatur.abbrechen') }}
        </button>
        <button class="btn-primary" @click="externBestaetigen">
          {{ $t('signatur.egress.bestaetigen') }}
        </button>
      </template>
    </ModalRahmen>

    <!-- Verwerfen mit Begründung (Pflicht ≥ 10 Zeichen) -->
    <ModalRahmen v-if="verwerfenDialog != null" :titel="$t('signatur.aktion.verwerfen')"
                 breite="schmal" @close="verwerfenDialog = null">
      <template #inhalt>
        <textarea v-model="verwerfenGrund" rows="3" class="sv-grund"
                  :placeholder="$t('signatur.verwerfenGrund')"></textarea>
      </template>
      <template #fuss>
        <button class="btn-sekundaer" @click="verwerfenDialog = null">
          {{ $t('signatur.abbrechen') }}
        </button>
        <button class="btn-primary btn-gefahr"
                :disabled="verwerfenGrund.trim().length < 10"
                @click="verwerfenBestaetigen">
          {{ $t('signatur.aktion.verwerfen') }}
        </button>
      </template>
    </ModalRahmen>

    <!-- Vorgang im Detail (#2220): Unterzeichner, Signier-Link, Status, Revisionspfad -->
    <ModalRahmen v-if="detail" :titel="detail.vorgang.titel || $t('signatur.detail.titel')"
                 breite="breit" @close="detailSchliessen">
      <template #inhalt>
        <FehlerHinweis :text="store.fehler" art="fehler" @close="store.fehler = ''" />
        <FehlerHinweis :text="erfolg" art="erfolg" @close="erfolg = ''" />

        <dl class="sv-dl" data-testid="sv-detail">
          <dt>{{ $t('signatur.detail.stufe') }}</dt><dd>{{ detail.vorgang.stufe }}</dd>
          <dt>{{ $t('signatur.detail.status') }}</dt>
          <dd><span :class="['sv-status', 'st-' + detail.vorgang.status]">
            {{ $t('signatur.status.' + detail.vorgang.status) }}</span></dd>
          <dt>{{ $t('signatur.detail.anbieter') }}</dt><dd>{{ anbieterName(detail.vorgang.anbieter) }}</dd>
          <template v-if="detail.vorgang.anbieter_referenz">
            <dt>{{ $t('signatur.detail.referenz') }}</dt>
            <dd><code>{{ detail.vorgang.anbieter_referenz }}</code></dd>
          </template>
        </dl>

        <!-- Der Anbieter liefert den Link — geprüft, bevor er als href landet. -->
        <div v-if="signierLinks[detail.vorgang.id]" class="sv-link-box" data-testid="sv-signier-link">
          <p>{{ $t('signatur.detail.signierLinkHinweis') }}</p>
          <a :href="safeUrl(signierLinks[detail.vorgang.id])" target="_blank"
             rel="noopener noreferrer" class="btn-primary">
            {{ $t('signatur.detail.signierLinkText') }}
          </a>
        </div>

        <div v-if="istOffenExtern(detail.vorgang)" class="sv-hinweis sv-zeile">
          <span>{{ $t('signatur.detail.statusHinweis') }}</span>
          <button class="btn-klein" data-testid="sv-status-abrufen"
                  @click="statusAbrufen(detail.vorgang.id)">
            {{ $t('signatur.aktion.statusAbrufen') }}
          </button>
        </div>

        <h4>{{ $t('signatur.detail.unterzeichner') }}</h4>
        <p v-if="detail.vorgang.anbieter !== 'lokal' && !detail.unterzeichner.length"
           class="sv-warnung" data-testid="sv-uz-pflicht">
          {{ $t('signatur.detail.externBrauchtUnterzeichner') }}
        </p>
        <p v-else-if="!detail.unterzeichner.length" class="sv-leer">
          {{ $t('signatur.detail.keineUnterzeichner') }}
        </p>
        <table v-else class="sv-tabelle" data-testid="sv-uz-liste">
          <thead>
            <tr>
              <th>{{ $t('signatur.detail.name') }}</th>
              <th>{{ $t('signatur.detail.kennung') }}</th>
              <th>{{ $t('signatur.detail.rolle') }}</th>
              <th>{{ $t('signatur.detail.reihenfolge') }}</th>
              <th>{{ $t('signatur.detail.status') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="u in detail.unterzeichner" :key="u.id">
              <td>{{ u.name }}</td>
              <td>{{ u.kennung }}</td>
              <td>{{ u.rolle }}</td>
              <td>{{ u.reihenfolge }}</td>
              <td>{{ uzStatus(u.status) }}</td>
            </tr>
          </tbody>
        </table>

        <!-- Unterzeichner nur, solange der Vorgang noch nicht unterwegs ist. -->
        <div v-if="['entwurf', 'vorbereitet'].includes(detail.vorgang.status)" class="sv-uz-form">
          <input v-model="uzName" type="text" :placeholder="$t('signatur.detail.name')"
                 :aria-label="$t('signatur.detail.name')" data-testid="sv-uz-name" />
          <input v-model="uzKennung" type="email" :placeholder="$t('signatur.detail.kennung')"
                 :aria-label="$t('signatur.detail.kennung')" data-testid="sv-uz-kennung" />
          <input v-model="uzRolle" type="text" :placeholder="$t('signatur.detail.rolle')"
                 :aria-label="$t('signatur.detail.rolle')" />
          <input v-model.number="uzReihenfolge" type="number" min="0" class="sv-schmal"
                 :aria-label="$t('signatur.detail.reihenfolge')" />
          <button class="btn-primary" :disabled="!uzName.trim()" data-testid="sv-uz-hinzu"
                  @click="unterzeichnerHinzu">
            {{ $t('signatur.detail.hinzu') }}
          </button>
        </div>

        <h4>{{ $t('signatur.detail.revisionspfad') }}</h4>
        <p v-if="!detail.ereignisse.length" class="sv-leer">
          {{ $t('signatur.detail.keineEreignisse') }}
        </p>
        <table v-else class="sv-tabelle sv-klein" data-testid="sv-revisionspfad">
          <thead>
            <tr>
              <th>{{ $t('signatur.detail.zeit') }}</th>
              <th>{{ $t('signatur.detail.ereignis') }}</th>
              <th>{{ $t('signatur.detail.akteur') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(e, i) in detail.ereignisse" :key="i">
              <td>{{ (e.ts || '').replace('T', ' ').slice(0, 19) }}</td>
              <td>{{ e.ereignis }}</td>
              <td>{{ e.akteur }}</td>
            </tr>
          </tbody>
        </table>
      </template>
      <template #fuss>
        <button v-if="detail.vorgang.status === 'entwurf' && detail.vorgang.anbieter !== 'lokal'
                      && detail.unterzeichner.length"
                class="btn-primary" data-testid="sv-detail-extern"
                @click="externFragen(detail.vorgang.id, detail.vorgang.anbieter)">
          {{ $t('signatur.aktion.externStarten') }}
        </button>
        <button class="btn-sekundaer" @click="detailSchliessen">
          {{ $t('signatur.detail.schliessen') }}
        </button>
      </template>
    </ModalRahmen>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  useSignaturStore, type Signaturvorgang, type Verifikationsergebnis, type VorgangDetail,
} from '../../stores/signatur'
import { useAuthStore } from '../../stores/auth'
import { fehlerText } from '../../utils/fehler'
import { safeUrl } from '../../utils/safeUrl'
import FehlerHinweis from '../../components/shared/FehlerHinweis.vue'
import ModalRahmen from '../../components/shared/ModalRahmen.vue'
import UnterschreibenDialog from '../../components/signatur/UnterschreibenDialog.vue'
import UnterschriftWaehlen, { type Gewaehlt } from '../../components/signatur/UnterschriftWaehlen.vue'
import type { MeineUnterschrift } from '../../stores/signatur'

const { t } = useI18n()
const store = useSignaturStore()
const auth = useAuthStore()

const STUFEN = ['SES', 'AES', 'QES'] as const

const darfVerwalten = computed(() => auth.hasPermission('signatur:manage'))
const darfSignieren = computed(() => auth.hasPermission('signatur:sign'))

// ── Sichtbar unterschreiben (#2231) + Meine Unterschrift (#2228) ─────────
const unterschreibenId = ref<number | null>(null)
const zeigeMeine = ref(false)
const meine = ref<MeineUnterschrift | null>(null)

async function ladeMeine() {
  if (!darfSignieren.value) return
  try { meine.value = await store.ladeMeine() } catch (e) { store.fehler = fehlerText(e) }
}

async function meineGewaehlt(w: Gewaehlt) {
  zeigeMeine.value = false
  if (w.auftrag.art === 'meine') return
  try {
    meine.value = await store.speichereMeine(w.auftrag)
    erfolg.value = t('signatur.unterschreiben.meineGespeichertOk')
  } catch (e) {
    store.fehler = fehlerText(e)
  }
}

async function meineLoeschen() {
  try {
    await store.loescheMeine()
    meine.value = { vorhanden: false }
    erfolg.value = t('signatur.unterschreiben.meineGeloescht')
  } catch (e) {
    store.fehler = fehlerText(e)
  }
}

async function unterschreibenSchliessen() {
  unterschreibenId.value = null
  await Promise.all([store.ladeVorgaenge(), ladeMeine()])
}
const erfolg = ref('')

const zeigeNeu = ref(false)
const zeigeVerify = ref(false)
const neuDatei = ref<File | null>(null)
const neuTitel = ref('')
const neuStufe = ref('SES')
const neuAnbieter = ref('')
const verifyDatei = ref<File | null>(null)
const verifyErgebnis = ref<Verifikationsergebnis | null>(null)
const egressDialog = ref<{ id: number; anbieter: string } | null>(null)
const verwerfenDialog = ref<number | null>(null)
const verwerfenGrund = ref('')

// ── Was der Katalog erlaubt (vom Server, nichts hartkodiert) ─────────────
function stufeMoeglich(stufe: string): boolean {
  return store.anbieter.some(a => a.verfuegbar && (a.stufen ?? []).includes(stufe))
}
const eineStufeFehlt = computed(() => STUFEN.some(s => !stufeMoeglich(s)))
const anbieterFuerStufe = computed(() =>
  store.anbieter.filter(a => a.verfuegbar && (a.stufen ?? []).includes(neuStufe.value)))

// Ein gewählter Anbieter, der die neue Stufe nicht kann, fällt auf „automatisch" zurück.
watch(neuStufe, () => {
  if (neuAnbieter.value && !anbieterFuerStufe.value.some(a => a.name === neuAnbieter.value)) {
    neuAnbieter.value = ''
  }
})

function anbieterName(name: string): string {
  return store.anbieter.find(a => a.name === name)?.anzeigename || name
}

function istOffenExtern(v: Pick<Signaturvorgang, 'anbieter' | 'status'>): boolean {
  return v.anbieter !== 'lokal' && ['ausstehend', 'teil_signiert'].includes(v.status)
}

function uzStatus(status: string): string {
  return status ? t('signatur.detail.uzStatus.' + status) : ''
}

function dateiVon(ev: Event): File | null {
  const el = ev.target as HTMLInputElement
  return el.files && el.files.length ? el.files[0] : null
}

async function anlegen() {
  if (!neuDatei.value) return
  const erg = await store.anlegen(neuDatei.value, {
    titel: neuTitel.value, stufe: neuStufe.value,
    anbieter: neuAnbieter.value || undefined, herkunft_modul: 'signatur',
  })
  if (erg) {
    // #2214: Formular vollständig zurücksetzen — sonst erbt der nächste Vorgang
    // die vorige Stufe/den vorigen Anbieter.
    zeigeNeu.value = false
    neuDatei.value = null
    neuTitel.value = ''
    neuStufe.value = 'SES'
    neuAnbieter.value = ''
    // Ein externer Vorgang braucht zuerst Unterzeichner (#2220) — gleich dorthin.
    if (erg.anbieter !== 'lokal') await detailOeffnen(erg.id)
    // Lokal: wie DocuSign direkt in die Platzierung (#2231).
    else if (darfSignieren.value) unterschreibenId.value = erg.id
  }
}

async function signierenLokal(id: number) { await store.signierenLokal(id) }

// ── Detail (#2220) ───────────────────────────────────────────────────────
const detail = ref<VorgangDetail | null>(null)
/** Signier-Links aus der Start-Antwort; der Server speichert sie nicht. */
const signierLinks = reactive<Record<number, string>>({})
const uzName = ref('')
const uzKennung = ref('')
const uzRolle = ref('')
const uzReihenfolge = ref(0)

async function detailOeffnen(id: number) {
  store.fehler = ''
  detail.value = await store.ladeDetail(id)
}

async function detailNeuLaden(id: number) {
  if (detail.value?.vorgang.id === id) detail.value = await store.ladeDetail(id)
}

function detailSchliessen() {
  detail.value = null
  uzName.value = ''
  uzKennung.value = ''
  uzRolle.value = ''
  uzReihenfolge.value = 0
}

async function unterzeichnerHinzu() {
  if (!detail.value) return
  const id = detail.value.vorgang.id
  // DocuSign/Adobe/D-Trust adressieren den Unterzeichner über die E-Mail.
  if (detail.value.vorgang.anbieter !== 'lokal' && !uzKennung.value.trim()) {
    store.fehler = t('signatur.detail.kennungPflicht')
    return
  }
  const ok = await store.unterzeichnerHinzu(id, {
    name: uzName.value.trim(), kennung: uzKennung.value.trim(),
    rolle: uzRolle.value.trim(), reihenfolge: Number(uzReihenfolge.value) || 0,
  })
  if (ok) {
    uzName.value = ''
    uzKennung.value = ''
    uzRolle.value = ''
    uzReihenfolge.value = 0
    await detailNeuLaden(id)
  }
}

async function statusAbrufen(id: number) {
  if (await store.statusAbrufen(id)) {
    erfolg.value = t('signatur.detail.statusAbgerufen')
    await detailNeuLaden(id)
  }
}

// ── Externer Start ───────────────────────────────────────────────────────
async function externFragen(id: number, anbieter: string) {
  // Ohne Unterzeichner hätte der Auftrag keinen Empfänger — erst eintragen.
  const d = await store.ladeDetail(id)
  if (d && !d.unterzeichner.length) {
    detail.value = d
    return
  }
  egressDialog.value = { id, anbieter }
}

async function externBestaetigen() {
  if (!egressDialog.value) return
  const { id, anbieter } = egressDialog.value
  egressDialog.value = null
  try {
    const erg = await store.externStarten(id, true, anbieter)
    if (erg.signier_url) signierLinks[id] = erg.signier_url
    erfolg.value = t('signatur.externGestartet')
    detail.value = await store.ladeDetail(id)   // zeigt Signier-Link und Status
  } catch (e) {
    store.fehler = fehlerText(e)
  }
}

function verwerfenFragen(id: number) {
  verwerfenDialog.value = id
  verwerfenGrund.value = ''
}

async function verwerfenBestaetigen() {
  if (verwerfenDialog.value == null || verwerfenGrund.value.trim().length < 10) return
  await store.verwerfen(verwerfenDialog.value, verwerfenGrund.value.trim())
  verwerfenDialog.value = null
}

async function verifizieren() {
  if (!verifyDatei.value) return
  verifyErgebnis.value = await store.verifizieren(verifyDatei.value)
}

onMounted(() => { store.ladeVorgaenge(); store.ladeAnbieter(); ladeMeine() })
</script>

<style scoped>
.signatur-view { padding: 1.5rem; max-width: 1100px; margin: 0 auto; }
.sv-kopf { display: flex; justify-content: space-between; align-items: flex-start; gap: 1rem; }
.sv-kopf h1 { margin: 0; }
.sv-einrichten { text-decoration: none; white-space: nowrap; }
.sv-untertitel { color: #555; margin: 0.2rem 0 1rem; }
.sv-aktionen { display: flex; gap: 0.5rem; margin-bottom: 1rem; }
.sv-form { background: #f7f8fa; padding: 1rem; border-radius: 8px; margin-bottom: 1rem; }
.sv-feld { margin-bottom: 0.6rem; display: flex; flex-direction: column; gap: 0.2rem; }
.sv-feld input, .sv-feld select { padding: 0.4rem; max-width: 30rem; }
.sv-form-aktionen { display: flex; gap: 0.5rem; margin-top: 0.5rem; }
.sv-tabelle { width: 100%; border-collapse: collapse; }
.sv-tabelle th, .sv-tabelle td { text-align: left; padding: 0.5rem; border-bottom: 1px solid #eee; }
.sv-klein { font-size: 0.85em; }
.sv-status { padding: 0.1rem 0.5rem; border-radius: 10px; font-size: 0.85em; background: #eee; }
.st-signiert, .st-archiviert { background: #d8f5dd; }
.st-abgelehnt, .st-verworfen, .st-fehlgeschlagen { background: #fde2e2; }
.sv-zeilen-aktionen { display: flex; gap: 0.3rem; flex-wrap: wrap; }
.btn-klein { padding: 0.25rem 0.5rem; font-size: 0.85em; }
.btn-gefahr { color: #a00; }
.sv-verify { background: #f7f8fa; padding: 1rem; border-radius: 8px; margin-top: 1rem; }
.sv-verify-ergebnis { margin-top: 0.6rem; }
.sv-verify-ergebnis .ok { color: #1a7f37; }
.sv-verify-ergebnis .nok { color: #a00; font-weight: 600; }
.sv-leer { color: #777; }
.sv-grund { width: 100%; padding: 0.5rem; box-sizing: border-box; font: inherit; }
.sv-hinweis { color: #555; font-size: 0.9em; margin: 0.3rem 0; }
.sv-warnung { background: #fff7e0; border: 1px solid #e8c76a; border-radius: 6px;
  padding: 0.4rem 0.6rem; font-size: 0.9em; }
.sv-zeile { display: flex; gap: 0.6rem; align-items: center; flex-wrap: wrap; }
.sv-dl { display: grid; grid-template-columns: max-content 1fr; gap: 0.25rem 1rem; margin: 0 0 0.8rem; }
.sv-dl dt { color: #555; }
.sv-dl dd { margin: 0; }
.sv-link-box { background: #eef6ff; border: 1px solid #9cc3ee; border-radius: 6px;
  padding: 0.6rem 0.8rem; margin: 0.6rem 0; }
.sv-link-box p { margin: 0 0 0.4rem; }
.sv-link-box a { text-decoration: none; display: inline-block; }
.sv-uz-form { display: flex; gap: 0.4rem; flex-wrap: wrap; margin: 0.6rem 0 1rem; }
.sv-uz-form input { padding: 0.35rem; font: inherit; }
.sv-schmal { width: 5rem; }
.sv-aktionen { align-items: center; flex-wrap: wrap; }
.sv-meine-bild { max-height: 34px; max-width: 160px; border: 1px dashed #ccc; background: #fff; }
</style>
