<!--
  Unterschreiben wie in DocuSign (#2231): Dokument sehen, Felder setzen,
  Unterschrift wählen, zustimmen, fertig.

  Die Seiten rendert der Server (pypdfium2); hier wird nur in relativen
  Koordinaten (0..1 je Seite, Ursprung oben links) gerechnet. Was der Server
  stempelt, steht damit genau dort, wo das Feld in der Vorschau liegt — die
  Umrechnung in PDF-Punkte macht eine Stelle (shared/signatur/stempel.py).

  Felder werden beim Ändern (entprellt) gespeichert: Wer den Dialog schließt,
  findet seine Platzierung beim nächsten Öffnen wieder.
-->
<template>
  <ModalRahmen :titel="titel" breite="voll" :hintergrund-schliesst="false" @close="$emit('close')">
    <template #inhalt>
      <FehlerHinweis :text="fehler" art="fehler" @close="fehler = ''" />

      <div v-if="laedt" class="ud-laedt">{{ $t('signatur.unterschreiben.laedt') }}</div>

      <div v-else-if="!unterschreibbar && !fertig" class="ud-hinweis" data-testid="ud-nicht-moeglich">
        {{ nichtMoeglichText }}
      </div>

      <div v-else class="ud-rahmen">
        <!-- Leiste -->
        <aside class="ud-leiste">
          <template v-if="!fertig">
            <h4>{{ $t('signatur.unterschreiben.felder') }}</h4>
            <p class="ud-klein">{{ $t('signatur.unterschreiben.felderHinweis') }}</p>
            <button v-for="ft in FELDTYPEN" :key="ft" type="button"
                    :class="['ud-palette', { aktiv: platzierModus === ft }]"
                    :data-testid="'ud-palette-' + ft"
                    @click="platzierModus = platzierModus === ft ? null : ft">
              {{ $t('signatur.unterschreiben.typ.' + ft) }}
            </button>
            <p v-if="platzierModus" class="ud-modus" data-testid="ud-modus">
              {{ $t('signatur.unterschreiben.klickAufSeite') }}
            </p>
            <button v-if="vorschlaege.length" type="button" class="btn-sekundaer ud-vorschlag"
                    data-testid="ud-vorschlag" @click="vorschlagUebernehmen">
              {{ $t('signatur.unterschreiben.vorschlag') }}
            </button>

            <h4>{{ $t('signatur.unterschreiben.meineUnterschrift') }}</h4>
            <div class="ud-sig">
              <img v-if="wahl" :src="wahl.vorschau" alt="" data-testid="ud-sig-vorschau" />
              <span v-else class="ud-klein">{{ $t('signatur.unterschreiben.nochKeine') }}</span>
            </div>
            <button type="button" class="btn-sekundaer" data-testid="ud-waehlen"
                    @click="zeigeWahl = true">
              {{ wahl ? $t('signatur.unterschreiben.aendern') : $t('signatur.unterschreiben.waehlen') }}
            </button>

            <h4>{{ $t('signatur.unterschreiben.gesetzt', { n: felder.length }) }}</h4>
            <ul class="ud-liste" data-testid="ud-feldliste">
              <li v-for="(f, i) in felder" :key="i">
                <button type="button" class="ud-link" @click="zeigeFeld(i)">
                  {{ $t('signatur.unterschreiben.typ.' + f.typ) }} · {{ $t('signatur.unterschreiben.seiteN', { n: f.seite }) }}
                </button>
                <button type="button" class="ud-x" :aria-label="$t('signatur.unterschreiben.entfernen')"
                        @click="entferne(i)">✕</button>
              </li>
            </ul>
            <p class="ud-klein">{{ $t('signatur.unterschreiben.stufeInfo', { stufe: vorgang?.stufe }) }}</p>
          </template>
          <template v-else>
            <div class="ud-fertig" data-testid="ud-fertig">
              <p class="ud-gross">{{ $t('signatur.unterschreiben.fertigTitel') }}</p>
              <p class="ud-klein">{{ $t('signatur.unterschreiben.fertigText', { stufe: vorgang?.stufe }) }}</p>
              <button class="btn-primary" data-testid="ud-download" @click="herunterladen">
                {{ $t('signatur.unterschreiben.herunterladen') }}
              </button>
            </div>
          </template>
        </aside>

        <!-- Seiten -->
        <div ref="ansicht" class="ud-ansicht" data-testid="ud-ansicht">
          <p v-if="mehrSeiten" class="ud-hinweis">
            {{ $t('signatur.unterschreiben.zuVieleSeiten', { n: seiten.length }) }}
          </p>
          <div v-for="s in seiten" :key="s.nr" class="ud-seite-rahmen">
            <div class="ud-seitennr">{{ $t('signatur.unterschreiben.seiteVon', { n: s.nr, gesamt: seiten.length }) }}</div>
            <div :ref="(el) => seitenEl[s.nr] = el as HTMLElement"
                 :class="['ud-seite', { platzieren: !!platzierModus }]"
                 :style="{ aspectRatio: s.breite_pt + ' / ' + s.hoehe_pt }"
                 :data-seite="s.nr" @click="aufSeiteGeklickt($event, s.nr)">
              <img v-if="bilder[s.nr]" :src="bilder[s.nr]" alt="" draggable="false" />
              <div v-else class="ud-seite-laedt">⏳</div>
              <template v-if="!fertig">
                <div v-for="f in felderAufSeite(s.nr)" :key="f.idx"
                     :class="['ud-feld', 'ud-feld-' + f.feld.typ, { fokus: fokus === f.idx }]"
                     :style="feldStil(f.feld)" tabindex="0" :data-testid="'ud-feld-' + f.idx"
                     :aria-label="$t('signatur.unterschreiben.typ.' + f.feld.typ)"
                     @pointerdown.stop="ziehStart($event, f.idx, 'ziehen')" @click.stop
                     @keydown="taste($event, f.idx)" @focus="fokus = f.idx">
                  <img v-if="f.feld.typ === 'unterschrift' && wahl" :src="wahl.vorschau" alt="" draggable="false" />
                  <span v-else class="ud-feld-text">{{ feldText(f.feld.typ) }}</span>
                  <button type="button" class="ud-feld-x" :aria-label="$t('signatur.unterschreiben.entfernen')"
                          @pointerdown.stop @click.stop="entferne(f.idx)">✕</button>
                  <span class="ud-griff" @pointerdown.stop="ziehStart($event, f.idx, 'groesse')"></span>
                </div>
              </template>
            </div>
          </div>
        </div>
      </div>

      <UnterschriftWaehlen v-if="zeigeWahl" @close="zeigeWahl = false" @gewaehlt="gewaehlt" />
    </template>
    <template #fuss>
      <template v-if="!fertig && unterschreibbar">
        <label class="ud-zustimmung">
          <input v-model="zustimmung" type="checkbox" data-testid="ud-zustimmung" />
          {{ $t('signatur.unterschreiben.zustimmung') }}
        </label>
        <span v-if="fehltNoch" class="ud-klein ud-fehlt" data-testid="ud-fehlt">{{ fehltNoch }}</span>
        <button class="btn-sekundaer" @click="$emit('close')">{{ $t('signatur.abbrechen') }}</button>
        <button class="btn-primary" :disabled="!!fehltNoch || busy" data-testid="ud-fertigstellen"
                @click="fertigstellen">
          {{ busy ? $t('signatur.unterschreiben.wirdUnterschrieben')
             : $t('signatur.unterschreiben.fertigstellen') }}
        </button>
      </template>
      <button v-else class="btn-sekundaer" data-testid="ud-schliessen" @click="$emit('close')">
        {{ $t('signatur.detail.schliessen') }}
      </button>
    </template>
  </ModalRahmen>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  useSignaturStore, type FeldTyp, type SeitenInfo, type SignaturFeld,
  type Signaturvorgang,
} from '../../stores/signatur'
import { fehlerText } from '../../utils/fehler'
import { istZeitueberlauf } from '../../utils/langlauf'
import FehlerHinweis from '../shared/FehlerHinweis.vue'
import ModalRahmen from '../shared/ModalRahmen.vue'
import UnterschriftWaehlen, { type Gewaehlt } from './UnterschriftWaehlen.vue'

