"""Die Signatur-Engine — ein Weg für jeden Vorgang (S4+, #2191).

Bindet Vorgang (S1) + Anbieter (S2) + Egress/Vier-Augen (S3) + Archiv (S4)
zusammen. Dieser Modulteil trägt den **synchronen, lokalen** Weg (Stufe 1/2); der
asynchrone Fern-Weg (Webhooks/Polling) kommt in S12 darüber, nutzt aber dieselbe
Zustandsmaschine und dasselbe Archiv — keine zweite Wahrheit.

„Signiert" heißt an **einer** Stelle dasselbe: ``signiert_sha256`` gesetzt, Datei
im Archiv, Status ``signiert``, Ereignis im Revisionspfad. :func:`versiegele_lokal`
setzt alle vier gemeinsam.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from shared.signatur import archiv, db as sdb, freigabe, registry
from shared.signatur.anbieter.basis import Unterzeichner
from shared.signatur.modell import Stufe


def _unterzeichner(db_path: Path, dokument_id: int) -> list[Unterzeichner]:
    return [
        Unterzeichner(name=u.get("name", ""), kennung=u.get("kennung", ""),
                      rolle=u.get("rolle", ""),
                      reihenfolge=int(u.get("reihenfolge") or 0))
        for u in sdb.liste_unterzeichner(db_path, dokument_id)
    ]


def versiegele_lokal(db_path: Path, dokument_id: int, dokument: bytes, *,
                     akteur: str = "", confirmed: bool = False,
                     anbieter_name: Optional[str] = None) -> dict[str, Any]:
    """Einen lokalen Signaturvorgang ausführen (synchron). Gibt das Ergebnis.

    Treibt die Zustandsmaschine ``entwurf → vorbereitet → ausstehend → signiert``
    und schreibt je Schritt ein Ereignis. Egress wird geprüft (lokal → wirkungslos;
    ein externer Anbieter ohne ``confirmed`` wirft hier, bevor etwas geschieht).
    """
    vorgang = sdb.lade_dokument(db_path, dokument_id)
    if not vorgang:
        raise ValueError(f"Signaturvorgang {dokument_id} nicht gefunden")

    stufe = Stufe(vorgang["stufe"])
    name = anbieter_name or vorgang.get("anbieter") or "lokal"
    anbieter = registry.anbieter_fuer(name)

    # Egress zuerst — nichts geschieht, bevor die Zustimmung (falls nötig) vorliegt.
    freigabe.pruefe_egress(anbieter, confirmed=confirmed, user_id=akteur,
                           dokument_id=dokument_id)
    # #2235: Ein Entwurf wird nicht versiegelt — auf keinem Weg.
    from shared.signatur import seiten as _seiten

    _seiten.pruefe_kein_entwurf(dokument)

    # Zustandsmaschine bis 'ausstehend' (nur, soweit noch nicht dort).
    status = vorgang["status"]
    if status == "entwurf":
        sdb.setze_status(db_path, dokument_id, "vorbereitet", akteur=akteur)
        status = "vorbereitet"
    if status == "vorbereitet":
        sdb.setze_status(db_path, dokument_id, "ausstehend", akteur=akteur)
        status = "ausstehend"
    if status != "ausstehend":
        raise ValueError(
            f"Vorgang {dokument_id} ist im Zustand {status!r} nicht signierbar")

    auftrag = anbieter.auftrag_anlegen(
        dokument, _unterzeichner(db_path, dokument_id), stufe=stufe,
        titel=vorgang.get("titel", ""))
    signiert = anbieter.signiertes_dokument(auftrag)

    pfad, pruef = archiv.speichere(vorgang.get("projekt_name") or "",
                                   dokument_id, signiert)
    sdb.aktualisiere_dokument(db_path, dokument_id,
                              {"signiert_sha256": pruef, "signiert_pfad": pfad,
                               "anbieter": name})
    sdb.setze_status(db_path, dokument_id, "signiert", akteur=akteur,
                     anbieter_referenz=auftrag.referenz,
                     detail=f"{anbieter.name}/{stufe.value}")
    return {
        "dokument_id": dokument_id,
        "stufe": stufe.value,
        "anbieter": anbieter.name,
        "signiert_sha256": pruef,
        "signiert_pfad": pfad,
        "status": "signiert",
    }


#: Zustände, in denen ein Vorgang noch (sichtbar) unterschrieben werden kann.
UNTERSCHREIBBAR: tuple[str, ...] = ("entwurf", "vorbereitet", "ausstehend")


def unterschreiben(db_path: Path, dokument_id: int, dokument: bytes, *,
                   signatur_png: bytes, person: str, akteur: str = "",
                   kennung: str = "", sprache: str = "de",
                   felder: Optional[list[dict[str, Any]]] = None,
                   ) -> dict[str, Any]:
    """Sichtbar unterschreiben (U4, #2230): stempeln, dann lokal versiegeln.

    Ein Weg mit :func:`versiegele_lokal` — das gestempelte PDF wird dort
    versiegelt (SES-Prüfsumme bzw. AES-PAdES), also bedeutet „signiert" auch
    hier dasselbe: Hash gesetzt, Datei im Archiv, Status, Ereignis.

    Nur der **lokale** Anbieter: Bei DocuSign/Adobe/D-Trust platziert und
    unterschreibt die Person in deren Oberfläche; ein Bild aus der Suite dort
    hineinzustempeln wäre eine zweite Unterschrift neben der echten.
    """
    from shared.signatur import bild as _bild, seiten, stempel

    vorgang = sdb.lade_dokument(db_path, dokument_id)
    if not vorgang:
        raise ValueError(f"Signaturvorgang {dokument_id} nicht gefunden")
    if (vorgang.get("anbieter") or "lokal") != "lokal":
        raise ValueError(
            "Sichtbar unterschreiben geht nur beim lokalen Anbieter — bei "
            "externen Anbietern wird in deren Oberfläche unterschrieben")
    if vorgang.get("status") not in UNTERSCHREIBBAR:
        raise ValueError(
            f"Vorgang {dokument_id} ist im Zustand {vorgang.get('status')!r} "
            "nicht mehr unterschreibbar")
    seiten.pruefe_kein_entwurf(dokument)   # #2235 — vor jeder Nebenwirkung
    if felder is not None:
        sdb.ersetze_felder(db_path, dokument_id, felder, akteur=akteur,
                           seitenzahl=_seitenzahl(dokument))
    gesetzt = sdb.liste_felder(db_path, dokument_id)
    if not any(f["typ"] == "unterschrift" for f in gesetzt):
        raise ValueError("Es ist kein Unterschriftsfeld platziert")
    person = " ".join(str(person or "").split()) or akteur or "?"

    zeitpunkt = _bild.jetzt()
    zeile = _bild.beschriftung(name=person, zeitpunkt=zeitpunkt,
                               stufe=str(vorgang.get("stufe") or ""),
                               vorgang_id=int(dokument_id), sprache=sprache)

    def bild_fuer(feld: dict[str, Any], b: float, h: float) -> bytes:
        if feld["typ"] == "unterschrift":
            return _bild.unterschrift_bild(signatur_png, b, h, zeile)
        if feld["typ"] == "name":
            return _bild.text_bild(person, b, h)
        return _bild.text_bild(_bild.datum_text(zeitpunkt, sprache), b, h)

    gestempelt = stempel.stemple(dokument, gesetzt, bild_fuer)

    # Wer unterschreibt, steht als Unterzeichner im Vorgang — ohne Eintrag
    # bliebe die Liste leer, obwohl eine Person sichtbar unterschrieben hat.
    uz = sdb.liste_unterzeichner(db_path, dokument_id)
    eigener = next((u for u in uz if u.get("status") == "offen" and (
        (kennung and u.get("kennung") == kennung) or u.get("name") == person)), None)
    if eigener is None:
        uz_id = sdb.fuege_unterzeichner_hinzu(db_path, dokument_id, name=person,
                                              kennung=kennung, akteur=akteur)
    else:
        uz_id = int(eigener["id"])

    sdb.protokolliere(
        db_path, dokument_id, "unterschrift.gestempelt", akteur=akteur,
        detail=f"{person}: {len(gesetzt)} Feld(er) auf Seite(n) "
               + ", ".join(sorted({str(f['seite']) for f in gesetzt})))
    erg = versiegele_lokal(db_path, dokument_id, gestempelt, akteur=akteur)
    sdb.setze_unterzeichner_status(db_path, uz_id, "signiert")
    erg["felder"] = len(gesetzt)
    erg["unterzeichner"] = person
    return erg


def _seitenzahl(dokument: bytes) -> int:
    from shared.signatur import seiten

    return seiten.seitenzahl(dokument)


def archiviere(db_path: Path, dokument_id: int, *, akteur: str = "") -> dict[str, Any]:
    """Einen signierten Vorgang in den Endzustand ``archiviert`` überführen."""
    return sdb.setze_status(db_path, dokument_id, "archiviert", akteur=akteur)


# ── Workflow: mehrere Unterzeichner (S5, #2192) ─────────────────────────────

def starte(db_path: Path, dokument_id: int, *, akteur: str = "") -> dict[str, Any]:
    """Vorgang in den Zustand ``ausstehend`` bringen (bereit für Unterzeichner)."""
    vorgang = sdb.lade_dokument(db_path, dokument_id)
    if not vorgang:
        raise ValueError(f"Signaturvorgang {dokument_id} nicht gefunden")
    status = vorgang["status"]
    if status == "entwurf":
        sdb.setze_status(db_path, dokument_id, "vorbereitet", akteur=akteur)
        status = "vorbereitet"
    if status == "vorbereitet":
        sdb.setze_status(db_path, dokument_id, "ausstehend", akteur=akteur)
    return sdb.lade_dokument(db_path, dokument_id) or {}


def _fortschritt(db_path: Path, dokument_id: int, *, akteur: str) -> str:
    """Status aus dem Stand der Unterzeichner ableiten — eine Stelle.

    Alle ``signiert`` → ``signiert``; einige ``signiert`` → ``teil_signiert``.
    Keine stille Auto-Fortschaltung über den Schlusszustand hinaus: Der Übergang
    ist ein Revisionseintrag, keine Nebenwirkung.
    """
    uz = sdb.liste_unterzeichner(db_path, dokument_id)
    stati = [u.get("status") for u in uz]
    aktuell = (sdb.lade_dokument(db_path, dokument_id) or {}).get("status")
    if uz and all(s == "signiert" for s in stati):
        if aktuell in ("ausstehend", "teil_signiert"):
            sdb.setze_status(db_path, dokument_id, "signiert", akteur=akteur)
        return "signiert"
    if any(s == "signiert" for s in stati):
        if aktuell == "ausstehend":
            sdb.setze_status(db_path, dokument_id, "teil_signiert", akteur=akteur)
        return "teil_signiert"
    return aktuell or "ausstehend"


def unterzeichner_signiert(db_path: Path, dokument_id: int, unterzeichner_id: int,
                           *, akteur: str = "",
                           anbieter_referenz: str = "") -> dict[str, Any]:
    """Ein Unterzeichner hat signiert — Stand fortschreiben (teil_signiert/signiert).

    Die Person/den Zeitpunkt stempelt der Server (#1793). Wird parallel oder
    sequenziell gearbeitet, entscheidet allein, ob **alle** signiert haben.
    """
    sdb.setze_unterzeichner_status(db_path, unterzeichner_id, "signiert",
                                   anbieter_referenz=anbieter_referenz)
    neuer = _fortschritt(db_path, dokument_id, akteur=akteur)
    return {"dokument_id": dokument_id, "status": neuer}


def unterzeichner_lehnt_ab(db_path: Path, dokument_id: int, unterzeichner_id: int,
                           *, akteur: str = "", grund: str) -> dict[str, Any]:
    """Ein Unterzeichner lehnt ab — der Vorgang stoppt (``abgelehnt``), mit Grund."""
    sdb.setze_unterzeichner_status(db_path, unterzeichner_id, "abgelehnt",
                                   ablehnungsgrund=grund)
    sdb.setze_status(db_path, dokument_id, "abgelehnt", akteur=akteur, grund=grund)
    return {"dokument_id": dokument_id, "status": "abgelehnt"}


def frist_status(db_path: Path, dokument_id: int, *, frist_tage: int = 14,
                 ) -> dict[str, Any]:
    """Wiedervorlage über ``shared/deadlines`` — keine eigene Fristenuhr (#1193).

    Ampel aus dem Ausstellungsdatum des Vorgangs + Frist; ohne Anker
    ``unbestimmt`` statt rot (dieselbe Zurückhaltung wie #1760).
    """
    from shared import deadlines

    vorgang = sdb.lade_dokument(db_path, dokument_id)
    if not vorgang:
        raise ValueError(f"Signaturvorgang {dokument_id} nicht gefunden")
    start = vorgang.get("erstellt_am") or ""
    anker = deadlines.parse_dt(start)
    if not anker:
        return {"ampel": "unbestimmt", "faellig_am": "", "ueberfaellig": False}
    from datetime import timedelta

    faellig_dt = anker + timedelta(days=int(frist_tage))
    jetzt = deadlines.now_utc()
    offen = vorgang.get("status") in ("ausstehend", "teil_signiert")
    ueberfaellig = offen and jetzt > faellig_dt
    tage_rest = (faellig_dt - jetzt).days
    ampel = ("unbestimmt" if not offen else
             "rot" if ueberfaellig else
             "gelb" if tage_rest <= 3 else "gruen")
    return {"ampel": ampel, "faellig_am": faellig_dt.isoformat(timespec="seconds"),
            "ueberfaellig": ueberfaellig, "tage_rest": tage_rest,
            "wiedervorlage": ueberfaellig}


# ── Externer (asynchroner) Weg über einen TSP (S8–S12) ──────────────────────

def externe_signatur_starten(db_path: Path, dokument_id: int, dokument: bytes, *,
                             akteur: str = "", confirmed: bool = False,
                             anbieter_name: Optional[str] = None) -> dict[str, Any]:
    """Einen externen Signaturauftrag beim TSP anlegen (Egress-gated, S3).

    Ohne ``confirmed`` wirft :class:`freigabe.EgressNichtBestaetigt` — **bevor**
    etwas gesendet wird. Danach ist der Vorgang ``ausstehend`` und wird per
    Webhook (S12) oder Polling fortgeschrieben.
    """
    vorgang = sdb.lade_dokument(db_path, dokument_id)
    if not vorgang:
        raise ValueError(f"Signaturvorgang {dokument_id} nicht gefunden")
    stufe = Stufe(vorgang["stufe"])
    name = anbieter_name or vorgang.get("anbieter") or "lokal"
    anbieter = registry.anbieter_fuer(name)
    freigabe.pruefe_egress(anbieter, confirmed=confirmed, user_id=akteur,
                           dokument_id=dokument_id)
    from shared.signatur import seiten as _seiten

    _seiten.pruefe_kein_entwurf(dokument)   # #2235 — auch nicht beim TSP
    starte(db_path, dokument_id, akteur=akteur)
    auftrag = anbieter.auftrag_anlegen(
        dokument, _unterzeichner(db_path, dokument_id), stufe=stufe,
        titel=vorgang.get("titel", ""))
    sdb.aktualisiere_dokument(db_path, dokument_id,
                              {"anbieter": name,
                               "anbieter_referenz": auftrag.referenz})
    if auftrag.status == "signiert":
        _hole_und_archiviere(db_path, dokument_id, anbieter, auftrag, akteur=akteur)
    return {"dokument_id": dokument_id, "anbieter": name,
            "referenz": auftrag.referenz, "signier_url": auftrag.signier_url,
            "status": (sdb.lade_dokument(db_path, dokument_id) or {}).get("status")}


def _hole_und_archiviere(db_path: Path, dokument_id: int, anbieter: Any,
                         auftrag: Any, *, akteur: str = "") -> None:
    signiert = anbieter.signiertes_dokument(auftrag)
    vorgang = sdb.lade_dokument(db_path, dokument_id) or {}
    pfad, pruef = archiv.speichere(vorgang.get("projekt_name") or "",
                                   dokument_id, signiert)
    sdb.aktualisiere_dokument(db_path, dokument_id,
                              {"signiert_sha256": pruef, "signiert_pfad": pfad})
    if vorgang.get("status") in ("ausstehend", "teil_signiert"):
        sdb.setze_status(db_path, dokument_id, "signiert", akteur=akteur or "tsp",
                         anbieter_referenz=auftrag.referenz)


def webhook_verarbeiten(db_path: Path, anbieter_name: str, payload: bytes,
                        headers: dict[str, str]) -> Optional[dict[str, Any]]:
    """Einen eingehenden Webhook verarbeiten. ``None`` = abgewiesen (fail-closed).

    Die **Signaturprüfung** macht der Adapter (``webhook_pruefen``); ein
    ungeprüfter/gefälschter Webhook ändert nichts (#2199). Der Status kommt aus
    **einem** Weg — Webhook ODER Poll; der Poll ist nur Rückfall.
    """
    try:
        anbieter = registry.anbieter_fuer(anbieter_name)
    except ValueError:
        return None
    ereignis = anbieter.webhook_pruefen(payload, headers)
    if ereignis is None:
        return None
    vorgang = sdb.finde_nach_referenz(db_path, anbieter_name, ereignis.referenz)
    if not vorgang:
        return None
    return _ereignis_anwenden(db_path, vorgang, anbieter, ereignis.referenz,
                              ereignis.status, akteur="webhook")


def _ereignis_anwenden(db_path: Path, vorgang: dict[str, Any], anbieter: Any,
                       referenz: str, neuer_status: Optional[str], *,
                       akteur: str) -> dict[str, Any]:
    from shared.signatur.anbieter.basis import AnbieterAuftrag

    dok_id = int(vorgang["id"])
    aktuell = vorgang.get("status")
    if not neuer_status or neuer_status == aktuell:
        return {"dokument_id": dok_id, "status": aktuell, "geaendert": False}
    if neuer_status == "signiert":
        _hole_und_archiviere(
            db_path, dok_id, anbieter,
            AnbieterAuftrag(anbieter=anbieter.name, referenz=referenz),
            akteur=akteur)
    else:
        from shared.signatur import modell

        if modell.darf_uebergang(aktuell, neuer_status):
            grund = ("Vom Anbieter gemeldet" if neuer_status
                     in modell.BEGRUENDUNG_PFLICHT else "")
            sdb.setze_status(db_path, dok_id, neuer_status, akteur=akteur,
                             grund=grund or "Anbieter-Ereignis")
    return {"dokument_id": dok_id,
            "status": (sdb.lade_dokument(db_path, dok_id) or {}).get("status"),
            "geaendert": True}


#: Zustände, in denen ein externer Vorgang beim Anbieter noch etwas bewegen kann.
OFFENE_ZUSTAENDE: tuple[str, ...] = ("ausstehend", "teil_signiert")


def _poll_einen(db_path: Path, v: dict[str, Any], *, akteur: str) -> dict[str, Any]:
    """**Einen** offenen externen Vorgang beim Anbieter abfragen.

    Die eine Implementierung für den Zeitplan (:func:`poll_offene`) und den Knopf
    „Status abrufen" (:func:`status_abrufen`, #2220) — zwei Fassungen wären zwei
    Wahrheiten darüber, wann ein Vorgang als signiert gilt (#1726/#1727).
    Wirft bei Anbieter-/Netzfehlern; der Aufrufer entscheidet, ob das einen Lauf
    abbricht.
    """
    from shared.signatur.anbieter.basis import AnbieterAuftrag

    name = v.get("anbieter") or ""
    anbieter = registry.anbieter_fuer(name)
    referenz = v.get("anbieter_referenz", "") or ""
    st = anbieter.status(AnbieterAuftrag(anbieter=name, referenz=referenz))
    return _ereignis_anwenden(db_path, v, anbieter, referenz, st.status,
                              akteur=akteur)


def poll_offene(db_path: Path, *, anbieter_name: Optional[str] = None) -> list[dict[str, Any]]:
    """Polling-Fallback (S12): offene externe Vorgänge aktiv nachfragen.

    Für den In-App-Scheduler (opt-in). Nur dort gebraucht, wo ein Webhook
    ausbleibt; der Status kommt weiter aus einem Weg je Zeitpunkt.
    """
    ergebnisse: list[dict[str, Any]] = []
    for v in sdb.liste_dokumente(db_path):
        if v.get("status") not in OFFENE_ZUSTAENDE:
            continue
        name = v.get("anbieter") or ""
        if name == "lokal" or (anbieter_name and name != anbieter_name):
            continue
        try:
            ergebnisse.append(_poll_einen(db_path, v, akteur="poll"))
        except Exception:  # noqa: BLE001 — ein TSP-Ausfall darf den Lauf nicht abbrechen
            continue
    return ergebnisse


def status_abrufen(db_path: Path, dokument_id: int, *, akteur: str = "") -> dict[str, Any]:
    """Den Status **dieses** Vorgangs beim Anbieter abfragen (Knopf, #2220).

    Der Weg für Installationen, die keinen Webhook empfangen können (keine
    öffentliche URL) — ohne ihn bliebe ein externer Vorgang dort dauerhaft
    „ausstehend". Anders als der Zeitplan **wirft** diese Funktion bei einem
    Anbieterfehler: Wer auf den Knopf drückt, soll den Grund lesen.
    """
    v = sdb.lade_dokument(db_path, dokument_id)
    if not v:
        raise ValueError(f"Signaturvorgang {dokument_id} nicht gefunden")
    if (v.get("anbieter") or "lokal") == "lokal":
        raise ValueError("Ein lokaler Vorgang hat keinen Anbieter-Status")
    if v.get("status") not in OFFENE_ZUSTAENDE:
        return {"dokument_id": dokument_id, "status": v.get("status"),
                "geaendert": False}
    if not v.get("anbieter_referenz"):
        raise ValueError("Der Vorgang wurde beim Anbieter noch nicht gestartet")
    # „poll:<wer>": Den Übergang macht der Anbieter, ausgelöst hat ihn eine
    # Person — der Revisionspfad soll beides lesen lassen, ohne zu behaupten,
    # die Person habe signiert.
    return _poll_einen(db_path, v, akteur=f"poll:{akteur}" if akteur else "poll")
