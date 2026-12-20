<!-- #2312 — Hinweisliste der Logikprüfung (formale Prüfung und KI, gleiche Form). -->
<template>
  <ul class="lh">
    <li v-for="(h, i) in hinweise" :key="i" :class="'a-' + h.art">
      <span class="art">{{ ART[h.art] || h.art }}</span> <strong>{{ h.stelle }}</strong>
      <div>{{ h.beschreibung }}</div>
      <div v-if="h.vorschlag" class="vorschlag">→ {{ h.vorschlag }}</div>
      <div v-if="h.bezug?.length" class="bezug">Bezug: {{ h.bezug.join(', ') }}</div>
      <KorrekturBox v-if="h.korrektur" :projekt="projekt" :korrektur="h.korrektur" :problem="`${h.stelle}: ${h.beschreibung}`"
                    :vorschlag="h.vorschlag" :entwurf="entwurf" :anbieter="anbieter" @uebernommen="(d: any) => emit('uebernommen', d)" />
      <button v-else-if="h.ziel?.id" class="link" @click="emit('oeffnen', h.ziel.art, h.ziel.id)">✏ im Formular ändern</button>
    </li>
  </ul>
</template>

<script setup lang="ts">
import KorrekturBox from './KorrekturBox.vue'

withDefaults(defineProps<{ hinweise: any[]; projekt: string; entwurf?: any; anbieter?: string }>(),
  { entwurf: null, anbieter: '' })
const emit = defineEmits<{ uebernommen: [ergebnis: any]; oeffnen: [art: any, id: number] }>()
const ART: Record<string, string> = {
  luecke: 'Lücke', widerspruch: 'Widerspruch', sprung: 'Begründungssprung',
  rechtsbegriff: 'Rechtsbegriff', formulierung: 'Formulierung',
}
</script>

<style scoped>
.lh { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.lh li { border-left: 4px solid #90a4ae; background: #fafafa; padding: 6px 10px; font-size: 13px; }
.lh .a-luecke { border-color: #f9a825; }
.lh .a-widerspruch, .lh .a-sprung { border-color: #c62828; }
.lh .a-rechtsbegriff { border-color: #6a1b9a; }
.art { font-size: 11px; font-weight: 700; background: #eceff1; border-radius: 8px; padding: 1px 8px; }
.vorschlag { color: #1565c0; }
.link { background: none; border: none; padding: 0; color: #1565c0; font-size: 13px; cursor: pointer; }
.bezug { color: #607d8b; font-size: 12px; }
</style>
