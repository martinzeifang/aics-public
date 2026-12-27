<template>
  <div class="admin-signatur">
    <header class="as-kopf">
      <div>
        <h2>✍️ {{ $t('signatur.admin.titel') }}</h2>
        <p>{{ $t('signatur.admin.untertitel') }}</p>
      </div>
      <div class="as-kopf-aktionen">
        <!-- #2251: Stufen, Anbieter, wann was richtig ist — Möglichkeiten und Grenzen. -->
        <ModuleHelpButton module="signatur" />
        <router-link v-if="modulAn" to="/signatur" class="btn-sekundaer as-link">
          {{ $t('signatur.admin.zurAnsicht') }}
        </router-link>
      </div>
    </header>

    <FehlerHinweis :text="store.fehler" art="fehler" @close="store.fehler = ''" />
    <FehlerHinweis :text="erfolg" art="erfolg" @close="erfolg = ''" />

    <!-- #2288: Modul als Ganzes an/aus -->
    <section class="as-karte as-modul" data-testid="as-modul">
      <div class="as-modul-zeile">
        <div>
          <h3>{{ $t('signatur.admin.modul.titel') }}</h3>
          <p class="as-hilfe" v-if="modulAn">{{ $t('signatur.admin.modul.an') }}</p>
          <p class="as-hilfe" v-else>{{ $t('signatur.admin.modul.aus') }}</p>
        </div>
        <label class="as-schalter as-gross">
          <input type="checkbox" :checked="modulAn" :disabled="modulBusy" data-testid="as-modul-schalter"
                 @change="modulSchalten(($event.target as HTMLInputElement).checked)" />
          {{ $t(modulAn ? 'signatur.admin.modul.aktiviert' : 'signatur.admin.modul.deaktiviert') }}
        </label>
      </div>
    </section>

    <!-- 1. Einsatzbereitschaft je Stufe -->
    <section class="as-karte" data-testid="as-status">
      <h3>{{ $t('signatur.admin.status.titel') }}</h3>
      <table class="as-tabelle">
        <thead>
          <tr>
            <th>{{ $t('signatur.admin.status.stufe') }}</th>
            <th>{{ $t('signatur.admin.status.standard') }}</th>
            <th>{{ $t('signatur.admin.status.zustand') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in STUFEN" :key="s" :data-stufe="s">
            <td>{{ $t('signatur.stufen.' + s) }}</td>
            <td>{{ anzeigename(defaultFuer(s)) }}</td>
            <td>
              <span :class="['as-zustand', bereit(s) ? 'ok' : 'nok']">
                {{ bereit(s) ? $t('signatur.admin.status.bereit') : $t('signatur.admin.status.nichtBereit') }}
              </span>
              <span v-if="!bereit(s)" class="as-grund">{{ grundFuer(s) }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- 2. AES-Zertifikat -->
    <section class="as-karte" data-testid="as-aes">
      <h3>{{ $t('signatur.admin.aes.titel') }}</h3>
      <p class="as-hilfe">{{ $t('signatur.admin.aes.hilfe') }}</p>
      <div class="as-aktionen">
        <button class="btn-primary" data-testid="as-ca-erzeugen" @click="caOeffnen">
          {{ $t('signatur.admin.aes.erzeugen') }}
        </button>
        <button class="btn-sekundaer" data-testid="as-p12-import" @click="p12Oeffnen">
          {{ $t('signatur.admin.aes.importieren') }}
        </button>
        <label class="as-schalter">
          <input v-model="zeigeInaktive" type="checkbox" @change="ladeZertifikate" />
          {{ $t('signatur.admin.aes.inaktiveZeigen') }}
        </label>
      </div>
      <p v-if="lokalHinweis" class="as-warnung">{{ lokalHinweis }}</p>
      <p v-else-if="!aesId" class="as-warnung">{{ $t('signatur.admin.aes.keinAesGewaehlt') }}</p>
      <p v-if="!store.zertifikate.length" class="as-leer">{{ $t('signatur.admin.aes.leer') }}</p>
      <table v-else class="as-tabelle" data-testid="as-zertifikate">
        <thead>
          <tr>
            <th>{{ $t('signatur.admin.aes.name') }}</th>
            <th>{{ $t('signatur.admin.aes.art') }}</th>
            <th>{{ $t('signatur.admin.aes.gueltigBis') }}</th>
            <th>{{ $t('signatur.admin.aes.verwendung') }}</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="z in store.zertifikate" :key="z.id" :class="{ 'as-inaktiv': !z.aktiv }">
            <td>{{ z.name }}</td>
            <td>
              {{ z.typ === 'haus_ca' ? $t('signatur.admin.aes.artHaus') : $t('signatur.admin.aes.artImport') }}
              <span v-if="z.selbst_ausgestellt" class="as-badge">
                {{ $t('signatur.admin.aes.selbstAusgestellt') }}</span>
            </td>
            <td>{{ (z.gueltig_bis || '').slice(0, 10) }}</td>
            <td>
              <span v-if="aesId === z.id" class="as-badge as-badge-aes">
                {{ $t('signatur.admin.aes.fuerAes') }}</span>
              <span v-if="!z.aktiv" class="as-badge">{{ $t('signatur.admin.aes.deaktiviert') }}</span>
            </td>
            <td class="as-zeilen-aktionen">
              <button v-if="z.aktiv && aesId !== z.id" class="btn-klein"
                      :data-testid="'as-fuer-aes-' + z.id" @click="fuerAes(z.id)">
                {{ $t('signatur.admin.aes.fuerAesWaehlen') }}
              </button>
              <button v-if="aesId === z.id" class="btn-klein" @click="fuerAes(null)">
                {{ $t('signatur.admin.aes.abwaehlen') }}
              </button>
              <button class="btn-klein" @click="aktivSetzen(z.id, !z.aktiv)">
                {{ z.aktiv ? $t('signatur.admin.aes.deaktivieren') : $t('signatur.admin.aes.reaktivieren') }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- 3. Externe Anbieter — Felder kommen vom Server (#2217), nichts hartkodiert -->
    <section class="as-karte" data-testid="as-extern">
      <h3>{{ $t('signatur.admin.extern.titel') }}</h3>
      <p class="as-hilfe">{{ $t('signatur.admin.extern.hilfe') }}</p>
      <div class="as-anbieter-grid">
        <div v-for="(sch, name) in schema" :key="name" class="as-anbieter"
             :data-anbieter="name">
          <template v-if="formular[name]">
          <div class="as-anbieter-kopf">
            <strong>{{ sch.anzeigename }}</strong>
            <span :class="['as-zustand', katalog(name)?.verfuegbar ? 'ok' : 'nok']">
              {{ katalog(name)?.verfuegbar ? $t('signatur.admin.extern.verfuegbar') : $t('signatur.admin.extern.nichtVerfuegbar') }}
            </span>
          </div>
          <label class="as-schalter">
            <input v-model="formular[name].aktiv" type="checkbox" :data-testid="'as-aktiv-' + name" />
            {{ $t('signatur.admin.extern.aktiv') }}
          </label>
          <div v-for="f in sch.felder" :key="f.key" class="as-feld">
            <label :for="'as-' + name + '-' + f.key">
              {{ feldLabel(f.key) }}
              <span v-if="f.pflicht" class="as-pflicht">({{ $t('signatur.admin.extern.pflicht') }})</span>
            </label>
            <input :id="'as-' + name + '-' + f.key" v-model="formular[name][f.key]"
                   :type="f.geheim ? 'password' : 'text'"
                   :autocomplete="f.geheim ? 'new-password' : 'off'"
                   :placeholder="f.geheim ? (gesetzt(name, f.key) ? $t('signatur.admin.extern.geheimGesetzt') : $t('signatur.admin.extern.geheimLeer')) : ''"
                   :data-testid="'as-feld-' + name + '-' + f.key" />
          </div>
          <p v-if="katalog(name) && !katalog(name)?.verfuegbar && katalog(name)?.grund" class="as-grund">
            {{ katalog(name)?.grund }}
          </p>
          <div class="as-aktionen">
            <button class="btn-primary" :data-testid="'as-speichern-' + name"
                    @click="speichereAnbieter(name)">
              {{ $t('signatur.admin.extern.speichern') }}
            </button>
            <!-- „leer = unverändert" heißt: Löschen braucht einen eigenen Weg. -->
            <button v-if="hatGeheimnis(name, sch)" class="btn-sekundaer btn-gefahr"
                    :data-testid="'as-loeschen-' + name" @click="loeschenAnbieter = name">
              {{ $t('signatur.admin.extern.loeschen') }}
            </button>
          </div>
          </template>
        </div>
      </div>
    </section>

    <!-- 4. Standard-Anbieter je Stufe -->
    <section class="as-karte" data-testid="as-standard">
      <h3>{{ $t('signatur.admin.standard.titel') }}</h3>
      <p class="as-hilfe">{{ $t('signatur.admin.standard.hilfe') }}</p>
      <div v-for="s in STUFEN" :key="s" class="as-feld">
        <label :for="'as-std-' + s">{{ $t('signatur.stufen.' + s) }}</label>
        <select :id="'as-std-' + s" v-model="defaults[s]" :data-testid="'as-std-' + s">
          <option v-for="n in alleAnbieter" :key="n" :value="n">
            {{ anzeigename(n) }}{{ kannStufe(n, s) ? '' : ' — ' + $t('signatur.admin.standard.nichtBereit') }}
          </option>
        </select>
      </div>
      <button class="btn-primary" data-testid="as-std-speichern" @click="speichereDefaults">
        {{ $t('signatur.admin.standard.speichern') }}
      </button>
    </section>

    <!-- 5. Abweichend je Mandant -->
    <section class="as-karte" data-testid="as-mandant">
      <h3>{{ $t('signatur.admin.mandant.titel') }}</h3>
      <p class="as-hilfe">{{ $t('signatur.admin.mandant.hilfe') }}</p>
      <p v-if="!overrides.length" class="as-leer">{{ $t('signatur.admin.mandant.leer') }}</p>
      <table v-else class="as-tabelle">
        <thead>
          <tr>
            <th>{{ $t('signatur.admin.mandant.firma') }}</th>
            <th v-for="s in STUFEN" :key="s">{{ s }}</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(zeile, i) in overrides" :key="i">
            <td>
              <select v-model="zeile.firmen_id">
                <option value="">{{ $t('signatur.admin.mandant.firmaWaehlen') }}</option>
                <option v-for="f in firmen" :key="f.id" :value="String(f.id)">{{ f.name }}</option>
              </select>
            </td>
            <td v-for="s in STUFEN" :key="s">
              <select v-model="zeile.stufen[s]">
                <option value="">{{ $t('signatur.admin.mandant.standardWert') }}</option>
                <option v-for="n in alleAnbieter" :key="n" :value="n">{{ anzeigename(n) }}</option>
              </select>
            </td>
            <td>
              <button class="btn-klein btn-gefahr" @click="overrides.splice(i, 1)">
                {{ $t('signatur.admin.mandant.entfernen') }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <div class="as-aktionen">
        <button class="btn-sekundaer" @click="mandantHinzu">{{ $t('signatur.admin.mandant.hinzu') }}</button>
        <button class="btn-primary" @click="speichereOverrides">
          {{ $t('signatur.admin.mandant.speichern') }}
        </button>
      </div>
    </section>

    <!-- Zugangsdaten löschen — ausdrücklich bestätigt -->
    <ModalRahmen v-if="loeschenAnbieter" :titel="$t('signatur.admin.extern.loeschenTitel')"
                 breite="schmal" @close="loeschenAnbieter = ''">
      <template #inhalt>
        <p>{{ $t('signatur.admin.extern.loeschenText', { v0: anzeigename(loeschenAnbieter) }) }}</p>
      </template>
      <template #fuss>
        <button class="btn-sekundaer" @click="loeschenAnbieter = ''">{{ $t('signatur.abbrechen') }}</button>
        <button class="btn-primary btn-gefahr" data-testid="as-loeschen-ok" @click="zugangsdatenLoeschen">
          {{ $t('signatur.admin.extern.loeschenBestaetigen') }}
        </button>
      </template>
    </ModalRahmen>

    <!-- Haus-Zertifikat erzeugen -->
    <ModalRahmen v-if="caDialog" :titel="$t('signatur.admin.aes.erzeugen')" breite="schmal"
                 @close="caDialog = false">
      <template #inhalt>
        <div class="as-feld">
          <label for="as-ca-name">{{ $t('signatur.admin.aes.name') }}</label>
          <input id="as-ca-name" v-model="caName" type="text" data-testid="as-ca-name" />
        </div>
        <div class="as-feld">
          <label for="as-ca-org">{{ $t('signatur.admin.aes.organisation') }}</label>
          <input id="as-ca-org" v-model="caOrg" type="text" />
        </div>
      </template>
      <template #fuss>
        <button class="btn-sekundaer" @click="caDialog = false">{{ $t('signatur.abbrechen') }}</button>
        <button class="btn-primary" :disabled="!caName.trim()" data-testid="as-ca-ok"
                @click="caErzeugen">{{ $t('signatur.admin.aes.erzeugen') }}</button>
      </template>
    </ModalRahmen>

    <!-- PKCS#12 importieren -->
    <ModalRahmen v-if="p12Dialog" :titel="$t('signatur.admin.aes.importieren')" breite="schmal"
                 @close="p12Dialog = false">
      <template #inhalt>
        <div class="as-feld">
          <label for="as-p12-name">{{ $t('signatur.admin.aes.name') }}</label>
          <input id="as-p12-name" v-model="p12Name" type="text" />
        </div>
        <div class="as-feld">
          <label for="as-p12-datei">{{ $t('signatur.admin.aes.datei') }}</label>
          <input id="as-p12-datei" type="file" accept=".p12,.pfx,application/x-pkcs12"
                 @change="p12Datei = dateiVon($event)" />
        </div>
        <div class="as-feld">
          <label for="as-p12-pw">{{ $t('signatur.admin.aes.passwort') }}</label>
          <input id="as-p12-pw" v-model="p12Passwort" type="password" autocomplete="new-password" />
        </div>
      </template>
      <template #fuss>
        <button class="btn-sekundaer" @click="p12Dialog = false">{{ $t('signatur.abbrechen') }}</button>
        <button class="btn-primary" :disabled="!p12Name.trim() || !p12Datei"
                @click="p12Importieren">{{ $t('signatur.admin.aes.importieren') }}</button>
      </template>
    </ModalRahmen>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import apiClient from '../../api/client'
import { useSignaturStore, type AnbieterSchema } from '../../stores/signatur'
import ModuleHelpButton from '../../components/shared/ModuleHelpButton.vue'
import FehlerHinweis from '../../components/shared/FehlerHinweis.vue'
import ModalRahmen from '../../components/shared/ModalRahmen.vue'
import { useAuthStore } from '../../stores/auth'
import { useAdminStore } from '../../stores/admin'

const { t } = useI18n()
const store = useSignaturStore()

const STUFEN = ['SES', 'AES', 'QES'] as const
type StufeKey = typeof STUFEN[number]

const erfolg = ref('')
const zeigeInaktive = ref(false)

// ── Ableitungen aus Config + Katalog ─────────────────────────────────────
const schema = computed<Record<string, AnbieterSchema>>(() => store.config?.schema ?? {})
const alleAnbieter = computed(() => ['lokal', ...Object.keys(schema.value)])

const aesId = computed<number | null>(() => {
  const roh = store.config?.anbieter?.lokal?.zertifikat_id
  return roh === undefined || roh === null || roh === '' ? null : Number(roh)
})

function katalog(name: string) {
  return store.anbieter.find(a => a.name === name)
}

/** Warum AES gerade nicht geht, obwohl ein Zertifikat gewählt ist (#2218). */
const lokalHinweis = computed(() => katalog('lokal')?.hinweis || '')

function anzeigename(name: string): string {
  if (!name) return ''
  if (name === 'lokal') return katalog('lokal')?.anzeigename || name
  return schema.value[name]?.anzeigename || name
}

function kannStufe(name: string, stufe: string): boolean {
  const k = katalog(name)
  return !!k?.verfuegbar && (k.stufen ?? []).includes(stufe)
}

function defaultFuer(stufe: string): string {
  return store.config?.default_anbieter?.[stufe] || ''
}

function bereit(stufe: string): boolean {
  return kannStufe(defaultFuer(stufe), stufe)
}

function grundFuer(stufe: string): string {
  const k = katalog(defaultFuer(stufe))
  if (k && !k.verfuegbar && k.grund) return k.grund
  if (k?.hinweis) return k.hinweis
  return t('signatur.admin.status.keinAnbieter')
}

/** Beschriftung eines Server-Feldes; ohne Übersetzung der Schlüsselname selbst. */
function feldLabel(key: string): string {
  const k = 'signatur.admin.extern.feld.' + key
  const s = t(k)
  return s === k ? key : s
}

function gesetzt(name: string, key: string): boolean {
  return !!store.config?.anbieter?.[name]?.[key + '_gesetzt']
}

function hatGeheimnis(name: string, sch: AnbieterSchema): boolean {
  return sch.felder.some(f => f.geheim && gesetzt(name, f.key))
}

// Zugangsdaten löschen: eine Anweisung an den Server, keine Einstellung.
const loeschenAnbieter = ref('')
async function zugangsdatenLoeschen() {
  const name = loeschenAnbieter.value
  loeschenAnbieter.value = ''
  if (!name) return
  if (await store.speichereConfig({ anbieter: { [name]: { zugangsdaten_loeschen: true } } })) {
    erfolg.value = t('signatur.admin.extern.geloescht')
    await store.ladeAnbieter()
  }
}

// ── Formulare ────────────────────────────────────────────────────────────
const formular = reactive<Record<string, Record<string, string | boolean>>>({})
const defaults = reactive<Record<string, string>>({ SES: '', AES: '', QES: '' })

interface OverrideZeile { firmen_id: string; stufen: Record<StufeKey, string> }
const overrides = ref<OverrideZeile[]>([])

/** Formulare aus der (maskierten) Config füllen. Geheimnisse nie vorbelegen. */
function formulareFuellen() {
  const cfg = store.config
  if (!cfg) return
  for (const [name, sch] of Object.entries(cfg.schema ?? {})) {
    const werte = (cfg.anbieter?.[name] ?? {}) as Record<string, unknown>
    const f: Record<string, string | boolean> = { aktiv: !!werte.aktiv }
    for (const feld of sch.felder) {
      f[feld.key] = feld.geheim ? '' : String(werte[feld.key] ?? '')
    }
    formular[name] = f
  }
  for (const s of STUFEN) defaults[s] = cfg.default_anbieter?.[s] || ''
  overrides.value = Object.entries(cfg.firma_override ?? {}).map(([fid, z]) => ({
    firmen_id: fid,
    stufen: { SES: z.SES || '', AES: z.AES || '', QES: z.QES || '' },
  }))
}
watch(() => store.config, formulareFuellen)

// ── Speichern ────────────────────────────────────────────────────────────
async function gespeichert(ok: boolean) {
  if (ok) {
    erfolg.value = t('signatur.admin.gespeichert')
    await store.ladeAnbieter()
  }
}

async function speichereAnbieter(name: string) {
  const sch = schema.value[name]
  const werte = formular[name] ?? {}
  const patch: Record<string, unknown> = { aktiv: !!werte.aktiv }
  for (const feld of sch?.felder ?? []) {
    const v = String(werte[feld.key] ?? '').trim()
    // Ein leeres Geheimnisfeld heißt „unverändert" — nicht mitschicken.
    if (feld.geheim && !v) continue
    patch[feld.key] = v
  }
  await gespeichert(await store.speichereConfig({ anbieter: { [name]: patch } }))
}

async function speichereDefaults() {
  await gespeichert(await store.speichereConfig({ default_anbieter: { ...defaults } }))
}

function mandantHinzu() {
  overrides.value.push({ firmen_id: '', stufen: { SES: '', AES: '', QES: '' } })
}

async function speichereOverrides() {
  const fo: Record<string, Record<string, string>> = {}
  for (const z of overrides.value) {
    if (!z.firmen_id) continue
    const belegt = Object.fromEntries(Object.entries(z.stufen).filter(([, a]) => a))
    if (Object.keys(belegt).length) fo[z.firmen_id] = belegt
  }
  await gespeichert(await store.speichereConfig({ firma_override: fo }))
}

// ── Zertifikate ──────────────────────────────────────────────────────────
async function ladeZertifikate() {
  await store.ladeZertifikate(zeigeInaktive.value)
}

async function fuerAes(id: number | null) {
  await gespeichert(await store.speichereConfig({
    anbieter: { lokal: { zertifikat_id: id } } }))
}

async function aktivSetzen(id: number, aktiv: boolean) {
  if (await store.setzeZertifikatAktiv(id, aktiv)) {
    await ladeZertifikate()
    await store.ladeAnbieter()
  }
}

/** Ein frisch angelegtes Zertifikat übernimmt AES, solange noch keins gewählt ist. */
async function nachAnlage(id: number | null) {
  if (id === null) return
  await ladeZertifikate()
  if (aesId.value === null) {
    if (await store.speichereConfig({ anbieter: { lokal: { zertifikat_id: id } } })) {
      erfolg.value = t('signatur.admin.aes.automatischGewaehlt')
    }
  } else {
    erfolg.value = t('signatur.admin.gespeichert')
  }
  await store.ladeAnbieter()
}

const caDialog = ref(false)
const caName = ref('')
const caOrg = ref('')
function caOeffnen() { caName.value = ''; caOrg.value = ''; caDialog.value = true }
async function caErzeugen() {
  const id = await store.erzeugeHausZertifikat(caName.value.trim(), caOrg.value.trim())
  if (id !== null) caDialog.value = false
  await nachAnlage(id)
}

const p12Dialog = ref(false)
const p12Name = ref('')
const p12Datei = ref<File | null>(null)
const p12Passwort = ref('')
function p12Oeffnen() {
  p12Name.value = ''; p12Datei.value = null; p12Passwort.value = ''; p12Dialog.value = true
}
function dateiVon(ev: Event): File | null {
  const el = ev.target as HTMLInputElement
  return el.files && el.files.length ? el.files[0] : null
}
async function p12Importieren() {
  if (!p12Datei.value) return
  const id = await store.importiereP12(p12Name.value.trim(), p12Datei.value, p12Passwort.value)
  if (id !== null) p12Dialog.value = false
  await nachAnlage(id)
}

// ── Mandanten ────────────────────────────────────────────────────────────
const firmen = ref<Array<{ id: number; name: string }>>([])
async function ladeFirmen() {
  try {
    const r = await apiClient.get('/firmen')
    const liste = Array.isArray(r.data) ? r.data : (r.data?.items ?? [])
    firmen.value = liste.map((f: { id: number; name: string }) => ({ id: f.id, name: f.name }))
  } catch {
    firmen.value = []   // ohne Firmenliste bleibt die Zuordnung leer, die Seite nicht
  }
}

// #2288: Modul als Ganzes schalten. Danach das Profil neu laden — es trägt
// `disabled_modules`, und daraus baut AppLayout das Menü.
const auth = useAuthStore()
const adminStore = useAdminStore()
const modulAn = ref(true)
const modulBusy = ref(false)
async function ladeModul() {
  try { modulAn.value = !!(await apiClient.get('/signatur/modul')).data.aktiv } catch { /* Anzeige bleibt */ }
}
async function modulSchalten(an: boolean) {
  if (!an && !window.confirm(t('signatur.admin.modul.frage'))) { modulAn.value = true; return }
  modulBusy.value = true
  try {
    modulAn.value = !!(await apiClient.put('/signatur/modul', { aktiv: an })).data.aktiv
    // Das Menü liest bei Admins zusätzlich die geladene Einstellungskopie —
    // ohne Neuladen bliebe dort der alte Stand stehen.
    await Promise.all([auth.loadProfile(), adminStore.settings ? adminStore.fetchSettings() : null])
    erfolg.value = t(modulAn.value ? 'signatur.admin.modul.okAn' : 'signatur.admin.modul.okAus')
  } catch (e: any) {
    store.fehler = e?.response?.data?.error || t('signatur.admin.modul.fehler')
    await ladeModul()
  } finally { modulBusy.value = false }
}

onMounted(async () => {
  store.fehler = ''
  ladeModul()
  await Promise.all([store.ladeAnbieter(), store.ladeConfig(), ladeZertifikate(), ladeFirmen()])
  formulareFuellen()
})
</script>

<style scoped>
.admin-signatur { max-width: 1100px; padding: 16px; }
.as-kopf { display: flex; justify-content: space-between; align-items: flex-start;
  gap: 1rem; margin-bottom: 1rem; padding-bottom: 12px; border-bottom: 1px solid var(--color-border); }
.as-kopf h2 { margin: 0; font-size: 22px; }
.as-kopf p { margin: 2px 0 0; color: var(--color-text-secondary); font-size: 13px; }
.as-link { text-decoration: none; white-space: nowrap; }
.as-karte { background: var(--color-surface); border: 1px solid var(--color-border);
  border-radius: 8px; padding: 1rem 1.2rem; margin-bottom: 1rem; }
.as-karte h3 { margin: 0 0 0.5rem; }
.as-hilfe { color: var(--color-text-secondary); font-size: 13px; margin: 0 0 0.75rem; }
.as-aktionen { display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap; margin: 0.5rem 0; }
.as-modul-zeile { display: flex; justify-content: space-between; align-items: flex-start; gap: 1rem; }
.as-modul .as-hilfe { margin: 0; max-width: 720px; }
.as-gross { font-size: 14px; font-weight: 600; white-space: nowrap; }
.as-schalter { display: inline-flex; gap: 0.35rem; align-items: center; font-size: 13px; }
.as-tabelle { width: 100%; border-collapse: collapse; margin: 0.5rem 0; }
.as-tabelle th, .as-tabelle td { text-align: left; padding: 0.4rem 0.5rem;
  border-bottom: 1px solid var(--color-border); vertical-align: top; }
.as-zeilen-aktionen { display: flex; gap: 0.3rem; flex-wrap: wrap; }
.as-inaktiv { opacity: 0.55; }
.as-zustand { font-weight: 600; }
.as-zustand.ok { color: #1a7f37; }
.as-zustand.nok { color: #a00; }
.as-grund { display: block; color: var(--color-text-secondary); font-size: 12px; margin-top: 2px; }
.as-warnung { background: #fff7e0; border: 1px solid #e8c76a; border-radius: 6px;
  padding: 0.4rem 0.6rem; font-size: 13px; }
.as-leer { color: var(--color-text-secondary); }
.as-badge { display: inline-block; font-size: 11px; padding: 0.05rem 0.4rem; border-radius: 8px;
  background: #eee; margin-left: 0.3rem; }
.as-badge-aes { background: #d8f5dd; }
.as-anbieter-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 1rem; }
.as-anbieter { border: 1px solid var(--color-border); border-radius: 8px; padding: 0.8rem;
  display: flex; flex-direction: column; gap: 0.4rem; }
.as-anbieter-kopf { display: flex; justify-content: space-between; align-items: center; }
.as-feld { display: flex; flex-direction: column; gap: 0.2rem; margin-bottom: 0.4rem; }
.as-feld input, .as-feld select { padding: 0.4rem; max-width: 30rem; font: inherit; }
.as-pflicht { color: var(--color-text-secondary); font-size: 11px; }
.btn-klein { padding: 0.25rem 0.5rem; font-size: 0.85em; }
.btn-gefahr { color: #a00; }
.as-kopf-aktionen { display: flex; gap: 0.5rem; align-items: center; }
</style>
