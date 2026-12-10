import { defineStore } from 'pinia'
import { ref } from 'vue'
import apiClient from '../api/client'
import { fehlerText } from '../utils/fehler'
import { OBJEKT_LAUF_MS } from '../utils/langlauf'

// Blueprint unter '/api/signatur'; apiClient.baseURL = '/api'.
const BASE = '/signatur'

export interface Signaturvorgang {
  id: number
  herkunft_modul: string
  projekt_name: string
  titel: string
  stufe: 'SES' | 'AES' | 'QES'
  anbieter: string
  status: string
  signiert_sha256: string | null
  erstellt_am: string
}

export interface AnbieterKatalog {
  name: string
  verfuegbar: boolean
  grund?: string
  stufen?: string[]
  extern?: boolean
  asynchron?: boolean
  anzeigename?: string
  beschreibung?: string
  /** Warum eine Stufe gerade nicht geht, obwohl der Anbieter sie könnte (#2218). */
  hinweis?: string
}

/** Ein Konfigurationsfeld, wie der Adapter es liest — vom Server (#2217). */
export interface KonfigFeld {
  key: string
  geheim: boolean
  pflicht: boolean
}

export interface AnbieterSchema {
  anzeigename: string
  felder: KonfigFeld[]
}

/** Maskierte Config: Geheimnisse als '***' plus `<feld>_gesetzt`. */
export interface SignaturConfig {
  default_anbieter: Record<string, string>
  anbieter: Record<string, Record<string, unknown>>
  firma_override: Record<string, Record<string, string>>
  schema: Record<string, AnbieterSchema>
}

export interface Zertifikat {
  id: number
  name: string
  typ: string
  subjekt: string
  aussteller: string
  gueltig_bis: string
  aktiv: number | boolean
  selbst_ausgestellt: boolean
  firmen_id: number | null
  erstellt_am: string
}

export interface Unterzeichner {
  id: number
  name: string
  kennung: string
  rolle: string
  reihenfolge: number
  status: string
}

export interface Ereignis {
  ts: string
  ereignis: string
  von_status: string
  nach_status: string
  akteur: string
  detail: string
}

export interface VorgangDetail {
  vorgang: Signaturvorgang & { anbieter_referenz?: string }
  unterzeichner: Unterzeichner[]
  ereignisse: Ereignis[]
  frist: Record<string, unknown> | null
}

export interface ExternStart {
  dokument_id: number
  anbieter: string
  referenz: string
  signier_url: string | null
  status: string
}

export interface Verifikationsergebnis {
  stufe: string
  intakt: boolean
  vertrauenswuerdig: boolean
  unterzeichner: Array<{ unterzeichner: string }>
  qtsp: { anbieter: string; land: string } | null
  hinweise: string[]
}

// ── Sichtbar unterschreiben (Sprint #52, #2226) ─────────────────────────────

export type FeldTyp = 'unterschrift' | 'name' | 'datum'

/** Ein Feld relativ zur angezeigten Seite (0..1, Ursprung oben links). */
export interface SignaturFeld {
  typ: FeldTyp
  seite: number
  x: number
  y: number
  breite: number
  hoehe: number
  anker?: string
}

export interface SeitenInfo {
  nr: number
  breite_pt: number
  hoehe_pt: number
  drehung: number
}

export interface MeineUnterschrift {
  vorhanden: boolean
  art?: string
  name?: string
  stil?: string
  png_b64?: string
}

/** Woher das Unterschriftsbild kommt — wie der Server es erwartet. */
export type BildAuftrag =
  | { art: 'meine' }
  | { art: 'generiert'; name: string; stil: string }
  | { art: 'gezeichnet' | 'hochgeladen'; png_b64: string }

export async function dateiNachBase64(datei: File | Blob): Promise<string> {
  const puffer = await datei.arrayBuffer()
  let binaer = ''
  const bytes = new Uint8Array(puffer)
  for (let i = 0; i < bytes.length; i++) binaer += String.fromCharCode(bytes[i])
  return btoa(binaer)
}

