/**
 * #1573: Adapter für die EINHEITLICHE Massenbewertung in allen Modulen.
 *
 * Ein Adapter beschreibt, welche Objekte ein Modul bewertet und welche Endpunkte
 * Sammel-Prompt / Vorschau / Übernahme bedienen. Dadurch nutzen CRA, NIS2, AI Act,
 * DSGVO, WiBA und Risikobewertung denselben Dialog (MassAssessmentModal) und dieselbe
 * automatische Massenbewertung (AutoMassBewertungModal).
 */
import apiClient from '../api/client'
import type { AutoMassItem } from './autoBewertung'

// Eine Stelle fürs ganze Frontend (#1850) — vorher stand die
// Zeichenkette hier und an vier weiteren Orten.
import { NEUBEWERTUNG_MARKER as REASSESS } from './neubewertung'
import { t } from '../i18n'

export interface MassPreviewRow {
  id: string
  code: string
  label: string
  /** neuer Wert laut KI-Antwort, z. B. „4/5", „Hoch (16)", „Ja" */
  neu: string
  text: string
  data: any
}

export interface MassAdapter {
  objekt: string
  objekte: string
  /**
   * #1835: Modulschlüssel für die gespeicherten Prompt-Hinweise. Steht hier,
   * weil der Adapter die einzige Stelle ist, die das Modul schon kennt — aus
   * einer URL zu raten wäre eine zweite Wahrheit (`cra-konformitaet` ist nicht
   * `cra`).
   */
  modul: string
  wertLabel: string
  items: AutoMassItem[]
  responsePlaceholder: string
  /** Stream-URL der automatischen Einzelbewertung (auch für den Massenlauf) */
  streamUrl: (id: string | number) => string
  prompt(ids: string[]): Promise<{ prompt: string; count: number }>
  preview(raw: string): Promise<{ rows: MassPreviewRow[]; unknown: (string | number)[]
                                   /** #2265: was der Server an der Antwort reparieren musste */
                                   reparaturen?: string[] }>
  apply(rows: MassPreviewRow[]): Promise<{ ok: number; total: number }>
  /**
   * Optional (nur Risikobewertung): einen von der KI als „gelöst" vorgeschlagenen
   * Eintrag bestätigen → Behandlung „reduziert", der Server löst das Risiko auf
   * (is_resolved). Die KI entscheidet nicht, sie schlägt vor (#1526/#1773). Fehlt
   * der Hook, zeigt die Massenbewertung keinen „gelöst"-Knopf.
   */
  bestaetigeLoesung?: (id: string | number, begruendung?: string) => Promise<boolean>
}

const enc = encodeURIComponent

async function applyEach(rows: MassPreviewRow[], fn: (r: MassPreviewRow) => Promise<unknown>) {
  let ok = 0
  for (const r of rows) {
    try { await fn(r); ok++ } catch { /* einzelner Fehler stoppt nicht den Rest */ }
  }
  return { ok, total: rows.length }
}

