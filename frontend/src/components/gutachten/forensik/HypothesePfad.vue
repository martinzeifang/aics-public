<template>
  <ol v-if="pfad?.length" class="pfad">
    <li v-for="(p, i) in pfad" :key="i" :class="{ annahme: p.annahme }">
      {{ p.schritt }}
      <span v-for="sid in p.spuren" :key="sid" class="chip klein" :title="spurText(sid)">S{{ sid }}</span>
      <span v-if="p.annahme" class="annahme-marke">Annahme — keine Spur</span>
    </li>
  </ol>
</template>

<script setup lang="ts">
/** Möglicher Ablauf einer Hypothese (#2289): Schritte, jeder an Spuren gebunden. */
defineProps<{ pfad: { schritt: string; spuren: number[]; annahme: boolean }[]; spurText: (id: number) => string }>()
</script>

<style scoped src="./forensik.css"></style>
<style scoped>
.pfad { margin: 0; padding-left: 22px; font-size: 13px; display: flex; flex-direction: column; gap: 3px; }
.pfad li.annahme { color: #6d4c41; }
.chip.klein { font-size: 11px; padding: 0 6px; margin-left: 4px; }
.annahme-marke { font-size: 11px; color: #8d6e63; font-style: italic; margin-left: 6px; }
</style>
