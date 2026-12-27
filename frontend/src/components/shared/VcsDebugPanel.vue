<!-- Ausführliche VCS-Verbindungsdiagnose (#2153), für GitHub UND GitLab.
     Zeigt möglichst viel: Ziel, DNS, TLS-Zertifikat (Aussteller/Gültigkeit),
     Status + Timing, auffällige Antwort-Header (verraten Proxy/WAF), Redirects,
     Body-Auszug, Schritt-Protokoll und die Deutung. Rein datengetrieben —
     die Werte kommen vom Server. -->
<template>
  <details class="vcs-debug" open>
    <summary>🔎 {{ titel || $t('geteilt.settingsDialog.dbgDiagnose') }}
      <span v-if="debug.status" :class="debug.ok ? 'ok' : 'fail'">· HTTP {{ debug.status }}</span>
      <span v-else-if="debug.fehler" class="fail">· {{ debug.fehler.klasse }}</span>
    </summary>

    <p v-if="debug.diagnose" class="dbg-deutung">{{ debug.diagnose }}</p>

    <table class="dbg-table">
      <tbody>
        <tr v-if="debug.ziel">
          <th>{{ $t('geteilt.settingsDialog.dbgZiel') }}</th>
          <td><code>{{ debug.method }} {{ debug.url }}</code></td>
        </tr>
        <tr v-if="debug.dns">
          <th>DNS</th>
          <td><code>{{ Array.isArray(debug.dns) ? debug.dns.join(', ') : (debug.dns.fehler || '') }}</code></td>
        </tr>
        <tr v-if="debug.tls">
          <th>TLS</th>
          <td>
            <template v-if="debug.tls.fehler">{{ debug.tls.fehler }}</template>
            <template v-else>
              {{ $t('geteilt.settingsDialog.dbgAussteller') }}: <code>{{ renderCN(debug.tls.issuer_org) }}</code>
              · {{ $t('geteilt.settingsDialog.dbgGueltigBis') }}: <code>{{ debug.tls.not_after }}</code>
            </template>
          </td>
        </tr>
        <tr v-if="debug.status">
          <th>Status</th>
          <td><code :class="debug.ok ? 'ok' : 'fail'">{{ debug.status }} {{ debug.reason }}</code>
            <span v-if="debug.elapsed_ms != null" class="hint-inline"> · {{ debug.elapsed_ms }} ms</span></td>
        </tr>
        <tr v-if="debug.redirects">
          <th>Redirects</th>
          <td><code>{{ debug.redirects.map((r: any) => r.status + '→' + r.location).join('  ') }}</code></td>
        </tr>
        <tr v-if="debug.fehler">
          <th class="fail">{{ debug.fehler.klasse }}</th>
          <td><code>{{ debug.fehler.text }}</code></td>
        </tr>
      </tbody>
    </table>

    <div v-if="auffaelligeHeader.length" class="dbg-block">
      <div class="dbg-label">{{ $t('geteilt.settingsDialog.dbgAntwortHeader') }}</div>
      <table class="dbg-table">
        <tbody>
          <tr v-for="[k, v] in auffaelligeHeader" :key="k"><th>{{ k }}</th><td><code>{{ v }}</code></td></tr>
        </tbody>
      </table>
    </div>

    <div v-if="debug.steps?.length" class="dbg-block">
      <div class="dbg-label">{{ $t('geteilt.settingsDialog.dbgSchritte') }}</div>
      <ol class="dbg-steps"><li v-for="(s, i) in debug.steps" :key="i">{{ s }}</li></ol>
    </div>

    <div v-if="debug.body_auszug" class="dbg-block">
      <div class="dbg-label">{{ $t('geteilt.settingsDialog.dbgBody') }}</div>
      <pre class="dbg-body">{{ debug.body_auszug }}</pre>
    </div>
  </details>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ debug: any; titel?: string }>()

// Header, die eine vorgeschaltete Schicht verraten — zuerst zeigen.
const INTERESSANT = ['server', 'via', 'x-powered-by', 'www-authenticate', 'location',
  'x-request-id', 'x-gitlab-meta', 'cf-ray', 'x-cache', 'x-served-by', 'content-type', 'retry-after']

const auffaelligeHeader = computed<[string, string][]>(() => {
  const h = props.debug?.response_header || {}
  return Object.keys(h)
    .filter((k) => INTERESSANT.includes(k.toLowerCase()))
    .map((k) => [k, h[k]] as [string, string])
})

function renderCN(v: any): string {
  if (v == null) return ''
  if (typeof v === 'string') return v
  try { return JSON.stringify(v) } catch { return String(v) }
}
</script>

<style scoped>
.vcs-debug { margin-top: 10px; font-size: 0.85rem; border: 1px solid #ddd; border-radius: 6px; padding: 8px 10px; background: #fafafa; }
.vcs-debug summary { cursor: pointer; font-weight: 600; }
.vcs-debug .ok { color: #2e7d32; }
.vcs-debug .fail { color: #c62828; }
.dbg-deutung { margin: 8px 0; font-style: italic; }
.dbg-table { width: 100%; border-collapse: collapse; margin: 4px 0; }
.dbg-table th { text-align: left; vertical-align: top; width: 130px; color: #555; font-weight: 600; padding: 2px 6px 2px 0; }
.dbg-table td { word-break: break-all; }
.dbg-block { margin-top: 8px; }
.dbg-label { font-weight: 600; color: #555; margin-bottom: 2px; }
.dbg-steps { margin: 0; padding-left: 18px; }
.dbg-body { max-height: 160px; overflow: auto; background: #272822; color: #eee; padding: 8px; border-radius: 4px; white-space: pre-wrap; word-break: break-all; }
.hint-inline { color: #888; }
</style>