/**
 * Datei aus einem Blob speichern (#2219).
 *
 * Der Download lief vorher über einen nackten `<a href="/api/...">` — das Token
 * liegt aber in `sessionStorage`, nicht in einem Cookie, also schickte der
 * Browser keinen Bearer und bekam 401. Jetzt holt `apiClient` die Datei (mit
 * Token), und gespeichert wird sie über eine Objekt-URL. Der Link hängt kurz im
 * DOM, und die URL wird verzögert freigegeben: sofort nach `click()` kann ein
 * Browser den Download sonst abbrechen.
 */
function blobSpeichern(blob: Blob, dateiname: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = dateiname
  a.style.display = 'none'
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1500)
}

export const useSignaturStore = defineStore('signatur', () => {
  const vorgaenge = ref<Signaturvorgang[]>([])
  const anbieter = ref<AnbieterKatalog[]>([])
  const defaultAnbieter = ref<Record<string, string>>({})
  const laden = ref(false)
  const fehler = ref('')

  async function ladeVorgaenge() {
    laden.value = true
    fehler.value = ''
    try {
      const r = await apiClient.get(`${BASE}/vorgaenge`)
      vorgaenge.value = r.data
    } catch (e) {
      fehler.value = fehlerText(e)
    } finally {
      laden.value = false
    }
  }

  async function ladeAnbieter() {
    try {
      const r = await apiClient.get(`${BASE}/anbieter`)
      anbieter.value = r.data.anbieter
      defaultAnbieter.value = r.data.default_anbieter
    } catch (e) {
      fehler.value = fehlerText(e)
    }
  }

  async function anlegen(datei: File, felder: {
    titel: string; stufe: string; anbieter?: string; projekt_name?: string
    herkunft_modul?: string
  }): Promise<Signaturvorgang | null> {
    fehler.value = ''
    try {
      const dokument_b64 = await dateiNachBase64(datei)
      const r = await apiClient.post(`${BASE}/vorgaenge`, { dokument_b64, ...felder })
      await ladeVorgaenge()
      return r.data
    } catch (e) {
      fehler.value = fehlerText(e)
      return null
    }
  }

  async function signierenLokal(id: number): Promise<boolean> {
    fehler.value = ''
    try {
      await apiClient.post(`${BASE}/vorgaenge/${id}/signieren`)
      await ladeVorgaenge()
      return true
    } catch (e) {
      fehler.value = fehlerText(e)
      return false
    }
  }

  async function externStarten(id: number, confirmed: boolean,
    anbieterName?: string): Promise<ExternStart> {
    // 428 ohne confirmed → fehlerText; der Aufrufer zeigt den Egress-Dialog.
    // Die Antwort trägt `signier_url` — der Aufrufer zeigt sie an (#2220).
    const r = await apiClient.post(`${BASE}/vorgaenge/${id}/extern-starten`,
      { confirmed, anbieter: anbieterName })
    await ladeVorgaenge()
    return r.data
  }

  /** Status **dieses** externen Vorgangs beim Anbieter abfragen (#2220). */
  async function statusAbrufen(id: number): Promise<boolean> {
    fehler.value = ''
    try {
      await apiClient.post(`${BASE}/vorgaenge/${id}/status-abrufen`)
      await ladeVorgaenge()
      return true
    } catch (e) {
      fehler.value = fehlerText(e)
      return false
    }
  }

  async function ladeDetail(id: number): Promise<VorgangDetail | null> {
    try {
      const r = await apiClient.get(`${BASE}/vorgaenge/${id}`)
      return r.data
    } catch (e) {
      fehler.value = fehlerText(e)
      return null
    }
  }

  async function unterzeichnerHinzu(id: number, uz: {
    name: string; kennung: string; rolle: string; reihenfolge: number
  }): Promise<boolean> {
    fehler.value = ''
    try {
      await apiClient.post(`${BASE}/vorgaenge/${id}/unterzeichner`, uz)
      return true
    } catch (e) {
      fehler.value = fehlerText(e)
      return false
    }
  }

  /** Signiertes Dokument mit Token laden und speichern (#2219, statt `<a href>`). */
  async function ladeDokument(id: number): Promise<boolean> {
    fehler.value = ''
    try {
      const r = await apiClient.get(`${BASE}/vorgaenge/${id}/dokument`,
        { responseType: 'blob' })
      blobSpeichern(r.data as Blob, `signatur_${id}.pdf`)
      return true
    } catch (e) {
      fehler.value = fehlerText(e)
      return false
    }
  }

  // ── Verwaltung (#2217) — Permission signatur:manage ─────────────────────
  const config = ref<SignaturConfig | null>(null)
  const zertifikate = ref<Zertifikat[]>([])

  async function ladeConfig(): Promise<boolean> {
    try {
      const r = await apiClient.get(`${BASE}/config`)
      config.value = r.data
      return true
    } catch (e) {
      fehler.value = fehlerText(e)
      return false
    }
  }

  /** Teil-Update: nur, was im Patch steht, wird geändert. Leere Geheimnisse bleiben. */
  async function speichereConfig(patch: Partial<Omit<SignaturConfig, 'schema'>>):
    Promise<boolean> {
    fehler.value = ''
    try {
      const r = await apiClient.put(`${BASE}/config`, patch)
      config.value = r.data
      await ladeAnbieter()
      return true
    } catch (e) {
      fehler.value = fehlerText(e)
      return false
    }
  }

  async function ladeZertifikate(alle = false): Promise<void> {
    try {
      const r = await apiClient.get(`${BASE}/zertifikate`, { params: alle ? { alle: 1 } : {} })
      zertifikate.value = r.data
    } catch (e) {
      fehler.value = fehlerText(e)
    }
  }

  async function erzeugeHausZertifikat(name: string, organisation: string):
    Promise<number | null> {
    fehler.value = ''
    try {
      const r = await apiClient.post(`${BASE}/zertifikate/haus-ca`, { name, organisation })
      return r.data.zertifikat_id
    } catch (e) {
      fehler.value = fehlerText(e)
      return null
    }
  }

  async function importiereP12(name: string, datei: File, passwort: string):
    Promise<number | null> {
    fehler.value = ''
    try {
      const p12_b64 = await dateiNachBase64(datei)
      const r = await apiClient.post(`${BASE}/zertifikate/import`, { name, p12_b64, passwort })
      return r.data.zertifikat_id
    } catch (e) {
      fehler.value = fehlerText(e)
      return null
    }
  }

  async function setzeZertifikatAktiv(id: number, aktiv: boolean): Promise<boolean> {
    fehler.value = ''
    try {
      await apiClient.put(`${BASE}/zertifikate/${id}/aktiv`, { aktiv })
      return true
    } catch (e) {
      fehler.value = fehlerText(e)
      return false
    }
  }

  async function verwerfen(id: number, grund: string): Promise<boolean> {
    fehler.value = ''
    try {
      await apiClient.post(`${BASE}/vorgaenge/${id}/verwerfen`, { grund })
      await ladeVorgaenge()
      return true
    } catch (e) {
      fehler.value = fehlerText(e)
      return false
    }
  }

  async function verifizieren(datei: File): Promise<Verifikationsergebnis | null> {
    fehler.value = ''
    try {
      const dokument_b64 = await dateiNachBase64(datei)
      const r = await apiClient.post(`${BASE}/verifizieren`, { dokument_b64 })
      return r.data
    } catch (e) {
      fehler.value = fehlerText(e)
      return null
    }
  }

  // ── Sichtbar unterschreiben (Sprint #52) ────────────────────────────────
  // Diese Funktionen werfen: Der Unterschreiben-Dialog zeigt die Meldung
  // selbst — `store.fehler` läge hinter seinem Overlay.

  /** Vorgang aus einem PDF-Blob anlegen (Einstieg vor dem Download, #2232). */
  async function anlegenAusBlob(pdf: Blob, felder: {
    titel: string; stufe?: string; herkunft_modul?: string; herkunft_id?: string
    projekt_name?: string
  }): Promise<Signaturvorgang> {
    const dokument_b64 = await dateiNachBase64(pdf)
    // #2239: große PDFs, langsamer Server — nie vor dem Server aufgeben.
    const r = await apiClient.post(`${BASE}/vorgaenge`, { dokument_b64, ...felder },
      { timeout: OBJEKT_LAUF_MS })
    return r.data
  }

  async function ladeSeiten(id: number, fassung = ''): Promise<{ anzahl: number; seiten: SeitenInfo[] }> {
    const r = await apiClient.get(`${BASE}/vorgaenge/${id}/seiten`, { params: fassung ? { fassung } : {} })
    return r.data
  }

  /** Eine Seite als Data-URL (die CSP erlaubt `data:`, nicht `blob:`). */
  async function seitenBild(id: number, nr: number, breite: number, fassung = ''): Promise<string> {
    const r = await apiClient.get(`${BASE}/vorgaenge/${id}/seiten/${nr}`,
      { params: { breite, ...(fassung ? { fassung } : {}) } })
    return `data:image/png;base64,${r.data.png_b64}`
  }

  async function ladeFelder(id: number): Promise<SignaturFeld[]> {
    return (await apiClient.get(`${BASE}/vorgaenge/${id}/felder`)).data.felder
  }

  async function speichereFelder(id: number, felder: SignaturFeld[]): Promise<SignaturFeld[]> {
    return (await apiClient.put(`${BASE}/vorgaenge/${id}/felder`, { felder })).data.felder
  }

  async function feldVorschlaege(id: number): Promise<SignaturFeld[]> {
    return (await apiClient.get(`${BASE}/vorgaenge/${id}/felder/vorschlag`)).data.vorschlaege
  }

  async function ladeStile(): Promise<{ stile: Array<{ key: string; name: string }>; standard: string; name: string }> {
    return (await apiClient.get(`${BASE}/unterschrift/stile`)).data
  }

  async function generiere(name: string, stil: string): Promise<string> {
    return (await apiClient.post(`${BASE}/unterschrift/generieren`, { name, stil })).data.png_b64
  }

  async function normalisiere(png_b64: string): Promise<string> {
    return (await apiClient.post(`${BASE}/unterschrift/normalisieren`, { png_b64 })).data.png_b64
  }

  async function ladeMeine(): Promise<MeineUnterschrift> {
    return (await apiClient.get(`${BASE}/unterschrift/meine`)).data
  }

  async function speichereMeine(bild: Exclude<BildAuftrag, { art: 'meine' }>): Promise<MeineUnterschrift> {
    return (await apiClient.put(`${BASE}/unterschrift/meine`, bild)).data
  }

  async function loescheMeine(): Promise<void> {
    await apiClient.delete(`${BASE}/unterschrift/meine`)
  }

  async function unterschreiben(id: number, auftrag: {
    bild: BildAuftrag; felder: SignaturFeld[]; speichern: boolean
  }): Promise<{ status: string; signiert_sha256: string; felder: number }> {
    const felder = auftrag.felder.map(({ typ, seite, x, y, breite, hoehe }) =>
      ({ typ, seite, x, y, breite, hoehe }))
    // #2239: Stempeln + Versiegeln (AES: RSA/PAdES) kann unter Last > 30 s
    // dauern; mit der 30-s-Vorgabe meldete die Oberfläche „zu lange", während
    // der Server signierte.
    const r = await apiClient.post(`${BASE}/vorgaenge/${id}/unterschreiben`,
      { zustimmung: true, bild: auftrag.bild, felder, speichern: auftrag.speichern },
      { timeout: OBJEKT_LAUF_MS })
    return r.data
  }

  /** Signiertes PDF unter einem sprechenden Namen speichern (#2232). */
  async function speichereSigniert(id: number, dateiname: string): Promise<void> {
    const r = await apiClient.get(`${BASE}/vorgaenge/${id}/dokument`, { responseType: 'blob' })
    blobSpeichern(r.data as Blob, dateiname)
  }

  return {
    vorgaenge, anbieter, defaultAnbieter, laden, fehler, config, zertifikate,
    ladeVorgaenge, ladeAnbieter, anlegen, signierenLokal, externStarten,
    verwerfen, verifizieren, statusAbrufen, ladeDetail, unterzeichnerHinzu,
    ladeDokument, ladeConfig, speichereConfig, ladeZertifikate,
    erzeugeHausZertifikat, importiereP12, setzeZertifikatAktiv,
    anlegenAusBlob, ladeSeiten, seitenBild, ladeFelder, speichereFelder,
    feldVorschlaege, ladeStile, generiere, normalisiere, ladeMeine, speichereMeine,
    loescheMeine, unterschreiben, speichereSigniert,
  }
})