const props = withDefaults(defineProps<{
  vorgangId: number
  /** Dateiname für das signierte PDF. */
  dateiname?: string
  /** Nach dem Unterschreiben sofort herunterladen (Einstieg „vor dem Download"). */
  sofortHerunterladen?: boolean
}>(), { dateiname: '', sofortHerunterladen: false })

const emit = defineEmits<{ close: []; fertig: [id: number] }>()

const { t, locale } = useI18n()
const store = useSignaturStore()

const FELDTYPEN: FeldTyp[] = ['unterschrift', 'name', 'datum']
const UNTERSCHREIBBAR = ['entwurf', 'vorbereitet', 'ausstehend']
/** Pixelbreite der Seitenbilder — scharf genug zum Platzieren, klein genug zum Laden. */
const RENDER_BREITE = 1200

const vorgang = ref<Signaturvorgang | null>(null)
const seiten = ref<SeitenInfo[]>([])
const anzahlGesamt = ref(0)
const bilder = reactive<Record<number, string>>({})
const seitenEl = reactive<Record<number, HTMLElement | null>>({})
const felder = ref<SignaturFeld[]>([])
const vorschlaege = ref<SignaturFeld[]>([])
const platzierModus = ref<FeldTyp | null>(null)
const fokus = ref(-1)
const wahl = ref<Gewaehlt | null>(null)
const zeigeWahl = ref(false)
const zustimmung = ref(false)
const fehler = ref('')
const laedt = ref(true)
const busy = ref(false)
const fertig = ref(false)
const ansicht = ref<HTMLElement | null>(null)

