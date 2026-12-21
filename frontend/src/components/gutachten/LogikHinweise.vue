<!--
  #2312 — Hinweisliste der Logikprüfung (formale Prüfung und KI, gleiche Form).
  #2316 — KI-Hinweise tragen ein Gewicht und eine Entscheidung. Was übernommen
  oder bewusst so belassen ist, kennt der nächste Lauf und meldet es nicht wieder.
-->
<template>
  <ul class="lh">
    <li v-for="(h, i) in hinweise" :key="h.verlauf_id || i" :class="['a-' + h.art, { erledigt: entscheidung(h) !== 'offen' }]">
      <span class="art">{{ ART[h.art] || h.art }}</span>
      <span v-if="h.gewicht" :class="['gew', 'g-' + h.gewicht]">{{ h.gewicht === 'wesentlich' ? 'wesentlich' : 'redaktionell' }}</span>
      <strong>{{ h.stelle }}</strong>
      <span v-if="entscheidung(h) === 'uebernommen'" class="status ok">✓ übernommen</span>
      <span v-else-if="entscheidung(h) === 'verworfen'" class="status">✓ bewusst so belassen</span>
      <div>{{ h.beschreibung }}</div>
      <div v-if="h.vorschlag" class="vorschlag">→ {{ h.vorschlag }}</div>
      <div v-if="h.bezug?.length" class="bezug">Bezug: {{ h.bezug.join(', ') }}</div>
      <div v-if="entscheidung(h) === 'verworfen' && (h.begruendung || begruendet[h.verlauf_id])" class="bezug">
        Begründung: {{ h.begruendung || begruendet[h.verlauf_id] }}</div>
      <template v-if="entscheidung(h) === 'offen'">
        <KorrekturBox v-if="h.korrektur" :projekt="projekt" :korrektur="h.korrektur" :problem="`${h.stelle}: ${h.beschreibung}`"
                      :vorschlag="h.vorschlag" :entwurf="entwurf" :anbieter="anbieter" @uebernommen="(d: any) => onUebernommen(h, d)" />
        <button v-else-if="h.ziel?.id" class="link" @click="emit('oeffnen', h.ziel.art, h.ziel.id)">✏ im Formular ändern</button>
        <div v-if="h.verlauf_id" class="entscheiden">
          <template v-if="offenFuer === h.verlauf_id">
            <input v-model="grund" class="grund" maxlength="1000" :placeholder="'Begründung (optional), z. B. „so beabsichtigt, weil …“'" />
            <button class="link" :disabled="busy" @click="entscheide(h, 'verworfen', grund)">Bestätigen</button>
            <button class="link" @click="offenFuer = null">Abbrechen</button>
          </template>
          <button v-else class="link grau" :title="'Der nächste Lauf meldet diesen Punkt nicht wieder.'"
                  @click="offenFuer = h.verlauf_id; grund = ''">✕ bewusst so belassen</button>
        </div>
      </template>
      <button v-else-if="h.verlauf_id" class="link grau" @click="entscheide(h, 'offen', '')">Entscheidung zurücknehmen</button>
    </li>
  </ul>
  <FehlerHinweis :text="error" @close="error = ''" />
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import apiClient from '../../api/client'
import FehlerHinweis from '../shared/FehlerHinweis.vue'
import KorrekturBox from './KorrekturBox.vue'

const props = withDefaults(defineProps<{ hinweise: any[]; projekt: string; entwurf?: any; anbieter?: string }>(),
  { entwurf: null, anbieter: '' })
const emit = defineEmits<{ uebernommen: [ergebnis: any]; oeffnen: [art: any, id: number] }>()
const ART: Record<string, string> = {
  luecke: 'Lücke', widerspruch: 'Widerspruch', sprung: 'Begründungssprung',
  rechtsbegriff: 'Rechtsbegriff', formulierung: 'Formulierung',
}

// Entscheidungen dieser Sitzung; der Server ist die Quelle, das hier spiegelt nur die Antwort.
const entschieden = reactive<Record<number, string>>({})
const begruendet = reactive<Record<number, string>>({})
const offenFuer = ref<number | null>(null)
const grund = ref('')
const busy = ref(false)
const error = ref('')

const entscheidung = (h: any): string => entschieden[h.verlauf_id] ?? h.entscheidung ?? 'offen'

async function entscheide(h: any, was: string, begruendung: string) {
  busy.value = true; error.value = ''
  try {
    await apiClient.put(`/gutachten/gerichts/${encodeURIComponent(props.projekt)}/beurteilung-ki/logik/hinweise/${h.verlauf_id}`,
      { entscheidung: was, begruendung })
    entschieden[h.verlauf_id] = was
    begruendet[h.verlauf_id] = was === 'verworfen' ? begruendung : ''
    offenFuer.value = null
  } catch (e: any) {
    error.value = e?.response?.data?.error || 'Entscheidung konnte nicht gespeichert werden'
  } finally { busy.value = false }
}

async function onUebernommen(h: any, d: any) {
  if (h.verlauf_id) await entscheide(h, 'uebernommen', '')
  emit('uebernommen', d)
}
</script>

<style scoped>
.lh { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.lh li { border-left: 4px solid #90a4ae; background: #fafafa; padding: 6px 10px; font-size: 13px; }
.lh .a-luecke { border-color: #f9a825; }
.lh .a-widerspruch, .lh .a-sprung { border-color: #c62828; }
.lh .a-rechtsbegriff { border-color: #6a1b9a; }
.lh li.erledigt { opacity: .65; border-color: #a5d6a7; }
.art { font-size: 11px; font-weight: 700; background: #eceff1; border-radius: 8px; padding: 1px 8px; }
.gew { font-size: 11px; border-radius: 8px; padding: 1px 8px; margin-right: 4px; }
.g-wesentlich { background: #ffebee; color: #b71c1c; font-weight: 700; }
.g-redaktionell { background: #eceff1; color: #546e7a; }
.status { font-size: 12px; color: #546e7a; margin-left: 6px; }
.status.ok { color: #2e7d32; }
.vorschlag { color: #1565c0; }
.link { background: none; border: none; padding: 0; color: #1565c0; font-size: 13px; cursor: pointer; }
.link.grau { color: #607d8b; }
.entscheiden { display: flex; gap: 8px; align-items: center; margin-top: 4px; }
.grund { flex: 1; font-size: 13px; padding: 2px 6px; }
.bezug { color: #607d8b; font-size: 12px; }
</style>
