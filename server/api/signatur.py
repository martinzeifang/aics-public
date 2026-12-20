"""REST-Schnittstelle der Dokumenten-Unterschrift (S5/S12/S13, #2192/#2199/#2200).

``/api/signatur`` — Vorgänge anlegen/führen, lokal oder extern signieren,
Status, Dokument holen, verifizieren; Anbieter-Katalog + Konfiguration; Webhooks.

Die Person stempelt der **Server** (``get_jwt_identity``, Muster #1793). Die
Egress-Bestätigung (S3) ist fail-closed: ein externer Versand ohne ``confirmed``
endet mit **428**. Der Webhook ist **ungeschützt erreichbar**, aber die Nutzlast
wird vom Adapter signaturgeprüft (fail-closed) — ein gefälschter Webhook ändert
nichts.
"""
from __future__ import annotations

import base64
import functools
from pathlib import Path
from typing import Any

from flask import Blueprint, current_app, jsonify, request, send_file
from flask_jwt_extended import get_jwt_identity

from server.models.permission import Permission, require_permission
from shared.signatur import (archiv, db as sdb, engine, freigabe, konfig,
                             registry, seiten, verifikation, zertifikate,
                             zugriff)
from shared.signatur.modell import UebergangUnzulaessig
from shared.vier_augen import VierAugenVerletzt

signatur_bp = Blueprint("signatur", __name__)
DB = sdb.DB_PATH


@signatur_bp.before_request
def _modul_abgeschaltet():
    """#2288: Abgeschaltet heißt abgeschaltet — nicht nur ausgeblendet.

    Die Knöpfe in CRA/AI Act/Berichts-Center sprechen diese Endpunkte an; ein
    Modul, das nur aus dem Menü verschwindet, legte über sie weiter Vorgänge an.
    """
    from shared.signatur import modul
    if request.method == "OPTIONS" or modul.aktiv():
        return None
    pfad = request.path.split("/api/signatur", 1)[-1] or "/"
    if not modul.gesperrt(pfad):
        return None
    return jsonify({"error": "Das Modul Unterschrift ist abgeschaltet "
                             "(Administration → Unterschrift).",
                    "code": "signatur-abgeschaltet"}), 403


@signatur_bp.route("/modul", methods=["GET"])
@require_permission(Permission.SIGNATUR_READ)
def modul_lesen():
    from shared.signatur import modul
    return jsonify({"aktiv": modul.aktiv()})


@signatur_bp.route("/modul", methods=["PUT"])
@require_permission(Permission.SIGNATUR_MANAGE)
def modul_schalten():
    """Ganzes Modul an/aus — installationsweit, also nur ohne Firmen-Whitelist."""
    from shared.audit import audit_event
    from shared.signatur import modul
    if zugriff.sicht_aus_request().firmen is not None:     # wie _global_verwalten (#2255)
        return jsonify({"error": ("Das Modul gilt für alle Mandanten; schalten dürfen es nur "
                                  "Konten ohne Firmenbeschränkung."),
                        "code": "signatur-einrichtung-global"}), 403
    body = request.get_json(silent=True) or {}
    if not isinstance(body.get("aktiv"), bool):
        return jsonify({"error": "Feld „aktiv“ (true/false) fehlt."}), 400
    geaendert = modul.setze(body["aktiv"])
    if geaendert:
        audit_event("signatur.modul." + ("aktiviert" if body["aktiv"] else "deaktiviert"),
                    module="signatur", outcome="success",
                    details={"user_id": get_jwt_identity()})
    return jsonify({"aktiv": modul.aktiv(), "geaendert": geaendert})


def _uid() -> str:
    return str(get_jwt_identity() or "")


def _b64(feld: str) -> bytes:
    roh = (request.get_json(silent=True) or {}).get(feld) or ""
    try:
        return base64.b64decode(roh)
    except Exception:  # noqa: BLE001
        return b""


def _fehler(exc: Exception, *, extern: bool = False):
    """Fachfehler → Antwort. ``extern=True`` nur für Routen, die mit einem TSP sprechen.

    Dort ist ein ``RuntimeError`` die Ansage des **Anbieters** (die Adapter werfen
    ihn bei 4xx/5xx, z. B. „DocuSign-Envelope ohne envelopeId: HTTP 401"), und ein
    Netzfehler heißt „Anbieter nicht erreichbar". Beides ist ein Fehler der
    Gegenstelle (502) mit Grund — vorher wurde es ein nackter 500
    „Interner Serverfehler", und ein Admin mit falschen Zugangsdaten las nie, was
    falsch war (#2220). In allen anderen Routen bleibt ein ``RuntimeError`` ein
    echter Defekt und kommt als 500 heraus.
    """
    if isinstance(exc, freigabe.EgressNichtBestaetigt):
        return jsonify({"error": str(exc), "code": exc.code,
                        "anbieter": exc.anbieter}), 428
    if isinstance(exc, (VierAugenVerletzt, UebergangUnzulaessig,
                        seiten.EntwurfNichtSignierbar)):
        return jsonify({"error": str(exc)}), 409
    if isinstance(exc, ValueError):
        return jsonify({"error": str(exc)}), 400
    if extern:
        from shared.signatur.http import ZielNichtErlaubt

        if isinstance(exc, ZielNichtErlaubt):
            # Konfigurationsfehler, keine Störung der Gegenstelle.
            return jsonify({"error": f"Anbieter-Adresse nicht erlaubt: {exc}",
                            "code": "signatur-ziel-nicht-erlaubt"}), 400
        try:
            import requests

            netz = isinstance(exc, requests.exceptions.RequestException)
        except Exception:  # noqa: BLE001 — requests fehlt nie im Image, aber sicher ist sicher
            netz = False
        if netz or isinstance(exc, RuntimeError):
            current_app.logger.warning("Signatur-Anbieter: %s: %s",
                                       type(exc).__name__, exc)
            # #2257: Netzwerkfehler nur als Klasse — der Rohtext nannte Host,
            # Port, Pfad samt Konto und TLS-Details und unterschied offene von
            # geschlossenen internen Diensten (Orakel, Pentest 8.9.0 F-04). Das
            # Detail steht im Server-Log (oben). Die Ansage des Anbieters selbst
            # (HTTP-Status, #2220) bleibt im Text.
            text = (f"Anbieter nicht erreichbar: {_netzfehler_klasse(exc)}" if netz
                    else f"Anbieter meldet einen Fehler: {exc}")
            return jsonify({"error": text, "code": "signatur-anbieter-fehler"}), 502
    raise exc