const titel = computed(() => t('signatur.unterschreiben.titel') +
  (vorgang.value?.titel ? ' — ' + vorgang.value.titel : ''))
const unterschreibbar = computed(() => !!vorgang.value && vorgang.value.anbieter === 'lokal'
  && UNTERSCHREIBBAR.includes(vorgang.value.status))
const nichtMoeglichText = computed(() => !vorgang.value ? ''
  : vorgang.value.anbieter !== 'lokal' ? t('signatur.unterschreiben.nurLokal')
    : t('signatur.unterschreiben.nichtMehr', { status: t('signatur.status.' + vorgang.value.status) }))
const mehrSeiten = computed(() => anzahlGesamt.value > seiten.value.length)

const fehltNoch = computed(() => {
  if (!felder.value.some(f => f.typ === 'unterschrift')) return t('signatur.unterschreiben.fehltFeld')
  if (!wahl.value) return t('signatur.unterschreiben.fehltUnterschrift')
  if (!zustimmung.value) return t('signatur.unterschreiben.fehltZustimmung')
  return ''
})

function feldText(typ: FeldTyp): string {
  if (typ === 'datum') {
    const d = new Date()
    return locale.value === 'en' ? d.toISOString().slice(0, 10)
      : d.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' })
  }
  if (typ === 'name') return t('signatur.unterschreiben.typ.name')
  return t('signatur.unterschreiben.typ.unterschrift')
}

function felderAufSeite(nr: number) {
  return felder.value.map((feld, idx) => ({ feld, idx })).filter(f => f.feld.seite === nr)
}

function feldStil(f: SignaturFeld) {
  return { left: f.x * 100 + '%', top: f.y * 100 + '%',
           width: f.breite * 100 + '%', height: f.hoehe * 100 + '%' }
}

// ── Speichern (entprellt) ─────────────────────────────────────────────────
let speicherZeit: ReturnType<typeof setTimeout> | null = null
/** Laufendes Speichern — „Fertigstellen" wartet darauf (#2239), statt parallel
 *  dieselben Felder zu schreiben. */
let speicherLauf: Promise<unknown> | null = null
function merken() {
  if (!unterschreibbar.value) return
  if (speicherZeit) clearTimeout(speicherZeit)
  speicherZeit = setTimeout(() => {
    speicherZeit = null
    speicherLauf = store.speichereFelder(props.vorgangId, felder.value)
      .catch((e) => { fehler.value = fehlerText(e) })
      .finally(() => { speicherLauf = null })
  }, 600)
}

