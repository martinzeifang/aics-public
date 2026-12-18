<!--
  Unterschrift wählen (#2228) — wie DocuSigns „Adopt signature".

  Drei Wege: den Namen in einer Handschrift (der Server rendert — Vorschau und
  Stempel stammen aus derselben Funktion), zeichnen, hochladen. Gezeichnete und
  hochgeladene Bilder schickt die Maske zum Freistellen an den Server; was hier
  angezeigt wird, ist damit genau das, was ins Dokument kommt.
-->
<template>
  <ModalRahmen :titel="$t('signatur.unterschreiben.waehlenTitel')" breite="normal"
               :hintergrund-schliesst="false" @close="$emit('close')">
    <template #inhalt>
      <FehlerHinweis :text="fehler" art="fehler" @close="fehler = ''" />

      <div v-if="meine?.vorhanden" class="uw-meine" data-testid="uw-meine">
        <span>{{ $t('signatur.unterschreiben.meineGespeichert') }}</span>
        <img :src="'data:image/png;base64,' + meine.png_b64" alt="" class="uw-vorschau-klein" />
        <button class="btn-primary" data-testid="uw-meine-nehmen" @click="nimmMeine">
          {{ $t('signatur.unterschreiben.meineVerwenden') }}
        </button>
      </div>

      <div class="uw-reiter" role="tablist">
        <button v-for="r in REITER" :key="r" role="tab" :aria-selected="reiter === r"
                :class="['uw-reiter-knopf', { aktiv: reiter === r }]"
                :data-testid="'uw-reiter-' + r" @click="reiter = r">
          {{ $t('signatur.unterschreiben.reiter.' + r) }}
        </button>
      </div>

      <!-- Stil: Name in Handschrift -->
      <section v-if="reiter === 'stil'" class="uw-teil">
        <label class="uw-label">{{ $t('signatur.unterschreiben.name') }}
          <input v-model="name" type="text" maxlength="80" data-testid="uw-name" />
        </label>
        <div class="uw-stile">
          <button v-for="s in stile" :key="s.key" type="button"
                  :class="['uw-stil', { aktiv: stil === s.key }]"
                  :data-testid="'uw-stil-' + s.key" @click="stil = s.key">
            <img v-if="vorschauen[s.key]" :src="vorschauen[s.key]" :alt="s.name" />
            <span v-else class="uw-platzhalter">{{ s.name }}</span>
          </button>
        </div>
      </section>

      <!-- Zeichnen -->
      <section v-else-if="reiter === 'zeichnen'" class="uw-teil">
        <p class="uw-hinweis">{{ $t('signatur.unterschreiben.zeichnenHinweis') }}</p>
        <canvas ref="leinwand" class="uw-leinwand" width="900" height="260"
                data-testid="uw-leinwand"
                @pointerdown="zeichneStart" @pointermove="zeichne"
                @pointerup="zeichneEnde" @pointerleave="zeichneEnde"></canvas>
        <button class="btn-sekundaer" @click="leeren">{{ $t('signatur.unterschreiben.leeren') }}</button>
      </section>

      <!-- Hochladen -->
      <section v-else class="uw-teil">
        <p class="uw-hinweis">{{ $t('signatur.unterschreiben.hochladenHinweis') }}</p>
        <input type="file" accept="image/png,image/jpeg" data-testid="uw-datei"
               @change="dateiGewaehlt" />
        <img v-if="hochgeladen" :src="'data:image/png;base64,' + hochgeladen" alt=""
             class="uw-vorschau" data-testid="uw-upload-vorschau" />
      </section>

      <label class="uw-speichern">
        <input v-model="speichern" type="checkbox" data-testid="uw-speichern" />
        {{ $t('signatur.unterschreiben.alsMeineSpeichern') }}
      </label>
    </template>
    <template #fuss>
      <button class="btn-sekundaer" @click="$emit('close')">{{ $t('signatur.abbrechen') }}</button>
      <button class="btn-primary" :disabled="!kannUebernehmen || busy" data-testid="uw-uebernehmen"
              @click="uebernehmen">
        {{ busy ? '⏳' : $t('signatur.unterschreiben.uebernehmen') }}
      </button>
    </template>
  </ModalRahmen>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useSignaturStore, type BildAuftrag, type MeineUnterschrift } from '../../stores/signatur'
