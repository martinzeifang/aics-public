<!--
  Zuordnung eines Befunds/einer Beurteilung zu Beweisfragen (#2271).

  Standard ist **eine** Frage (Hauptfrage). Sie bestimmt die Nummer
  (Befund zu Frage 3 → 4.3.1). Weitere Fragen sind optional und eingeklappt:
  Sie lassen den Eintrag auch im Filter dieser Fragen erscheinen und werden im
  Gutachten genannt, ändern aber die Nummer nicht.

  Die Hand-Nummer gibt es nur ohne Hauptfrage („allgemein“). Mit Hauptfrage
  vergibt der Server die Nummer, und ein Eingabefeld dafür wäre ein Feld ohne
  Wirkung (#1805).
-->
<template>
  <div class="bfz">
    <div class="row">
      <label class="haupt">Beweisfrage
        <select :value="haupt ?? ''" @change="setHaupt(($event.target as HTMLSelectElement).value)">
          <option value="">Allgemein (ohne Beweisfrage)</option>
          <option v-for="f in fragen" :key="f.id" :value="f.id">Frage {{ f.nr }} — {{ kurz(f) }}</option>
        </select>
      </label>
      <label v-if="haupt == null" class="nr">Nr
        <input :value="nr" :placeholder="$t('gutachten.forensik.leerAutomatisch')" @input="emit('update:nr', ($event.target as HTMLInputElement).value)" />
      </label>
      <span v-else class="auto" :title="`Nummer ergibt sich aus Beweisfrage ${hauptNr}`">
        Nr. automatisch ({{ kapitel }}.{{ hauptNr }}.n)
      </span>
    </div>
    <!-- #2281: voller Wortlaut — das Dropdown kürzt lange Fragen -->
    <p v-if="hauptFrage" class="volltext" :title="hauptFrage.frage_text">{{ hauptFrage.frage_text }}</p>
    <details v-if="andere.length" :open="weitere.length > 0" class="weitere">
      <summary>
        Weitere Beweisfragen (optional)
        <span v-if="weitere.length" class="sel">· {{ weitereText }}</span>
      </summary>
      <label v-for="f in andere" :key="f.id" class="chk">
        <input type="checkbox" :checked="weitere.includes(f.id)" @change="toggle(f.id)" />
        Frage {{ f.nr }} — {{ kurz(f) }}
      </label>
    </details>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  fragen: any[]
  haupt: number | null | undefined
  weitere: number[]
  nr?: string
  kapitel: 4 | 5
}>()
const emit = defineEmits<{
  (e: 'update:haupt', v: number | null): void
  (e: 'update:weitere', v: number[]): void
  (e: 'update:nr', v: string): void
}>()

const hauptFrage = computed(() => props.haupt == null ? null : props.fragen.find((f: any) => f.id === props.haupt) || null)
const kurz = (f: any) => {
  const t = String(f.frage_text || '').replace(/\s+/g, ' ').trim()
  return t.length > 80 ? `${t.slice(0, 77)}…` : t
}
const hauptNr = computed(() => props.fragen.find((f) => f.id === props.haupt)?.nr ?? '?')
const andere = computed(() => props.fragen.filter((f) => f.id !== props.haupt))
const weitereText = computed(() => props.fragen.filter((f) => props.weitere.includes(f.id))
  .map((f) => f.nr).join(', '))

const setHaupt = (v: string) => {
  const id = v === '' ? null : Number(v)
  emit('update:haupt', id)
  // Die Hauptfrage ist nicht zugleich „weitere“ Frage.
  if (id != null && props.weitere.includes(id)) emit('update:weitere', props.weitere.filter((x) => x !== id))
}
const toggle = (id: number) => emit('update:weitere',
  props.weitere.includes(id) ? props.weitere.filter((x) => x !== id) : [...props.weitere, id])
</script>

<style scoped>
.bfz { display: flex; flex-direction: column; gap: 4px; }
.row { display: flex; gap: 8px; align-items: flex-end; flex-wrap: wrap; }
.haupt { flex: 1; min-width: 240px; display: flex; flex-direction: column; font-size: 12px; }
.nr { width: 150px; display: flex; flex-direction: column; font-size: 12px; }
.auto { font-size: 12px; color: #546e7a; padding-bottom: 6px; }
.weitere { font-size: 12px; }
.weitere summary { cursor: pointer; color: #1565c0; }
.sel { color: #546e7a; }
.volltext { margin: 0; padding: 6px 10px; font-size: 12px; color: #37474f; background: #f5f8fc;
  border-left: 3px solid #90caf9; border-radius: 0 4px 4px 0; white-space: pre-wrap; }
.chk { display: block; margin: 2px 0 2px 12px; font-weight: normal; }
/* #2277: gleiche Feldoptik wie die übrigen Eingaben des Formulars */
.bfz select, .bfz input { padding: 7px 10px; border: 1px solid var(--color-border); border-radius: 6px;
  font: inherit; font-size: 14px; background: var(--color-surface, #fff); }
.haupt, .nr { color: #555; gap: 4px; font-size: 13px; }
</style>
