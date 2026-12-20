#!/usr/bin/env node
// Prüft das gebaute Bundle auf zirkuläre STATISCHE Chunk-Importe (#2224).
//
// Warum: 8.9.0-beta.7 startete im Produktions-Build nicht ("undefined is not a
// function" in vendors-*.js, keine Login-Seite). Der Bundler hatte seinen
// Laufzeit-Helfer (__exportAll) in den i18n-Chunk gelegt; vendors (axios)
// importierte ihn von dort, und i18n importierte vendors — ein ES-Modul-Zyklus,
// in dem der Helfer beim Ausführen noch undefined war. Im Vite-Dev-Server gibt
// es keine Chunks, dort lief alles; vue-tsc und `vite build` waren grün.
//
// Ein statischer Zyklus zwischen Chunks ist nicht immer ein Absturz, aber immer
// eine Wette auf die Ausführungsreihenfolge — deshalb wird jeder gemeldet.
//
//   node scripts/chunk_zyklen.mjs [dist]
import { readFileSync, readdirSync } from 'fs'
import { join } from 'path'

const dist = process.argv[2] || 'dist'
const ordner = join(dist, 'assets')
const dateien = readdirSync(ordner).filter(f => f.endsWith('.js'))

// Statische Importe am Dateianfang (minifiziert: import{…}from"./x.js" / import"./x.js").
// Dynamische import("./x.js") zählen nicht — sie laufen erst später.
const statisch = /(?:^|[;\s}])import\s*(?:[^'"()]*?\s*from\s*)?["']\.\/([^"']+\.js)["']/g
const kanten = new Map()
for (const f of dateien) {
  const code = readFileSync(join(ordner, f), 'utf8')
  const ziele = new Set()
  for (const m of code.matchAll(statisch)) ziele.add(m[1])
  kanten.set(f, [...ziele])
}

const zyklen = []
const zustand = new Map()   // 1 = in Arbeit, 2 = fertig
const pfad = []
function besuche(k) {
  zustand.set(k, 1); pfad.push(k)
  for (const z of kanten.get(k) || []) {
    if (zustand.get(z) === 1) zyklen.push([...pfad.slice(pfad.indexOf(z)), z].join(' → '))
    else if (!zustand.has(z)) besuche(z)
  }
  pfad.pop(); zustand.set(k, 2)
}
for (const k of kanten.keys()) if (!zustand.has(k)) besuche(k)

if (zyklen.length) {
  console.error(`✖ ${zyklen.length} zirkuläre Chunk-Importe in ${ordner}:`)
  for (const z of zyklen) console.error('  ' + z)
  process.exit(1)
}
console.log(`✔ keine zirkulären Chunk-Importe (${dateien.length} Chunks)`)
