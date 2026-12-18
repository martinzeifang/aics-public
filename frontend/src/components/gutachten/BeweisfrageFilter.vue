<!--
  Filter „Befunde/Beurteilungen je Beweisfrage“ (#2271).

  Bei 14 Beweisfragen wurden die Reiter Befunde und Beurteilungen
  unübersichtlich. Die Chips zeigen, wie viele Einträge zu jeder Frage gehören,
  und filtern auf eine Frage. Zur Frage gehören Einträge, deren **Haupt**frage
  sie ist, und Einträge, die sie als **weitere** Frage nennen.

  Die Komponente zählt nur. Welche Einträge zu welcher Frage gehören und welche
  Nummer sie tragen, rechnet der Server (gutachten/nummerierung.py); eine zweite
  Rechnung hier wäre die zweite Wahrheit (#1703/S9).
-->
<template>
  <div class="bf-filter" role="tablist" aria-label="Nach Beweisfrage filtern">
    <button type="button" role="tab" :aria-selected="modelValue === 'alle'"
            :class="['chip', { aktiv: modelValue === 'alle' }]" @click="waehle('alle')">
      Alle <span class="anz">{{ eintraege.length }}</span>
    </button>
    <button type="button" role="tab" :aria-selected="modelValue === 'allgemein'"
            :class="['chip', { aktiv: modelValue === 'allgemein' }]"
            title="Einträge ohne Beweisfrage" @click="waehle('allgemein')">
      Allgemein <span class="anz">{{ zaehle('allgemein') }}</span>
    </button>
    <button v-for="f in fragen" :key="f.id" type="button" role="tab"
            :aria-selected="modelValue === f.id"
            :class="['chip', { aktiv: modelValue === f.id, leer: !zaehle(f.id) }]"
            :title="`Beweisfrage ${f.nr}: ${f.frage_text || ''}`" @click="waehle(f.id)">
      Frage {{ f.nr }} <span class="anz">{{ zaehle(f.id) }}</span>
    </button>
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

const zaehle = (ff: FrageFilter) => props.eintraege.filter((e) => gehoertZu(e, ff)).length

const aktiveFrage = computed(() =>
  typeof props.modelValue === 'number' ? props.fragen.find((f) => f.id === props.modelValue) : null)
</script>


<style scoped>
.bf-filter { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0 6px; }
.chip { border: 1px solid #b0bec5; background: #fff; border-radius: 14px; padding: 3px 10px;
        font-size: 12px; cursor: pointer; line-height: 1.6; }
.chip:hover { border-color: #1565c0; }
.chip.aktiv { background: #1565c0; border-color: #1565c0; color: #fff; }
.chip.leer:not(.aktiv) { color: #90a4ae; }
.anz { display: inline-block; min-width: 1.4em; margin-left: 4px; padding: 0 5px; border-radius: 8px;
       background: rgba(0, 0, 0, .08); font-size: 11px; text-align: center; }
.chip.aktiv .anz { background: rgba(255, 255, 255, .25); }
.bf-frage { margin: 2px 0 10px; padding: 6px 10px; background: #e3f2fd; border-left: 3px solid #1565c0;
            font-size: 13px; }
</style>
