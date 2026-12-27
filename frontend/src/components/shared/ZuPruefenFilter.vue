<template>
  <!--
    #2185: Einheitlicher Filter „nur fachlich zu prüfen" in allen sechs Modulen.
    Zeigt nur Objekte mit ungeprüfter KI-Bewertung (#1765). Die Zählung steht
    daneben, damit sichtbar ist, ob überhaupt etwas zu prüfen ist.
  -->
  <label class="zp-filter" :class="{ aktiv: modelValue }"
         :title="$t('geteilt.zuPruefenFilter.titel')">
    <input type="checkbox" :checked="modelValue"
           @change="emit('update:modelValue', ($event.target as HTMLInputElement).checked)" />
    <span>🔎 {{ $t('geteilt.zuPruefenFilter.label') }}</span>
    <span v-if="anzahl" class="zp-count">{{ anzahl }}</span>
  </label>
</template>

<script setup lang="ts">
defineProps<{ modelValue: boolean; anzahl?: number }>()
const emit = defineEmits<{ 'update:modelValue': [boolean] }>()
</script>

<style scoped>
.zp-filter {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  font-size: 0.9em;
  white-space: nowrap;
  padding: 4px 9px;
  border: 1px solid #cdd7e0;
  border-radius: 6px;
  background: #fff;
}
.zp-filter.aktiv {
  border-color: #e3a008;
  background: #fffbeb;
}
.zp-filter input {
  cursor: pointer;
  margin: 0;
}
.zp-count {
  background: #e3a008;
  color: #fff;
  border-radius: 10px;
  padding: 0 7px;
  font-size: 0.8em;
  font-weight: 600;
}
</style>
