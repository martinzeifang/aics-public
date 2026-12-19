/**
 * Documents-Store (Sprint #24, S7) — generisches Dokumenten-Management.
 *
 * Verwaltet die Pflicht-/Weitere-Dokumente eines Moduls/Projekts gegen die
 * Backend-API `/<urlmod>-dokumente` (urlmod ∈ {aiact, cra, nis2, dsgvo, wiba}).
 *
 * State ist pro `${modul}:${projekt}` getrennt abgelegt, damit ein Wechsel des
 * Moduls oder Projekts keine Datenkollision verursacht.
 */
import { defineStore } from 'pinia'
import apiClient from '../api/client'
import { fehlerText, type FehlerFall } from '../utils/fehler'

export type DocStatus = 'entwurf' | 'final' | 'freigegeben'
/** #2304: 'akte' = aus der Akte erzeugt (Berichts-Center), keine Register-Fassung. */
export type CatalogStatus = 'fehlt' | 'akte' | DocStatus
/** #1233: In-App-Editor vs. externe Web-Doku. */
export type DocMode = 'inapp' | 'extern'

/** Ein im Backend gespeichertes Dokument. */
export interface Document {
  id: number
  projekt: string
  doc_type: string
  titel: string
  status: DocStatus
  content_html: string
  version: number
  source: string | null
  assistant_key: string | null
  sha256: string | null
  rechtsgrundlage: string | null
  katalog_titel: string | null
  meta: Record<string, any> | null
  updated_at: string | null
  // #1233 Web-Verknüpfung
  doc_mode: DocMode
  external_url: string | null
  external_label: string | null
  external_checked_at: string | null
  external_reachable: number | null
}

/** Ein Katalog-Eintrag (Pflichtdokument-Spezifikation). */
export interface DocSpec {
  doc_type: string
  titel: string
  rechtsgrundlage: string | null
  kategorie: string | null
  beschreibung: string | null
  // #1253 Laienverständliche Erklärung (was/wofür/Inhalt)
  erklaerung?: string
  suggested_assistant: string | null
  pflicht: boolean
  vorhanden: boolean
  status: CatalogStatus
  doc_id: number | null
  /** #2304: Berichtstyp, aus dem das Dokument erzeugt wird. */
  bericht_typ?: string
  /** #2304: Zahl abgelöster älterer Fassungen. */
  abgeloest?: number
  // #1233 Web-Verknüpfung (vom vorhandenen Dokument gespiegelt)
  doc_mode?: DocMode
  external_url?: string | null
  // #1234 Konformitäts-Checkliste (Soll-Inhalte je Dokumenttyp)
  checklist?: { id: string; label: string; rechtsbezug: string; pflicht: boolean }[]
}

/** Antwort des Katalog-Endpoints. */
export interface Catalog {
  katalog: DocSpec[]
  weitere: Document[]
}

/** #1234: Ein Konformitäts-Checklisten-Item (Soll + Ist). */
export interface ChecklistItem {
  id: string
  label: string
  rechtsbezug: string
  pflicht: boolean
  erfuellt: boolean
  kommentar: string
}

/** #1236: Querverweis-Baustein (vorhandene Modul-Daten als Dokument-Bestandteil). */
export interface ChecklistBaustein {
  label: string
  ziel: string
  hinweis: string
}

/** #1234: Checklisten-Antwort (Soll-Ist + Fortschritt). */
export interface Checklist {
  doc_type: string
  items: ChecklistItem[]
  /** #1236: optionale Querverweis-Bausteine. */
  bausteine?: ChecklistBaustein[]
  fortschritt: {
    erfuellt: number
    gesamt: number
    pflicht_erfuellt: number
    pflicht_gesamt: number
  }
}

/** Pro-Schlüssel-State (modul:projekt). */
interface KeyState {
  catalog: Catalog | null
  documents: Document[]
  current: Document | null
  loading: boolean
  error: string | null
}

interface DocumentsState {
  byKey: Record<string, KeyState>
}

function makeKey(modul: string, projekt: string): string {
  return `${modul}:${projekt}`
}

function emptyKeyState(): KeyState {
  return { catalog: null, documents: [], current: null, loading: false, error: null }
}

/** Basis-URL-Segment je Modul. */
function base(modul: string, projekt: string): string {
  return `/${modul}-dokumente/${encodeURIComponent(projekt)}`
}

function extractError(e: any, fall: FehlerFall): string {
  return fehlerText(e, fall)
}

/** Eine auswählbare Word-Vorlage für ein Dokument (#1997). */
export interface DokumentVorlage {
  id: number
  name: string
  version?: number
  ist_default: boolean
  bericht_typ: string
  /** Leer = gilt für alle Dokumente des Moduls. */
  doc_type: string
  firmen_id?: number | null
}

