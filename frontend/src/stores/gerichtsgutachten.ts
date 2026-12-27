// G7 — Pinia Store für BISG-Gerichtsgutachten (Backend: /api/gutachten/gerichts/*)
import { defineStore } from 'pinia'
import { ref } from 'vue'
import apiClient from '../api/client'
import { fehlerText, type FehlerFall } from '../utils/fehler'
import { t } from '../i18n'

export const useGerichtsgutachtenStore = defineStore('gerichtsgutachten', () => {
  const projekte = ref<any[]>([])
  const aktuell = ref<any>(null)
  const beweisfragen = ref<any[]>([])
  const befunde = ref<any[]>([])
  const beurteilungen = ref<any[]>([])
  const assets = ref<any[]>([])
  const verfahrensereignisse = ref<any[]>([])
  const normen = ref<any[]>([])
  const normenStatus = ref<any[]>([])
  const werkzeuge = ref<any[]>([])
  // #2063: `validatorErrors`/`validatorWarnings` standen hier, wurden bei jedem
  // Validator-Lauf geschrieben und exportiert — und von **keiner** Maske
  // gelesen: `GerichtsgutachtenView` hält `validatorResult` lokal aus demselben
  // Rückgabewert. Zwei Kopien derselben Antwort, von denen eine niemand
  // ansieht; wer sie künftig benutzt (sie waren exportiert, also für die
  // Benutzung gedacht), bekäme einen Stand, der veraltet, sobald ein Lauf über
  // den anderen Weg geht — ohne dass etwas fehlschlägt. Die leiseste Form der
  // Klasse aus #1805/#1870. `validiere()` gibt die Antwort unverändert zurück.
  const loading = ref(false)
  const error = ref<string>('')

  const _err = (e: any, fall: FehlerFall = 'allgemein') => {
    error.value = fehlerText(e, fall)
  }

  // ── Projekte ───────────────────────────────────────────
  const fetchProjekte = async () => {
    try { projekte.value = (await apiClient.get('/gutachten/gerichts')).data?.projekte || [] }
    catch (e) { _err(e, 'laden') }
  }
  const fetchProjekt = async (name: string) => {
    try { aktuell.value = (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(name)}`)).data }
    catch (e) { _err(e, 'laden') }
  }
  const createProjekt = async (data: any) => {
    try {
      const res = await apiClient.post('/gutachten/gerichts', data)
      await fetchProjekte()
      return res.data?.name
    } catch (e) { _err(e, 'anlegen'); return null }
  }
  const updateProjekt = async (name: string, data: any) => {
    try { await apiClient.put(`/gutachten/gerichts/${encodeURIComponent(name)}`, data); return true }
    catch (e) { _err(e, 'aktualisieren'); return false }
  }
  const deleteProjekt = async (name: string) => {
    try { await apiClient.delete(`/gutachten/gerichts/${encodeURIComponent(name)}`); await fetchProjekte(); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }

  // ── #969 Final-Archiv ──────────────────────────────────
  const finalExports = ref<any[]>([])
  const fetchFinalExports = async (name: string) => {
    try { finalExports.value = (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(name)}/final-exports`)).data?.final_exports || [] }
    catch (e) { _err(e, 'laden') }
  }
  const uploadFinalExport = async (name: string, file: File, bemerkung = '') => {
    try {
      const fd = new FormData(); fd.append('file', file); fd.append('bemerkung', bemerkung)
      const res = await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(name)}/final-export`, fd,
        { headers: { 'Content-Type': 'multipart/form-data' } })
      await fetchFinalExports(name); return res.data
    } catch (e: any) { error.value = fehlerText(e, 'hochladen'); return null }
  }
  const downloadFinalExport = async (name: string, id: number, dateiname: string) => {
    try {
      const res = await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(name)}/final-export/${id}/download`, { responseType: 'blob' })
      const url = URL.createObjectURL(res.data); const a = document.createElement('a')
      a.href = url; a.download = dateiname || `final_${id}`; a.click(); URL.revokeObjectURL(url); return true
    } catch (e) { _err(e, 'exportieren'); return false }
  }
  // Ein einfacher Link schickt das Anmelde-Token nicht mit → über den Client laden (#2314).
  const downloadSicherungsprotokoll = async (id: number) => {
    try {
      const res = await apiClient.get(`/gutachten/gerichts/assets/${id}/sicherungsprotokoll.pdf`, { responseType: 'blob' })
      const url = URL.createObjectURL(res.data); const a = document.createElement('a')
      a.href = url; a.download = `sicherungsprotokoll_${id}.pdf`; a.click(); URL.revokeObjectURL(url); return true
    } catch (e) { _err(e, 'exportieren'); return false }
  }
  const deleteFinalExport = async (name: string, id: number, reason: string) => {
    try { await apiClient.delete(`/gutachten/gerichts/${encodeURIComponent(name)}/final-export/${id}`, { data: { reason } }); await fetchFinalExports(name); return true }
    catch (e: any) {
      error.value = e?.response?.status === 403 ? t('ansichten.gerichtsgutachten.loschenNurFurAdministratoren') : (fehlerText(e, 'loeschen'))
      return false
    }
  }

  // ── Befangenheits-Check ────────────────────────────────
  const befangenheitsCheck = async (firma: string, system = '', parteien: string[] = [], svUser = '') => {
    try {
      const res = await apiClient.post('/gutachten/befangenheits-check', { firma, system, partei_namen: parteien, sv_user: svUser })
      return res.data
    } catch (e) { _err(e, 'allgemein'); return null }
  }

  // ── Beweisfragen / Befunde / Beurteilungen / Assets ────
  const _list = async (key: string, name: string, target: any) => {
    try { target.value = (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(name)}/${key}`)).data?.[key] || [] }
    catch (e) { _err(e, 'allgemein') }
  }
  const fetchBeweisfragen = (n: string) => _list('beweisfragen', n, beweisfragen)
  const fetchBefunde = (n: string) => _list('befunde', n, befunde)
  const fetchBeurteilungen = (n: string) => _list('beurteilungen', n, beurteilungen)
  const fetchAssets = (n: string) => _list('assets', n, assets)
  const fetchVerfahren = async (n: string) => {
    try { verfahrensereignisse.value = (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(n)}/verfahren`)).data?.ereignisse || [] }
    catch (e) { _err(e, 'laden') }
  }

  const saveBeweisfrage = async (n: string, data: any) => {
    try { await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(n)}/beweisfragen`, data); await fetchBeweisfragen(n); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }
  const saveBefund = async (n: string, data: any) => {
    try { await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(n)}/befunde`, data); await fetchBefunde(n); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }
  const saveBeurteilung = async (n: string, data: any) => {
    try { await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(n)}/beurteilungen`, data); await fetchBeurteilungen(n); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }
  const saveAsset = async (n: string, data: any) => {
    try { await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(n)}/assets`, data); await fetchAssets(n); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }
  const saveVerfahren = async (n: string, data: any) => {
    try { await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(n)}/verfahren`, data); await fetchVerfahren(n); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }
  const reorderVerfahren = async (n: string, orderedIds: number[]) => {  // #979
    try { await apiClient.put(`/gutachten/gerichts/${encodeURIComponent(n)}/verfahren/reorder`, { ordered_ids: orderedIds }); await fetchVerfahren(n); return true }
    catch (e) { _err(e, 'allgemein'); return false }
  }

  // ── #983/#984 Glossar ──────────────────────────────────
  const glossar = ref<any[]>([])
  const _gl = (n: string) => `/gutachten/gerichts/${encodeURIComponent(n)}/glossar`
  const fetchGlossar = async (n: string) => {
    try { glossar.value = (await apiClient.get(_gl(n))).data?.glossar || [] } catch (e) { _err(e, 'laden') }
  }
  const generateGlossar = async (n: string) => {
    try { const r = await apiClient.post(`${_gl(n)}/generate`); glossar.value = r.data?.glossar || []; return r.data?.stats }
    catch (e) { _err(e, 'erzeugen'); return null }
  }
  const saveGlossarEntry = async (n: string, data: any) => {
    try {
      if (data.id) await apiClient.put(`${_gl(n)}/${data.id}`, data)
      else await apiClient.post(_gl(n), data)
      await fetchGlossar(n); return true
    } catch (e) { _err(e, 'speichern'); return false }
  }
  const deleteGlossarEntry = async (n: string, id: number) => {
    try { await apiClient.delete(`${_gl(n)}/${id}`); await fetchGlossar(n); return true } catch (e) { _err(e, 'loeschen'); return false }
  }

  const deleteBeweisfrage = async (id: number, n: string) => {
    try { await apiClient.delete(`/gutachten/gerichts/beweisfragen/${id}`); await fetchBeweisfragen(n); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }
  // #2271: Reihenfolge innerhalb einer Beweisfrage (▲▼)
  const reorderEintraege = async (n: string, art: 'befunde' | 'beurteilungen', ids: number[]) => {
    try {
      await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(n)}/${art}/reihenfolge`, { ids })
      await (art === 'befunde' ? fetchBefunde(n) : fetchBeurteilungen(n))
      return true
    } catch (e: any) { _err(e, 'speichern'); return false }
  }
  const deleteBefund = async (id: number, n: string) => {
    try { await apiClient.delete(`/gutachten/gerichts/befunde/${id}`); await fetchBefunde(n); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }
  const deleteBeurteilung = async (id: number, n: string) => {
    try { await apiClient.delete(`/gutachten/gerichts/beurteilungen/${id}`); await fetchBeurteilungen(n); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }
  const deleteAsset = async (id: number, n: string) => {
    try { await apiClient.delete(`/gutachten/gerichts/assets/${id}`); await fetchAssets(n); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }

  // ── SHA-256 Upload ─────────────────────────────────────
  const uploadAndHash = async (file: File): Promise<{sha256: string, size_bytes: number} | null> => {
    try {
      const fd = new FormData()
      fd.append('file', file)
      const res = await apiClient.post('/gutachten/gerichts/sha256', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
      return res.data
    } catch (e) { _err(e, 'hochladen'); return null }
  }

  // ── Normen + Werkzeuge ─────────────────────────────────
  const fetchNormen = async () => {
    try { normen.value = (await apiClient.get('/gutachten/normen')).data?.normen || [] }
    catch (e) { _err(e, 'laden') }
  }
  // #2128 Je Norm: ob ein lizenzierter Normtext hinterlegt ist
  const fetchNormenStatus = async () => {
    try { normenStatus.value = (await apiClient.get('/gutachten/normen/status')).data?.normen || [] }
    catch (e) { _err(e, 'laden') }
  }
  // #2130 Eigene Normen (Laufzeit-Katalog)
  const customNormen = ref<any[]>([])
  const fetchCustomNormen = async () => {
    try { customNormen.value = (await apiClient.get('/gutachten/custom-normen')).data?.normen || [] }
    catch (e) { _err(e, 'laden') }
  }
  const createCustomNorm = async (data: any) => {
    try {
      await apiClient.post('/gutachten/custom-normen', data)
      await Promise.all([fetchCustomNormen(), fetchNormen(), fetchNormenStatus()])
      return true
    } catch (e) { _err(e, 'speichern'); return false }
  }
  const deleteCustomNorm = async (id: number) => {
    try {
      await apiClient.delete(`/gutachten/custom-normen/${id}`)
      await Promise.all([fetchCustomNormen(), fetchNormen(), fetchNormenStatus()])
      return true
    } catch (e) { _err(e, 'loeschen'); return false }
  }
  const fetchWerkzeuge = async () => {
    try { werkzeuge.value = (await apiClient.get('/gutachten/werkzeuge')).data?.werkzeuge || [] }
    catch (e) { _err(e, 'laden') }
  }
  const saveWerkzeug = async (data: any) => {
    try { await apiClient.post('/gutachten/werkzeuge', data); await fetchWerkzeuge(); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }

  // ── Wizards ────────────────────────────────────────────
  const selbstcheckFragen = ref<any[]>([])
  const fetchSelbstcheckFragen = async () => {
    try { selbstcheckFragen.value = (await apiClient.get('/gutachten/gerichts/wizards/selbstcheck-fragen')).data?.fragen || [] }
    catch (e) { _err(e, 'laden') }
  }
  const runSelbstcheck = async (name: string, antworten: any, svUser = '', prueferId: number | null = null) => {
    try { return (await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(name)}/wizards/selbstcheck`, { antworten, sv_user: svUser, pruefer_id: prueferId })).data }
    catch (e) { _err(e, 'allgemein'); return null }
  }
  const validateBefundText = async (text: string) => {
    try { return (await apiClient.post('/gutachten/gerichts/wizards/befund-validate', { text })).data }
    catch (e) { _err(e, 'allgemein'); return null }
  }
  const beurteilungPrompt = async (name: string, normId: string, subId: string | null, befundIds: number[] = []) => {
    try { return (await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(name)}/wizards/beurteilung/prompt`, { norm_id: normId, sub_id: subId, befund_ids: befundIds })).data?.prompt || '' }
    catch (e) { _err(e, 'erzeugen'); return '' }
  }
  const beurteilungParse = async (name: string, response: string, normId: string, subId: string | null) => {
    try { return (await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(name)}/wizards/beurteilung/parse`, { response, norm_id: normId, sub_id: subId })).data }
    catch (e) { _err(e, 'allgemein'); return null }
  }

  // ── Validator ──────────────────────────────────────────
  const runSchlussValidator = async (name: string) => {
    try {
      const res = (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(name)}/wizards/schluss-validator`)).data
      return res
    } catch (e) { _err(e, 'allgemein'); return null }
  }

  // ── DOCX + Archiv ──────────────────────────────────────
  const downloadDocx = async (name: string, includeAnhang = true, templateId: number | null = null,
                              opts: { methodeWerkzeug?: boolean; beurteilungSubheadings?: boolean; verfahrenDatum?: boolean; glossar?: boolean;
                                      art?: string; fragen?: number[] } = {}) => {
    try {
      const params = new URLSearchParams()
      // #2308 Teilgutachten/Kurzfassung — Auswahl rechnet der Server
      if (opts.art && opts.art !== 'vollstaendig') params.set('art', opts.art)
      if (opts.fragen?.length) params.set('fragen', opts.fragen.join(','))
      if (!includeAnhang) params.set('include_anhang', 'false')
      if (opts.methodeWerkzeug === false) params.set('include_methode_werkzeug', 'false')
      if (opts.beurteilungSubheadings === false) params.set('include_beurteilung_subheadings', 'false')
      if (opts.verfahrenDatum === false) params.set('include_verfahren_datum', 'false')
      if (opts.glossar === false) params.set('include_glossar', 'false')
      if (templateId) params.set('template_id', String(templateId))
      const q = params.toString() ? `?${params.toString()}` : ''
      const res = await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(name)}/docx${q}`, { responseType: 'blob' })
      const url = URL.createObjectURL(res.data)
      const a = document.createElement('a')
      a.href = url
      // #1000: <Datum>_<Projekt>_<PG|GG>(_vorlage|_ohne-anhang).docx — wie der Server
      const today = new Date().toISOString().slice(0, 10)
      const safe = (name || t('nav.gutachten.label')).replace(/[^A-Za-z0-9._-]+/g, '_').replace(/^_+|_+$/g, '') || t('nav.gutachten.label')
      const art = aktuell.value?.gutachten_art === 'privat' ? 'PG' : 'GG'
      const sfx = templateId ? '_vorlage' : (includeAnhang ? '' : '_ohne-anhang')
      // #2308: Den Dateinamen nennt der Server (er kennt die Fragennummern); Rückfall wie bisher.
      const cd = String(res.headers?.['content-disposition'] || '')
      const m = cd.match(/filename\*=UTF-8''([^;]+)/i) || cd.match(/filename="?([^";]+)"?/i)
      a.download = m ? decodeURIComponent(m[1]) : `${today}_${safe}_${art}${sfx}.docx`
      a.click()
      URL.revokeObjectURL(url)
      return true
    } catch (e) { _err(e, 'exportieren'); return false }
  }
  const downloadArchiv = async (name: string) => {
    try {
      const res = await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(name)}/archiv.zip`, { responseType: 'blob' })
      const url = URL.createObjectURL(res.data)
      const a = document.createElement('a')
      a.href = url
      a.download = `Archiv_${name}.zip`
      a.click()
      URL.revokeObjectURL(url)
      return true
    } catch (e) { _err(e, 'exportieren'); return false }
  }

  // ── Symmetrie + Non-liquet ─────────────────────────────
  const symmetrieCheck = async (name: string) => {
    try { return (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(name)}/symmetrie-check`)).data }
    catch (e) { _err(e, 'allgemein'); return null }
  }

  const macbEintraege = ref<any[]>([])
  const volatilityChecklist = ref<any[]>([])
  const werkzeugValidator = ref<any>(null)

  const fetchMacb = async (n: string) => {
    try { macbEintraege.value = (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(n)}/macb`)).data?.eintraege || [] }
    catch (e) { _err(e, 'laden') }
  }
  const saveMacb = async (n: string, data: any) => {
    try { await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(n)}/macb`, data); await fetchMacb(n); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }
  const deleteMacb = async (id: number, n: string) => {
    try { await apiClient.delete(`/gutachten/gerichts/macb/${id}`); await fetchMacb(n); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }
  const fetchVolatility = async () => {
    try { volatilityChecklist.value = (await apiClient.get('/gutachten/gerichts/volatility-checklist')).data?.checklist || [] }
    catch (e) { _err(e, 'laden') }
  }
  const runWerkzeugValidator = async (n: string) => {
    try { werkzeugValidator.value = (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(n)}/werkzeug-validator`)).data; return werkzeugValidator.value }
    catch (e) { _err(e, 'allgemein'); return null }
  }
  const classifyLogFile = async (file: File) => {
    try {
      const fd = new FormData()
      fd.append('file', file)
      return (await apiClient.post('/gutachten/gerichts/log-classify', fd,
        { headers: { 'Content-Type': 'multipart/form-data' } })).data
    } catch (e) { _err(e, 'allgemein'); return null }
  }

  // ── G5 Peer-Review + Aufbewahrung ──────────────────────
  const peerReviews = ref<any[]>([])
  const aufbewahrung = ref<any>(null)
  const fetchPeerReviews = async (n: string) => {
    try { peerReviews.value = (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(n)}/peer-review`)).data?.reviews || [] }
    catch (e) { _err(e, 'laden') }
  }
  const requestPeerReview = async (n: string, reviewer: string) => {
    try { await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(n)}/peer-review/request`, { reviewer_name: reviewer }); await fetchPeerReviews(n); return true }
    catch (e) { _err(e, 'allgemein'); return false }
  }
  const addPeerKommentar = async (rid: number, n: string, kapitel: string, text: string, author: string) => {
    try { await apiClient.post(`/gutachten/gerichts/peer-review/${rid}/kommentar`, { kapitel, text, author }); await fetchPeerReviews(n); return true }
    catch (e) { _err(e, 'anlegen'); return false }
  }
  const closePeerReview = async (rid: number, n: string) => {
    try { await apiClient.post(`/gutachten/gerichts/peer-review/${rid}/close`); await fetchPeerReviews(n); return true }
    catch (e) { _err(e, 'allgemein'); return false }
  }
  const setAufbewahrung = async (n: string, jahre = 10) => {
    try { return (await apiClient.post(`/gutachten/gerichts/${encodeURIComponent(n)}/aufbewahrung`, { jahre })).data }
    catch (e) { _err(e, 'aktualisieren'); return null }
  }
  const fetchAufbewahrung = async (n: string) => {
    try { aufbewahrung.value = (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(n)}/aufbewahrung`)).data }
    catch (e) { aufbewahrung.value = null }
  }
  const fetchPdfHash = async (n: string) => {
    try { return (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(n)}/pdf/sha256`)).data }
    catch (e) { _err(e, 'laden'); return null }
  }

  // ── G6 Hypothesen + Anonymized ────────
  const hypothesen = ref<any[]>([])
  const fetchHypothesen = async (n: string) => {
    try { hypothesen.value = (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(n)}/hypothesen`)).data?.hypothesen || [] }
    catch (e) { _err(e, 'laden') }
  }
  const saveHypothese = async (data: any, n: string) => {
    try { await apiClient.post('/gutachten/gerichts/hypothesen', data); await fetchHypothesen(n); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }
  const updateHypothese = async (hid: number, n: string, status: string, begruendung: string) => {
    try { await apiClient.put(`/gutachten/gerichts/hypothesen/${hid}`, { status, begruendung }); await fetchHypothesen(n); return true }
    catch (e) { _err(e, 'aktualisieren'); return false }
  }
  const deleteHypothese = async (hid: number, n: string) => {
    try { await apiClient.delete(`/gutachten/gerichts/hypothesen/${hid}`); await fetchHypothesen(n); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }
  const crossRefCheck = async (n: string) => {
    try { return (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(n)}/cross-ref-check`)).data }
    catch (e) { _err(e, 'allgemein'); return null }
  }
  const fetchAnonymized = async (n: string) => {
    try { return (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(n)}/anonymized`)).data }
    catch (e) { _err(e, 'laden'); return null }
  }

  // ── BISG-Hilfen (#671) ─────────────────────────────────
  const fetchHelp = async (key: string) => {
    try { return (await apiClient.get(`/gutachten/help/${encodeURIComponent(key)}`)).data }
    catch (e) { return null }
  }

  // ── #955 Stammdaten: Gutachter + Hilfspersonen ───────────
  const gutachter = ref<any[]>([])
  const hilfspersonen = ref<any[]>([])
  const templates = ref<any[]>([])
  const fetchGutachter = async () => {
    try { gutachter.value = (await apiClient.get('/gutachten/gutachter')).data?.gutachter || [] }
    catch (e) { _err(e, 'laden') }
  }
  const saveGutachter = async (data: any) => {
    try {
      if (data.id) await apiClient.put(`/gutachten/gutachter/${data.id}`, data)
      else await apiClient.post('/gutachten/gutachter', data)
      await fetchGutachter(); return true
    } catch (e) { _err(e, 'speichern'); return false }
  }
  const deleteGutachter = async (id: number) => {
    try { await apiClient.delete(`/gutachten/gutachter/${id}`); await fetchGutachter(); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }
  const fetchHilfspersonen = async () => {
    try { hilfspersonen.value = (await apiClient.get('/gutachten/hilfspersonen')).data?.hilfspersonen || [] }
    catch (e) { _err(e, 'laden') }
  }
  const saveHilfsperson = async (data: any) => {
    try {
      if (data.id) await apiClient.put(`/gutachten/hilfspersonen/${data.id}`, data)
      else await apiClient.post('/gutachten/hilfspersonen', data)
      await fetchHilfspersonen(); return true
    } catch (e) { _err(e, 'speichern'); return false }
  }
  const deleteHilfsperson = async (id: number) => {
    try { await apiClient.delete(`/gutachten/hilfspersonen/${id}`); await fetchHilfspersonen(); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }
  const fetchProjektHilfspersonen = async (name: string) => {
    try { return (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(name)}/hilfspersonen`)).data?.hilfspersonen || [] }
    catch (e) { _err(e, 'laden'); return [] }
  }
  const setProjektHilfspersonen = async (name: string, entries: any[]) => {
    try { await apiClient.put(`/gutachten/gerichts/${encodeURIComponent(name)}/hilfspersonen`, { hilfspersonen: entries }); return true }
    catch (e) { _err(e, 'aktualisieren'); return false }
  }

  // ── #957 Custom-Vorlagen ─────────────────────────────────
  const fetchTemplates = async () => {
    try { templates.value = (await apiClient.get('/gutachten/templates')).data?.templates || [] }
    catch (e) { _err(e, 'laden') }
  }
  const uploadTemplate = async (file: File, name: string, art = 'beide', berichtArt = 'vollstaendig') => {
    try {
      const fd = new FormData()
      fd.append('file', file); fd.append('name', name); fd.append('gutachten_art', art)
      fd.append('bericht_art', berichtArt)  // #2308
      const res = await apiClient.post('/gutachten/templates', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
      await fetchTemplates(); return res.data
    } catch (e: any) {
      error.value = fehlerText(e, 'hochladen')
      return null
    }
  }
  const setDefaultTemplate = async (id: number, art = 'beide') => {
    try { await apiClient.post(`/gutachten/templates/${id}/default`, { gutachten_art: art }); await fetchTemplates(); return true }
    catch (e) { _err(e, 'aktualisieren'); return false }
  }
  const fetchTemplateDetail = async (id: number) => {
    try { return (await apiClient.get(`/gutachten/templates/${id}`)).data }
    catch (e) { _err(e, 'laden'); return null }
  }
  const fetchTemplateSchema = async () => {
    try { return (await apiClient.get('/gutachten/templates/schema')).data?.variables || [] }
    catch (e) { _err(e, 'laden'); return [] }
  }
  const saveTemplateMapping = async (id: number, mapping: Record<string, string>) => {
    try { await apiClient.put(`/gutachten/templates/${id}/mapping`, { mapping }); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }
  // #2308 Teilgutachten/Kurzfassung: Umfang vorab, Standardvorlagen, Download
  const fetchAuszug = async (name: string, art: string, fragen: number[]) => {
    try {
      const params = new URLSearchParams({ art })
      if (fragen.length) params.set('fragen', fragen.join(','))
      return (await apiClient.get(`/gutachten/gerichts/${encodeURIComponent(name)}/auszug?${params}`)).data
    } catch (e: any) { return { error: fehlerText(e, 'laden') } }
  }
  const installStandardTemplates = async () => {
    try {
      const res = (await apiClient.post('/gutachten/templates/standard')).data
      await fetchTemplates(); return res?.vorlagen || []
    } catch (e) { _err(e, 'speichern'); return null }
  }
  const downloadTemplate = async (id: number, name: string) => {
    try {
      const res = await apiClient.get(`/gutachten/templates/${id}/download`, { responseType: 'blob' })
      const url = URL.createObjectURL(res.data)
      const a = document.createElement('a')
      a.href = url
      a.download = `${(name || 'Vorlage').replace(/[^A-Za-z0-9._-]+/g, '_')}.docx`
      a.click()
      URL.revokeObjectURL(url)
      return true
    } catch (e) { _err(e, 'exportieren'); return false }
  }
  const deleteTemplate = async (id: number) => {
    try { await apiClient.delete(`/gutachten/templates/${id}`); await fetchTemplates(); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }

  // ── #2107 Mehr-Prüfer-Verfahren ───────────────────────────────────────────
  const pruefer = ref<any[]>([])
  const projektNormen = ref<any[]>([])
  const selbstpruefungen = ref<any[]>([])
  const itemreviews = ref<any[]>([])
  const _g = (n: string) => `/gutachten/gerichts/${encodeURIComponent(n)}`

  const fetchPruefer = async (n: string) => {
    try { pruefer.value = (await apiClient.get(`${_g(n)}/pruefer`)).data?.pruefer || [] }
    catch (e) { _err(e, 'laden') }
  }
  const savePruefer = async (n: string, data: any) => {
    try { await apiClient.post(`${_g(n)}/pruefer`, data); await fetchPruefer(n); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }
  const deletePruefer = async (n: string, id: number) => {
    try { await apiClient.delete(`/gutachten/gerichts/pruefer/${id}`); await fetchPruefer(n); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }

  const fetchProjektNormen = async (n: string) => {
    try { projektNormen.value = (await apiClient.get(`${_g(n)}/normen`)).data?.normen || [] }
    catch (e) { _err(e, 'laden') }
  }
  const saveProjektNorm = async (n: string, data: any) => {
    try { await apiClient.post(`${_g(n)}/normen`, data); await fetchProjektNormen(n); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }
  const deleteProjektNorm = async (n: string, id: number) => {
    try { await apiClient.delete(`/gutachten/gerichts/normen/${id}`); await fetchProjektNormen(n); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }

  const fetchSelbstpruefung = async (n: string) => {
    try { selbstpruefungen.value = (await apiClient.get(`${_g(n)}/selbstpruefung`)).data?.selbstpruefung || [] }
    catch (e) { _err(e, 'laden') }
  }
  const saveSelbstpruefung = async (n: string, data: any) => {
    try { await apiClient.post(`${_g(n)}/selbstpruefung`, data); await fetchSelbstpruefung(n); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }
  const bestaetigeSelbstpruefung = async (n: string, id: number, prueferId: number) => {
    try {
      await apiClient.post(`/gutachten/gerichts/selbstpruefung/${id}/bestaetigen`, { pruefer_id: prueferId })
      await fetchSelbstpruefung(n); return true
    } catch (e) { _err(e, 'speichern'); return false }
  }

  const fetchItemreviews = async (n: string) => {
    try { itemreviews.value = (await apiClient.get(`${_g(n)}/itemreviews`)).data?.itemreviews || [] }
    catch (e) { _err(e, 'laden') }
  }
  const saveItemreview = async (n: string, data: any) => {
    try { await apiClient.post(`${_g(n)}/itemreviews`, data); await fetchItemreviews(n); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }
  const updateItemreview = async (n: string, id: number, data: any) => {
    try { await apiClient.put(`/gutachten/gerichts/itemreviews/${id}`, data); await fetchItemreviews(n); return true }
    catch (e) { _err(e, 'speichern'); return false }
  }
  const deleteItemreview = async (n: string, id: number) => {
    try { await apiClient.delete(`/gutachten/gerichts/itemreviews/${id}`); await fetchItemreviews(n); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }

  // ── #2114 KI-Assistenten + Projekt-Dokumente ──────────────────────────────
  const dokumente = ref<any[]>([])
  const fetchDokumente = async (n: string) => {
    try { dokumente.value = (await apiClient.get(`${_g(n)}/dokumente`)).data?.dokumente || [] }
    catch (e) { _err(e, 'laden') }
  }
  const uploadDokument = async (n: string, file: File) => {
    try {
      const fd = new FormData(); fd.append('file', file)
      const r = await apiClient.post(`${_g(n)}/dokumente`, fd,
        { headers: { 'Content-Type': 'multipart/form-data' } })
      await fetchDokumente(n)
      return r.data
    } catch (e) { _err(e, 'hochladen'); return null }
  }
  const deleteDokument = async (n: string, id: number) => {
    try { await apiClient.delete(`/gutachten/gerichts/dokumente/${id}`); await fetchDokumente(n); return true }
    catch (e) { _err(e, 'loeschen'); return false }
  }
  const kiQuellen = async (n: string) => {
    try { return (await apiClient.get(`${_g(n)}/ki/quellen`)).data || null }
    catch (e) { _err(e, 'laden'); return null }
  }
  const kiRecherchePrompt = async (n: string, frage: string, verlauf: any[] = [], quellen: any = null) => {
    try { return (await apiClient.post(`${_g(n)}/ki/recherche/prompt`, { frage, verlauf, quellen })).data }
    catch (e) { _err(e, 'erzeugen'); return null }
  }
  const kiFormulierungPrompt = async (n: string, stichworte: string, feld: string) => {
    try { return (await apiClient.post(`${_g(n)}/ki/formulierung/prompt`, { stichworte, feld })).data?.prompt || '' }
    catch (e) { _err(e, 'erzeugen'); return '' }
  }
  const kiBeweisfragenPrompt = async (n: string, fliesstext: string) => {
    try { return (await apiClient.post(`${_g(n)}/ki/beweisfragen/prompt`, { fliesstext })).data?.prompt || '' }
    catch (e) { _err(e, 'erzeugen'); return '' }
  }
  const kiBeweisfragenParse = async (n: string, response: string) => {
    try { return (await apiClient.post(`${_g(n)}/ki/beweisfragen/parse`, { response })).data?.fragen || [] }
    catch (e) { _err(e, 'auswerten'); return [] }
  }

  return {
    dokumente, fetchDokumente, uploadDokument, deleteDokument,
    kiQuellen, kiRecherchePrompt, kiFormulierungPrompt, kiBeweisfragenPrompt, kiBeweisfragenParse,
    pruefer, projektNormen, selbstpruefungen, itemreviews,
    fetchPruefer, savePruefer, deletePruefer,
    fetchProjektNormen, saveProjektNorm, deleteProjektNorm,
    fetchSelbstpruefung, saveSelbstpruefung, bestaetigeSelbstpruefung,
    fetchItemreviews, saveItemreview, updateItemreview, deleteItemreview,
    gutachter, hilfspersonen, templates,
    fetchGutachter, saveGutachter, deleteGutachter,
    fetchHilfspersonen, saveHilfsperson, deleteHilfsperson,
    fetchProjektHilfspersonen, setProjektHilfspersonen,
    fetchTemplates, uploadTemplate, setDefaultTemplate, deleteTemplate,
    fetchAuszug, installStandardTemplates, downloadTemplate,
    fetchTemplateDetail, fetchTemplateSchema, saveTemplateMapping,
    finalExports, fetchFinalExports, uploadFinalExport, downloadFinalExport, downloadSicherungsprotokoll, deleteFinalExport,
    projekte, aktuell, beweisfragen, befunde, beurteilungen, assets, verfahrensereignisse,
    normen, normenStatus, fetchNormenStatus, customNormen, fetchCustomNormen, createCustomNorm, deleteCustomNorm, werkzeuge, loading, error,
    selbstcheckFragen,
    macbEintraege, volatilityChecklist, werkzeugValidator,
    peerReviews, aufbewahrung, hypothesen,
    fetchProjekte, fetchProjekt, createProjekt, updateProjekt, deleteProjekt,
    befangenheitsCheck,
    fetchBeweisfragen, fetchBefunde, fetchBeurteilungen, fetchAssets, fetchVerfahren,
    saveBeweisfrage, saveBefund, saveBeurteilung, saveAsset, saveVerfahren, reorderVerfahren,
    reorderEintraege,
    glossar, fetchGlossar, generateGlossar, saveGlossarEntry, deleteGlossarEntry,
    deleteBeweisfrage, deleteBefund, deleteBeurteilung, deleteAsset,
    uploadAndHash,
    fetchNormen, fetchWerkzeuge, saveWerkzeug,
    fetchSelbstcheckFragen, runSelbstcheck, validateBefundText,
    beurteilungPrompt, beurteilungParse,
    runSchlussValidator, downloadDocx, downloadArchiv, symmetrieCheck,
    // G4
    fetchMacb, saveMacb, deleteMacb, fetchVolatility, runWerkzeugValidator, classifyLogFile,
    // G5
    fetchPeerReviews, requestPeerReview, addPeerKommentar, closePeerReview,
    setAufbewahrung, fetchAufbewahrung, fetchPdfHash,
    // G6
    fetchHypothesen, saveHypothese, updateHypothese, deleteHypothese,
    crossRefCheck, fetchAnonymized,
    // #671 Hilfen
    fetchHelp,
  }
})