// ── Platzieren ────────────────────────────────────────────────────────────
function standardGroesse(typ: FeldTyp, s: SeitenInfo): { breite: number; hoehe: number } {
  const pt = { unterschrift: [190, 56], name: [170, 18], datum: [90, 16] }[typ]
  return { breite: Math.min(0.9, pt[0] / s.breite_pt), hoehe: Math.min(0.5, pt[1] / s.hoehe_pt) }
}

function begrenze(f: SignaturFeld): SignaturFeld {
  const breite = Math.min(1, Math.max(0.02, f.breite))
  const hoehe = Math.min(1, Math.max(0.012, f.hoehe))
  return { ...f, breite, hoehe,
           x: Math.min(1 - breite, Math.max(0, f.x)), y: Math.min(1 - hoehe, Math.max(0, f.y)) }
}

function aufSeiteGeklickt(ev: MouseEvent, nr: number) {
  if (!platzierModus.value || fertig.value) return
  const el = seitenEl[nr]
  const s = seiten.value.find(x => x.nr === nr)
  if (!el || !s) return
  const r = el.getBoundingClientRect()
  const g = standardGroesse(platzierModus.value, s)
  const px = (ev.clientX - r.left) / r.width
  const py = (ev.clientY - r.top) / r.height
  felder.value.push(begrenze({ typ: platzierModus.value, seite: nr, ...g,
                               x: px - g.breite / 2, y: py - g.hoehe / 2 }))
  fokus.value = felder.value.length - 1
  platzierModus.value = null
  merken()
}

function entferne(idx: number) {
  felder.value.splice(idx, 1)
  fokus.value = -1
  merken()
}

async function zeigeFeld(idx: number) {
  fokus.value = idx
  // Zum FELD scrollen, nicht zur Seite — eine Seite ist höher als die Ansicht,
  // „Seitenmitte" ließ die Unterschriftszeile außerhalb (#2237). Ohne
  // Animation: eine laufende smooth-Animation brach beim Nachladen ab.
  await nextTick()
  const el = ansicht.value?.querySelector(`[data-testid="ud-feld-${idx}"]`) as HTMLElement | null
  el?.scrollIntoView({ block: 'center' })
}

function vorschlagUebernehmen() {
  const v = vorschlaege.value[0]
  if (!v) return
  felder.value.push(begrenze({ typ: 'unterschrift', seite: v.seite, x: v.x, y: v.y,
                               breite: v.breite, hoehe: v.hoehe }))
  fokus.value = felder.value.length - 1
  zeigeFeld(fokus.value)
  merken()
}

// ── Ziehen / Größe ändern ─────────────────────────────────────────────────
let zug: { idx: number; art: 'ziehen' | 'groesse'; sx: number; sy: number;
           start: SignaturFeld; rect: DOMRect } | null = null

function ziehStart(ev: PointerEvent, idx: number, art: 'ziehen' | 'groesse') {
  const f = felder.value[idx]
  const el = seitenEl[f.seite]
  if (!el) return
  fokus.value = idx
  zug = { idx, art, sx: ev.clientX, sy: ev.clientY, start: { ...f }, rect: el.getBoundingClientRect() }
  window.addEventListener('pointermove', ziehBewegung)
  window.addEventListener('pointerup', ziehEnde, { once: true })
}

function ziehBewegung(ev: PointerEvent) {
  if (!zug) return
  const dx = (ev.clientX - zug.sx) / zug.rect.width
  const dy = (ev.clientY - zug.sy) / zug.rect.height
  const s = zug.start
  felder.value[zug.idx] = begrenze(zug.art === 'ziehen'
    ? { ...s, x: s.x + dx, y: s.y + dy }
    : { ...s, breite: Math.min(1 - s.x, s.breite + dx), hoehe: Math.min(1 - s.y, s.hoehe + dy) })
}

function ziehEnde() {
  window.removeEventListener('pointermove', ziehBewegung)
  if (zug) merken()
  zug = null
}

function taste(ev: KeyboardEvent, idx: number) {
  const schritt = ev.shiftKey ? 0.02 : 0.004
  const f = felder.value[idx]
  const d: Record<string, [number, number]> = {
    ArrowLeft: [-schritt, 0], ArrowRight: [schritt, 0], ArrowUp: [0, -schritt], ArrowDown: [0, schritt] }
  if (ev.key in d) {
    ev.preventDefault()
    felder.value[idx] = begrenze({ ...f, x: f.x + d[ev.key][0], y: f.y + d[ev.key][1] })
    merken()
  } else if (ev.key === 'Delete' || ev.key === 'Backspace') {
    ev.preventDefault()
    entferne(idx)
  }
}

