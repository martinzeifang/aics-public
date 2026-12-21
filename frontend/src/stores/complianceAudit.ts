import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import apiClient from '../api/client'
import { fehlerText } from '../utils/fehler'

export interface GutachtenProjekt {
  id: string
  name: string
  frameworks: string[]
  pruefungsfokus: string
  /** #2133: frei formulierte Audit-Frage; `_serialize_project` hebt sie aus `meta`. */
  audit_frage?: string
  /** #2133: Audit-Art — 'erfuellungsgrad' (klassisch) oder 'freie_frage'. */
  audit_modus?: 'erfuellungsgrad' | 'freie_frage'
  meta: Record<string, any>
  created_at?: string
  updated_at?: string
}

/** #2133: Empfehlung, wie viele Fragen die Audit-Frage braucht. */
export interface FragenEmpfehlung {
  gesamt: number
  verteilung: { framework: string; anzahl: number; begruendung?: string }[]
  begruendung: string
}

export interface GutachtenFrage {
  id: number
  question_num: number
  framework: string
  section_ref: string
  thema: string
  frage: string
  antwort: string
  bewertung: string
  /**
   * Der **kanonische** Erfüllungsgrad (#1713). Werte aus
   * `compliance_audit.status.ERFUELLUNG`; `load_questions` macht `SELECT *`,
   * die Spalte kommt also mit.
   *
   * #2043: Der Typ fehlte hier — dieselbe Klasse, die #1858 gefunden hat
   * (Store-Typen hinken der API nach). Gegen den Endpunkt geprüft, nicht gegen
   * die Fehlermeldung des Typprüfers: Ein Typ, der nur nachgetragen wird, damit
   * es grün wird, lässt den Prüfer künftig gegen die falsche Wahrheit prüfen.
   */
  erfuellung?: 'erfuellt' | 'teilweise' | 'nicht_erfuellt' | 'nicht_anwendbar' | 'offen' | ''
  kommentar: string
  source_file?: string
}

export interface FragenPrompt {
  framework: string
  content: string
  filename: string
  section_count: number
}

