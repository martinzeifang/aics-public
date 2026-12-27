<!--
  API-Tokens (#2328): Zugang für einen KI-Assistenten oder ein anderes Programm.

  Der Klartext erscheint genau einmal. Danach kennt ihn auch der Server nicht
  mehr — deshalb schließt dieser Dialog nicht durch einen Klick daneben.
-->
<template>
  <div class="tokens-view">
    <div class="header">
      <h2>{{ $t('apiTokens.titel') }}</h2>
      <p>{{ $t('apiTokens.untertitel') }}</p>
      <div class="knoepfe">
        <button class="btn-primary" @click="neu">{{ $t('apiTokens.neu') }}</button>
        <button class="btn-danger" :disabled="!hatAktive" @click="notschalter">
          {{ $t('apiTokens.alleSperren') }}
        </button>
      </div>
    </div>

    <FehlerHinweis :text="fehler" @close="fehler = ''" />

    <div v-if="tokens.length" class="tabelle-scroll">
      <table class="data-table">
        <thead>
          <tr>
            <th>{{ $t('common.name') }}</th>
            <th>{{ $t('apiTokens.bereich') }}</th>
            <th>{{ $t('common.status') }}</th>
            <th>{{ $t('apiTokens.ablauf') }}</th>
            <th>{{ $t('apiTokens.zuletzt') }}</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="tk in tokens" :key="tk.id">
            <td>
              <strong>{{ tk.name }}</strong>
              <div class="klein">{{ tk.anfang }}… · {{ tk.konto }}</div>
              <div v-if="tk.ki_ziel === 'cloud'" class="klein">☁️ {{ $t('apiTokens.zielCloud') }}</div>
            </td>
            <td class="klein">
              <div>🏢 {{ tk.alle_firmen ? $t('apiTokens.alleFirmen') : tk.firmen_namen.join(', ') }}</div>
              <div>🧩 {{ tk.module.map(modulName).join(', ') }}</div>
              <div v-if="tk.projekte.length">📁 {{ tk.projekte.join(', ') }}</div>
              <div>🔐 {{ tk.aktionen.map(aktionName).join(', ') }}</div>
              <div v-if="tk.netze.length">🌐 {{ tk.netze.join(', ') }}</div>
            </td>
            <td>
              <span :class="['status', tk.status]">{{ $t(statusTexte[tk.status]) }}</span>
              <div v-if="tk.widerruf_grund" class="klein">{{ tk.widerruf_grund }}</div>
            </td>
            <td class="klein">{{ zeit(tk.laeuft_ab) }}</td>
            <td class="klein">{{ zeit(tk.zuletzt_am) }}<div>{{ tk.zuletzt_ip }}</div></td>
            <td class="aktionen">
              <button class="btn-secondary" @click="zeigeVerlauf(tk)">{{ $t('apiTokens.verlauf') }}</button>
              <button v-if="tk.status === 'aktiv'" class="btn-danger" @click="sperre(tk)">
                {{ $t('apiTokens.sperren') }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="!laedt" class="klein">{{ $t('apiTokens.leer') }}</p>

    <ModalRahmen v-if="form" :titel="$t('apiTokens.neuTitel')" :hintergrund-schliesst="false" @close="form = null">
      <template #inhalt>
        <FehlerHinweis :text="formFehler" @close="formFehler = ''" />
        <label class="feld">{{ $t('common.name') }}
          <input v-model="form.name" name="token-name" :placeholder="$t('apiTokens.namePlatzhalter')" />
        </label>
        <label class="feld">{{ $t('apiTokens.konto') }}
          <select v-model="form.user_id" name="token-konto">
            <option value="">{{ $t('apiTokens.bitteWaehlen') }}</option>
            <option v-for="k in opt.konten" :key="k.id" :value="k.id">{{ k.email }}</option>
          </select>
          <small>{{ $t('apiTokens.kontoHinweis') }}</small>
        </label>

        <fieldset>
          <legend>{{ $t('apiTokens.firmen') }}</legend>
          <label class="wahl"><input v-model="form.alle_firmen" type="checkbox" name="token-alle-firmen" />
            {{ $t('apiTokens.alleFirmenWahl') }}</label>
          <div v-if="!form.alle_firmen" class="wahlliste">
            <label v-for="f in opt.firmen" :key="f.id" class="wahl">
              <input v-model="form.firmen" type="checkbox" :value="f.id" /> {{ f.name }}
            </label>
          </div>
        </fieldset>

        <fieldset>
          <legend>{{ $t('apiTokens.module') }}</legend>
          <div class="wahlliste">
            <label v-for="m in opt.module" :key="m" class="wahl">
              <input v-model="form.module" type="checkbox" :value="m"
                     :disabled="m === 'gutachten' && !form.alle_firmen" /> {{ modulName(m) }}
            </label>
          </div>
          <small>{{ $t('apiTokens.gutachtenHinweis') }}</small>
        </fieldset>

        <fieldset v-if="projektWahl.length">
          <legend>{{ $t('apiTokens.projekte') }}</legend>
          <small>{{ $t('apiTokens.projekteHinweis') }}</small>
          <div class="wahlliste">
            <label v-for="p in projektWahl" :key="p.schluessel" class="wahl">
              <input v-model="form.projekte" type="checkbox" :value="p.schluessel" />
              {{ modulName(p.modul) }} · {{ p.name }}
            </label>
          </div>
        </fieldset>

        <fieldset>
          <legend>{{ $t('apiTokens.rechte') }}</legend>
          <p class="klein">{{ $t('apiTokens.nurLesen') }}</p>
          <label class="wahl"><input v-model="form.export" type="checkbox" name="token-export" />
            {{ $t('apiTokens.exportWahl') }}</label>
        </fieldset>

        <div class="zeile">
          <label class="feld">{{ $t('apiTokens.laufzeit') }}
            <select v-model.number="form.tage" name="token-tage">
              <option v-for="d in [1, 7, 30, 90]" :key="d" :value="d">{{ $t('apiTokens.tage', { v0: d }) }}</option>
            </select>
          </label>
          <label class="feld">{{ $t('apiTokens.netze') }}
            <input v-model="form.netze" name="token-netze" placeholder="192.168.10.0/24" />
          </label>
        </div>

        <fieldset>
          <legend>{{ $t('apiTokens.werLiest') }}</legend>
          <label v-for="z in ziele" :key="z.wert" class="wahl">
            <input v-model="form.ki_ziel" type="radio" name="token-ziel" :value="z.wert" /> {{ $t(z.text) }}
          </label>
          <label v-if="form.ki_ziel === 'cloud'" class="wahl warnung">
            <input v-model="form.cloud_bestaetigt" type="checkbox" name="token-cloud" />
            {{ $t('apiTokens.cloudBestaetigung') }}
          </label>
        </fieldset>

        <label class="feld">{{ $t('apiTokens.nachweis') }}
          <input v-model="form.nachweis" type="password" name="token-nachweis" autocomplete="current-password" />
          <small>{{ $t('apiTokens.nachweisHinweis') }}</small>
        </label>
      </template>
      <template #fuss>
        <button class="btn-secondary" @click="form = null">{{ $t('common.cancel') }}</button>
        <button class="btn-primary" :disabled="!bereit || speichert" @click="anlegen">
          {{ $t('apiTokens.anlegen') }}
        </button>
      </template>
    </ModalRahmen>

    <ModalRahmen v-if="klartext" :titel="$t('apiTokens.fertigTitel')" breite="schmal"
                 :hintergrund-schliesst="false" @close="klartext = ''">
      <template #inhalt>
        <p>{{ $t('apiTokens.fertigHinweis') }}</p>
        <code class="klartext">{{ klartext }}</code>
        <p v-if="kopierFehler" class="warnung">{{ $t('apiTokens.kopierenVonHand') }}</p>
      </template>
      <template #fuss>
        <button class="btn-secondary" @click="kopieren">
          {{ kopiert ? $t('apiTokens.kopiert') : $t('apiTokens.kopieren') }}
        </button>
        <button class="btn-primary" @click="klartext = ''">{{ $t('apiTokens.gesichert') }}</button>
      </template>
    </ModalRahmen>

    <ModalRahmen v-if="verlauf" :titel="$t('apiTokens.verlaufTitel', { v0: verlauf.name })" breite="breit"
                 @close="verlauf = null">
      <template #inhalt>
        <p class="klein">{{ $t('apiTokens.verlaufHinweis', { v0: verlauf.tage }) }}</p>
        <div v-if="verlauf.items.length" class="tabelle-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>{{ $t('apiTokens.zeit') }}</th><th>{{ $t('apiTokens.zugriff') }}</th>
                <th>{{ $t('apiTokens.ergebnis') }}</th><th>{{ $t('apiTokens.datensaetze') }}</th>
                <th>IP</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="z in verlauf.items" :key="z.id" :class="{ abgelehnt: z.status >= 400 }">
                <td class="klein">{{ zeit(z.ts) }}</td>
                <td class="klein pfad">{{ z.methode }} {{ z.pfad }}</td>
                <td class="klein">{{ z.status }}<span v-if="z.grund"> · {{ z.grund }}</span></td>
                <td class="klein">{{ z.datensaetze ?? '—' }}</td>
                <td class="klein">{{ z.ip }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else>{{ $t('apiTokens.verlaufLeer') }}</p>
      </template>
    </ModalRahmen>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import apiClient from '../../api/client'
import FehlerHinweis from '../../components/shared/FehlerHinweis.vue'
import ModalRahmen from '../../components/shared/ModalRahmen.vue'
import { t } from '../../i18n'
import { kopiere } from '../../utils/zwischenablage'

type Status = 'aktiv' | 'abgelaufen' | 'widerrufen'
interface Token {
  id: number; name: string; anfang: string; konto: string; status: Status
  alle_firmen: boolean; firmen: number[]; firmen_namen: string[]; module: string[]
  projekte: string[]; aktionen: string[]; netze: string[]; ki_ziel: string
  laeuft_ab: number; zuletzt_am: number | null; zuletzt_ip: string; widerruf_grund: string
}
interface Projekt { schluessel: string; modul: string; name: string; firmen_id: number | null }
interface Zugriff {
  id: number; ts: number; methode: string; pfad: string; status: number
  grund: string; datensaetze: number | null; ip: string
}

const statusTexte: Record<Status, string> = {
  aktiv: 'apiTokens.statusAktiv',
  abgelaufen: 'apiTokens.statusAbgelaufen',
  widerrufen: 'apiTokens.statusGesperrt',
}
const ziele = [
  { wert: 'keine', text: 'apiTokens.zielKeine' },
  { wert: 'lokal', text: 'apiTokens.zielLokal' },
  { wert: 'cloud', text: 'apiTokens.zielCloudWahl' },
]
const MODULNAMEN: Record<string, string> = {
  cra: 'CRA', nis2: 'NIS2', aiact: 'AI Act', dsgvo: 'DSGVO', wiba: 'WiBA',
}

const tokens = ref<Token[]>([])
const opt = ref<{ module: string[]; firmen: { id: number; name: string }[]
  projekte: Projekt[]; konten: { id: string; email: string }[] }>(
  { module: [], firmen: [], projekte: [], konten: [] })
const laedt = ref(true)
const speichert = ref(false)
const fehler = ref('')
const formFehler = ref('')
const klartext = ref('')
const kopiert = ref(false)
const kopierFehler = ref(false)
const verlauf = ref<{ name: string; tage: number; items: Zugriff[] } | null>(null)

const leer = () => ({
  name: '', user_id: '', alle_firmen: false, firmen: [] as number[], module: [] as string[],
  projekte: [] as string[], export: false, tage: 30, netze: '', ki_ziel: '',
  cloud_bestaetigt: false, nachweis: '',
})
const form = ref<ReturnType<typeof leer> | null>(null)

const hatAktive = computed(() => tokens.value.some(x => x.status === 'aktiv'))
const projektWahl = computed(() => {
  const f = form.value
  if (!f) return []
  return opt.value.projekte.filter(p => f.module.includes(p.modul)
    && (f.alle_firmen || (p.firmen_id !== null && f.firmen.includes(p.firmen_id))))
})
const bereit = computed(() => {
  const f = form.value
  return !!f && f.name.trim().length >= 3 && !!f.user_id && !!f.module.length
    && (f.alle_firmen || !!f.firmen.length) && !!f.ki_ziel && !!f.nachweis
    && (f.ki_ziel !== 'cloud' || f.cloud_bestaetigt)
})

// Was nicht mehr zur Auswahl steht, darf nicht unsichtbar ausgewählt bleiben.
watch([projektWahl, () => form.value?.alle_firmen], () => {
  const f = form.value
  if (!f) return
  const erlaubt = new Set(projektWahl.value.map(p => p.schluessel))
  if (f.projekte.some(p => !erlaubt.has(p))) f.projekte = f.projekte.filter(p => erlaubt.has(p))
  if (!f.alle_firmen && f.module.includes('gutachten')) f.module = f.module.filter(m => m !== 'gutachten')
})

function modulName(m: string): string {
  const texte: Record<string, string> = {
    firmen: t('apiTokens.modulFirmen'), risikobewertung: t('apiTokens.modulRisiko'),
    compliance_audit: t('apiTokens.modulAudit'), gutachten: t('apiTokens.modulGutachten'),
  }
  return MODULNAMEN[m] || texte[m] || m
}
const aktionName = (a: string) => a === 'export' ? t('apiTokens.aktionExport') : t('apiTokens.aktionLesen')
const zeit = (s: number | null) => s ? new Date(s * 1000).toLocaleString() : '—'
const meldung = (e: any) => e?.response?.data?.error || t('apiTokens.fehlgeschlagen')

async function laden() {
  laedt.value = true
  try {
    tokens.value = (await apiClient.get('/admin/api-tokens')).data.items
  } catch (e) { fehler.value = meldung(e) } finally { laedt.value = false }
}

async function neu() {
  fehler.value = ''
  try {
    opt.value = (await apiClient.get('/admin/api-tokens/optionen')).data
    formFehler.value = ''
    form.value = leer()
  } catch (e) { fehler.value = meldung(e) }
}

async function anlegen() {
  const f = form.value
  if (!f) return
  speichert.value = true
  formFehler.value = ''
  // Sechs Ziffern sind ein TOTP-Code; ein Kennwort ist nie so kurz.
  const nachweis = /^\d{6}$/.test(f.nachweis) ? { totp_code: f.nachweis } : { current_password: f.nachweis }
  try {
    const r = await apiClient.post('/admin/api-tokens', {
      name: f.name.trim(), user_id: f.user_id, alle_firmen: f.alle_firmen,
      firmen: f.alle_firmen ? [] : f.firmen, module: f.module, projekte: f.projekte,
      aktionen: f.export ? ['read', 'export'] : ['read'], tage: f.tage,
      netze: f.netze.split(/[\s,;]+/).filter(Boolean), ki_ziel: f.ki_ziel,
      cloud_bestaetigt: f.cloud_bestaetigt, ...nachweis,
    })
    form.value = null
    kopiert.value = false
    kopierFehler.value = false
    klartext.value = r.data.klartext
    await laden()
  } catch (e) { formFehler.value = meldung(e) } finally { speichert.value = false }
}

async function kopieren() {
  kopiert.value = await kopiere(klartext.value)
  kopierFehler.value = !kopiert.value
}

async function sperre(tk: Token) {
  if (!confirm(t('apiTokens.sperrenFrage', { v0: tk.name }))) return
  try { await apiClient.delete(`/admin/api-tokens/${tk.id}`) } catch (e) { fehler.value = meldung(e) }
  await laden()
}

async function notschalter() {
  if (!confirm(t('apiTokens.alleSperrenFrage'))) return
  try { await apiClient.post('/admin/api-tokens/alle-widerrufen') } catch (e) { fehler.value = meldung(e) }
  await laden()
}

async function zeigeVerlauf(tk: Token) {
  try {
    const d = (await apiClient.get(`/admin/api-tokens/${tk.id}/zugriffe`)).data
    verlauf.value = { name: tk.name, tage: d.aufbewahrung_tage, items: d.items }
  } catch (e) { fehler.value = meldung(e) }
}

onMounted(laden)
</script>

<style scoped>
.tokens-view { max-width: 1200px; padding: 16px; }
.header { margin-bottom: 16px; }
.header h2 { margin: 0; font-size: 22px; }
.header p { margin: 4px 0 12px; color: var(--color-text-secondary); font-size: 13px; }
.knoepfe { display: flex; gap: 8px; flex-wrap: wrap; }
.data-table { width: 100%; border-collapse: collapse; }
.data-table th, .data-table td { text-align: left; padding: 8px 10px; font-size: 13px;
  vertical-align: top; border-bottom: 1px solid var(--color-border); }
.klein, small { font-size: 12px; color: var(--color-text-secondary); }
.pfad { word-break: break-all; }
.aktionen { white-space: nowrap; }
.aktionen button { margin-left: 6px; }
.status { font-weight: 600; }
.status.aktiv { color: #2e7d32; }
.status.widerrufen, .status.abgelaufen { color: #b71c1c; }
.abgelehnt { background: #fff3f3; }
.feld { display: flex; flex-direction: column; gap: 4px; margin-bottom: 12px; font-size: 13px;
  font-weight: 600; flex: 1; }
.feld input, .feld select { padding: 7px 9px; border: 1px solid var(--color-border); border-radius: 6px; }
.feld small { font-weight: 400; }
.zeile { display: flex; gap: 16px; flex-wrap: wrap; }
fieldset { border: 1px solid var(--color-border); border-radius: 8px; padding: 10px 12px; margin: 0 0 12px; }
legend { font-size: 13px; font-weight: 600; padding: 0 6px; }
.wahlliste { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 4px;
  max-height: 180px; overflow: auto; margin: 6px 0; }
.wahl { display: flex; align-items: center; gap: 6px; font-size: 13px; }
.warnung { color: #6d4c41; background: #fff8e1; border: 1px solid #ffe082; border-radius: 6px;
  padding: 8px 10px; margin-top: 8px; font-size: 13px; }
.klartext { display: block; padding: 12px; background: #f5f5f5; border-radius: 6px;
  word-break: break-all; user-select: all; }
</style>
