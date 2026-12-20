<!-- #2312 — Hinweisliste der Logikprüfung (formale Prüfung und KI, gleiche Form). -->
<template>
  <ul class="lh">
    <li v-for="(h, i) in hinweise" :key="i" :class="'a-' + h.art">
      <span class="art">{{ ART[h.art] || h.art }}</span> <strong>{{ h.stelle }}</strong>
      <div>{{ h.beschreibung }}</div>
      <div v-if="h.vorschlag" class="vorschlag">→ {{ h.vorschlag }}</div>
      <div v-if="h.bezug?.length" class="bezug">Bezug: {{ h.bezug.join(', ') }}</div>
    </li>
  </ul>
</template>

<script setup lang="ts">
defineProps<{ hinweise: any[] }>()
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
.bezug { color: #607d8b; font-size: 12px; }
</style>