/** Auswahl + **serverseitige** Vorauswahl je Dokumenttyp. */
export interface VorlagenAuswahl {
  vorlagen: DokumentVorlage[]
  /** 0 = programmatischer Standard-Export. Die Rangfolge rechnet der Server. */
  vorlage_id: number
}

export const useDocumentsStore = defineStore('documents', {
  state: (): DocumentsState => ({ byKey: {} }),

  getters: {
    /** Liefert (lazy) den State-Slice für modul:projekt. */
    keyState: (state) => {
      return (modul: string, projekt: string | null): KeyState => {
        if (!projekt) return emptyKeyState()
        return state.byKey[makeKey(modul, projekt)] ?? emptyKeyState()
      }
    },
  },

  actions: {
    /** Stellt sicher, dass ein State-Slice existiert, und gibt ihn zurück. */
    _ensure(modul: string, projekt: string): KeyState {
      const key = makeKey(modul, projekt)
      if (!this.byKey[key]) this.byKey[key] = emptyKeyState()
      return this.byKey[key]
    },

    async fetchCatalog(modul: string, projekt: string): Promise<Catalog | null> {
      const slice = this._ensure(modul, projekt)
      slice.loading = true
      slice.error = null
      try {
        const r = await apiClient.get(`${base(modul, projekt)}/catalog`)
        const cat: Catalog = {
          katalog: r.data?.katalog ?? [],
          weitere: r.data?.weitere ?? [],
        }
        slice.catalog = cat
        return cat
      } catch (e: any) {
        slice.error = extractError(e, 'laden')
        return null
      } finally {
        slice.loading = false
      }
    },

    async fetchDocuments(modul: string, projekt: string): Promise<Document[]> {
      const slice = this._ensure(modul, projekt)
      slice.loading = true
      slice.error = null
      try {
        const r = await apiClient.get(base(modul, projekt))
        slice.documents = Array.isArray(r.data) ? r.data : []
        return slice.documents
      } catch (e: any) {
        slice.error = extractError(e, 'laden')
        return []
      } finally {
        slice.loading = false
      }
    },

    async fetchDocument(modul: string, projekt: string, id: number): Promise<Document | null> {
      const slice = this._ensure(modul, projekt)
      slice.error = null
      try {
        const r = await apiClient.get(`${base(modul, projekt)}/${id}`)
        slice.current = r.data ?? null
        return slice.current
      } catch (e: any) {
        slice.error = extractError(e, 'laden')
        return null
      }
    },

    async createDocument(
      modul: string,
      projekt: string,
      payload: {
        doc_type: string
        titel?: string
        content_html?: string
        source?: string
        assistant_key?: string
        meta?: Record<string, any>
        doc_mode?: DocMode
        external_url?: string
        external_label?: string
      },
    ): Promise<number | null> {
      const slice = this._ensure(modul, projekt)
      slice.error = null
      try {
        const r = await apiClient.post(base(modul, projekt), payload)
        const id = r.data?.id ?? null
        await this.fetchCatalog(modul, projekt)
        return id
      } catch (e: any) {
        slice.error = extractError(e, 'anlegen')
        return null
      }
    },

    async updateDocument(
      modul: string,
      projekt: string,
      id: number,
      payload: {
        titel?: string
        content_html?: string
        meta?: Record<string, any>
        doc_mode?: DocMode
        external_url?: string
        external_label?: string
      },
    ): Promise<Document | null> {
      const slice = this._ensure(modul, projekt)
      slice.error = null
      try {
        const r = await apiClient.put(`${base(modul, projekt)}/${id}`, payload)
        const doc: Document | null = r.data?.dokument ?? null
        if (doc) slice.current = doc
        return doc
      } catch (e: any) {
        slice.error = extractError(e, 'speichern')
        return null
      }
    },

    async setStatus(
      modul: string,
      projekt: string,
      id: number,
      status: DocStatus,
    ): Promise<Document | null> {
      const slice = this._ensure(modul, projekt)
      slice.error = null
      try {
        const r = await apiClient.post(`${base(modul, projekt)}/${id}/status`, { status })
        const doc: Document | null = r.data?.dokument ?? null
        if (doc) slice.current = doc
        return doc
      } catch (e: any) {
        slice.error = extractError(e, 'aktualisieren')
        return null
      }
    },

    /**
     * #1233: Manueller Erreichbarkeits-Check eines externen Web-Dokuments.
     * Liefert den aktualisierten Datensatz (mit external_checked_at/reachable).
     */
    async checkLink(modul: string, projekt: string, id: number): Promise<Document | null> {
      const slice = this._ensure(modul, projekt)
      slice.error = null
      try {
        const r = await apiClient.post(`${base(modul, projekt)}/${id}/check-link`, {})
        const doc: Document | null = r.data?.dokument ?? null
        if (doc) slice.current = doc
        return doc
      } catch (e: any) {
        slice.error = extractError(e, 'laden')
        return null
      }
    },

    async deleteDocument(modul: string, projekt: string, id: number): Promise<boolean> {
      const slice = this._ensure(modul, projekt)
      slice.error = null
      try {
        await apiClient.delete(`${base(modul, projekt)}/${id}`)
        if (slice.current?.id === id) slice.current = null
        await this.fetchCatalog(modul, projekt)
        return true
      } catch (e: any) {
        slice.error = extractError(e, 'loeschen')
        return false
      }
    },

    /**
     * Exportiert ein Dokument als DOCX/PDF und stößt den Browser-Download an.
     * Wirft bei Fehlern, damit der Aufrufer (z.B. 503 PDF-Konverter) reagieren kann.
     */
    /**
     * Auswählbare Vorlagen je Dokumenttyp — samt Vorauswahl (#1997).
     *
     * Die Rangfolge rechnet der **Server**. Sie hier nachzubauen heißt, dass
     * Anzeige und Export irgendwann verschiedene Vorlagen meinen — und am
     * Dokument fällt das niemandem auf, weil beide gültig aussehen (#1703/S9).
     *
     * Best effort: ohne Vorlagen bleibt der Export unverändert nutzbar.
     */
    async fetchVorlagen(
      modul: string,
      projekt: string,
    ): Promise<Record<string, VorlagenAuswahl>> {
      try {
        const r = await apiClient.get(`${base(modul, projekt)}/vorlagen`)
        return (r.data?.je_doc_type || {}) as Record<string, VorlagenAuswahl>
      } catch {
        return {}
      }
    },

    async exportDocument(
      modul: string,
      projekt: string,
      id: number,
      format: 'docx' | 'pdf',
      templateId = 0,
    ): Promise<void> {
      // 0 heißt unverändert: programmatischer Export. Der Parameter wird dann
      // gar nicht gesendet — ein `template_id=0` wäre eine Angabe über nichts.
      const vorlage = templateId ? `&template_id=${templateId}` : ''
      const r = await apiClient.post(
        `${base(modul, projekt)}/${id}/export?format=${format}${vorlage}`,
        {},
        { responseType: 'blob', timeout: 120000 },
      )
      const blob = r.data as Blob
      // Dateiname aus Content-Disposition wenn vorhanden, sonst Fallback.
      const cd = (r.headers?.['content-disposition'] || '') as string
      const match = cd.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i)
      const filename = match
        ? decodeURIComponent(match[1])
        : `dokument_${id}.${format}`
      const url = window.URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      document.body.appendChild(a)
      a.click()
      a.remove()
      window.URL.revokeObjectURL(url)
    },

    /** #1234: Konformitäts-Checkliste (Soll-Ist + Fortschritt) eines Dokuments. */
    async fetchChecklist(modul: string, projekt: string, id: number): Promise<Checklist | null> {
      const slice = this._ensure(modul, projekt)
      slice.error = null
      try {
        const r = await apiClient.get(`${base(modul, projekt)}/${id}/checklist`)
        return r.data ?? null
      } catch (e: any) {
        slice.error = extractError(e, 'laden')
        return null
      }
    },

    /** #1234: Abhak-Status der Checkliste speichern (Upsert mehrerer Items). */
    async saveChecklist(
      modul: string,
      projekt: string,
      id: number,
      items: Record<string, { erfuellt: boolean; kommentar?: string }>,
    ): Promise<boolean> {
      const slice = this._ensure(modul, projekt)
      slice.error = null
      try {
        await apiClient.put(`${base(modul, projekt)}/${id}/checklist`, { items })
        return true
      } catch (e: any) {
        slice.error = extractError(e, 'speichern')
        return false
      }
    },

    /** #1234: Copy/Paste-KI-Prompt zur Checklisten-Prüfung holen. */
    async fetchChecklistPrompt(modul: string, projekt: string, id: number): Promise<string | null> {
      const slice = this._ensure(modul, projekt)
      slice.error = null
      try {
        const r = await apiClient.get(`${base(modul, projekt)}/${id}/checklist/prompt`)
        return r.data?.prompt ?? null
      } catch (e: any) {
        slice.error = extractError(e, 'erzeugen')
        return null
      }
    },

    /**
     * Generische Hilfsfunktion „Wizard-Ergebnis → managed_doc" (#1235).
     *
     * Erzeugt ein editier-/freigabe-/exportierbares Dokument aus einem
     * Assistenten-Ergebnis: `doc_type` aus dem DocSpec/Wizard, `source='assistent'`
     * (Kanon — Backend normalisiert auch 'assistant'), `assistant_key` für die
     * Provenienz. `content_html` ist bereits sanitisiertes HTML.
     */
    async createFromAssistant(
      modul: string,
      projekt: string,
      doc_type: string,
      assistant_key: string,
      content_html: string,
    ): Promise<number | null> {
      return this.createDocument(modul, projekt, {
        doc_type,
        content_html,
        source: 'assistent',
        assistant_key,
      })
    },
  },
})
