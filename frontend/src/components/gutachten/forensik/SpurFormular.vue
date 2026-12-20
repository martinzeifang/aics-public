<template>
  <div class="raster">
    <label class="feld">Art
      <select v-model="m.art">
        <option v-for="(l, k) in ARTEN" :key="k" :value="k">{{ l }}</option>
      </select>
    </label>
    <label class="feld">Zeitpunkt (wie in der Quelle, mit Zeitzone)
      <input v-model="m.zeitpunkt_roh" placeholder="2026-03-02T08:15:00Z" />
    </label>
    <label class="feld">Akteur / Konto / Host
      <input v-model="m.akteur" />
    </label>
    <label class="feld">Beweisfrage
      <select v-model="m.beweisfrage_id">
        <option :value="null">— keine —</option>
        <option v-for="f in beweisfragen" :key="f.id" :value="f.id">{{ f.nr }} {{ kurz(f.frage_text) }}</option>
      </select>
    </label>
    <label class="feld breit">Titel
      <input v-model="m.titel" />
    </label>
    <label class="feld breit">Beschreibung
      <textarea v-model="m.beschreibung" rows="3" />
    </label>
    <label class="feld">Quelle / Artefakt
      <input v-model="m.quelle" :placeholder="$t('gutachten.forensik.fundstelleDateiBeispiel')" />
    </label>
    <label class="feld">Fundstelle im Bericht
      <input v-model="m.fundstelle" :placeholder="$t('gutachten.forensik.fundstelleBerichtBeispiel')" />
    </label>
    <label class="feld">Werkzeug
      <input v-model="m.werkzeug_name" />
    </label>
    <label class="feld">Version
      <input v-model="m.werkzeug_version" />
    </label>
    <label class="feld">Konfidenz
      <input v-model="m.konfidenz" />
    </label>
    <label class="feld">Hash
      <input v-model="m.hash_wert" class="code" />
    </label>
    <label class="feld breit">Vorbehalt der Quelle
      <input v-model="m.vorbehalt" :placeholder="$t('gutachten.forensik.vorbehaltBeispiel')" />
    </label>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { SPUR_ARTEN as ARTEN } from './spurArten'

// Das übergebene (reaktive) Objekt wird an Ort und Stelle bearbeitet.
const props = defineProps<{ modelValue: any; beweisfragen: any[] }>()
const m = computed(() => props.modelValue)
const kurz = (t: string) => (t || '').length > 70 ? t.slice(0, 68) + '…' : (t || '')
</script>

<style scoped src="./forensik.css"></style>