import { useAuthStore } from '../../stores/auth'
import { fehlerText } from '../../utils/fehler'
import FehlerHinweis from '../shared/FehlerHinweis.vue'
import ModalRahmen from '../shared/ModalRahmen.vue'

export interface Gewaehlt {
  auftrag: BildAuftrag
  /** Data-URL zur Anzeige im Feld. */
  vorschau: string
  speichern: boolean
}

const emit = defineEmits<{ close: []; gewaehlt: [wahl: Gewaehlt] }>()

const { t } = useI18n()
const store = useSignaturStore()
const auth = useAuthStore()

const REITER = ['stil', 'zeichnen', 'hochladen'] as const
type Reiter = typeof REITER[number]
const reiter = ref<Reiter>('stil')
const fehler = ref('')
const busy = ref(false)
const speichern = ref(true)
const meine = ref<MeineUnterschrift | null>(null)

// ── Stil ──────────────────────────────────────────────────────────────────
const stile = ref<Array<{ key: string; name: string }>>([])
const stil = ref('')
const name = ref('')
const vorschauen = reactive<Record<string, string>>({})
let entprellen: ReturnType<typeof setTimeout> | null = null

async function vorschauenLaden() {
  const n = name.value.trim()
  for (const k of Object.keys(vorschauen)) delete vorschauen[k]
  if (!n) return
  for (const s of stile.value) {
    try {
      vorschauen[s.key] = 'data:image/png;base64,' + await store.generiere(n, s.key)
    } catch (e) {
      fehler.value = fehlerText(e)
      return
    }
  }
}

watch(name, () => {
  if (entprellen) clearTimeout(entprellen)
  entprellen = setTimeout(vorschauenLaden, 350)
})

// ── Zeichnen ──────────────────────────────────────────────────────────────
const leinwand = ref<HTMLCanvasElement | null>(null)
let zeichnetGerade = false
const gezeichnet = ref(false)

function punkt(e: PointerEvent): [number, number] {
  const c = leinwand.value!
  const r = c.getBoundingClientRect()
  return [(e.clientX - r.left) * (c.width / r.width), (e.clientY - r.top) * (c.height / r.height)]
}

function zeichneStart(e: PointerEvent) {
  const ctx = leinwand.value?.getContext('2d')
  if (!ctx) return
  zeichnetGerade = true
  leinwand.value!.setPointerCapture(e.pointerId)
  ctx.lineWidth = 4
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  ctx.strokeStyle = '#162678'
  ctx.beginPath()
  ctx.moveTo(...punkt(e))
}

function zeichne(e: PointerEvent) {
  if (!zeichnetGerade) return
  const ctx = leinwand.value?.getContext('2d')
  if (!ctx) return
  ctx.lineTo(...punkt(e))
  ctx.stroke()
  gezeichnet.value = true
}

function zeichneEnde() { zeichnetGerade = false }

function leeren() {
  const c = leinwand.value
  c?.getContext('2d')?.clearRect(0, 0, c.width, c.height)
  gezeichnet.value = false
}

watch(reiter, async (r) => { if (r === 'zeichnen') { await nextTick(); gezeichnet.value = false } })

// ── Hochladen ─────────────────────────────────────────────────────────────
const hochgeladen = ref('')

async function dateiGewaehlt(ev: Event) {
  const el = ev.target as HTMLInputElement
  const datei = el.files?.[0]
  hochgeladen.value = ''
  if (!datei) return
  if (datei.size > 2 * 1024 * 1024) {
    fehler.value = t('signatur.unterschreiben.zuGross')
    return
  }
  busy.value = true
  try {
    const puffer = new Uint8Array(await datei.arrayBuffer())
    let bin = ''
    for (let i = 0; i < puffer.length; i++) bin += String.fromCharCode(puffer[i])
    hochgeladen.value = await store.normalisiere(btoa(bin))
  } catch (e) {
    fehler.value = fehlerText(e)
  } finally {
    busy.value = false
  }
}

