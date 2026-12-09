import { defineStore } from 'pinia'
import { ref } from 'vue'
import apiClient from '../api/client'
import { fehlerText } from '../utils/fehler'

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
  anzeigename?: string
}

export interface Verifikationsergebnis {
  stufe: string
  intakt: boolean
  vertrauenswuerdig: boolean
  unterzeichner: Array<{ unterzeichner: string }>
  qtsp: { anbieter: string; land: string } | null
  hinweise: string[]
}

async function pdfNachBase64(datei: File): Promise<string> {
  const puffer = await datei.arrayBuffer()
  let binaer = ''
  const bytes = new Uint8Array(puffer)
  for (let i = 0; i < bytes.length; i++) binaer += String.fromCharCode(bytes[i])
  return btoa(binaer)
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
      const dokument_b64 = await pdfNachBase64(datei)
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

  async function externStarten(id: number, confirmed: boolean, anbieterName?: string) {
    // 428 ohne confirmed → fehlerText; der Aufrufer zeigt den Egress-Dialog.
    const r = await apiClient.post(`${BASE}/vorgaenge/${id}/extern-starten`,
      { confirmed, anbieter: anbieterName })
    await ladeVorgaenge()
    return r.data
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
      const dokument_b64 = await pdfNachBase64(datei)
      const r = await apiClient.post(`${BASE}/verifizieren`, { dokument_b64 })
      return r.data
    } catch (e) {
      fehler.value = fehlerText(e)
      return null
    }
  }

  function dokumentUrl(id: number): string {
    return `/api${BASE}/vorgaenge/${id}/dokument`
  }

  return {
    vorgaenge, anbieter, defaultAnbieter, laden, fehler,
    ladeVorgaenge, ladeAnbieter, anlegen, signierenLokal, externStarten,
    verwerfen, verifizieren, dokumentUrl,
  }
})
