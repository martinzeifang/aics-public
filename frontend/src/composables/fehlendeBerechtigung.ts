import { ref } from 'vue'

/**
 * Hinweis „hier fehlt eine Berechtigung" nach einer Umleitung durch den Router.
 *
 * Bis #2223 leitete der Wächter bei fehlender Berechtigung **stumm** auf `/`
 * (→ `/firmen`) um: Wer auf „Unterschriften einrichten" klickte, landete
 * kommentarlos in der Firmenübersicht und konnte nur raten, warum — die Klasse
 * „Knopf ohne Wirkung" (#1805/#1830), diesmal am Router.
 *
 * Ein gemeinsamer Zustand statt eines Query-Parameters: `/` leitet selbst
 * weiter, und ein Parameter überlebt das nicht zuverlässig.
 */
export interface FehlendeBerechtigung {
  /** Wohin wollte die Person? */
  ziel: string
  /** Welche Berechtigung fehlte? */
  recht: string
  /** Wo ist sie gelandet — erst danach räumt die nächste Navigation den Hinweis ab. */
  landung: string | null
}

export const fehlendeBerechtigung = ref<FehlendeBerechtigung | null>(null)

export function berechtigungFehlt(ziel: string, recht: string) {
  fehlendeBerechtigung.value = { ziel, recht, landung: null }
}

/** Nach jeder abgeschlossenen Navigation: die Landung merken, danach abräumen. */
export function nachNavigation(pfad: string) {
  const h = fehlendeBerechtigung.value
  if (!h) return
  if (h.landung === null) h.landung = pfad
  else if (pfad !== h.landung) fehlendeBerechtigung.value = null
}