// ── Übernehmen ────────────────────────────────────────────────────────────
const kannUebernehmen = computed(() =>
  reiter.value === 'stil' ? !!(name.value.trim() && stil.value && vorschauen[stil.value])
    : reiter.value === 'zeichnen' ? gezeichnet.value
      : !!hochgeladen.value)

function nimmMeine() {
  if (!meine.value?.png_b64) return
  emit('gewaehlt', { auftrag: { art: 'meine' },
                     vorschau: 'data:image/png;base64,' + meine.value.png_b64, speichern: false })
}

async function uebernehmen() {
  fehler.value = ''
  busy.value = true
  try {
    if (reiter.value === 'stil') {
      emit('gewaehlt', { auftrag: { art: 'generiert', name: name.value.trim(), stil: stil.value },
                         vorschau: vorschauen[stil.value], speichern: speichern.value })
    } else if (reiter.value === 'zeichnen') {
      const roh = leinwand.value!.toDataURL('image/png').split(',')[1]
      // Freistellen beim Server — angezeigt wird, was ins Dokument kommt.
      const png = await store.normalisiere(roh)
      emit('gewaehlt', { auftrag: { art: 'gezeichnet', png_b64: png },
                         vorschau: 'data:image/png;base64,' + png, speichern: speichern.value })
    } else {
      emit('gewaehlt', { auftrag: { art: 'hochgeladen', png_b64: hochgeladen.value },
                         vorschau: 'data:image/png;base64,' + hochgeladen.value,
                         speichern: speichern.value })
    }
  } catch (e) {
    fehler.value = fehlerText(e)
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  try {
    const [st, m] = await Promise.all([store.ladeStile(), store.ladeMeine()])
    stile.value = st.stile
    stil.value = st.standard
    meine.value = m
    // Nur ein LEERES Feld vorbelegen: Wer schneller tippt, als die Stile laden,
    // verlor sonst seine Eingabe (Fund im lokalen E2E, #2234).
    if (!name.value.trim()) {
      name.value = st.name && !st.name.includes('@') ? st.name
        : (auth.user?.display_name || '')
    } else {
      await vorschauenLaden()
    }
  } catch (e) {
    fehler.value = fehlerText(e)
  }
})
</script>

<style scoped>
.uw-meine { display: flex; align-items: center; gap: 0.8rem; background: #eef6ff;
  border: 1px solid #9cc3ee; border-radius: 6px; padding: 0.5rem 0.8rem; margin-bottom: 0.8rem; }
.uw-vorschau-klein { max-height: 48px; max-width: 220px; }
.uw-reiter { display: flex; gap: 0.3rem; border-bottom: 1px solid #ddd; margin-bottom: 0.8rem; }
.uw-reiter-knopf { background: none; border: none; padding: 0.5rem 0.9rem; cursor: pointer;
  border-bottom: 3px solid transparent; font: inherit; }
.uw-reiter-knopf.aktiv { border-bottom-color: var(--color-primary, #1f4e79); font-weight: 600; }
.uw-teil { display: flex; flex-direction: column; gap: 0.6rem; }
.uw-label { display: flex; flex-direction: column; gap: 0.2rem; max-width: 26rem; }
.uw-label input { padding: 0.4rem; font: inherit; }
.uw-stile { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 0.5rem; }
.uw-stil { background: #fff; border: 2px solid #ddd; border-radius: 6px; padding: 0.5rem;
  min-height: 84px; display: flex; align-items: center; justify-content: center; cursor: pointer; }
.uw-stil.aktiv { border-color: var(--color-primary, #1f4e79); background: #f3f8ff; }
.uw-stil img { max-width: 100%; max-height: 70px; }
.uw-platzhalter { color: #999; }
.uw-leinwand { width: 100%; height: auto; aspect-ratio: 900 / 260; border: 1px dashed #888;
  border-radius: 6px; background: #fff; touch-action: none; cursor: crosshair; }
.uw-vorschau { max-width: 100%; max-height: 140px; border: 1px dashed #ccc; background: #fff;
  align-self: flex-start; }
.uw-hinweis { color: #555; font-size: 0.9em; margin: 0; }
.uw-speichern { display: flex; gap: 0.4rem; align-items: center; margin-top: 0.9rem; }
</style>
