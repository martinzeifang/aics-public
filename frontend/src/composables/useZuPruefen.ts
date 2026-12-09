/**
 * #2185 — Filter „nur fachlich zu prüfen" für die Objektlisten aller Module.
 *
 * „Fachlich zu prüfen" ist der Zustand aus dem KI-Herkunft-Register (#1765):
 * eine **KI-generierte** Bewertung, die noch **kein Mensch bestätigt** hat
 * (Badge „🤖 KI-Entwurf … fachlich nicht geprüft"). Ein von Hand bewertetes
 * Objekt hat keinen Registereintrag und gilt daher nicht als zu prüfen — genau
 * die Semantik, die `KiHerkunftBadge` anzeigt.
 *
 * Eine Stelle für alle sechs Module (CRA/NIS2/AI-Act/DSGVO/WiBA/RB), damit die
 * Regel „KI-erzeugt und nicht geprüft" nicht sechsmal im Template steht und
 * auseinanderläuft (Lehre #1731/#1735). Der `kiHerkunft`-Store lädt die Karte
 * je (Modul, Projekt, Art) ohnehin einmal für die Badges — dieser Filter liest
 * dieselbe Karte, es entsteht keine zusätzliche Abfrage.
 */
import { computed, ref, watch, type Ref } from 'vue'
import { useKiHerkunftStore, type KiArt } from '../stores/kiHerkunft'

export function useZuPruefen(
  modul: string,
  projekt: Ref<string | null | undefined>,
  art: KiArt,
) {
  const store = useKiHerkunftStore()
  const nurZuPruefen = ref(false)

  // Die Karte sicherstellen, sobald ein Projekt vorliegt und – erneut – beim
  // Einschalten des Filters: Eine Massenbewertung kann zwischendurch neue
  // Einträge erzeugt haben (dasselbe Verfallsalter wie die Badges).
  const laden = () => {
    if (projekt.value) store.ensureKarte(modul, projekt.value, art)
  }
  watch(projekt, laden, { immediate: true })
  watch(nurZuPruefen, (an) => { if (an) laden() })

  /** IDs mit KI-Herkunft, die noch nicht fachlich geprüft sind. */
  const ids = computed<Set<string>>(() => {
    const items = store.keyState(modul, projekt.value ?? null, art).items
    const s = new Set<string>()
    for (const [id, st] of Object.entries(items)) {
      if (st && st.ki && !st.geprueft) s.add(id)
    }
    return s
  })

  const anzahl = computed(() => ids.value.size)

  /** Gehört dieses Objekt in die „zu prüfen"-Menge? */
  const istZuPruefen = (id: string | number | null | undefined): boolean =>
    id != null && ids.value.has(String(id))

  return { nurZuPruefen, ids, anzahl, istZuPruefen }
}