// ── Unterschrift wählen / fertigstellen ───────────────────────────────────
function gewaehlt(w: Gewaehlt) {
  wahl.value = w
  zeigeWahl.value = false
}

async function seitenLaden(fassung = '') {
  const info = await store.ladeSeiten(props.vorgangId, fassung)
  anzahlGesamt.value = info.anzahl
  seiten.value = info.seiten
  for (const k of Object.keys(bilder)) delete bilder[Number(k)]
  // Nacheinander: der Server rendert unter einer Sperre (pdfium ist nicht thread-sicher).
  for (const s of info.seiten) {
    bilder[s.nr] = await store.seitenBild(props.vorgangId, s.nr, RENDER_BREITE, fassung)
  }
}

async function fertigstellen() {
  if (fehltNoch.value || !wahl.value) return
  busy.value = true
  fehler.value = ''
  try {
    if (speicherZeit) { clearTimeout(speicherZeit); speicherZeit = null }
    if (speicherLauf) await speicherLauf
    try {
      await store.unterschreiben(props.vorgangId,
        { bild: wahl.value.auftrag, felder: felder.value, speichern: wahl.value.speichern })
    } catch (e) {
      // #2239: Nach einem Abbruch kann der Server trotzdem signiert haben —
      // nachsehen, statt „fehlgeschlagen" zu behaupten und zum Wiederholen zu
      // verleiten (das endete dann mit „nicht mehr unterschreibbar").
      const d = istZeitueberlauf(e) ? await store.ladeDetail(props.vorgangId) : null
      if (!d || !['signiert', 'archiviert'].includes(d.vorgang.status)) throw e
    }
    // #2236: Erst die signierte Fassung laden, DANN „fertig" zeigen — sonst
    // stand unter „Unterschrieben" für die Dauer des Downloads das Original.
    await seitenLaden('signiert')
    vorgang.value = (await store.ladeDetail(props.vorgangId))?.vorgang ?? vorgang.value
    fertig.value = true
    emit('fertig', props.vorgangId)
    if (props.sofortHerunterladen) await herunterladen()
  } catch (e) {
    fehler.value = fehlerText(e)
  } finally {
    busy.value = false
  }
}

async function herunterladen() {
  try {
    const basis = (props.dateiname || vorgang.value?.titel || `signatur_${props.vorgangId}`)
      .replace(/\.pdf$/i, '').replace(/[^\w.\- äöüÄÖÜß]+/g, '_')
    await store.speichereSigniert(props.vorgangId, `${basis}_${t('signatur.unterschreiben.suffix')}.pdf`)
  } catch (e) {
    fehler.value = fehlerText(e)
  }
}

