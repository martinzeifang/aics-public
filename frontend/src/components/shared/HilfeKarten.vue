<!--
  HilfeKarten (#2252) — die „wann welches“-Karten der Modulhilfe (Frameworks der
  Risikobewertung, Stufen der Unterschrift). Eigene Komponente, damit der Dialog
  sie oben ODER unten zeigen kann, ohne das Markup doppelt zu führen.
-->
<template>
  <section v-if="help.frameworks && help.frameworks.length" class="mh-section">
    <h3>{{ help.frameworksTitle || $t('geteilt.moduleHelpDialog.frameworksWannWelchesSinnvollIst') }}</h3>
    <div class="mh-fw-grid">
      <article v-for="(fw, i) in help.frameworks" :key="fw.name" class="mh-fw-card"
               :style="{ borderTopColor: fwColor(i) }">
        <header class="mh-fw-head">
          <span class="mh-fw-name" :style="{ color: fwColor(i) }">{{ fw.name }}</span>
        </header>
        <p class="mh-fw-ref">{{ fw.ref }}</p>
        <p class="mh-fw-when">{{ fw.whenToUse }}</p>
      </article>
    </div>
  </section>
</template>

<script setup lang="ts">
import type { ModuleHelp } from '../../help/types'

defineProps<{ help: ModuleHelp }>()

// #1067: Farbpalette für die Karten (stabil je Position).
const _FW_COLORS = ['#1565c0', '#2e7d32', '#c62828', '#6a1b9a', '#ef6c00', '#00838f', '#ad1457']
const fwColor = (i: number): string => _FW_COLORS[i % _FW_COLORS.length]
</script>

<style scoped>
.mh-section { margin-bottom: 1.1rem; }
.mh-section h3 { font-size: 1rem; color: #0d47a1; margin: 0 0 0.4rem; border-bottom: 1px solid #e3f2fd; padding-bottom: 0.2rem; }
.mh-fw-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 0.7rem;
}
.mh-fw-card {
  border: 1px solid #e0e0e0; border-top: 3px solid #1565c0; border-radius: 8px;
  padding: 0.6rem 0.8rem; background: #fafbfc;
  display: flex; flex-direction: column; gap: 0.3rem;
}
.mh-fw-head { display: flex; align-items: center; }
.mh-fw-name { font-weight: 700; font-size: 0.95rem; }
.mh-fw-ref { color: #78909c; font-size: 0.74rem; margin: 0; line-height: 1.35; }
.mh-fw-when { color: #37474f; font-size: 0.83rem; margin: 0; line-height: 1.45; }
</style>
