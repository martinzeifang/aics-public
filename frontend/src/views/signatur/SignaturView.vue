<template>
  <div class="signatur-view">
    <header class="sv-kopf">
      <h1>{{ $t('signatur.titel') }}</h1>
      <p class="sv-untertitel">{{ $t('signatur.untertitel') }}</p>
    </header>

    <FehlerHinweis :text="store.fehler" art="fehler" @close="store.fehler = ''" />

    <section class="sv-aktionen">
      <button class="btn-primary" @click="zeigeNeu = !zeigeNeu">
        + {{ $t('signatur.neu') }}
      </button>
      <button class="btn-sekundaer" @click="zeigeVerify = !zeigeVerify">
        🔎 {{ $t('signatur.verifikation.titel') }}
      </button>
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
        <select v-model="neuStufe">
          <option value="SES">{{ $t('signatur.stufen.SES') }}</option>
          <option value="AES">{{ $t('signatur.stufen.AES') }}</option>
          <option value="QES">{{ $t('signatur.stufen.QES') }}</option>
        </select>
      </div>
      <div class="sv-feld">
        <label>{{ $t('signatur.anbieter') }}</label>
        <select v-model="neuAnbieter">
          <option value="">{{ $t('signatur.anbieterAuto') }}</option>
          <option v-for="a in verfuegbareAnbieter" :key="a.name" :value="a.name">
            {{ a.anzeigename || a.name }}
          </option>
        </select>
      </div>
      <div class="sv-form-aktionen">
        <button class="btn-primary" :disabled="!neuDatei || !neuTitel" @click="anlegen">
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
          <tr v-for="v in store.vorgaenge" :key="v.id">
            <td>{{ v.titel || '—' }}</td>
            <td>{{ v.stufe }}</td>
            <td><span :class="['sv-status', 'st-' + v.status]">
              {{ $t('signatur.status.' + v.status) }}</span></td>
            <td>{{ v.anbieter }}</td>
            <td class="sv-zeilen-aktionen">
              <button v-if="v.status === 'entwurf' && v.anbieter === 'lokal'"
                      class="btn-klein" @click="signierenLokal(v.id)">
                {{ $t('signatur.aktion.signierenLokal') }}
              </button>
              <button v-if="v.status === 'entwurf' && v.anbieter !== 'lokal'"
                      class="btn-klein" @click="externFragen(v.id, v.anbieter)">
                {{ $t('signatur.aktion.externStarten') }}
              </button>
              <a v-if="v.signiert_sha256" class="btn-klein" :href="store.dokumentUrl(v.id)">
                {{ $t('signatur.aktion.dokument') }}
              </a>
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
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useSignaturStore, type Verifikationsergebnis } from '../../stores/signatur'
import { fehlerText } from '../../utils/fehler'
import FehlerHinweis from '../../components/shared/FehlerHinweis.vue'
import ModalRahmen from '../../components/shared/ModalRahmen.vue'

const store = useSignaturStore()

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

const verfuegbareAnbieter = computed(() => store.anbieter.filter(a => a.verfuegbar))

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
  }
}

async function signierenLokal(id: number) { await store.signierenLokal(id) }

function externFragen(id: number, anbieter: string) {
  egressDialog.value = { id, anbieter }
}

async function externBestaetigen() {
  if (!egressDialog.value) return
  try {
    await store.externStarten(egressDialog.value.id, true, egressDialog.value.anbieter)
  } catch (e) {
    store.fehler = fehlerText(e)
  }
  egressDialog.value = null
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

onMounted(() => { store.ladeVorgaenge(); store.ladeAnbieter() })
</script>

<style scoped>
.signatur-view { padding: 1.5rem; max-width: 1100px; margin: 0 auto; }
.sv-kopf h1 { margin: 0; }
.sv-untertitel { color: #555; margin: 0.2rem 0 1rem; }
.sv-aktionen { display: flex; gap: 0.5rem; margin-bottom: 1rem; }
.sv-form { background: #f7f8fa; padding: 1rem; border-radius: 8px; margin-bottom: 1rem; }
.sv-feld { margin-bottom: 0.6rem; display: flex; flex-direction: column; gap: 0.2rem; }
.sv-feld input, .sv-feld select { padding: 0.4rem; max-width: 30rem; }
.sv-form-aktionen { display: flex; gap: 0.5rem; margin-top: 0.5rem; }
.sv-tabelle { width: 100%; border-collapse: collapse; }
.sv-tabelle th, .sv-tabelle td { text-align: left; padding: 0.5rem; border-bottom: 1px solid #eee; }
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
</style>