def _netzfehler_klasse(exc: Exception) -> str:
    """requests-Ausnahme → kurze Klasse ohne Host/Port/Pfad (#2257)."""
    import requests

    if isinstance(exc, requests.exceptions.SSLError):
        return "TLS-Zertifikat der Gegenstelle ungültig"
    if isinstance(exc, requests.exceptions.Timeout):
        return "Zeitüberschreitung"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "Verbindung fehlgeschlagen"
    return "Netzwerkfehler"


# ── Sichtbarkeit (V1, #2244) ────────────────────────────────────────────────

def _global_verwalten(fn):
    """Einrichtung gilt für ALLE Mandanten — nur Konten ohne Firmen-Whitelist (#2255).

    Anbieter, Zugangsdaten, Default-/Firmen-Zuordnung und Zertifikate sind
    installationsweit. Ein auf Firma A beschränktes Konto mit
    ``signatur:manage`` änderte sie bisher für alle und sah alle Zertifikate.
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if zugriff.sicht_aus_request().firmen is not None:
            return jsonify({
                "error": ("Die Einrichtung der Unterschriften gilt für alle Mandanten "
                          "und ist Konten ohne Firmenbeschränkung vorbehalten."),
                "code": "signatur-einrichtung-global"}), 403
        return fn(*args, **kwargs)
    return wrapper


def _sichtbar(fn):
    """Jede Route mit ``dok_id``: nur, wenn die Person den Vorgang sehen darf.

    Sonst **404**, nicht 403 — ein 403 bestätigte, dass es den Vorgang gibt.
    Bei ``uz_id`` muss der Unterzeichner zu **diesem** Vorgang gehören; vorher
    ließ sich über die eigene Vorgangs-ID ein fremder Unterzeichner als
    „signiert" markieren.
    """
    import functools

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        dok_id = kwargs.get("dok_id")
        v = sdb.lade_dokument(DB, int(dok_id)) if dok_id is not None else None
        if not v:
            return jsonify({"error": "nicht gefunden"}), 404
        uz = sdb.liste_unterzeichner(DB, int(dok_id))
        if not zugriff.darf_sehen(zugriff.sicht_aus_request(), v, uz):
            return jsonify({"error": "nicht gefunden"}), 404
        if "uz_id" in kwargs and not any(int(u["id"]) == int(kwargs["uz_id"]) for u in uz):
            return jsonify({"error": "Unterzeichner gehört nicht zu diesem Vorgang"}), 404
        return fn(*args, **kwargs)
    return wrapper

# ── Anbieter-Katalog & Konfiguration (S13) ──────────────────────────────────

@signatur_bp.route("/anbieter", methods=["GET"])
@require_permission(Permission.SIGNATUR_READ)
def anbieter_katalog():
    cfg = konfig.lade()
    return jsonify({
        "anbieter": registry.faehigkeiten_katalog(),
        "default_anbieter": cfg.get("default_anbieter", {}),
    })


@signatur_bp.route("/config", methods=["GET"])
@require_permission(Permission.SIGNATUR_MANAGE)
@_global_verwalten
def config_lesen():
    return jsonify(_config_antwort())


def _config_antwort() -> dict[str, Any]:
    """Maskierte Config **plus** Feld-Schema je externem Anbieter (#2217).

    Das Schema kommt aus den Adapterklassen; die Oberfläche baut ihre
    Eingabefelder daraus und hartkodiert keine Feldliste.
    """
    return {**konfig.maskiere(), "schema": registry.konfig_schema()}


@signatur_bp.route("/config", methods=["PUT"])
@require_permission(Permission.SIGNATUR_MANAGE)
@_global_verwalten
def config_schreiben():
    body = request.get_json(silent=True) or {}
    fehler = _pruefe_config(body)
    if fehler:
        return jsonify({"error": fehler}), 400
    cfg = konfig.lade()
    # Geheimnisfelder, die maskiert ("***") **oder leer** kommen, nicht
    # überschreiben: Die Oberfläche zeigt gespeicherte Geheimnisse nie an, ein
    # leeres Feld heißt dort „unverändert". Ohne den Leer-Fall löschte das
    # Speichern einer anderen Einstellung still die Zugangsdaten (#2217).
    #
    # Weil „leer" nicht löschen heißt, braucht Löschen einen **eigenen**,
    # ausdrücklichen Weg: ``zugangsdaten_loeschen: true`` entfernt alle
    # Geheimnisse dieses Anbieters. Ohne ihn ließe sich ein falsch eingetragener
    # oder nach Vertragsende überflüssiger Schlüssel nie mehr entfernen —
    # Deaktivieren lässt ihn verschlüsselt liegen.
    protokoll: dict[str, dict[str, Any]] = {}
    for name, acfg in (body.get("anbieter") or {}).items():
        if not isinstance(acfg, dict):
            continue
        ziel = cfg.setdefault("anbieter", {}).setdefault(name, {})
        eintrag: dict[str, Any] = {}
        # #2254: Die Zugangsdaten gehören zu der Adresse, für die sie eingetragen
        # wurden. Ändert sich die Adresse und kommen keine neuen mit, werden die
        # alten verworfen — sonst lenkte, wer die Adresse ändern darf, das
        # gespeicherte Token an ein Ziel seiner Wahl (Pentest 8.9.0, F-01).
        neu_geheim = any(k in konfig.SENSITIVE_FELDER and v not in ("", None, "***")
                         for k, v in acfg.items())
        adresse_neu = any(f in acfg and str(acfg.get(f) or "") != str(ziel.get(f) or "")
                          for f in _ADRESS_FELDER)
        if adresse_neu and not neu_geheim and not acfg.get("zugangsdaten_loeschen"):
            verworfen = sorted(f for f in list(ziel) if f in konfig.SENSITIVE_FELDER and ziel.get(f))
            for f in verworfen:
                ziel.pop(f, None)
            if verworfen:
                eintrag["zugangsdaten_verworfen"] = verworfen
        if acfg.get("zugangsdaten_loeschen"):
            geloescht = sorted(f for f in list(ziel) if f in konfig.SENSITIVE_FELDER)
            for f in geloescht:
                ziel.pop(f, None)
            eintrag["zugangsdaten_geloescht"] = geloescht
        for k, v in acfg.items():
            if k == "zugangsdaten_loeschen":
                continue  # eine Anweisung, keine Einstellung
            if k in konfig.SENSITIVE_FELDER and (v == "***" or v in ("", None)):
                continue
            if k in konfig.SENSITIVE_FELDER:
                eintrag.setdefault("zugangsdaten_gesetzt", []).append(k)
            ziel[k] = v
        if "aktiv" in acfg:
            eintrag["aktiv"] = bool(acfg.get("aktiv"))
        protokoll[name] = eintrag
    # AES-Zertifikat abwählen = Schlüssel entfernen (dann wieder nur SES, #2218).
    lokal = (cfg.get("anbieter") or {}).get("lokal")
    if isinstance(lokal, dict) and not lokal.get("zertifikat_id"):
        lokal.pop("zertifikat_id", None)
    if "default_anbieter" in body:
        cfg["default_anbieter"] = body["default_anbieter"]
    if "firma_override" in body:
        # Leere Zuordnungen nicht als Override stehen lassen.
        cfg["firma_override"] = {
            str(fid): {s: a for s, a in (z or {}).items() if a}
            for fid, z in (body["firma_override"] or {}).items()
            if any((z or {}).values())}
    konfig.speichere(cfg)
    # Revisionspfad: wer hat welchen Anbieter (de)aktiviert und Zugangsdaten
    # gesetzt oder gelöscht — Feldnamen, nie Werte (#1784, #2217).
    try:
        from shared.audit import audit_event

        audit_event("signatur.config.geaendert", module="signatur", details={
            "user_id": _uid(), "anbieter": protokoll,
            "default_anbieter": "default_anbieter" in body,
            "firma_override": "firma_override" in body})
    except Exception:  # noqa: BLE001 — Audit ist additiv, nie blockierend
        current_app.logger.warning("Audit signatur.config.geaendert fehlgeschlagen")
    return jsonify(_config_antwort())


_STUFEN: tuple[str, ...] = ("SES", "AES", "QES")
#: Felder, die ein Ziel ausgehender Aufrufe bezeichnen (#2254).
_ADRESS_FELDER: tuple[str, ...] = ("basis_url", "oauth_basis_url")


def _pruefe_config(body: dict[str, Any]) -> str:
    """Eingaben der Konfiguration prüfen — Fehlertext oder ``""``.

    Ein vertippter Anbieter fiele sonst erst beim Signieren auf („Unbekannter
    Anbieter"), Tage später und bei jemand anderem. Bekannt ist, was die Registry
    lädt (eine Quelle, keine zweite Liste).
    """
    bekannte = set(registry.STANDARD_LADER)

    def _zuordnung(z: Any, wo: str) -> str:
        if not isinstance(z, dict):
            return f"{wo} muss ein Objekt sein"
        for stufe, name in z.items():
            if stufe not in _STUFEN:
                return f"{wo}: unbekannte Stufe {stufe!r}"
            if name and name not in bekannte:
                return f"{wo}: unbekannter Anbieter {name!r}"
        return ""

    if "default_anbieter" in body:
        f = _zuordnung(body["default_anbieter"], "Default-Anbieter")
        if f:
            return f
    if "firma_override" in body:
        fo = body["firma_override"]
        if not isinstance(fo, dict):
            return "Per-Firma-Zuordnung muss ein Objekt sein"
        for fid, z in fo.items():
            f = _zuordnung(z or {}, f"Firma {fid}")
            if f:
                return f
    anb = body.get("anbieter") or {}
    if not isinstance(anb, dict):
        return "anbieter muss ein Objekt sein"
    for name in anb:
        if name not in bekannte:
            return f"Unbekannter Anbieter: {name!r}"
    # #2254: Anbieter-Adressen sind Ziele ausgehender Aufrufe mit Zugangsdaten —
    # geprüft wie jedes andere Egress-Ziel, beim Speichern UND vor jedem Aufruf.
    from shared.signatur import http as _http

    for name, acfg in anb.items():
        if not isinstance(acfg, dict):
            return f"anbieter.{name} muss ein Objekt sein"
        for feld in _ADRESS_FELDER:
            url = str(acfg.get(feld) or "").strip()
            if not url:
                continue
            try:
                _http.pruefe_ziel(url, bekannte_hosts=registry.bekannte_hosts(name))
            except _http.ZielNichtErlaubt as exc:
                return f"{name}.{feld}: {exc}"
    lok = anb.get("lokal") if isinstance(anb.get("lokal"), dict) else {}
    zid = lok.get("zertifikat_id")
    if zid not in (None, "", 0):
        try:
            zid_i = int(zid)
        except (TypeError, ValueError):
            return "Das AES-Zertifikat muss über seine Nummer gewählt werden"
        z = zertifikate.hole(DB, zid_i)
        if not z:
            return f"Zertifikat {zid_i} existiert nicht"
        if not z.get("aktiv", 1):
            return f"Zertifikat {zid_i} ist deaktiviert"
    return ""


# ── Vorgänge (S5) ────────────────────────────────────────────────────────────

@signatur_bp.route("/vorgaenge", methods=["POST"])
@require_permission(Permission.SIGNATUR_PREPARE)
def vorgang_anlegen():
    body = request.get_json(silent=True) or {}
    dokument = _b64("dokument_b64")
    if not dokument:
        return jsonify({"error": "dokument_b64 (PDF) ist Pflicht"}), 400
    # #2227: Vorher wurde jede Datei angenommen und „versiegelt".
    # #2235: Ein Entwurf wird gar nicht erst zum Vorgang — die Meldung kommt
    # beim Klick, nicht erst nach dem Platzieren.
    try:
        seiten.pruefe_pdf(dokument)
        seiten.pruefe_kein_entwurf(dokument)
    except ValueError as exc:
        return _fehler(exc)
    stufe = str(body.get("stufe") or "SES").upper()
    herkunft = zugriff.kanonisch(str(body.get("herkunft_modul") or "signatur"))
    projekt = str(body.get("projekt_name") or "")
    # #2244: Die Firma eines Fachmodul-Vorgangs löst der SERVER aus Modul +
    # Projekt auf (vorher legte die EU-KE Vorgänge ohne firmen_id an — sie
    # waren für Nutzer mit Firmen-Whitelist unsichtbar bzw. ungeschützt).
    firmen_id = zugriff.firma_fuer(herkunft, projekt)
    if firmen_id is None and body.get("firmen_id") not in (None, ""):
        try:
            firmen_id = int(body["firmen_id"])
        except (TypeError, ValueError):
            return jsonify({"error": "firmen_id ist keine Zahl"}), 400
    try:
        zugriff.pruefe_anlage(zugriff.sicht_aus_request(), herkunft, firmen_id)
    except zugriff.KeinZugriff as exc:
        return jsonify({"error": str(exc)}), 403
    anbieter = body.get("anbieter") or konfig.default_anbieter(
        stufe, firmen_id=firmen_id)
    try:
        dok_id = sdb.erstelle_dokument(
            DB, herkunft_modul=herkunft,
            original_sha256=archiv.sha256(dokument), stufe=stufe,
            projekt_name=projekt,
            firmen_id=firmen_id, titel=str(body.get("titel") or ""),
            herkunft_id=str(body.get("herkunft_id") or ""), anbieter=anbieter,
            erstellt_von=_uid())
    except ValueError as exc:
        return _fehler(exc)
    # Original ablegen, damit das Signieren es findet (storage_pfad).
    pfad, _ = archiv.speichere(str(body.get("projekt_name") or ""), dok_id,
                               dokument, suffix="orig.pdf")
    sdb.aktualisiere_dokument(DB, dok_id, {"storage_pfad": pfad})
    return jsonify(sdb.lade_dokument(DB, dok_id)), 201


@signatur_bp.route("/vorgaenge", methods=["GET"])
@require_permission(Permission.SIGNATUR_READ)
def vorgaenge_liste():
    """Vorgänge, die die Person sehen darf (#2244) — gefiltert, sortiert (#2245).

    Ohne ``limit`` bleibt die Antwort eine **Liste** (bestehende Aufrufer,
    Muster #1703/S6); mit ``limit`` kommt ``{items, total, zaehler, optionen,
    archiv_anzahl, firmen_namen}``. Das Archiv ist ohne ``archiv=archiv|alle``
    ausgeblendet (#2246).
    """
    a = request.args
    sicht = zugriff.sicht_aus_request()
    limit = None
    if a.get("limit"):
        try:
            limit = int(a["limit"])
        except ValueError:
            return jsonify({"error": "limit ist keine Zahl"}), 400
    herkunft = a.getlist("herkunft") or a.get("modul") or None
    if isinstance(herkunft, str):
        herkunft = [zugriff.kanonisch(h) for h in herkunft.split(",") if h.strip()]
    elif herkunft:
        herkunft = [zugriff.kanonisch(h) for h in herkunft]
    erg = sdb.suche_dokumente(
        DB, zugriff=zugriff.sql_bedingung(sicht), suche=a.get("suche", ""),
        projekt=a.get("projekt", ""),
        status=a.getlist("status") or a.get("status"),
        stufe=a.getlist("stufe") or a.get("stufe"),
        anbieter=a.getlist("anbieter") or a.get("anbieter"),
        herkunft=herkunft, firmen=a.getlist("firma") or a.get("firma"),
        von=a.get("von", ""), bis=a.get("bis", ""),
        meine_uid=sicht.uid if a.get("meine") in ("1", "true") else "",
        meine_email=sicht.email if a.get("meine") in ("1", "true") else "",
        archiv=a.get("archiv", "aktiv"), sortierung=a.get("sort", "erstellt_am"),
        richtung=a.get("richtung", "desc"), limit=limit,
        offset=int(a.get("offset") or 0) if str(a.get("offset") or "0").isdigit() else 0)
    if limit is None:
        return jsonify(erg["items"])
    erg["firmen_namen"] = _firmen_namen(erg["optionen"].get("firmen") or [])
    # Eine Quelle für die Oberfläche (keine Spiegel-Liste im Frontend, #1731):
    from shared.signatur import modell

    erg["archivierbar"] = sorted(sdb.ARCHIVIERBAR)
    erg["status_reihe"] = list(modell.ALLE_STATUS)
    return jsonify(erg)


def _firmen_namen(ids: list[Any]) -> dict[str, str]:
    """Namen der Firmen, die in den sichtbaren Vorgängen vorkommen — nur diese."""
    if not ids:
        return {}
    try:
        from firmen.db import DEFAULT_DB_PATH, load_firma_by_id

        out = {}
        for fid in ids:
            f = load_firma_by_id(DEFAULT_DB_PATH, int(fid)) or {}
            out[str(fid)] = str(f.get("name") or f"#{fid}")
        return out
    except Exception:  # noqa: BLE001
        return {str(i): f"#{i}" for i in ids}


# ── Archiv (V3, #2246) ───────────────────────────────────────────────────────

@signatur_bp.route("/vorgaenge/archiv", methods=["POST"])
@require_permission(Permission.SIGNATUR_PREPARE)
def vorgaenge_archiv_auswahl():
    """Mehrere Vorgänge ablegen bzw. zurückholen. Jeder einzeln geprüft.

    Was die Person nicht sehen darf, wird behandelt wie „nicht gefunden“ —
    die Antwort nennt je ID das Ergebnis, ohne Fremdes zu bestätigen.
    """
    body = request.get_json(silent=True) or {}
    archivieren = body.get("archivieren", True) is not False
    ids = body.get("ids") or []
    if not isinstance(ids, list) or not ids or len(ids) > 200:
        return jsonify({"error": "ids: Liste mit 1–200 Vorgängen"}), 400
    sicht = zugriff.sicht_aus_request()
    ergebnisse = []
    for roh in ids:
        try:
            dok_id = int(roh)
        except (TypeError, ValueError):
            ergebnisse.append({"id": roh, "ok": False, "fehler": "ungültige ID"})
            continue
        v = sdb.lade_dokument(DB, dok_id)
        if not v or not zugriff.darf_sehen(sicht, v, sdb.liste_unterzeichner(DB, dok_id)):
            ergebnisse.append({"id": dok_id, "ok": False, "fehler": "nicht gefunden"})
            continue
        try:
            sdb.setze_archiv(DB, dok_id, archivieren, akteur=_uid())
            ergebnisse.append({"id": dok_id, "ok": True})
        except ValueError as exc:
            ergebnisse.append({"id": dok_id, "ok": False, "fehler": str(exc)})
    return jsonify({"ergebnisse": ergebnisse,
                    "ok": sum(1 for e in ergebnisse if e["ok"])})


@signatur_bp.route("/vorgaenge/<int:dok_id>", methods=["GET"])
@require_permission(Permission.SIGNATUR_READ)
@_sichtbar
def vorgang_detail(dok_id: int):
    v = sdb.lade_dokument(DB, dok_id)
    if not v:
        return jsonify({"error": "nicht gefunden"}), 404
    return jsonify({
        "vorgang": v,
        "unterzeichner": sdb.liste_unterzeichner(DB, dok_id),
        "ereignisse": sdb.liste_ereignisse(DB, dok_id),
        "frist": engine.frist_status(DB, dok_id),
    })


@signatur_bp.route("/vorgaenge/<int:dok_id>/unterzeichner", methods=["POST"])
@require_permission(Permission.SIGNATUR_PREPARE)
@_sichtbar
def unterzeichner_hinzu(dok_id: int):
    body = request.get_json(silent=True) or {}
    if not body.get("name"):
        return jsonify({"error": "name ist Pflicht"}), 400
    uz = sdb.fuege_unterzeichner_hinzu(
        DB, dok_id, name=str(body["name"]), kennung=str(body.get("kennung") or ""),
        rolle=str(body.get("rolle") or ""), reihenfolge=int(body.get("reihenfolge") or 0),
        akteur=_uid())
    return jsonify({"created": True, "unterzeichner_id": uz,
                    "unterzeichner": sdb.liste_unterzeichner(DB, dok_id)}), 201


@signatur_bp.route("/vorgaenge/<int:dok_id>/signieren", methods=["POST"])
@require_permission(Permission.SIGNATUR_SIGN)
@_sichtbar
def lokal_signieren(dok_id: int):
    """Lokal versiegeln (SES/AES) — kein Datenausgang."""
    v = sdb.lade_dokument(DB, dok_id)
    if not v:
        return jsonify({"error": "nicht gefunden"}), 404
    if not v.get("storage_pfad") or not archiv.vorhanden(v["storage_pfad"]):
        return jsonify({"error": "Originaldokument nicht vorhanden"}), 400
    dokument = archiv.lies(v["storage_pfad"])
    try:
        erg = engine.versiegele_lokal(DB, dok_id, dokument, akteur=_uid())
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc)
    return jsonify(erg)


@signatur_bp.route("/vorgaenge/<int:dok_id>/extern-starten", methods=["POST"])
@require_permission(Permission.SIGNATUR_SIGN)
@_sichtbar
def extern_starten(dok_id: int):
    """Externen Signaturauftrag beim TSP anlegen — Egress-gated (428 ohne confirmed)."""
    body = request.get_json(silent=True) or {}
    v = sdb.lade_dokument(DB, dok_id)
    if not v or not v.get("storage_pfad") or not archiv.vorhanden(v["storage_pfad"]):
        return jsonify({"error": "Originaldokument nicht vorhanden"}), 400
    dokument = archiv.lies(v["storage_pfad"])
    try:
        erg = engine.externe_signatur_starten(
            DB, dok_id, dokument, akteur=_uid(),
            confirmed=bool(body.get("confirmed")),
            anbieter_name=body.get("anbieter"))
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc, extern=True)
    return jsonify(erg)


@signatur_bp.route("/vorgaenge/<int:dok_id>/status-abrufen", methods=["POST"])
@require_permission(Permission.SIGNATUR_PREPARE)
@_sichtbar
def status_abrufen(dok_id: int):
    """Status **dieses** externen Vorgangs beim Anbieter abfragen (#2220).

    Für Installationen ohne öffentliche URL kommt kein Webhook an; ohne diesen
    Weg bliebe ein externer Vorgang dort dauerhaft „ausstehend". Es geht nur die
    Referenz hinaus, kein Dokument — deshalb keine Egress-Bestätigung.
    """
    try:
        erg = engine.status_abrufen(DB, dok_id, akteur=_uid())
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc, extern=True)
    return jsonify(erg)


@signatur_bp.route("/vorgaenge/<int:dok_id>/unterzeichner/<int:uz_id>/signiert",
                   methods=["POST"])
@require_permission(Permission.SIGNATUR_SIGN)
@_sichtbar
def unterzeichner_signiert(dok_id: int, uz_id: int):
    try:
        return jsonify(engine.unterzeichner_signiert(DB, dok_id, uz_id, akteur=_uid()))
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc)


@signatur_bp.route("/vorgaenge/<int:dok_id>/unterzeichner/<int:uz_id>/ablehnen",
                   methods=["POST"])
@require_permission(Permission.SIGNATUR_SIGN)
@_sichtbar
def unterzeichner_ablehnen(dok_id: int, uz_id: int):
    grund = str((request.get_json(silent=True) or {}).get("grund") or "")
    try:
        return jsonify(engine.unterzeichner_lehnt_ab(DB, dok_id, uz_id,
                                                     akteur=_uid(), grund=grund))
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc)


@signatur_bp.route("/vorgaenge/<int:dok_id>/verwerfen", methods=["POST"])
@require_permission(Permission.SIGNATUR_MANAGE)
@_sichtbar
def vorgang_verwerfen(dok_id: int):
    grund = str((request.get_json(silent=True) or {}).get("grund") or "")
    try:
        return jsonify(sdb.setze_status(DB, dok_id, "verworfen", akteur=_uid(),
                                        grund=grund))
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc)


@signatur_bp.route("/vorgaenge/<int:dok_id>/archiv", methods=["POST"])
@require_permission(Permission.SIGNATUR_PREPARE)
@_sichtbar
def vorgang_archiv(dok_id: int):
    """Einen Vorgang ablegen (``archivieren: true``) oder zurückholen (#2246)."""
    body = request.get_json(silent=True) or {}
    try:
        return jsonify(sdb.setze_archiv(DB, dok_id, body.get("archivieren", True) is not False,
                                        akteur=_uid()))
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc)


@signatur_bp.route("/vorgaenge/<int:dok_id>/dokument", methods=["GET"])
@require_permission(Permission.SIGNATUR_READ)
@_sichtbar
def vorgang_dokument(dok_id: int):
    v = sdb.lade_dokument(DB, dok_id)
    if not v:
        return jsonify({"error": "nicht gefunden"}), 404
    pfad = v.get("signiert_pfad") or v.get("storage_pfad")
    if not pfad or not archiv.vorhanden(pfad):
        return jsonify({"error": "Dokument nicht vorhanden"}), 404
    # Absolut auflösen: send_file löst relative Pfade gegen app.root_path auf,
    # das Archiv liegt aber unter CWD (data/signatur/...).
    return send_file(Path(pfad).resolve(), mimetype="application/pdf",
                     as_attachment=True, download_name=f"signatur_{dok_id}.pdf")


# ── Verifikation (S7) ────────────────────────────────────────────────────────

@signatur_bp.route("/verifizieren", methods=["POST"])
@require_permission(Permission.SIGNATUR_VERIFY)
def verifizieren():
    pdf = _b64("dokument_b64")
    if not pdf:
        return jsonify({"error": "dokument_b64 (PDF) ist Pflicht"}), 400
    sha = (request.get_json(silent=True) or {}).get("erwarteter_sha256")
    return jsonify(verifikation.pruefe(pdf, erwarteter_sha256=sha,
                                       vertraue_signer_cert=True))


# ── Sichtbar unterschreiben wie DocuSign (Sprint #52, #2226) ────────────────

def _vorgang_pdf(dok_id: int, *, fassung: str = "") -> tuple[dict[str, Any], bytes]:
    """Vorgang + PDF. ``fassung='signiert'`` nimmt das Ergebnis, sonst das Original.

    Wirft ``LookupError`` (→ 404) statt eine leere Seite zu zeigen.
    """
    v = sdb.lade_dokument(DB, dok_id)
    if not v:
        raise LookupError("nicht gefunden")
    pfad = (v.get("signiert_pfad") if fassung == "signiert" else "") or v.get("storage_pfad")
    if not pfad or not archiv.vorhanden(pfad):
        raise LookupError("Dokument nicht vorhanden")
    return v, archiv.lies(pfad)


def _person() -> tuple[str, str]:
    """Name und E-Mail der angemeldeten Person — vom Server, nicht vom Browser.

    Eine Unterschrift, deren Namen der Browser mitschickt, wäre keine (#1793).
    """
    uid = _uid()
    try:
        from server.auth.users_db import get_user_by_id

        u = get_user_by_id(uid) or {}
        return (str(u.get("name") or u.get("email") or uid).strip(),
                str(u.get("email") or "").strip())
    except Exception:  # noqa: BLE001
        return uid, ""


def _sprache_fuer(v: dict[str, Any]) -> str:
    """Inhaltssprache: die des Mandanten, sonst die Anzeigesprache (#1954)."""
    from shared import sprache as _sp

    try:
        from firmen.db import DEFAULT_DB_PATH as _FIRMEN_DB

        s = _sp.firma_sprache(_FIRMEN_DB, v.get("firmen_id"))
    except Exception:  # noqa: BLE001
        s = ""
    return s or _sp.anzeige_sprache() or "de"


@signatur_bp.route("/vorgaenge/<int:dok_id>/seiten", methods=["GET"])
@require_permission(Permission.SIGNATUR_READ)
@_sichtbar
def vorgang_seiten(dok_id: int):
    """Seiten des Dokuments (Anzahl + Maße) für die Vorschau (#2227)."""
    try:
        v, pdf = _vorgang_pdf(dok_id, fassung=request.args.get("fassung", ""))
        info = seiten.info(pdf)
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc if isinstance(exc, ValueError) else ValueError(
            f"Das PDF ist nicht lesbar: {exc}"))
    return jsonify({"anzahl": seiten.seitenzahl(pdf), "seiten": info,
                    "max_seiten": seiten.MAX_SEITEN, "status": v.get("status")})


@signatur_bp.route("/vorgaenge/<int:dok_id>/seiten/<int:nr>", methods=["GET"])
@require_permission(Permission.SIGNATUR_READ)
@_sichtbar
def vorgang_seite_bild(dok_id: int, nr: int):
    """Eine Seite als PNG (Base64 in JSON — die CSP erlaubt ``data:``, nicht ``blob:``)."""
    try:
        _, pdf = _vorgang_pdf(dok_id, fassung=request.args.get("fassung", ""))
        breite = int(request.args.get("breite") or seiten.STANDARD_BREITE)
        png = seiten.rendere(pdf, nr, breite=breite)
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return _fehler(exc)
    from shared.signatur import bild as _bild

    return jsonify({"nr": nr, "png_b64": _bild.b64(png)})


@signatur_bp.route("/vorgaenge/<int:dok_id>/felder", methods=["GET"])
@require_permission(Permission.SIGNATUR_READ)
@_sichtbar
def felder_lesen(dok_id: int):
    if not sdb.lade_dokument(DB, dok_id):
        return jsonify({"error": "nicht gefunden"}), 404
    return jsonify({"felder": sdb.liste_felder(DB, dok_id)})


@signatur_bp.route("/vorgaenge/<int:dok_id>/felder", methods=["PUT"])
@require_permission(Permission.SIGNATUR_PREPARE)
@_sichtbar
def felder_schreiben(dok_id: int):
    """Alle Felder ersetzen (#2229) — geprüft gegen die echte Seitenzahl."""
    body = request.get_json(silent=True) or {}
    try:
        _, pdf = _vorgang_pdf(dok_id)
        felder = sdb.ersetze_felder(DB, dok_id, body.get("felder") or [],
                                    akteur=_uid(), seitenzahl=seiten.seitenzahl(pdf))
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc)
    return jsonify({"felder": felder})


@signatur_bp.route("/vorgaenge/<int:dok_id>/felder/vorschlag", methods=["GET"])
@require_permission(Permission.SIGNATUR_READ)
@_sichtbar
def felder_vorschlag(dok_id: int):
    """Unterschriftslinie/„Unterschrift" im PDF finden (#2229) — nur Vorschlag."""
    from shared.signatur import vorschlag

    try:
        _, pdf = _vorgang_pdf(dok_id)
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    return jsonify({"vorschlaege": vorschlag.vorschlaege(pdf)})


@signatur_bp.route("/unterschrift/stile", methods=["GET"])
@require_permission(Permission.SIGNATUR_SIGN)
def unterschrift_stile():
    from shared.signatur import bild as _bild

    name, _ = _person()
    return jsonify({"stile": _bild.stile(), "standard": _bild.STANDARD_STIL,
                    "name": name})


@signatur_bp.route("/unterschrift/generieren", methods=["POST"])
@require_permission(Permission.SIGNATUR_SIGN)
def unterschrift_generieren():
    """Den Namen als Handschrift rendern (#2228) — Vorschau und Stempel aus derselben Funktion."""
    from shared.signatur import bild as _bild

    body = request.get_json(silent=True) or {}
    try:
        png = _bild.generiere(str(body.get("name") or ""),
                              str(body.get("stil") or _bild.STANDARD_STIL))
    except ValueError as exc:
        return _fehler(exc)
    return jsonify({"png_b64": _bild.b64(png)})


@signatur_bp.route("/unterschrift/normalisieren", methods=["POST"])
@require_permission(Permission.SIGNATUR_SIGN)
def unterschrift_normalisieren():
    """Gezeichnetes/hochgeladenes Bild prüfen + freistellen (#2228)."""
    from shared.signatur import bild as _bild

    try:
        png = _bild.normalisiere(_bild.aus_b64(
            (request.get_json(silent=True) or {}).get("png_b64") or ""))
    except ValueError as exc:
        return _fehler(exc)
    return jsonify({"png_b64": _bild.b64(png)})


def _bild_aus_auftrag(auftrag: dict[str, Any]) -> tuple[bytes, str, str, str]:
    """Das Unterschriftsbild aus einer Anfrage → (png, art, name, stil).

    ``art='meine'`` nimmt die gespeicherte Unterschrift **dieser** Person; ein
    fremdes Bild ist über diese API nicht adressierbar.
    """
    from shared.signatur import bild as _bild

    art = str(auftrag.get("art") or "")
    if art == "meine":
        e = sdb.lade_bild(DB, _uid())
        if not e:
            raise ValueError("Es ist keine eigene Unterschrift gespeichert")
        return (_bild.aus_b64(e["png_b64"]), e.get("art") or "generiert",
                e.get("name") or "", e.get("stil") or "")
    if art == "generiert":
        name = str(auftrag.get("name") or "")
        stil = str(auftrag.get("stil") or _bild.STANDARD_STIL)
        return _bild.generiere(name, stil), art, name, stil
    if art in ("gezeichnet", "hochgeladen"):
        return (_bild.normalisiere(_bild.aus_b64(auftrag.get("png_b64") or "")),
                art, "", "")
    raise ValueError("Unterschrift fehlt: art = meine | generiert | gezeichnet | hochgeladen")


@signatur_bp.route("/unterschrift/meine", methods=["GET"])
@require_permission(Permission.SIGNATUR_SIGN)
def meine_unterschrift_lesen():
    from shared.signatur import bild as _bild

    return jsonify(_bild.vorschau_dict(sdb.lade_bild(DB, _uid())))


@signatur_bp.route("/unterschrift/meine", methods=["PUT"])
@require_permission(Permission.SIGNATUR_SIGN)
def meine_unterschrift_schreiben():
    from shared.signatur import bild as _bild

    body = request.get_json(silent=True) or {}
    try:
        if body.get("art") == "meine":
            raise ValueError("art muss generiert, gezeichnet oder hochgeladen sein")
        png, art, name, stil = _bild_aus_auftrag(body)
        e = sdb.speichere_bild(DB, _uid(), art=art, png_b64=_bild.b64(png),
                               name=name, stil=stil)
    except ValueError as exc:
        return _fehler(exc)
    return jsonify(_bild.vorschau_dict(e))


@signatur_bp.route("/unterschrift/meine", methods=["DELETE"])
@require_permission(Permission.SIGNATUR_SIGN)
def meine_unterschrift_loeschen():
    return jsonify({"geloescht": sdb.loesche_bild(DB, _uid())})


@signatur_bp.route("/vorgaenge/<int:dok_id>/unterschreiben", methods=["POST"])
@require_permission(Permission.SIGNATUR_SIGN)
@_sichtbar
def vorgang_unterschreiben(dok_id: int):
    """Sichtbar unterschreiben (#2230): Felder stempeln, dann lokal versiegeln.

    Verlangt ``zustimmung: true`` — die ausdrückliche Erklärung, elektronisch
    zu unterschreiben (wie DocuSigns Zustimmung vor dem Unterschreiben). Ohne
    sie **428**, und es geschieht nichts.
    """
    from shared.signatur import bild as _bild

    body = request.get_json(silent=True) or {}
    if body.get("zustimmung") is not True:
        return jsonify({"error": "Bitte bestätigen, dass elektronisch unterschrieben "
                                 "werden soll", "code": "zustimmung-fehlt"}), 428
    try:
        v, pdf = _vorgang_pdf(dok_id)
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    person, email = _person()
    try:
        png, art, name, stil = _bild_aus_auftrag(body.get("bild") or {})
        erg = engine.unterschreiben(
            DB, dok_id, pdf, signatur_png=png, person=person, kennung=email,
            akteur=_uid(), sprache=_sprache_fuer(v),
            felder=body.get("felder") if isinstance(body.get("felder"), list) else None)
        if body.get("speichern") and art != "meine":
            sdb.speichere_bild(DB, _uid(), art=art, png_b64=_bild.b64(png),
                               name=name, stil=stil)
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc)
    return jsonify(erg)


# ── Zertifikate (S6) ─────────────────────────────────────────────────────────

@signatur_bp.route("/zertifikate", methods=["GET"])
@require_permission(Permission.SIGNATUR_MANAGE)
@_global_verwalten
def zertifikate_liste():
    # ?alle=1 zeigt auch deaktivierte — die Verwaltung braucht sie zum Reaktivieren.
    alle = str(request.args.get("alle") or "").lower() in ("1", "true", "ja")
    return jsonify(zertifikate.liste(DB, mit_inaktiven=alle))


@signatur_bp.route("/zertifikate/<int:zid>/aktiv", methods=["PUT"])
@require_permission(Permission.SIGNATUR_MANAGE)
@_global_verwalten
def zertifikat_aktiv(zid: int):
    """Zertifikat (de)aktivieren — reversibel, nie gelöscht (#2217)."""
    body = request.get_json(silent=True) or {}
    if "aktiv" not in body:
        return jsonify({"error": "aktiv ist Pflicht"}), 400
    try:
        z = zertifikate.setze_aktiv(DB, zid, bool(body["aktiv"]), akteur=_uid())
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc)
    return jsonify(z)


@signatur_bp.route("/zertifikate/haus-ca", methods=["POST"])
@require_permission(Permission.SIGNATUR_MANAGE)
@_global_verwalten
def zertifikat_haus_ca():
    body = request.get_json(silent=True) or {}
    if not body.get("name"):
        return jsonify({"error": "name ist Pflicht"}), 400
    zid = zertifikate.erzeuge_haus_ca(
        DB, name=str(body["name"]), organisation=str(body.get("organisation") or ""),
        firmen_id=body.get("firmen_id"), erstellt_von=_uid())
    return jsonify({"created": True, "zertifikat_id": zid}), 201


@signatur_bp.route("/zertifikate/import", methods=["POST"])
@require_permission(Permission.SIGNATUR_MANAGE)
@_global_verwalten
def zertifikat_import():
    body = request.get_json(silent=True) or {}
    p12 = _b64("p12_b64")
    if not p12 or not body.get("name"):
        return jsonify({"error": "name und p12_b64 sind Pflicht"}), 400
    passwort = str(body.get("passwort") or "").encode("utf-8")
    try:
        zid = zertifikate.importiere_p12(DB, name=str(body["name"]), p12=p12,
                                         passwort=passwort, firmen_id=body.get("firmen_id"),
                                         erstellt_von=_uid())
    except ValueError as exc:
        return _fehler(exc)
    return jsonify({"created": True, "zertifikat_id": zid}), 201


# ── Webhook (S12) — ohne JWT, Nutzlast signaturgeprüft ──────────────────────

@signatur_bp.route("/webhook/<anbieter>", methods=["POST"])
def webhook(anbieter: str):
    payload = request.get_data() or b""
    headers = {k: v for k, v in request.headers.items()}
    erg = engine.webhook_verarbeiten(DB, anbieter, payload, headers)
    # Nie Details preisgeben: 204, egal ob angenommen oder (fail-closed) verworfen.
    return ("", 204) if erg is None else (jsonify({"ok": True}), 200)
