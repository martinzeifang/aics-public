<template>
  <div v-if="liste?.length" class="fb">
    <strong>🔎 Fehlende Beweise</strong>
    <ul>
      <li v-for="(f, i) in liste" :key="i" :class="{ erledigt: f.erledigt }">
        <slot name="vorne" :f="f" :i="i" />
        <span :class="['prio', 'prio-' + f.prioritaet]">{{ f.prioritaet }}</span>
        <span class="beweis">{{ f.beweis }}</span>
        <span class="wirkung">{{ WIRKUNG[f.wirkung] || '' }}</span>
        <div v-if="f.warum || f.wo" class="hinweis">
          {{ f.warum }}<template v-if="f.warum && f.wo"> · </template><template v-if="f.wo">Fundort: {{ f.wo }}</template>
        </div>
        <slot name="hinten" :f="f" :i="i" />
      </li>
    </ul>
  </div>
</template>

<script setup lang="ts">
/** Beweise, die eine Hypothese stützen oder widerlegen würden (#2290).
 *  Nur Anzeige — Bedienelemente liefert der Aufrufer über die Slots `vorne`/`hinten`,
 *  damit im Vorschlagsdialog kein Knopf ohne Wirkung steht (#1805). */
defineProps<{ liste: any[] }>()
const WIRKUNG: Record<string, string> = { stuetzen: 'würde stützen', widerlegen: 'würde widerlegen', beides: 'würde stützen oder widerlegen' }
</script>

<style scoped>
.fb { background: #fffaf0; border: 1px solid #ffe0b2; border-radius: 6px; padding: 8px 10px; font-size: 13px; }
.fb strong { font-size: 12px; color: #e65100; }
.fb ul { margin: 4px 0 0; padding-left: 4px; list-style: none; display: flex; flex-direction: column; gap: 4px; }
.fb li.erledigt .beweis { text-decoration: line-through; color: #888; }
.prio { font-size: 10px; text-transform: uppercase; padding: 1px 6px; border-radius: 8px; margin-right: 6px; background: #eceff1; }
.prio-hoch { background: #ffcdd2; color: #b71c1c; }
.prio-mittel { background: #ffe0b2; color: #e65100; }
.beweis { font-weight: 500; }
.wirkung { font-size: 11px; color: #6d4c41; margin-left: 6px; }
</style>
