// #2271 — Filter „je Beweisfrage“ für Befunde und Beurteilungen.
// Nur Zugehörigkeit; Nummer und Reihenfolge rechnet der Server
// (gutachten/nummerierung.py).

export type FrageFilter = 'alle' | 'allgemein' | number

/** Gehört ein Eintrag zum Filter? Hauptfrage **oder** weitere Frage. */
export function gehoertZu(e: any, ff: FrageFilter): boolean {
  if (ff === 'alle') return true
  if (ff === 'allgemein') return e.beweisfrage_id == null
  return e.beweisfrage_id === ff || (e.weitere_beweisfrage_ids || []).includes(ff)
}