onMounted(async () => {
  try {
    const d = await store.ladeDetail(props.vorgangId)
    if (!d) { fehler.value = store.fehler; return }
    vorgang.value = d.vorgang
    fertig.value = ['signiert', 'archiviert'].includes(d.vorgang.status)
    laedt.value = false
    if (unterschreibbar.value) {
      const [gespeichert, vor, meine] = await Promise.all([
        store.ladeFelder(props.vorgangId), store.feldVorschlaege(props.vorgangId),
        store.ladeMeine()])
      felder.value = gespeichert
      vorschlaege.value = vor
      if (meine.vorhanden && meine.png_b64) {
        wahl.value = { auftrag: { art: 'meine' }, vorschau: 'data:image/png;base64,' + meine.png_b64,
                       speichern: false }
      }
    }
    await seitenLaden(fertig.value ? 'signiert' : '')
    // Vorschlag gleich anwenden, wenn noch nichts gesetzt ist — wie DocuSigns
    // Vorlagenfelder. Der Mensch sieht es und verschiebt, wenn es nicht passt.
    if (unterschreibbar.value && !felder.value.length && vorschlaege.value.length) vorschlagUebernehmen()
  } catch (e) {
    fehler.value = fehlerText(e)
  } finally {
    laedt.value = false
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('pointermove', ziehBewegung)
  if (speicherZeit) {
    clearTimeout(speicherZeit)
    store.speichereFelder(props.vorgangId, felder.value).catch(() => { /* Dialog ist zu */ })
  }
})
</script>

<style scoped>
.ud-laedt, .ud-hinweis { padding: 1rem; color: #555; }
.ud-rahmen { display: flex; gap: 1rem; height: calc(94vh - 170px); min-height: 400px; }
.ud-leiste { width: 240px; flex: 0 0 240px; overflow-y: auto; display: flex; flex-direction: column;
  gap: 0.45rem; padding-right: 0.5rem; border-right: 1px solid #e5e5e5; }
.ud-leiste h4 { margin: 0.6rem 0 0.1rem; font-size: 0.95em; }
.ud-palette { text-align: left; padding: 0.5rem 0.7rem; border: 1px solid #c8d3e0; background: #f6f9fc;
  border-radius: 6px; cursor: grab; font: inherit; }
.ud-palette.aktiv { background: #fff4c2; border-color: #d4a900; }
.ud-modus { background: #fff4c2; border-radius: 6px; padding: 0.4rem 0.5rem; font-size: 0.88em; margin: 0; }
.ud-vorschlag { margin-top: 0.3rem; }
.ud-sig { min-height: 56px; border: 1px dashed #bbb; border-radius: 6px; display: flex;
  align-items: center; justify-content: center; background: #fff; padding: 0.3rem; }
.ud-sig img { max-width: 100%; max-height: 60px; }
.ud-liste { list-style: none; padding: 0; margin: 0; font-size: 0.88em; }
.ud-liste li { display: flex; justify-content: space-between; align-items: center; gap: 0.3rem; }
.ud-link { background: none; border: none; color: var(--color-primary, #1f4e79); cursor: pointer;
  padding: 0.15rem 0; text-align: left; font: inherit; }
.ud-x { background: none; border: none; color: #a00; cursor: pointer; }
.ud-klein { font-size: 0.85em; color: #555; margin: 0; }
.ud-gross { font-size: 1.15em; font-weight: 600; margin: 0.4rem 0; }
.ud-fertig { display: flex; flex-direction: column; gap: 0.6rem; }
.ud-ansicht { flex: 1; overflow-y: auto; background: #e9ecef; padding: 1rem; border-radius: 6px; }
.ud-seite-rahmen { max-width: 900px; margin: 0 auto 1.2rem; }
.ud-seitennr { font-size: 0.8em; color: #666; margin-bottom: 0.2rem; }
.ud-seite { position: relative; width: 100%; background: #fff; box-shadow: 0 2px 8px rgba(0,0,0,0.18);
  user-select: none; }
.ud-seite.platzieren { cursor: crosshair; outline: 2px dashed #d4a900; }
.ud-seite > img { width: 100%; height: 100%; display: block; }
.ud-seite-laedt { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; }
.ud-feld { position: absolute; box-sizing: border-box; border: 2px solid #d4a900;
  background: rgba(255, 236, 140, 0.45); cursor: move; display: flex; align-items: flex-end;
  touch-action: none; outline: none; }
.ud-feld.fokus { border-color: #1f4e79; box-shadow: 0 0 0 2px rgba(31, 78, 121, 0.35); }
.ud-feld img { max-width: 100%; max-height: 100%; pointer-events: none; }
.ud-feld-text { font-size: 0.75em; padding: 0 0.2rem; color: #5a4600; white-space: nowrap;
  overflow: hidden; pointer-events: none; }
.ud-feld-x { position: absolute; top: -10px; right: -10px; width: 20px; height: 20px; border-radius: 50%;
  border: none; background: #a00; color: #fff; font-size: 11px; line-height: 20px; padding: 0;
  cursor: pointer; }
.ud-griff { position: absolute; right: -6px; bottom: -6px; width: 12px; height: 12px; background: #1f4e79;
  border-radius: 2px; cursor: nwse-resize; }
.ud-zustimmung { display: flex; gap: 0.4rem; align-items: center; margin-right: auto; max-width: 60%; }
.ud-fehlt { color: #8a6d00; }
</style>