export const useComplianceAuditStore = defineStore('complianceAudit', () => {
  const projekte = ref<GutachtenProjekt[]>([])
  const selectedProjekt = ref<string | null>(null)
  const fragen = ref<GutachtenFrage[]>([])
  const sectionsCount = ref<Record<string, number>>({})
  // #1716: Der kanonische Framework-Katalog des Moduls. NICHT aus
  // sectionsCount ableiten — das sind nur die bereits eingelesenen Texte.
  // Vorher war die Auswahl im Anlegen-Formular daraus gebaut, und auf einer
  // Instanz ohne eingelesenen Korpus blieb sie leer. Damit liess sich das
  // Pflichtfeld 'frameworks' nie fuellen und 'Anlegen' war dauerhaft grau.
  const frameworkKatalog = ref<Array<{ id: string; label: string; sections_count: number }>>([])
  const draftPayload = ref<any | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)

  const selectedProjektObj = computed(() =>
    projekte.value.find(p => p.name === selectedProjekt.value) || null,
  )

  // ────── Projekte
  const fetchProjekte = async () => {
    loading.value = true
    try {
      const res = await apiClient.get('/compliance-audit/projekte')
      projekte.value = res.data
    } catch (err: any) {
      error.value = fehlerText(err, 'laden')
    } finally {
      loading.value = false
    }
  }

  const createProjekt = async (data: Partial<GutachtenProjekt>) => {
    try {
      const res = await apiClient.post('/compliance-audit', data)
      projekte.value.push(res.data)
      return res.data as GutachtenProjekt
    } catch (err: any) {
      error.value = fehlerText(err, 'anlegen')
      return null
    }
  }

  const updateProjekt = async (name: string, data: Partial<GutachtenProjekt>) => {
    try {
      const res = await apiClient.put(`/compliance-audit/${encodeURIComponent(name)}`, data)
      const idx = projekte.value.findIndex(p => p.name === name)
      if (idx >= 0) projekte.value[idx] = res.data
      return res.data
    } catch (err: any) {
      error.value = fehlerText(err, 'aktualisieren')
      return null
    }
  }

  // #2307: Projektnamen ändern. Der Server benennt alle Verweise in einer
  // Transaktion um; hier wird nur die Liste und die Auswahl nachgezogen.
  const renameProjekt = async (alt: string, neu: string) => {
    try {
      const res = await apiClient.post(`/compliance-audit/${encodeURIComponent(alt)}/umbenennen`, { name: neu })
      const idx = projekte.value.findIndex(p => p.name === alt)
      if (idx >= 0) projekte.value[idx] = res.data
      if (selectedProjekt.value === alt) selectedProjekt.value = res.data.name
      return res.data as GutachtenProjekt
    } catch (err: any) {
      error.value = err?.response?.data?.error || fehlerText(err, 'aktualisieren')
      return null
    }
  }

  const deleteProjekt = async (name: string) => {
    try {
      await apiClient.delete(`/compliance-audit/${encodeURIComponent(name)}`)
      projekte.value = projekte.value.filter(p => p.name !== name)
      if (selectedProjekt.value === name) selectedProjekt.value = null
      return true
    } catch (err: any) {
      error.value = fehlerText(err, 'loeschen')
      return false
    }
  }

  // ────── Fragen
  const fetchFragen = async (projekt: string) => {
    try {
      const res = await apiClient.get(`/compliance-audit/${encodeURIComponent(projekt)}/questions`)
      fragen.value = res.data
    } catch (err: any) {
      error.value = fehlerText(err, 'laden')
    }
  }

  const updateFrage = async (id: number, data: Partial<GutachtenFrage>) => {
    try {
      await apiClient.put(`/compliance-audit/questions/${id}`, data)
      const idx = fragen.value.findIndex(f => f.id === id)
      if (idx >= 0) fragen.value[idx] = { ...fragen.value[idx], ...data } as GutachtenFrage
      return true
    } catch (err: any) {
      error.value = fehlerText(err, 'speichern')
      return false
    }
  }

  const deleteFrage = async (id: number) => {
    try {
      await apiClient.delete(`/compliance-audit/questions/${id}`)
      fragen.value = fragen.value.filter(f => f.id !== id)
      if (selectedProjekt.value) await fetchFragen(selectedProjekt.value)
      return true
    } catch (err: any) {
      error.value = fehlerText(err, 'loeschen')
      return false
    }
  }

  const addFrage = async (projekt: string, data: Partial<GutachtenFrage>) => {
    try {
      await apiClient.post(`/compliance-audit/${encodeURIComponent(projekt)}/questions`, data)
      await fetchFragen(projekt)
      return true
    } catch (err: any) {
      error.value = fehlerText(err, 'anlegen')
      return false
    }
  }

  // ────── Sections
  const fetchFrameworkKatalog = async () => {
    try {
      const res = await apiClient.get('/compliance-audit/frameworks')
      frameworkKatalog.value = Array.isArray(res.data)
        ? res.data.map((f: any) => ({
            id: f.id,
            label: f.label || f.id,
            sections_count: f.sections_count || 0,
          }))
        : []
    } catch {
      frameworkKatalog.value = []
    }
  }

  const fetchSectionsCount = async () => {
    try {
      const res = await apiClient.get('/compliance-audit/sections/count')
      sectionsCount.value = res.data || {}
    } catch (err: any) {
      sectionsCount.value = {}
    }
  }

  // ────── Prompt-Generierung
  const buildFragenPrompt = async (
    projekt: string, batchSize = 15, testMode = false,
    verteilung: { framework: string; anzahl: number }[] | null = null,
  ) => {
    try {
      const res = await apiClient.post(
        `/compliance-audit/${encodeURIComponent(projekt)}/fragen/prompt`,
        { batch_size: batchSize, test_mode: testMode, verteilung: verteilung || undefined },
        { timeout: 60000 },
      )
      return res.data as { prompts: FragenPrompt[]; frameworks: string[]; sections_total: number }
    } catch (err: any) {
      error.value = fehlerText(err, 'erzeugen')
      return null
    }
  }

  // ────── Fragenzahl-Empfehlung zur Audit-Frage (#2133)
  const buildEmpfehlungPrompt = async (projekt: string) => {
    try {
      const res = await apiClient.post(
        `/compliance-audit/${encodeURIComponent(projekt)}/fragen/empfehlung/prompt`,
        {}, { timeout: 60000 },
      )
      return res.data as { prompt: string; frameworks: string[] }
    } catch (err: any) {
      error.value = fehlerText(err, 'erzeugen')
      return null
    }
  }

  const parseEmpfehlung = async (projekt: string, response: string) => {
    try {
      const res = await apiClient.post(
        `/compliance-audit/${encodeURIComponent(projekt)}/fragen/empfehlung/import`,
        { response },
      )
      return (res.data as { empfehlung: FragenEmpfehlung }).empfehlung
    } catch (err: any) {
      error.value = fehlerText(err, 'uebernehmen')
      return null
    }
  }

  const importFragen = async (projekt: string, raw: string, replace = false) => {
    try {
      const res = await apiClient.post(
        `/compliance-audit/${encodeURIComponent(projekt)}/fragen/import`,
        { raw, replace },
      )
      await fetchFragen(projekt)
      return res.data
    } catch (err: any) {
      error.value = fehlerText(err, 'uebernehmen')
      return null
    }
  }

  // ────── Gutachten
  const buildGutachtenPrompt = async (projekt: string) => {
    try {
      const res = await apiClient.post(
        `/compliance-audit/${encodeURIComponent(projekt)}/bericht/prompt`,
        {},
        { timeout: 60000 },
      )
      return res.data
    } catch (err: any) {
      error.value = fehlerText(err, 'erzeugen')
      return null
    }
  }

  const importGutachten = async (projekt: string, raw: string) => {
    try {
      const res = await apiClient.post(
        `/compliance-audit/${encodeURIComponent(projekt)}/bericht/import`,
        { raw },
      )
      draftPayload.value = res.data.draft
      return res.data.draft
    } catch (err: any) {
      error.value = fehlerText(err, 'uebernehmen')
      return null
    }
  }

  const fetchDraft = async (projekt: string) => {
    try {
      const res = await apiClient.get(`/compliance-audit/${encodeURIComponent(projekt)}/bericht/draft`)
      draftPayload.value = res.data.draft
      return res.data.draft
    } catch {
      draftPayload.value = null
      return null
    }
  }

  const saveDraft = async (projekt: string, draft: any) => {
    try {
      await apiClient.put(`/compliance-audit/${encodeURIComponent(projekt)}/bericht/draft`, draft)
      draftPayload.value = draft
      return true
    } catch (err: any) {
      error.value = fehlerText(err, 'speichern')
      return false
    }
  }

  return {
    projekte,
    selectedProjekt,
    selectedProjektObj,
    fragen,
    sectionsCount,
    frameworkKatalog,
    draftPayload,
    loading,
    error,
    fetchProjekte,
    createProjekt,
    updateProjekt,
    renameProjekt,
    deleteProjekt,
    fetchFragen,
    updateFrage,
    deleteFrage,
    addFrage,
    fetchSectionsCount,
    fetchFrameworkKatalog,
    buildFragenPrompt,
    buildEmpfehlungPrompt,
    parseEmpfehlung,
    importFragen,
    buildGutachtenPrompt,
    importGutachten,
    fetchDraft,
    saveDraft,
  }
})
