<template>
  <div class="signatur-view">
    <header class="sv-kopf">
      <div>
        <h1>{{ $t('signatur.titel') }}</h1>
        <p class="sv-untertitel">{{ $t('signatur.untertitel') }}</p>
      </div>
      <!-- #2217: Wer einrichten darf, findet den Weg von hier aus. -->
      <div class="sv-kopf-aktionen">
        <ModuleHelpButton module="signatur" />
        <router-link v-if="darfVerwalten" to="/admin/signatur" class="btn-sekundaer sv-einrichten"
                     data-testid="sv-einrichten">
          {{ $t('signatur.aktion.einrichten') }}
        </router-link>
      </div>
    </header>

    <!-- Im offenen Detail stehen die Meldungen im Dialog — hier lägen sie hinter dem Overlay. -->
    <template v-if="!detail">
      <FehlerHinweis :text="store.fehler" art="fehler" @close="store.fehler = ''" />
      <FehlerHinweis :text="erfolg" art="erfolg" @close="erfolg = ''" />
    </template>

    <section class="sv-aktionen">
      <button class="btn-primary" @click="zeigeNeu = !zeigeNeu">
        + {{ $t('signatur.neu') }}
      </button>
      <button class="btn-sekundaer" @click="zeigeVerify = !zeigeVerify">
        🔎 {{ $t('signatur.verifikation.titel') }}
      </button>
      <!-- #2228: „Meine Unterschrift" — einmal wählen, in jedem Dokument verwenden. -->
      <template v-if="darfSignieren">
        <button class="btn-sekundaer" data-testid="sv-meine" @click="zeigeMeine = true">
          ✍️ {{ $t('signatur.unterschreiben.meineVerwalten') }}
        </button>
        <img v-if="meine?.vorhanden" :src="'data:image/png;base64,' + meine.png_b64" alt=""
             class="sv-meine-bild" data-testid="sv-meine-bild" />
        <button v-if="meine?.vorhanden" class="btn-klein btn-gefahr" data-testid="sv-meine-loeschen"
                @click="meineLoeschen">
          {{ $t('signatur.unterschreiben.meineLoeschen') }}
        </button>
      </template>
    </section>

    <!-- Neuer Vorgang -->
    <section v-if="zeigeNeu" class="sv-form">
      <div class="sv-feld">
        <label>{{ $t('signatur.hochladen') }}</label>
        <input type="file" accept="application/pdf" @change="neuDatei = dateiVon($event)" />
      </div>
      <div class="sv-feld">
        <label>{{ $t('signatur.titelFeld') }}</label>
        <input v-model="neuTitel" type="text" />
      </div>
      <div class="sv-feld">
        <label>{{ $t('signatur.stufe') }}</label>
        <!-- Nur, was ein verfügbarer Anbieter kann (Katalog vom Server) — sonst
             entstünde ein Vorgang, der sich nie signieren lässt. -->
        <select v-model="neuStufe" data-testid="sv-stufe">
          <option v-for="s in STUFEN" :key="s" :value="s" :disabled="!stufeMoeglich(s)">
            {{ $t('signatur.stufen.' + s) }}{{ stufeMoeglich(s) ? '' : ' — ' + $t('signatur.stufeNichtEingerichtet') }}
          </option>
        </select>
        <p v-if="eineStufeFehlt" class="sv-hinweis" data-testid="sv-stufe-hinweis">
          {{ $t('signatur.stufeHinweis') }}
        </p>
      </div>
      <div class="sv-feld">
        <label>{{ $t('signatur.anbieter') }}</label>
        <select v-model="neuAnbieter" data-testid="sv-anbieter">
          <option value="">{{ $t('signatur.anbieterAuto') }}</option>
          <option v-for="a in anbieterFuerStufe" :key="a.name" :value="a.name">
            {{ a.anzeigename || a.name }}
          </option>
        </select>
      </div>
      <div class="sv-form-aktionen">
        <button class="btn-primary" :disabled="!neuDatei || !neuTitel || !stufeMoeglich(neuStufe)"
                @click="anlegen">
          {{ $t('signatur.anlegen') }}
        </button>
        <button class="btn-sekundaer" @click="zeigeNeu = false">
          {{ $t('signatur.abbrechen') }}
        </button>
      </div>
    </section>

    <!-- Filter (#2245): serverseitig, nur über das, was die Person sehen darf (#2244). -->
    <section class="sv-filter" data-testid="sv-filter">
      <div class="sv-filterzeile">
        <input v-model="sucheEingabe" type="search" class="sv-suche" data-testid="sv-suche"
               :placeholder="$t('signatur.liste.suche')" :aria-label="$t('signatur.liste.suche')" />
        <div class="sv-segment" role="group" :aria-label="$t('signatur.liste.ansicht')">
          <button v-for="a in ANSICHTEN" :key="a" type="button" :data-testid="'sv-ansicht-' + a"
                  :class="{ aktiv: f.archiv === a }" @click="setze({ archiv: a })">
            {{ $t('signatur.liste.ansichten.' + a) }}<template v-if="a === 'archiv'"> ({{ store.archivAnzahl }})</template>
          </button>
        </div>
        <label class="sv-check">
          <input type="checkbox" :checked="f.meine" data-testid="sv-meine-filter"
                 @change="setze({ meine: ($event.target as HTMLInputElement).checked })" />
          {{ $t('signatur.liste.nurMeine') }}
        </label>
        <button v-if="filterAktiv" type="button" class="btn-klein" data-testid="sv-filter-reset"
                @click="zuruecksetzen">{{ $t('signatur.liste.zuruecksetzen') }}</button>
      </div>
      <div class="sv-filterzeile">
        <select :value="f.stufe" :aria-label="$t('signatur.liste.stufe')" data-testid="sv-f-stufe"
                @change="setze({ stufe: ($event.target as HTMLSelectElement).value })">
          <option value="">{{ $t('signatur.liste.alleStufen') }}</option>
          <option v-for="o in store.optionen.stufe || []" :key="o" :value="o">{{ o }}</option>
        </select>
        <select :value="f.anbieter" :aria-label="$t('signatur.liste.anbieter')" data-testid="sv-f-anbieter"
                @change="setze({ anbieter: ($event.target as HTMLSelectElement).value })">
          <option value="">{{ $t('signatur.liste.alleAnbieter') }}</option>
          <option v-for="o in store.optionen.anbieter || []" :key="o" :value="o">{{ anbieterName(String(o)) }}</option>
        </select>
        <select :value="f.herkunft" :aria-label="$t('signatur.liste.herkunft')" data-testid="sv-f-herkunft"
                @change="setze({ herkunft: ($event.target as HTMLSelectElement).value })">
          <option value="">{{ $t('signatur.liste.alleHerkuenfte') }}</option>
          <option v-for="o in store.optionen.herkunft || []" :key="o" :value="o">{{ herkunftName(String(o)) }}</option>
        </select>
        <select v-if="(store.optionen.firmen || []).length" :value="f.firma" data-testid="sv-f-firma"
                :aria-label="$t('signatur.liste.firma')"
                @change="setze({ firma: ($event.target as HTMLSelectElement).value })">
          <option value="">{{ $t('signatur.liste.alleFirmen') }}</option>
          <option v-for="o in store.optionen.firmen || []" :key="o" :value="String(o)">{{ firmaName(o) }}</option>
        </select>
        <label class="sv-datum">{{ $t('signatur.liste.von') }}
          <input type="date" :value="f.von" @change="setze({ von: ($event.target as HTMLInputElement).value })" /></label>
        <label class="sv-datum">{{ $t('signatur.liste.bis') }}
          <input type="date" :value="f.bis" @change="setze({ bis: ($event.target as HTMLInputElement).value })" /></label>
      </div>
      <div class="sv-chips" role="group" :aria-label="$t('signatur.liste.status')">
        <button v-for="st in statusListe" :key="st" type="button" :data-testid="'sv-chip-' + st"
                :class="['sv-chip', 'st-' + st, { aktiv: f.status.includes(st) }]"
                :aria-pressed="f.status.includes(st)" @click="statusUmschalten(st)">
          {{ $t('signatur.status.' + st) }} <span class="sv-chip-zahl">{{ store.zaehler[st] || 0 }}</span>
        </button>
      </div>
    </section>

    <!-- Liste -->
    <section class="sv-liste">
      <div v-if="auswahl.length" class="sv-sammel" data-testid="sv-sammel">
        <span>{{ $t('signatur.liste.ausgewaehlt', { n: auswahl.length }) }}</span>
        <button v-if="f.archiv !== 'archiv'" class="btn-primary btn-klein" data-testid="sv-sammel-archivieren"
                @click="auswahlArchivieren(true)">📦 {{ $t('signatur.archiv.ablegenN', { n: auswahl.length }) }}</button>
        <button v-if="f.archiv !== 'aktiv'" class="btn-sekundaer btn-klein" data-testid="sv-sammel-zurueck"
                @click="auswahlArchivieren(false)">{{ $t('signatur.archiv.zurueckN', { n: auswahl.length }) }}</button>
        <button class="btn-klein" @click="auswahl = []">{{ $t('signatur.abbrechen') }}</button>
      </div>
      <p v-if="!store.vorgaenge.length" class="sv-leer" data-testid="sv-leer">
        {{ filterAktiv || f.archiv !== 'aktiv' ? $t('signatur.liste.keineTreffer') : $t('signatur.liste.leer') }}
      </p>
      <div v-else class="tabelle-scroll">
      <table class="sv-tabelle" data-testid="sv-tabelle">
        <thead>
          <tr>
            <th class="sv-schmal-col">
              <input type="checkbox" :checked="alleGewaehlt" :aria-label="$t('signatur.liste.alleWaehlen')"
                     data-testid="sv-alle" @change="alleUmschalten" />
            </th>
            <th v-for="sp in SPALTEN" :key="sp.key" :aria-sort="ariaSort(sp.key)">
              <button v-if="sp.sort" type="button" class="sv-sortknopf" :data-testid="'sv-sort-' + sp.key"
                      @click="sortieren(sp.key)">
                {{ $t('signatur.liste.' + sp.label) }}<span class="sv-pfeil">{{ pfeil(sp.key) }}</span>
              </button>
              <template v-else>{{ $t('signatur.liste.' + sp.label) }}</template>
            </th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="v in store.vorgaenge" :key="v.id" :data-vorgang="v.id"
              :class="{ 'sv-archiviert': v.archiviert_am }">
            <td class="sv-schmal-col">
              <input type="checkbox" :value="v.id" v-model="auswahl" :aria-label="v.titel || String(v.id)"
                     :data-testid="'sv-wahl-' + v.id" />
            </td>
            <td>{{ v.titel || '—' }}<span v-if="v.archiviert_am" class="sv-archiv-marke">📦 {{ $t('signatur.archiv.marke') }}</span>
              <div v-if="v.projekt_name" class="sv-unterzeile">{{ v.projekt_name }}</div></td>
            <td>{{ herkunftName(v.herkunft_modul) }}</td>
            <td>{{ v.firmen_id ? firmaName(v.firmen_id) : '—' }}</td>
            <td>{{ v.stufe }}</td>
            <td><span :class="['sv-status', 'st-' + v.status]">
              {{ $t('signatur.status.' + v.status) }}</span></td>
            <td class="sv-datum-zelle">{{ (v.erstellt_am || '').slice(0, 10) }}</td>
            <td>{{ anbieterName(v.anbieter) }}</td>
            <td class="sv-zeilen-aktionen">
              <button class="btn-klein" :data-testid="'sv-details-' + v.id" @click="detailOeffnen(v.id)">
                {{ $t('signatur.aktion.details') }}
              </button>
              <!-- #2231: sichtbar unterschreiben (Platzierung) — der Hauptweg beim lokalen Anbieter. -->
              <button v-if="darfSignieren && v.anbieter === 'lokal' && !v.archiviert_am
                            && ['entwurf','vorbereitet','ausstehend'].includes(v.status)"
                      class="btn-klein btn-primary" :data-testid="'sv-unterschreiben-' + v.id"
                      @click="unterschreibenId = v.id">
                {{ $t('signatur.aktion.unterschreiben') }}
              </button>
              <button v-if="v.status === 'entwurf' && v.anbieter === 'lokal'"
                      class="btn-klein" @click="signierenLokal(v.id)">
                {{ $t('signatur.aktion.signierenLokal') }}
              </button>
              <button v-if="v.status === 'entwurf' && v.anbieter !== 'lokal'"
                      class="btn-klein" @click="externFragen(v.id, v.anbieter)">
                {{ $t('signatur.aktion.externStarten') }}
              </button>
              <button v-if="istOffenExtern(v)" class="btn-klein" @click="statusAbrufen(v.id)">
                {{ $t('signatur.aktion.statusAbrufen') }}
              </button>
              <!-- #2219: über apiClient (mit Token) statt <a href> — der nackte Link bekam 401. -->
              <button v-if="v.signiert_sha256" class="btn-klein" :data-testid="'sv-ansehen-' + v.id"
                      @click="unterschreibenId = v.id">
                {{ $t('signatur.aktion.ansehen') }}
              </button>
              <button v-if="v.signiert_sha256" class="btn-klein" :data-testid="'sv-dokument-' + v.id"
                      @click="store.ladeDokument(v.id)">
                {{ $t('signatur.aktion.dokument') }}
              </button>
              <button v-if="['entwurf','vorbereitet','ausstehend'].includes(v.status)"
                      class="btn-klein btn-gefahr" @click="verwerfenFragen(v.id)">
                {{ $t('signatur.aktion.verwerfen') }}
              </button>
              <!-- #2246: Ablage für Abgeschlossenes; zurückholen jederzeit. -->
              <button v-if="!v.archiviert_am && store.archivierbar.includes(v.status) && darfVorbereiten"
                      class="btn-klein" :data-testid="'sv-archivieren-' + v.id"
                      :title="$t('signatur.archiv.ablegenTitel')" @click="einzelArchivieren(v.id, true)">
                📦 {{ $t('signatur.archiv.ablegen') }}
              </button>
              <button v-if="v.archiviert_am && darfVorbereiten" class="btn-klein"
                      :data-testid="'sv-zurueckholen-' + v.id" @click="einzelArchivieren(v.id, false)">
                {{ $t('signatur.archiv.zurueck') }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      </div>
      <nav v-if="seitenZahl > 1" class="sv-seiten" :aria-label="$t('signatur.liste.seiten')" data-testid="sv-seiten">
        <button type="button" class="btn-klein" :disabled="f.seite <= 1" @click="blaettern(f.seite - 1)">‹</button>
        <span>{{ $t('signatur.liste.seiteVon', { n: f.seite, gesamt: seitenZahl, treffer: store.gesamt }) }}</span>
        <button type="button" class="btn-klein" :disabled="f.seite >= seitenZahl" data-testid="sv-weiter"
                @click="blaettern(f.seite + 1)">›</button>
      </nav>
      <p v-else-if="store.gesamt" class="sv-treffer">{{ $t('signatur.liste.treffer', { n: store.gesamt }) }}</p>
    </section>

    <!-- Verifikation -->
    <section v-if="zeigeVerify" class="sv-verify">
      <h2>{{ $t('signatur.verifikation.titel') }}</h2>
      <input type="file" accept="application/pdf" @change="verifyDatei = dateiVon($event)" />
      <button class="btn-primary" :disabled="!verifyDatei" @click="verifizieren">
        {{ $t('signatur.verifikation.pruefen') }}
      </button>
      <div v-if="verifyErgebnis" class="sv-verify-ergebnis">
        <p><b>{{ $t('signatur.verifikation.stufe') }}:</b> {{ verifyErgebnis.stufe }}</p>
        <p :class="verifyErgebnis.intakt ? 'ok' : 'nok'">
          <b>{{ $t('signatur.verifikation.intakt') }}:</b>
          {{ verifyErgebnis.intakt ? $t('signatur.verifikation.intaktJa')
             : $t('signatur.verifikation.intaktNein') }}
        </p>
        <p><b>{{ $t('signatur.verifikation.vertrauen') }}:</b>
          {{ verifyErgebnis.vertrauenswuerdig ? $t('signatur.verifikation.vertrauenJa')
             : $t('signatur.verifikation.vertrauenNein') }}</p>
        <p v-if="verifyErgebnis.qtsp">
          <b>{{ $t('signatur.verifikation.qtsp') }}:</b>
          {{ verifyErgebnis.qtsp.anbieter }} ({{ verifyErgebnis.qtsp.land }})</p>
        <ul v-if="verifyErgebnis.hinweise.length">
          <li v-for="(h, i) in verifyErgebnis.hinweise" :key="i">{{ h }}</li>
        </ul>
      </div>
    </section>

    <UnterschreibenDialog v-if="unterschreibenId" :vorgang-id="unterschreibenId"
                          @close="unterschreibenSchliessen" @fertig="store.ladeVorgaenge()" />
    <UnterschriftWaehlen v-if="zeigeMeine" @close="zeigeMeine = false" @gewaehlt="meineGewaehlt" />

    <!-- Egress-Bestätigung (externer Anbieter) -->
    <ModalRahmen v-if="egressDialog" :titel="$t('signatur.egress.titel')"
                 breite="schmal" @close="egressDialog = null">
      <template #inhalt>
        <p>{{ $t('signatur.egress.text') }}</p>
      </template>
      <template #fuss>
        <button class="btn-sekundaer" @click="egressDialog = null">
          {{ $t('signatur.abbrechen') }}
        </button>
        <button class="btn-primary" @click="externBestaetigen">
          {{ $t('signatur.egress.bestaetigen') }}
        </button>
      </template>
    </ModalRahmen>

    <!-- Verwerfen mit Begründung (Pflicht ≥ 10 Zeichen) -->
    <ModalRahmen v-if="verwerfenDialog != null" :titel="$t('signatur.aktion.verwerfen')"
                 breite="schmal" @close="verwerfenDialog = null">
      <template #inhalt>
        <textarea v-model="verwerfenGrund" rows="3" class="sv-grund"
                  :placeholder="$t('signatur.verwerfenGrund')"></textarea>
      </template>
      <template #fuss>
        <button class="btn-sekundaer" @click="verwerfenDialog = null">
          {{ $t('signatur.abbrechen') }}
        </button>
        <button class="btn-primary btn-gefahr"
                :disabled="verwerfenGrund.trim().length < 10"
                @click="verwerfenBestaetigen">
          {{ $t('signatur.aktion.verwerfen') }}
        </button>
      </template>
    </ModalRahmen>

    <!-- Vorgang im Detail (#2220): Unterzeichner, Signier-Link, Status, Revisionspfad -->
    <ModalRahmen v-if="detail" :titel="detail.vorgang.titel || $t('signatur.detail.titel')"
                 breite="breit" @close="detailSchliessen">
      <template #inhalt>
        <FehlerHinweis :text="store.fehler" art="fehler" @close="store.fehler = ''" />
        <FehlerHinweis :text="erfolg" art="erfolg" @close="erfolg = ''" />

        <dl class="sv-dl" data-testid="sv-detail">
          <dt>{{ $t('signatur.detail.stufe') }}</dt><dd>{{ detail.vorgang.stufe }}</dd>
          <dt>{{ $t('signatur.detail.status') }}</dt>
          <dd><span :class="['sv-status', 'st-' + detail.vorgang.status]">
            {{ $t('signatur.status.' + detail.vorgang.status) }}</span></dd>
          <dt>{{ $t('signatur.detail.anbieter') }}</dt><dd>{{ anbieterName(detail.vorgang.anbieter) }}</dd>
          <template v-if="detail.vorgang.anbieter_referenz">
            <dt>{{ $t('signatur.detail.referenz') }}</dt>
            <dd><code>{{ detail.vorgang.anbieter_referenz }}</code></dd>
          </template>
        </dl>

        <!-- Der Anbieter liefert den Link — geprüft, bevor er als href landet. -->
        <div v-if="signierLinks[detail.vorgang.id]" class="sv-link-box" data-testid="sv-signier-link">
          <p>{{ $t('signatur.detail.signierLinkHinweis') }}</p>
          <a :href="safeUrl(signierLinks[detail.vorgang.id])" target="_blank"
             rel="noopener noreferrer" class="btn-primary">
            {{ $t('signatur.detail.signierLinkText') }}
          </a>
        </div>

        <div v-if="istOffenExtern(detail.vorgang)" class="sv-hinweis sv-zeile">
          <span>{{ $t('signatur.detail.statusHinweis') }}</span>
          <button class="btn-klein" data-testid="sv-status-abrufen"
                  @click="statusAbrufen(detail.vorgang.id)">
            {{ $t('signatur.aktion.statusAbrufen') }}
          </button>
        </div>

        <h4>{{ $t('signatur.detail.unterzeichner') }}</h4>
        <p v-if="detail.vorgang.anbieter !== 'lokal' && !detail.unterzeichner.length"
           class="sv-warnung" data-testid="sv-uz-pflicht">
          {{ $t('signatur.detail.externBrauchtUnterzeichner') }}
        </p>
        <p v-else-if="!detail.unterzeichner.length" class="sv-leer">
          {{ $t('signatur.detail.keineUnterzeichner') }}
        </p>
        <table v-else class="sv-tabelle" data-testid="sv-uz-liste">
          <thead>
            <tr>
              <th>{{ $t('signatur.detail.name') }}</th>
              <th>{{ $t('signatur.detail.kennung') }}</th>
              <th>{{ $t('signatur.detail.rolle') }}</th>
              <th>{{ $t('signatur.detail.reihenfolge') }}</th>
              <th>{{ $t('signatur.detail.status') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="u in detail.unterzeichner" :key="u.id">
              <td>{{ u.name }}</td>
              <td>{{ u.kennung }}</td>
              <td>{{ u.rolle }}</td>
              <td>{{ u.reihenfolge }}</td>
              <td>{{ uzStatus(u.status) }}</td>
            </tr>
          </tbody>
        </table>

        <!-- Unterzeichner nur, solange der Vorgang noch nicht unterwegs ist. -->
        <div v-if="['entwurf', 'vorbereitet'].includes(detail.vorgang.status)" class="sv-uz-form">
          <input v-model="uzName" type="text" :placeholder="$t('signatur.detail.name')"
                 :aria-label="$t('signatur.detail.name')" data-testid="sv-uz-name" />
          <input v-model="uzKennung" type="email" :placeholder="$t('signatur.detail.kennung')"
                 :aria-label="$t('signatur.detail.kennung')" data-testid="sv-uz-kennung" />
          <input v-model="uzRolle" type="text" :placeholder="$t('signatur.detail.rolle')"
                 :aria-label="$t('signatur.detail.rolle')" />
          <input v-model.number="uzReihenfolge" type="number" min="0" class="sv-schmal"
                 :aria-label="$t('signatur.detail.reihenfolge')" />
          <button class="btn-primary" :disabled="!uzName.trim()" data-testid="sv-uz-hinzu"
                  @click="unterzeichnerHinzu">
            {{ $t('signatur.detail.hinzu') }}
          </button>
        </div>

        <h4>{{ $t('signatur.detail.revisionspfad') }}</h4>
        <p v-if="!detail.ereignisse.length" class="sv-leer">
          {{ $t('signatur.detail.keineEreignisse') }}
        </p>
        <table v-else class="sv-tabelle sv-klein" data-testid="sv-revisionspfad">
          <thead>
            <tr>
              <th>{{ $t('signatur.detail.zeit') }}</th>
              <th>{{ $t('signatur.detail.ereignis') }}</th>
              <th>{{ $t('signatur.detail.akteur') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(e, i) in detail.ereignisse" :key="i">
              <td>{{ (e.ts || '').replace('T', ' ').slice(0, 19) }}</td>
              <td>{{ e.ereignis }}</td>
              <td>{{ e.akteur }}</td>
            </tr>
          </tbody>
        </table>
      </template>
      <template #fuss>
        <button v-if="detail.vorgang.status === 'entwurf' && detail.vorgang.anbieter !== 'lokal'
                      && detail.unterzeichner.length"
                class="btn-primary" data-testid="sv-detail-extern"
                @click="externFragen(detail.vorgang.id, detail.vorgang.anbieter)">
          {{ $t('signatur.aktion.externStarten') }}
        </button>
        <button class="btn-sekundaer" @click="detailSchliessen">
          {{ $t('signatur.detail.schliessen') }}
        </button>
      </template>
    </ModalRahmen>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  LEERER_FILTER, useSignaturStore, type ListenFilter, type Signaturvorgang,
  type Verifikationsergebnis, type VorgangDetail,
} from '../../stores/signatur'
import { useAuthStore } from '../../stores/auth'
import { fehlerText } from '../../utils/fehler'
import { safeUrl } from '../../utils/safeUrl'
import FehlerHinweis from '../../components/shared/FehlerHinweis.vue'
import ModalRahmen from '../../components/shared/ModalRahmen.vue'
import ModuleHelpButton from '../../components/shared/ModuleHelpButton.vue'
import UnterschreibenDialog from '../../components/signatur/UnterschreibenDialog.vue'
import UnterschriftWaehlen, { type Gewaehlt } from '../../components/signatur/UnterschriftWaehlen.vue'
import type { MeineUnterschrift } from '../../stores/signatur'

const { t } = useI18n()
const store = useSignaturStore()
const auth = useAuthStore()

const STUFEN = ['SES', 'AES', 'QES'] as const

const darfVerwalten = computed(() => auth.hasPermission('signatur:manage'))
const darfSignieren = computed(() => auth.hasPermission('signatur:sign'))
const darfVorbereiten = computed(() => auth.hasPermission('signatur:prepare'))

// ── Filter, Sortierung, Seiten (#2245) ───────────────────────────────────
const f = computed(() => store.filter)
const ANSICHTEN = ['aktiv', 'archiv', 'alle'] as const
const SPALTEN = [
  { key: 'titel', label: 'titel', sort: true },
  { key: 'herkunft_modul', label: 'herkunft', sort: true },
  { key: 'firma', label: 'firma', sort: false },
  { key: 'stufe', label: 'stufe', sort: true },
  { key: 'status', label: 'status', sort: true },
  { key: 'erstellt_am', label: 'erstellt', sort: true },
  { key: 'anbieter', label: 'anbieter', sort: true },
]
/** Chips nur für Status, die es im sichtbaren Bestand gibt — oder die gewählt sind.
 *  Reihenfolge vom Server (`modell.ALLE_STATUS`). */
const statusListe = computed(() => store.statusReihe.filter(st =>
  (store.zaehler[st] || 0) > 0 || f.value.status.includes(st)))
const filterAktiv = computed(() => {
  const x = f.value
  return !!(x.suche || x.status.length || x.stufe || x.anbieter || x.herkunft || x.firma
    || x.von || x.bis || x.meine)
})
const seitenZahl = computed(() => Math.max(1, Math.ceil(store.gesamt / f.value.proSeite)))
const auswahl = ref<number[]>([])
const sucheEingabe = ref(store.filter.suche)
let sucheZeit: ReturnType<typeof setTimeout> | null = null
const alleGewaehlt = computed(() => store.vorgaenge.length > 0
  && store.vorgaenge.every(v => auswahl.value.includes(v.id)))

async function setze(teil: Partial<ListenFilter>, seiteZuruecksetzen = true) {
  // #2249: Eine noch ausstehende (entprellte) Suche sofort mitnehmen — sonst
  // überholt sie z. B. das Blättern und setzt die Seite wieder auf 1.
  if (sucheZeit) {
    clearTimeout(sucheZeit)
    sucheZeit = null
    if (!('suche' in teil) && sucheEingabe.value !== store.filter.suche) {
      teil = { ...teil, suche: sucheEingabe.value }
    }
  }
  // Eine ausdrücklich gewählte Seite (Blättern) hat Vorrang vor dem Zurücksetzen.
  const seiteGewaehlt = 'seite' in teil
  Object.assign(store.filter, teil)
  if (seiteZuruecksetzen && !seiteGewaehlt) store.filter.seite = 1
  auswahl.value = []
  await store.ladeVorgaenge()
}
function zuruecksetzen() {
  sucheEingabe.value = ''
  setze({ ...LEERER_FILTER, archiv: f.value.archiv, sort: f.value.sort, richtung: f.value.richtung })
}
function statusUmschalten(st: string) {
  const neu = f.value.status.includes(st) ? f.value.status.filter(x => x !== st)
    : [...f.value.status, st]
  setze({ status: neu })
}
function sortieren(key: string) {
  setze(f.value.sort === key
    ? { richtung: f.value.richtung === 'asc' ? 'desc' : 'asc' }
    : { sort: key, richtung: key === 'erstellt_am' ? 'desc' : 'asc' })
}
function pfeil(key: string) { return f.value.sort === key ? (f.value.richtung === 'asc' ? ' ▲' : ' ▼') : '' }
function ariaSort(key: string) {
  return f.value.sort === key ? (f.value.richtung === 'asc' ? 'ascending' : 'descending') : undefined
}
function blaettern(seite: number) { setze({ seite }, false) }
function alleUmschalten() {
  auswahl.value = alleGewaehlt.value ? [] : store.vorgaenge.map(v => v.id)
}

// Suche entprellt — sonst eine Anfrage je Tastendruck.
watch(sucheEingabe, (w) => {
  if (sucheZeit) clearTimeout(sucheZeit)
  sucheZeit = setTimeout(() => { sucheZeit = null; setze({ suche: w }) }, 350)
})

function herkunftName(m: string): string {
  const k = 'signatur.herkunft.' + (m || 'signatur')
  const txt = t(k)
  return txt === k ? m : txt
}
function firmaName(id: string | number): string {
  return store.firmenNamen[String(id)] || ('#' + id)
}

// ── Archiv (#2246) ───────────────────────────────────────────────────────
async function einzelArchivieren(id: number, ablegen: boolean) {
  if (await store.archivieren(id, ablegen)) {
    erfolg.value = t(ablegen ? 'signatur.archiv.abgelegt' : 'signatur.archiv.zurueckgeholt', { n: 1 })
  }
}
async function auswahlArchivieren(ablegen: boolean) {
  const ids = [...auswahl.value]
  const erg = await store.archivierenAuswahl(ids, ablegen)
  auswahl.value = []
  if (erg.ok) erfolg.value = t(ablegen ? 'signatur.archiv.abgelegt' : 'signatur.archiv.zurueckgeholt', { n: erg.ok })
  if (erg.fehler.length) {
    store.fehler = t('signatur.archiv.teilweise', { n: erg.fehler.length }) + ' '
      + erg.fehler.map(e => `#${e.id}: ${e.fehler || ''}`).join(' · ')
  }
}

// ── Sichtbar unterschreiben (#2231) + Meine Unterschrift (#2228) ─────────
const unterschreibenId = ref<number | null>(null)
const zeigeMeine = ref(false)
const meine = ref<MeineUnterschrift | null>(null)

async function ladeMeine() {
  if (!darfSignieren.value) return
  try { meine.value = await store.ladeMeine() } catch (e) { store.fehler = fehlerText(e) }
}

async function meineGewaehlt(w: Gewaehlt) {
  zeigeMeine.value = false
  if (w.auftrag.art === 'meine') return
  try {
    meine.value = await store.speichereMeine(w.auftrag)
    erfolg.value = t('signatur.unterschreiben.meineGespeichertOk')
  } catch (e) {
    store.fehler = fehlerText(e)
  }
}

async function meineLoeschen() {
  try {
    await store.loescheMeine()
    meine.value = { vorhanden: false }
    erfolg.value = t('signatur.unterschreiben.meineGeloescht')
  } catch (e) {
    store.fehler = fehlerText(e)
  }
}

async function unterschreibenSchliessen() {
  unterschreibenId.value = null
  await Promise.all([store.ladeVorgaenge(), ladeMeine()])
}
const erfolg = ref('')

const zeigeNeu = ref(false)
const zeigeVerify = ref(false)
const neuDatei = ref<File | null>(null)
const neuTitel = ref('')
const neuStufe = ref('SES')
const neuAnbieter = ref('')
const verifyDatei = ref<File | null>(null)
const verifyErgebnis = ref<Verifikationsergebnis | null>(null)
const egressDialog = ref<{ id: number; anbieter: string } | null>(null)
const verwerfenDialog = ref<number | null>(null)
const verwerfenGrund = ref('')

// ── Was der Katalog erlaubt (vom Server, nichts hartkodiert) ─────────────
function stufeMoeglich(stufe: string): boolean {
  return store.anbieter.some(a => a.verfuegbar && (a.stufen ?? []).includes(stufe))
}
const eineStufeFehlt = computed(() => STUFEN.some(s => !stufeMoeglich(s)))
const anbieterFuerStufe = computed(() =>
  store.anbieter.filter(a => a.verfuegbar && (a.stufen ?? []).includes(neuStufe.value)))

// Ein gewählter Anbieter, der die neue Stufe nicht kann, fällt auf „automatisch" zurück.
watch(neuStufe, () => {
  if (neuAnbieter.value && !anbieterFuerStufe.value.some(a => a.name === neuAnbieter.value)) {
    neuAnbieter.value = ''
  }
})

function anbieterName(name: string): string {
  return store.anbieter.find(a => a.name === name)?.anzeigename || name
}

function istOffenExtern(v: Pick<Signaturvorgang, 'anbieter' | 'status'>): boolean {
  return v.anbieter !== 'lokal' && ['ausstehend', 'teil_signiert'].includes(v.status)
}

function uzStatus(status: string): string {
  return status ? t('signatur.detail.uzStatus.' + status) : ''
}

function dateiVon(ev: Event): File | null {
  const el = ev.target as HTMLInputElement
  return el.files && el.files.length ? el.files[0] : null
}

async function anlegen() {
  if (!neuDatei.value) return
  const erg = await store.anlegen(neuDatei.value, {
    titel: neuTitel.value, stufe: neuStufe.value,
    anbieter: neuAnbieter.value || undefined, herkunft_modul: 'signatur',
  })
  if (erg) {
    // #2214: Formular vollständig zurücksetzen — sonst erbt der nächste Vorgang
    // die vorige Stufe/den vorigen Anbieter.
    zeigeNeu.value = false
    neuDatei.value = null
    neuTitel.value = ''
    neuStufe.value = 'SES'
    neuAnbieter.value = ''
    // Ein externer Vorgang braucht zuerst Unterzeichner (#2220) — gleich dorthin.
    if (erg.anbieter !== 'lokal') await detailOeffnen(erg.id)
    // Lokal: wie DocuSign direkt in die Platzierung (#2231).
    else if (darfSignieren.value) unterschreibenId.value = erg.id
  }
}

async function signierenLokal(id: number) { await store.signierenLokal(id) }

// ── Detail (#2220) ───────────────────────────────────────────────────────
const detail = ref<VorgangDetail | null>(null)
/** Signier-Links aus der Start-Antwort; der Server speichert sie nicht. */
const signierLinks = reactive<Record<number, string>>({})
const uzName = ref('')
const uzKennung = ref('')
const uzRolle = ref('')
const uzReihenfolge = ref(0)

async function detailOeffnen(id: number) {
  store.fehler = ''
  detail.value = await store.ladeDetail(id)
}

async function detailNeuLaden(id: number) {
  if (detail.value?.vorgang.id === id) detail.value = await store.ladeDetail(id)
}

function detailSchliessen() {
  detail.value = null
  uzName.value = ''
  uzKennung.value = ''
  uzRolle.value = ''
  uzReihenfolge.value = 0
}

async function unterzeichnerHinzu() {
  if (!detail.value) return
  const id = detail.value.vorgang.id
  // DocuSign/Adobe/D-Trust adressieren den Unterzeichner über die E-Mail.
  if (detail.value.vorgang.anbieter !== 'lokal' && !uzKennung.value.trim()) {
    store.fehler = t('signatur.detail.kennungPflicht')
    return
  }
  const ok = await store.unterzeichnerHinzu(id, {
    name: uzName.value.trim(), kennung: uzKennung.value.trim(),
    rolle: uzRolle.value.trim(), reihenfolge: Number(uzReihenfolge.value) || 0,
  })
  if (ok) {
    uzName.value = ''
    uzKennung.value = ''
    uzRolle.value = ''
    uzReihenfolge.value = 0
    await detailNeuLaden(id)
  }
}

async function statusAbrufen(id: number) {
  if (await store.statusAbrufen(id)) {
    erfolg.value = t('signatur.detail.statusAbgerufen')
    await detailNeuLaden(id)
  }
}

// ── Externer Start ───────────────────────────────────────────────────────
async function externFragen(id: number, anbieter: string) {
  // Ohne Unterzeichner hätte der Auftrag keinen Empfänger — erst eintragen.
  const d = await store.ladeDetail(id)
  if (d && !d.unterzeichner.length) {
    detail.value = d
    return
  }
  egressDialog.value = { id, anbieter }
}

async function externBestaetigen() {
  if (!egressDialog.value) return
  const { id, anbieter } = egressDialog.value
  egressDialog.value = null
  try {
    const erg = await store.externStarten(id, true, anbieter)
    if (erg.signier_url) signierLinks[id] = erg.signier_url
    erfolg.value = t('signatur.externGestartet')
    detail.value = await store.ladeDetail(id)   // zeigt Signier-Link und Status
  } catch (e) {
    store.fehler = fehlerText(e)
  }
}

function verwerfenFragen(id: number) {
  verwerfenDialog.value = id
  verwerfenGrund.value = ''
}

async function verwerfenBestaetigen() {
  if (verwerfenDialog.value == null || verwerfenGrund.value.trim().length < 10) return
  await store.verwerfen(verwerfenDialog.value, verwerfenGrund.value.trim())
  verwerfenDialog.value = null
}

async function verifizieren() {
  if (!verifyDatei.value) return
  verifyErgebnis.value = await store.verifizieren(verifyDatei.value)
}

onMounted(() => { store.ladeVorgaenge(); store.ladeAnbieter(); ladeMeine() })
</script>

<style scoped>
.signatur-view { padding: 1.5rem; max-width: 1100px; margin: 0 auto; }
.sv-kopf { display: flex; justify-content: space-between; align-items: flex-start; gap: 1rem; }
.sv-kopf h1 { margin: 0; }
.sv-einrichten { text-decoration: none; white-space: nowrap; }
.sv-kopf-aktionen { display: flex; gap: 0.5rem; align-items: center; }
.sv-untertitel { color: #555; margin: 0.2rem 0 1rem; }
.sv-aktionen { display: flex; gap: 0.5rem; margin-bottom: 1rem; }
.sv-form { background: #f7f8fa; padding: 1rem; border-radius: 8px; margin-bottom: 1rem; }
.sv-feld { margin-bottom: 0.6rem; display: flex; flex-direction: column; gap: 0.2rem; }
.sv-feld input, .sv-feld select { padding: 0.4rem; max-width: 30rem; }
.sv-form-aktionen { display: flex; gap: 0.5rem; margin-top: 0.5rem; }
.sv-tabelle { width: 100%; border-collapse: collapse; }
.sv-tabelle th, .sv-tabelle td { text-align: left; padding: 0.5rem; border-bottom: 1px solid #eee; }
.sv-klein { font-size: 0.85em; }
.sv-status { padding: 0.1rem 0.5rem; border-radius: 10px; font-size: 0.85em; background: #eee; }
.st-signiert, .st-archiviert { background: #d8f5dd; }
.st-abgelehnt, .st-verworfen, .st-fehlgeschlagen { background: #fde2e2; }
.sv-zeilen-aktionen { display: flex; gap: 0.3rem; flex-wrap: wrap; }
.btn-klein { padding: 0.25rem 0.5rem; font-size: 0.85em; }
.btn-gefahr { color: #a00; }
.sv-verify { background: #f7f8fa; padding: 1rem; border-radius: 8px; margin-top: 1rem; }
.sv-verify-ergebnis { margin-top: 0.6rem; }
.sv-verify-ergebnis .ok { color: #1a7f37; }
.sv-verify-ergebnis .nok { color: #a00; font-weight: 600; }
.sv-leer { color: #777; }
.sv-grund { width: 100%; padding: 0.5rem; box-sizing: border-box; font: inherit; }
.sv-hinweis { color: #555; font-size: 0.9em; margin: 0.3rem 0; }
.sv-warnung { background: #fff7e0; border: 1px solid #e8c76a; border-radius: 6px;
  padding: 0.4rem 0.6rem; font-size: 0.9em; }
.sv-zeile { display: flex; gap: 0.6rem; align-items: center; flex-wrap: wrap; }
.sv-dl { display: grid; grid-template-columns: max-content 1fr; gap: 0.25rem 1rem; margin: 0 0 0.8rem; }
.sv-dl dt { color: #555; }
.sv-dl dd { margin: 0; }
.sv-link-box { background: #eef6ff; border: 1px solid #9cc3ee; border-radius: 6px;
  padding: 0.6rem 0.8rem; margin: 0.6rem 0; }
.sv-link-box p { margin: 0 0 0.4rem; }
.sv-link-box a { text-decoration: none; display: inline-block; }
.sv-uz-form { display: flex; gap: 0.4rem; flex-wrap: wrap; margin: 0.6rem 0 1rem; }
.sv-uz-form input { padding: 0.35rem; font: inherit; }
.sv-schmal { width: 5rem; }
.sv-filter { background: #f7f8fa; border-radius: 8px; padding: 0.6rem 0.8rem; margin-bottom: 0.8rem;
  display: flex; flex-direction: column; gap: 0.5rem; }
.sv-filterzeile { display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap; }
.sv-filterzeile select, .sv-filterzeile input[type=date] { padding: 0.3rem; font: inherit; }
.sv-suche { flex: 1 1 16rem; padding: 0.4rem; font: inherit; min-width: 12rem; }
.sv-segment { display: inline-flex; border: 1px solid #c8d3e0; border-radius: 6px; overflow: hidden; }
.sv-segment button { background: #fff; border: none; padding: 0.35rem 0.7rem; cursor: pointer; font: inherit; }
.sv-segment button + button { border-left: 1px solid #c8d3e0; }
.sv-segment button.aktiv { background: var(--color-primary, #1f4e79); color: #fff; }
.sv-check, .sv-datum { display: inline-flex; gap: 0.3rem; align-items: center; font-size: 0.9em; }
.sv-chips { display: flex; gap: 0.35rem; flex-wrap: wrap; }
.sv-chip { border: 1px solid #ccc; border-radius: 14px; padding: 0.15rem 0.6rem; cursor: pointer;
  font: inherit; font-size: 0.85em; background: #fff; }
.sv-chip.aktiv { border-color: var(--color-primary, #1f4e79); box-shadow: inset 0 0 0 1px var(--color-primary, #1f4e79);
  font-weight: 600; }
.sv-chip-zahl { color: #666; margin-left: 0.2rem; }
.sv-sammel { display: flex; gap: 0.6rem; align-items: center; background: #eef6ff; border: 1px solid #9cc3ee;
  border-radius: 6px; padding: 0.4rem 0.6rem; margin-bottom: 0.5rem; }
.sv-sortknopf { background: none; border: none; padding: 0; font: inherit; font-weight: 600; cursor: pointer; }
.sv-pfeil { color: var(--color-primary, #1f4e79); }
.sv-schmal-col { width: 2rem; }
.sv-unterzeile { color: #777; font-size: 0.82em; }
.sv-datum-zelle { white-space: nowrap; }
.sv-archiviert td { color: #777; }
.sv-archiv-marke { margin-left: 0.4rem; font-size: 0.78em; background: #eee; border-radius: 8px;
  padding: 0 0.4rem; }
.sv-seiten { display: flex; gap: 0.6rem; align-items: center; justify-content: flex-end; margin-top: 0.6rem; }
.sv-treffer { color: #666; font-size: 0.88em; text-align: right; margin: 0.4rem 0 0; }
.sv-aktionen { align-items: center; flex-wrap: wrap; }
.sv-meine-bild { max-height: 34px; max-width: 160px; border: 1px dashed #ccc; background: #fff; }
</style>
