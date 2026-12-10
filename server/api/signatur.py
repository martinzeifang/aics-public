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
from pathlib import Path
from typing import Any

from flask import Blueprint, current_app, jsonify, request, send_file
from flask_jwt_extended import get_jwt_identity

from server.models.permission import Permission, require_permission
from shared.signatur import (archiv, db as sdb, engine, freigabe, konfig,
                             registry, verifikation, zertifikate)
from shared.signatur.modell import UebergangUnzulaessig
from shared.vier_augen import VierAugenVerletzt

signatur_bp = Blueprint("signatur", __name__)
DB = sdb.DB_PATH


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
    if isinstance(exc, (VierAugenVerletzt, UebergangUnzulaessig)):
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
            text = (f"Anbieter nicht erreichbar: {exc}" if netz
                    else f"Anbieter meldet einen Fehler: {exc}")
            return jsonify({"error": text, "code": "signatur-anbieter-fehler"}), 502
    raise exc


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
    stufe = str(body.get("stufe") or "SES").upper()
    firmen_id = body.get("firmen_id")
    anbieter = body.get("anbieter") or konfig.default_anbieter(
        stufe, firmen_id=firmen_id)
    try:
        dok_id = sdb.erstelle_dokument(
            DB, herkunft_modul=str(body.get("herkunft_modul") or "signatur"),
            original_sha256=archiv.sha256(dokument), stufe=stufe,
            projekt_name=str(body.get("projekt_name") or ""),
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
    kw: dict[str, Any] = {}
    if request.args.get("projekt"):
        kw["projekt_name"] = request.args["projekt"]
    if request.args.get("modul"):
        kw["herkunft_modul"] = request.args["modul"]
    return jsonify(sdb.liste_dokumente(DB, **kw))


@signatur_bp.route("/vorgaenge/<int:dok_id>", methods=["GET"])
@require_permission(Permission.SIGNATUR_READ)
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
def unterzeichner_signiert(dok_id: int, uz_id: int):
    try:
        return jsonify(engine.unterzeichner_signiert(DB, dok_id, uz_id, akteur=_uid()))
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc)


@signatur_bp.route("/vorgaenge/<int:dok_id>/unterzeichner/<int:uz_id>/ablehnen",
                   methods=["POST"])
@require_permission(Permission.SIGNATUR_SIGN)
def unterzeichner_ablehnen(dok_id: int, uz_id: int):
    grund = str((request.get_json(silent=True) or {}).get("grund") or "")
    try:
        return jsonify(engine.unterzeichner_lehnt_ab(DB, dok_id, uz_id,
                                                     akteur=_uid(), grund=grund))
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc)


@signatur_bp.route("/vorgaenge/<int:dok_id>/verwerfen", methods=["POST"])
@require_permission(Permission.SIGNATUR_MANAGE)
def vorgang_verwerfen(dok_id: int):
    grund = str((request.get_json(silent=True) or {}).get("grund") or "")
    try:
        return jsonify(sdb.setze_status(DB, dok_id, "verworfen", akteur=_uid(),
                                        grund=grund))
    except Exception as exc:  # noqa: BLE001
        return _fehler(exc)


@signatur_bp.route("/vorgaenge/<int:dok_id>/dokument", methods=["GET"])
@require_permission(Permission.SIGNATUR_READ)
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


# ── Zertifikate (S6) ─────────────────────────────────────────────────────────

@signatur_bp.route("/zertifikate", methods=["GET"])
@require_permission(Permission.SIGNATUR_MANAGE)
def zertifikate_liste():
    # ?alle=1 zeigt auch deaktivierte — die Verwaltung braucht sie zum Reaktivieren.
    alle = str(request.args.get("alle") or "").lower() in ("1", "true", "ja")
    return jsonify(zertifikate.liste(DB, mit_inaktiven=alle))


@signatur_bp.route("/zertifikate/<int:zid>/aktiv", methods=["PUT"])
@require_permission(Permission.SIGNATUR_MANAGE)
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
