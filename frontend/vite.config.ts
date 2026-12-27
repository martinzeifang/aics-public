import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import path from 'path'
import fs from 'fs'

// Check if HTTPS certificates exist, if not use HTTP
let https = false
const certPath = path.resolve(__dirname, '../certs/certificate.crt')
const keyPath = path.resolve(__dirname, '../certs/private.key')

if (fs.existsSync(certPath) && fs.existsSync(keyPath)) {
  https = {
    cert: fs.readFileSync(certPath),
    key: fs.readFileSync(keyPath),
  }
}

export default defineConfig({
  plugins: [vue()],

  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
      // #1816: vue-i18n ohne Laufzeit-Compiler einbinden.
      //
      // Der Standard-Build enthält einen Compiler, der Nachrichten mit
      // `new Function()` übersetzt. Die CSP dieser Anwendung ist
      // `script-src 'self'` ohne `unsafe-eval`; der Aufruf wird blockiert und
      // hinterlässt auf jeder Seite einen Konsolenfehler. Die Nachrichten
      // werden in `src/i18n/index.ts` bereits als Funktionen übergeben, der
      // Compiler also nicht gebraucht — mit diesem Alias ist er auch nicht
      // mehr im Bundle, und der Verstoß kann gar nicht erst entstehen.
      'vue-i18n': 'vue-i18n/dist/vue-i18n.runtime.esm-bundler.js',
    },
  },

  // #746: Dieser `server`-Block (inkl. Dev-Proxy) gilt AUSSCHLIESSLICH für den
  // lokalen Vite-Dev-Server (`vite dev`). In Produktion wird der statische
  // `dist/`-Build ausgeliefert/hinter nginx gestellt — dieser Proxy ist dort
  // nicht aktiv. `secure: false` (s.u.) ist daher rein localhost-only.
  server: {
    port: 5173,
    strictPort: false,
    https: https,
    proxy: {
      '/api': {
        // Ziel ist immer localhost (lokaler Backend-Dev-Server).
        target: 'https://localhost:5000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, '/api'),
        // secure:false akzeptiert das selbstsignierte Dev-Zertifikat von
        // localhost:5000. NUR für die lokale Entwicklung — kein Produktionspfad.
        secure: false, // localhost-only: self-signed Dev-Cert zulassen
        timeout: 180000,         // 3 min (für Repo-Scan ~30s + Reserve)
        proxyTimeout: 180000,
      }
    }
  },

  build: {
    outDir: 'dist',
    sourcemap: false,
    minify: 'terser',
    rollupOptions: {
      output: {
        // Funktions-Form statt Objekt-Form: kompatibel mit Rollup (vite 5) UND
        // dem Rolldown-Bundler (vite 8). Die Objekt-Form wirft unter vite 8
        // "manualChunks is not a function".
        //
        // #2224: Die frühere Gruppe 'vendors' (pinia + axios) ist entfernt. In
        // 8.9.0-beta.7 legte Rolldown seinen Laufzeit-Helfer (__exportAll) in
        // den i18n-Chunk; vendors (axios) importierte ihn von dort, i18n
        // importierte vendors → ES-Modul-Zyklus, der Helfer war beim Start
        // undefined, die App blieb weiß. Das Laufzeit-Modul erreicht
        // manualChunks nicht — es lässt sich also nicht gezielt platzieren.
        // Ohne Handgruppe vermeidet der Bundler solche Zyklen selbst.
        // 'vue' bleibt: Vue hängt von nichts ab, ist also Wurzel des Graphen.
        // scripts/chunk_zyklen.mjs prüft das Ergebnis in der CI.
        manualChunks(id: string) {
          if (id.includes('/node_modules/vue/') || id.includes('/node_modules/@vue/')) return 'vue'
        }
      }
    }
  }
})
