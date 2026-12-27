<!--
  „✍️ Unterschreiben & herunterladen" — der Einstieg direkt vor dem Download
  (#2232). Für jedes Dokument, das die Suite als PDF erzeugt: EU-Konformitäts-
  erklärung (CRA, AI Act), Berichte im Berichts-Center.

  Ablauf: PDF holen (über den Weg, den der normale Download nimmt — keine
  zweite Erzeugung) → Signaturvorgang anlegen (Herkunft = Modul/Projekt/Typ, im
  Revisionspfad und in der Unterschriften-Liste sichtbar) → Unterschreiben-
  Dialog → signiertes PDF speichern.

  Sichtbar nur mit `signatur:prepare` **und** `signatur:sign`: Ein Knopf, der
  danach mit 403 endet, wäre einer ohne Wirkung (#1805).
-->
<template>
  <button v-if="darf" type="button" :class="klasse" :disabled="busy || disabled || !!sperrgrund"
          :title="sperrgrund || $t('signatur.unterschreiben.knopfTitel')" data-testid="unterschreiben-knopf"
          @click="starten">
    {{ busy ? '⏳' : (beschriftung || $t('signatur.unterschreiben.knopf')) }}
  </button>
  <!-- #2235/#1898: Der Grund steht AM Knopf, nicht nur im Tooltip. -->
  <span v-if="darf && sperrgrund" class="uk-sperre" data-testid="unterschreiben-sperre">{{ sperrgrund }}</span>
  <p v-if="fehler" class="uk-fehler" role="alert">{{ fehler }}
    <button type="button" class="uk-x" :aria-label="$t('common.close')" @click="fehler = ''">✕</button>
  </p>
  <UnterschreibenDialog v-if="vorgangId" :vorgang-id="vorgangId" :dateiname="dateiname"
                        sofort-herunterladen @close="vorgangId = null" @fertig="fertigId = $event" />
  <p v-if="fertigId && !vorgangId" class="uk-ok" data-testid="unterschreiben-fertig">
    {{ $t('signatur.unterschreiben.imArchiv', { n: fertigId }) }}
    <router-link to="/signatur">{{ $t('signatur.unterschreiben.zurListe') }}</router-link>
  </p>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useSignaturStore } from '../../stores/signatur'
import { useAuthStore } from '../../stores/auth'
import { fehlerText } from '../../utils/fehler'
import { pdfFehlerText } from '../../utils/pdfFehler'
import UnterschreibenDialog from './UnterschreibenDialog.vue'
import { modulAbgeschaltet } from '../../utils/modulAbgeschaltet'

const props = withDefaults(defineProps<{
  /** Liefert das PDF — derselbe Weg wie der normale Download. */
  pdfLaden: () => Promise<Blob>
  titel: string
  dateiname: string
  herkunftModul: string
  herkunftId?: string
  projektName?: string
  /** Empfohlene Stufe (AES für die EU-KE); ohne eingerichtetes Zertifikat SES. */
  stufe?: 'SES' | 'AES'
  beschriftung?: string
  klasse?: string
  disabled?: boolean
  /** Warum gerade nicht unterschrieben werden kann (z. B. Erklärung nicht ausgestellt). */
  sperrgrund?: string
}>(), { herkunftId: '', projektName: '', stufe: 'SES', beschriftung: '',
        klasse: 'btn-secondary', disabled: false, sperrgrund: '' })

const { t } = useI18n()
const store = useSignaturStore()
const auth = useAuthStore()
const busy = ref(false)
const fehler = ref('')
const vorgangId = ref<number | null>(null)
/** Zuletzt unterschriebener Vorgang — der Weg dorthin bleibt sichtbar. */
const fertigId = ref<number | null>(null)

// #2288: Bei abgeschaltetem Modul gibt es den Knopf nicht — der Server wiese ihn ab.
const darf = computed(() => !modulAbgeschaltet('signatur', auth.user)
  && auth.hasPermission('signatur:prepare') && auth.hasPermission('signatur:sign'))

async function waehleStufe(): Promise<string> {
  if (props.stufe === 'SES') return 'SES'
  // AES nur, wenn der lokale Anbieter sie gerade kann (Zertifikat eingerichtet,
  // #2218) — sonst entstünde ein Vorgang, der sich nicht signieren lässt.
  if (!store.anbieter.length) await store.ladeAnbieter()
  const lokal = store.anbieter.find(a => a.name === 'lokal')
  return lokal?.verfuegbar && (lokal.stufen ?? []).includes(props.stufe) ? props.stufe : 'SES'
}

async function starten() {
  fehler.value = ''
  fertigId.value = null
  busy.value = true
  try {
    let pdf: Blob
    try {
      pdf = await props.pdfLaden()
    } catch (e) {
      fehler.value = await pdfFehlerText(e, t('common.downloadFehlgeschlagen'))
      return
    }
    const v = await store.anlegenAusBlob(pdf, {
      titel: props.titel, stufe: await waehleStufe(), herkunft_modul: props.herkunftModul,
      herkunft_id: props.herkunftId, projekt_name: props.projektName,
    })
    vorgangId.value = v.id
  } catch (e) {
    fehler.value = fehlerText(e)
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.uk-fehler { color: #a00; font-size: 0.88em; margin: 0.3rem 0; }
.uk-sperre { color: #8a6d00; font-size: 0.85em; align-self: center; }
.uk-ok { color: #1a7f37; font-size: 0.88em; margin: 0.3rem 0; }
.uk-x { background: none; border: none; cursor: pointer; color: #a00; }
</style>
