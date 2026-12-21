<template>
  <!-- #2281: Auswahl per Dropdown mit Fragentext. Bei großen Gutachten (14+ Fragen)
       sagte eine Knopfleiste „Frage 1 … Frage 14“ nicht mehr, welche Frage welche ist. -->
  <div class="bf-filter">
    <label class="bf-label" for="bf-filter-sel">Beweisfrage</label>
    <button type="button" class="nav" :disabled="!kannBlaettern(-1)" :title="$t('gutachten.forensik.vorherigeBeweisfrage')"
            :aria-label="$t('gutachten.forensik.vorherigeBeweisfrage')" @click="blaettern(-1)">◀</button>
    <select id="bf-filter-sel" class="bf-sel" :value="String(modelValue)"
            :title="aktiveFrage ? `Beweisfrage ${aktiveFrage.nr}: ${aktiveFrage.frage_text || ''}` : ''"
            @change="waehleText(($event.target as HTMLSelectElement).value)">
      <option value="alle">Alle Beweisfragen ({{ eintraege.length }})</option>
      <option value="allgemein">Allgemein — ohne Beweisfrage ({{ zaehle('allgemein') }})</option>
      <option v-for="f in fragen" :key="f.id" :value="String(f.id)">
        Frage {{ f.nr }} — {{ kurz(f) }} ({{ zaehle(f.id) }})
      </option>
    </select>
    <button type="button" class="nav" :disabled="!kannBlaettern(1)" :title="$t('gutachten.forensik.naechsteBeweisfrage')"
            :aria-label="$t('gutachten.forensik.naechsteBeweisfrage')" @click="blaettern(1)">▶</button>
  </div>
  <p v-if="aktiveFrage" class="bf-frage">
    <strong>Beweisfrage {{ aktiveFrage.nr }}:</strong> {{ aktiveFrage.frage_text }}
  </p>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { gehoertZu, type FrageFilter } from '../../utils/beweisfragen'

const props = defineProps<{
  modelValue: FrageFilter
  fragen: any[]
  eintraege: any[]
}>()
const emit = defineEmits<{ (e: 'update:modelValue', v: FrageFilter): void }>()

const waehle = (v: FrageFilter) => emit('update:modelValue', v)
/** Der Select liefert Text; Fragen-IDs sind Zahlen. */
const waehleText = (v: string) => waehle(v === 'alle' || v === 'allgemein' ? v : Number(v))

const zaehle = (ff: FrageFilter) => props.eintraege.filter((e) => gehoertZu(e, ff)).length

const kurz = (f: any) => {
  const t = String(f.frage_text || '').replace(/\s+/g, ' ').trim()
  return t.length > 90 ? `${t.slice(0, 87)}…` : t
}

const aktiveFrage = computed(() =>
  typeof props.modelValue === 'number' ? props.fragen.find((f) => f.id === props.modelValue) : null)

// Blättern in der Reihenfolge des Selects: Alle → Allgemein → Frage 1 … n
const stationen = computed<FrageFilter[]>(() => ['alle', 'allgemein', ...props.fragen.map((f) => f.id)])
const pos = computed(() => stationen.value.indexOf(props.modelValue))
const kannBlaettern = (d: number) => pos.value + d >= 0 && pos.value + d < stationen.value.length
const blaettern = (d: number) => { if (kannBlaettern(d)) waehle(stationen.value[pos.value + d]) }
</script>

<style scoped>
.bf-filter { display: flex; align-items: center; gap: 6px; }
.bf-label { font-size: 13px; font-weight: 600; color: #555; margin-right: 2px; }
.bf-sel { flex: 1; min-width: 0; max-width: 820px; padding: 7px 10px; font: inherit; font-size: 14px;
          border: 1px solid var(--color-border); border-radius: 6px; background: var(--color-surface, #fff); }
.bf-sel:focus { outline: none; border-color: var(--color-primary); box-shadow: 0 0 0 3px rgba(21, 101, 192, .12); }
.nav { border: 1px solid var(--color-border); background: var(--color-surface, #fff); color: var(--color-primary);
       border-radius: 6px; padding: 6px 9px; cursor: pointer; font-size: 12px; }
.nav:hover:not(:disabled) { border-color: var(--color-primary); }
.nav:disabled { opacity: .4; cursor: default; }
.bf-frage { margin: 2px 0 0; padding: 8px 12px; background: #e3f2fd; border-left: 3px solid #1565c0;
            border-radius: 0 6px 6px 0; font-size: 13px; }
</style>
