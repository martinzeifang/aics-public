// #2283: Spur-Arten — Beschriftungen wie gutachten/spuren.ART_LABEL (die API liefert sie
// zusätzlich mit; diese Liste dient nur der Formularauswahl vor dem ersten Laden).
export const SPUR_ARTEN: Record<string, string> = {
  ereignis: 'Ereignis',
  feststellung: 'Feststellung',
  artefakt: 'Artefakt/Beweisstück',
  luecke: 'Beweislücke',
}

export const HERKUNFT: Record<string, string> = {
  json: 'JSON-Import', csv: 'CSV-Import', 'pdf-ki': 'PDF (KI-gelesen, geprüft)', manuell: 'eigene Erfassung',
}

export function zeitAnzeige(s: { zeitpunkt?: string; zeitpunkt_roh?: string }): string {
  const z = s.zeitpunkt || ''
  if (!z) return s.zeitpunkt_roh || '—'
  if (z.endsWith('Z')) return z.replace('T', ' ').replace('Z', ' UTC')
  return z.replace('T', ' ') + (z.includes('T') ? ' (ohne Zone)' : '')
}