/** CRA / NIS2 / AI Act / DSGVO — Anforderungen mit Score 0–5. */
export function requirementAdapter(apiBase: string, projekt: string, reqs: any[]): MassAdapter {
  const base = `${apiBase}/projekte/${enc(projekt)}`
  return {
    objekt: t('common.anforderung'), objekte: t('ansichten.massAdapters.anforderungen'), wertLabel: t('common.bewertung'),
    modul: apiBase.replace(/^\//, ''),
    items: (reqs || []).map((r: any) => {
      const score = Number(r.bewertung ?? r.score ?? 0) || 0
      return {
        id: String(r.id), code: String(r.id), label: String(r.titel || r.title || ''),
        wert: `${score}/5`, open: score < 5,
        reassess: String(r.kommentar ?? r.notiz ?? '').includes(REASSESS),
      }
    }),
    responsePlaceholder: '[{"id":"…","score":4,"kommentar":"…","massnahmen":["…"]}]',
    streamUrl: id => `/api${base}/anforderungen/${enc(String(id))}/auto-bewertung/stream`,
    async prompt(ids) {
      const res = await apiClient.post(`${base}/anforderungen/mass-prompt`, { req_ids: ids })
      return { prompt: res.data.prompt, count: res.data.count }
    },
    async preview(raw) {
      const res = await apiClient.post(`${base}/anforderungen/mass-preview`, { response: raw })
      return {
        rows: (res.data.items || []).map((p: any) => ({
          id: String(p.id), code: String(p.id), label: p.titel || '',
          neu: `${p.bewertung}/5`, text: p.kommentar || '', data: p,
        })),
        unknown: res.data.unknown || [],
        reparaturen: res.data.reparaturen || [],
      }
    },
    apply: rows => applyEach(rows, r => apiClient.post(`${base}/bewertungen`, {
      anforderung_id: r.data.id, bewertung: r.data.bewertung, kommentar: r.data.kommentar,
      massnahme: r.data.massnahme || '',
    })),
  }
}

const WIBA_LABEL: Record<string, string> = { offen: t('common.offen'), ja: 'Ja', nein: t('common.no'), nicht_relevant: t('common.nichtRelevant') }

/** WiBA — Prüffragen mit BSI-Antwortmodell (ja/nein/nicht relevant). */
export function wibaAdapter(projekt: string, controls: any[]): MassAdapter {
  const base = `/wiba/projekte/${enc(projekt)}`
  return {
    objekt: t('ansichten.massAdapters.pruffrage'), objekte: t('ansichten.massAdapters.pruffragen'), wertLabel: t('common.antwort'),
    modul: 'wiba',
    items: (controls || []).map((c: any) => ({
      id: String(c.control_id), code: String(c.control_id), label: String(c.frage || ''),
      wert: WIBA_LABEL[c.status || 'offen'] || c.status, open: (c.status || 'offen') === 'offen',
      reassess: String(c.notiz || '').includes(REASSESS),
    })),
    responsePlaceholder: '[{"control_id":"…","status":"ja|nein|nicht_relevant","notiz":"…"}]',
    streamUrl: id => `/api${base}/controls/${enc(String(id))}/auto-bewertung/stream`,
    async prompt(ids) {
      const res = await apiClient.post(`${base}/controls/mass-prompt`, { control_ids: ids })
      return { prompt: res.data.prompt, count: res.data.count }
    },
    async preview(raw) {
      const res = await apiClient.post(`${base}/controls/mass-preview`, { response: raw })
      return {
        rows: (res.data.items || []).map((p: any) => ({
          id: String(p.control_id), code: String(p.control_id), label: p.frage || '',
          neu: WIBA_LABEL[p.status] || p.status, text: p.notiz || '', data: p,
        })),
        unknown: res.data.unknown || [],
        reparaturen: res.data.reparaturen || [],
      }
    },
    apply: rows => applyEach(rows, r => apiClient.post(`${base}/antworten`, {
      control_id: r.data.control_id, status: r.data.status, notiz: r.data.notiz || '',
    })),
  }
}

/** Risikobewertung — Risiken mit framework-spezifischen Feldern (erledigte ausgenommen). */
export function risikoAdapter(projekt: string, risiken: any[]): MassAdapter {
  const base = `/risikobewertung/projekte/${enc(projekt)}`
  return {
    objekt: t('common.risiko'), objekte: t('common.risiken'), wertLabel: t('common.risiko'),
    modul: 'risikobewertung',
    items: (risiken || []).filter((r: any) => !r.is_resolved).map((r: any) => ({
      id: String(r.id), code: `#${r.nr ?? r.id}`, label: String(r.risk_name || ''),
      wert: r.risiko_label ? `${r.risiko_label}${r.risikowert != null ? ` (${r.risikowert})` : ''}` : 'unbewertet',
      open: !r.risiko_label,
      reassess: String(r.bewertung_text || '').includes(REASSESS),
    })),
    responsePlaceholder: '[{"nr":1,"felder":{…},"bewertung":"…"}]',
    streamUrl: id => `/api${base}/risiken/${enc(String(id))}/ollama/stream`,
    async prompt(ids) {
      const res = await apiClient.post(`${base}/risiken/mass-assess-prompt`,
        { risk_ids: ids.map(Number), only_open: false })
      return { prompt: res.data.prompt, count: res.data.count }
    },
    async preview(raw) {
      const res = await apiClient.post(`${base}/risiken/mass-assess-preview`, { raw })
      return {
        rows: (res.data.assessments || []).map((a: any) => ({
          id: String(a.risk_id), code: `#${a.nr}`, label: a.risk_name || '',
          neu: a.risiko_label ? `${a.risiko_label} (${a.risikowert ?? '–'})` : '—',
          text: a.bewertung_text || '', data: a,
        })),
        unknown: res.data.unmatched || [],
        reparaturen: res.data.reparaturen || [],
      }
    },
    async apply(rows) {
      const res = await apiClient.post(`${base}/risiken/mass-assess-apply`,
        { assessments: rows.map(r => r.data) })
      return { ok: Number(res.data.applied_count || 0), total: rows.length }
    },
    async bestaetigeLoesung(id, begruendung) {
      // Behandlung „reduziert" → der Server setzt is_resolved (die Regel liegt
      // dort, nicht hier). Derselbe Endpunkt wie der Store (#1854).
      try {
        await apiClient.patch(`${base}/risiken/${enc(String(id))}/behandlung`, {
          behandlung: 'reduziert',
          grund: String(begruendung || '').trim() || t('risikobewertung.risikoEditor.geloestPerKiVorschlag'),
        })
        return true
      } catch {
        return false
      }
    },
  }
}

/**
 * OWASP-Kontrollen (CRA `owasp`, AI-Act `owasp-llm`) — Score 0–5 wie Anforderungen.
 *
 * #1873: Bis dahin konnte dieser Adapter **nur** die automatische Bewertung;
 * `prompt`, `preview` und `apply` wiesen mit „Sammel-Prompt für
 * OWASP-Kontrollen nicht verfügbar" ab. Damit war OWASP das einzige Register
 * ohne den Weg über EINEN Sammel-Prompt — und wer ohne lokale KI arbeitet oder
 * den Datenausgang nicht freigibt, hatte dort gar keinen Massenweg. Seit #1573
 * sollen sich die Register genau nicht mehr so unterscheiden.
 *
 * Der Schlüssel heißt je nach Register `owasp_id` bzw. `llm_id`, die Skala ist
 * dieselbe. Deshalb EIN Adapter mit zwei Pfaden statt zweier Kopien.
 */
export function owaspAutoAdapter(apiBase: string, pfad: 'owasp' | 'owasp-llm', projekt: string,
                                 controls: { id: string; title: string; score: number; kommentar?: string }[]): MassAdapter {
  const base = `${apiBase}/projekte/${enc(projekt)}/${pfad}`
  const idFeld = pfad === 'owasp' ? 'owasp_ids' : 'llm_ids'
  return {
    objekt: pfad === 'owasp' ? 'OWASP-Kontrolle' : t('ansichten.massAdapters.oWASPLLMKontrolle'),
    objekte: pfad === 'owasp' ? 'OWASP-Kontrollen' : t('ansichten.massAdapters.oWASPLLMKontrollen'),
    wertLabel: t('common.bewertung'),
    modul: apiBase.replace(/^\//, ''),
    items: (controls || []).map(c => {
      const score = Number(c.score ?? 0) || 0
      return { id: c.id, code: c.id, label: c.title, wert: `${score}/5`, open: score < 5,
               reassess: String(c.kommentar || '').includes(REASSESS) }
    }),
    responsePlaceholder: '[{"id":"…","score":4,"kommentar":"…","massnahmen":["…"]}]',
    streamUrl: id => `/api${base}/${enc(String(id))}/auto-bewertung/stream`,
    async prompt(ids) {
      const res = await apiClient.post(`${base}/mass-prompt`, { [idFeld]: ids })
      return { prompt: res.data.prompt, count: res.data.count }
    },
    async preview(raw) {
      const res = await apiClient.post(`${base}/mass-preview`, { response: raw })
      return {
        rows: (res.data.items || []).map((p: any) => ({
          id: String(p.id), code: String(p.id), label: p.titel || '',
          neu: `${p.status}/5`, text: p.kommentar || '', data: p,
        })),
        unknown: res.data.unknown || [],
        reparaturen: res.data.reparaturen || [],
      }
    },
    // Gespeichert wird je Kontrolle über den vorhandenen Einzel-Endpunkt —
    // CRA per PUT, AI Act per POST. Einen Sammel-Speicherweg zu erfinden wäre
    // ein zweiter Schreibpfad auf dieselbe Tabelle.
    apply: rows => applyEach(rows, r => (
      pfad === 'owasp'
        ? apiClient.put(`${base}/${enc(String(r.data.id))}`,
                        { status: r.data.status, kommentar: r.data.kommentar })
        : apiClient.post(`${base}/${enc(String(r.data.id))}`,
                         { status: r.data.status, kommentar: r.data.kommentar })
    )),
  }
}
