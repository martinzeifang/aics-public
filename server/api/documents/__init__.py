"""S4 (#1153) — Generisches Dokumenten-REST-Blueprint (Factory, 5× registriert).

Ein Blueprint, modul-parametrisiert. Mount je Modul unter ``/api/<urlmod>-dokumente``
(Area-Prefix-Muster wie dsgvo-tom/dsgvo-kontrollen). Explizite Permissions + Audit.
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from flask import Blueprint, current_app, jsonify, request, send_file
from flask_jwt_extended import jwt_required, get_jwt_identity

from server.models.permission import Permission, require_permission

from shared.documents import db as ddb
from shared.documents import catalog as dcat
from shared.documents import vorlage as dvorlage
from shared.reports.vorlagen import VorlageFehlt
from shared.net_validation import validate_outbound_url, SSRFError
from shared.templates.pdf_converter import PDFConversionError
from shared import meldungen as _md


def _validate_external_url(url: str | None) -> str | None:
    """SSRF-sichere Validierung (#1233). Leere URL → None; ungültig → ValueError."""
    if url is None:
        return None
    url = str(url).strip()
    if not url:
        return None
    return validate_outbound_url(url)  # nur http/https, keine internen Adressen


def _audit(modul: str, action: str, **details):
    try:
        from shared.audit import audit_event
        details.setdefault("actor", str(get_jwt_identity() or ""))
        audit_event(f"{modul}.dokument.{action}", module=modul, details=details)
    except Exception:  # noqa: BLE001
        pass


def _resolve_firmen_id(db_path: Path, modul: str, projekt: str):
    try:
        from shared import db as _sdb
        from shared.firmen_link import MODULE_PROJECT_TABLES
        entry = MODULE_PROJECT_TABLES.get(f"{modul}.sqlite")
        if not entry:
            return None
        table = entry[0]
        con = _sdb.connect(str(db_path))
        try:
            cols = [r[0] for r in con.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema=current_schema() AND table_name=?", (table,))]
            if "firmen_id" not in cols:
                return None
            row = con.execute(f"SELECT firmen_id FROM {table} WHERE name=?", (projekt,)).fetchone()
            return row[0] if row else None
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        return None


def make_documents_blueprint(modul: str, url_prefix: str, db_path: Path,
                             *, perm_read: Permission, perm_write: Permission,
                             perm_export: Permission) -> Blueprint:
    bp = Blueprint(f"{modul}_documents", __name__)

    def _spr() -> str:
        """Die **Anzeigesprache** des Bedieners (#2089).

        Nicht die Inhaltssprache des Mandanten: Der Rechts-Kanon erscheint hier
        im Register und in der Checkliste, also in der Oberfläche, die der
        Bearbeiter liest. Die beiden Kanäle dürfen auseinanderlaufen — ein
        deutscher Bearbeiter arbeitet für einen englischen Mandanten (#1954).
        Das **gedruckte** Dokument folgt dagegen dem Mandanten; das entscheidet
        ``shared/documents/export``.
        """
        try:
            from shared.sprache import anzeige_sprache
            return anzeige_sprache()
        except Exception:
            return ""

    def _log_500(e: Exception):
        current_app.logger.exception("%s %s — %s: %s", request.method, request.path,
                                     type(e).__name__, e)
        return jsonify({"error": "Interner Serverfehler"}), 500

    def _serialize(doc: dict) -> dict:
        spec = dcat.get_doc_spec(modul, doc.get("doc_type", ""), _spr()) or {}
        return {**doc, "rechtsgrundlage": spec.get("rechtsgrundlage", ""),
                "katalog_titel": spec.get("titel", "")}

    # ── Liste ──────────────────────────────────────────────────────────────
    @bp.get("/<projekt>")
    @jwt_required()
    @require_permission(perm_read)
    def list_docs(projekt):
        try:
            # #2087/2: Ohne Volltext. Der Editor holt das Dokument einzeln
            # (``GET /<projekt>/<id>``), die Liste zeigt Titel, Status und
            # Stand — sie hat den Inhalt noch nie angezeigt, nur übertragen.
            docs = ddb.list_documents(db_path, modul, projekt, mit_inhalt=False)
            return jsonify([_serialize(d) for d in docs])
        except Exception as e:
            return _log_500(e)

    # ── Katalog (Soll-Ist) ─────────────────────────────────────────────────
    @bp.get("/<projekt>/catalog")
    @jwt_required()
    @require_permission(perm_read)
    def catalog(projekt):
        try:
            # #2087/2: Der Katalog braucht aus den Zeilen nur ``doc_type``,
            # ``status``, ``id``, ``doc_mode`` und ``external_url`` — nicht den
            # Volltext. Bei sechs Dokumenten à 100–300 kB waren das 0,6–1,8 MB,
            # und diese Route läuft beim **Öffnen** von CRA, NIS2, AI Act und
            # DSGVO (``useModuleDashboard``).
            docs = ddb.list_documents(db_path, modul, projekt, mit_inhalt=False)
            # #2304: Die Kachel zeigt die **geltende** Fassung — die jüngste
            # Freigabe (``markiere_massgeblich``), sonst den jüngsten Entwurf.
            # Vorher gewann irgendeine Freigabe, und neben ihr standen ältere
            # Freigaben derselben Art, die jeder Bericht mitdruckte.
            by_type: dict[str, dict] = {}
            for d in docs:
                cur = by_type.get(d["doc_type"])
                if d.get("massgeblich") or (cur is None and not d.get("abgeloest")):
                    by_type[d["doc_type"]] = d
            abgeloest: dict[str, int] = {}
            for d in docs:
                if d.get("abgeloest"):
                    abgeloest[d["doc_type"]] = abgeloest.get(d["doc_type"], 0) + 1
            out = []
            for spec in dcat.get_catalog(modul, _spr()):
                if spec.get("bericht_typ"):
                    # Aus der Akte erzeugt: keine Register-Fassung, die eine
                    # zweite Wahrheit neben dem Berichts-Center wäre.
                    out.append({**spec, "vorhanden": True, "status": "akte",
                                "doc_id": None, "doc_mode": "inapp",
                                "external_url": None,
                                "abgeloest": abgeloest.get(spec["doc_type"], 0)})
                    continue
                ex = by_type.get(spec["doc_type"])
                out.append({**spec,
                            "abgeloest": abgeloest.get(spec["doc_type"], 0),
                            "vorhanden": bool(ex),
                            "status": ex["status"] if ex else "fehlt",
                            "doc_id": ex["id"] if ex else None,
                            # #1233: Web-Verknüpfung im Register-Badge anzeigen
                            "doc_mode": ex["doc_mode"] if ex else "inapp",
                            "external_url": ex.get("external_url") if ex else None})
            return jsonify({"katalog": out,
                            "weitere": [_serialize(d) for d in docs
                                        if not dcat.kennt_doc_type(
                                            modul, d.get("doc_type", ""))]})
        except Exception as e:
            return _log_500(e)

    # ── Anlegen ────────────────────────────────────────────────────────────
    @bp.post("/<projekt>")
    @jwt_required()
    @require_permission(perm_write)
    def create_doc(projekt):
        body = request.get_json(silent=True) or {}
        try:
            doc_type = body.get("doc_type", "")
            # #2089: Der Vorgabetitel wird **gespeichert** — er folgt dem
            # Mandanten, nicht dem Bediener. Sonst trüge das Dokument eines
            # englischen Mandanten dauerhaft einen deutschen Titel, weil
            # zufällig ein deutscher Bearbeiter es angelegt hat.
            spec_m = ""
            try:
                from shared.sprache import inhalt_fuer_projekt
                spec_m = inhalt_fuer_projekt(modul, projekt) or ""
            except Exception:  # noqa: BLE001
                spec_m = ""
            spec = dcat.get_doc_spec(modul, doc_type, spec_m)
            if spec and spec.get("bericht_typ"):
                # #2304: Aus der Akte erzeugt — eine Register-Fassung wäre die
                # zweite Wahrheit über dasselbe Rechtsdokument.
                return jsonify({
                    "error": ("Dieses Dokument wird aus der Akte erzeugt "
                              "(Berichts-Center) und kann im Register nicht "
                              "angelegt werden."),
                    "code": "dokument_aus_akte",
                    "bericht_typ": spec["bericht_typ"]}), 409
            titel = body.get("titel") or (spec["titel"] if spec else "Neues Dokument")
            doc_mode = body.get("doc_mode", "inapp")
            try:
                ext_url = _validate_external_url(body.get("external_url")) \
                    if doc_mode == "extern" else None
            except (SSRFError, ValueError) as e:
                return jsonify({"error": f"Ungültige Web-URL: {e}"}), 400
            did = ddb.create_document(
                db_path, modul, projekt=projekt, doc_type=doc_type, titel=titel,
                content_html=body.get("content_html", ""),
                source=body.get("source", "manuell"),
                assistant_key=body.get("assistant_key"),
                firmen_id=_resolve_firmen_id(db_path, modul, projekt),
                meta=body.get("meta") or {}, created_by=str(get_jwt_identity() or ""),
                doc_mode=doc_mode, external_url=ext_url,
                external_label=body.get("external_label"))
            _audit(modul, "created", projekt=projekt, doc_id=did, doc_type=doc_type,
                   doc_mode=doc_mode)
            return jsonify({"ok": True, "id": did}), 201
        except Exception as e:
            return _log_500(e)

    # ── Einzeln lesen/ändern/löschen ───────────────────────────────────────
    @bp.get("/<projekt>/<int:doc_id>")
    @jwt_required()
    @require_permission(perm_read)
    def get_doc(projekt, doc_id):
        d = ddb.get_document(db_path, modul, doc_id)
        if not d or d.get("projekt") != projekt:
            return jsonify({"error": _md.nicht_gefunden('dokument')}), 404
        return jsonify(_serialize(d))

    @bp.put("/<projekt>/<int:doc_id>")
    @jwt_required()
    @require_permission(perm_write)
    def update_doc(projekt, doc_id):
        d = ddb.get_document(db_path, modul, doc_id)
        if not d or d.get("projekt") != projekt:
            return jsonify({"error": _md.nicht_gefunden('dokument')}), 404
        if d.get("status") == "freigegeben" and not request.args.get("force"):
            # Freigegebenes Dokument: Bearbeitung erzeugt neue Version (erlaubt),
            # aber Status muss vorher zurückgesetzt werden — hier nur Warnung.
            pass
        body = request.get_json(silent=True) or {}
        # #1233: Ziel-Modus bestimmen (Body > Bestand) für die URL-Validierung.
        target_mode = body.get("doc_mode", d.get("doc_mode", "inapp"))
        try:
            ext_url_arg = body.get("external_url", None)
            if ext_url_arg is not None and target_mode == "extern":
                ext_url_arg = _validate_external_url(ext_url_arg)
        except (SSRFError, ValueError) as e:
            return jsonify({"error": f"Ungültige Web-URL: {e}"}), 400
        try:
            res = ddb.update_document(db_path, modul, doc_id,
                                      titel=body.get("titel"),
                                      content_html=body.get("content_html"),
                                      meta=body.get("meta"),
                                      doc_mode=body.get("doc_mode"),
                                      external_url=ext_url_arg,
                                      external_label=body.get("external_label"),
                                      updated_by=str(get_jwt_identity() or ""))
            _audit(modul, "updated", projekt=projekt, doc_id=doc_id,
                   doc_mode=res.get("doc_mode") if res else None)
            return jsonify({"ok": True, "dokument": _serialize(res)})
        except Exception as e:
            return _log_500(e)

    @bp.delete("/<projekt>/<int:doc_id>")
    @jwt_required()
    @require_permission(perm_write)
    def delete_doc(projekt, doc_id):
        ok = ddb.soft_delete_document(db_path, modul, doc_id, deleted_by=str(get_jwt_identity() or ""))
        if not ok:
            return jsonify({"error": _md.nicht_gefunden('dokument')}), 404
        _audit(modul, "deleted", projekt=projekt, doc_id=doc_id)
        return jsonify({"ok": True})

    @bp.post("/<projekt>/<int:doc_id>/status")
    @jwt_required()
    @require_permission(perm_write)
    def status_doc(projekt, doc_id):
        body = request.get_json(silent=True) or {}
        status = body.get("status", "")
        try:
            res = ddb.set_status(db_path, modul, doc_id, status,
                                 updated_by=str(get_jwt_identity() or ""))
            if not res:
                return jsonify({"error": _md.nicht_gefunden('dokument')}), 404
            _audit(modul, "status_changed", projekt=projekt, doc_id=doc_id, status=status)
            return jsonify({"ok": True, "dokument": _serialize(res)})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        except Exception as e:
            return _log_500(e)

    # ── Manueller Erreichbarkeits-Check (extern, #1233) ────────────────────
    @bp.post("/<projekt>/<int:doc_id>/check-link")
    @jwt_required()
    @require_permission(perm_write)
    def check_link(projekt, doc_id):
        d = ddb.get_document(db_path, modul, doc_id)
        if not d or d.get("projekt") != projekt:
            return jsonify({"error": _md.nicht_gefunden('dokument')}), 404
        url = (d.get("external_url") or "").strip()
        if d.get("doc_mode") != "extern" or not url:
            return jsonify({"error": _md.m('dokumentHatKeineExterneURL')}), 400
        reachable = False
        try:
            from shared.net_validation import safe_get
            # Manuell ausgelöst (kein Auto-Polling) — SSRF-sicher inkl. Redirects.
            resp = safe_get(url, timeout=8)
            reachable = resp.status_code < 400
            resp.close()
        except SSRFError as e:
            return jsonify({"error": f"Ungültige Web-URL: {e}"}), 400
        except Exception as e:  # noqa: BLE001 — Netzfehler = nicht erreichbar
            current_app.logger.info("Link-Check fehlgeschlagen (%s): %s", url, e)
            reachable = False
        res = ddb.record_reachability(db_path, modul, doc_id, reachable=reachable,
                                      updated_by=str(get_jwt_identity() or ""))
        _audit(modul, "link_checked", projekt=projekt, doc_id=doc_id, reachable=reachable)
        return jsonify({"ok": True, "reachable": reachable, "dokument": _serialize(res)})

    # ── Konformitäts-Checkliste (#1234) ────────────────────────────────────
    @bp.get("/<projekt>/<int:doc_id>/checklist")
    @jwt_required()
    @require_permission(perm_read)
    def get_checklist(projekt, doc_id):
        d = ddb.get_document(db_path, modul, doc_id)
        if not d or d.get("projekt") != projekt:
            return jsonify({"error": _md.nicht_gefunden('dokument')}), 404
        try:
            soll = dcat.get_checklist(modul, d.get("doc_type", ""), _spr())
            ist = ddb.get_checklist_status(db_path, modul, doc_id)
            items = []
            erfuellt_pflicht = pflicht_total = 0
            for it in soll:
                st = ist.get(it["id"], {})
                done = bool(st.get("erfuellt"))
                items.append({**it, "erfuellt": done,
                              "kommentar": st.get("kommentar", "")})
                if it.get("pflicht", True):
                    pflicht_total += 1
                    if done:
                        erfuellt_pflicht += 1
            erfuellt_total = sum(1 for i in items if i["erfuellt"])
            return jsonify({
                "doc_type": d.get("doc_type", ""),
                "items": items,
                # #1236: Querverweis-Bausteine (vorhandene Modul-Daten als Bestandteil).
                "bausteine": dcat.get_bausteine(modul, d.get("doc_type", "")),
                "fortschritt": {
                    "erfuellt": erfuellt_total, "gesamt": len(items),
                    "pflicht_erfuellt": erfuellt_pflicht, "pflicht_gesamt": pflicht_total,
                }})
        except Exception as e:
            return _log_500(e)

    @bp.put("/<projekt>/<int:doc_id>/checklist")
    @jwt_required()
    @require_permission(perm_write)
    def put_checklist(projekt, doc_id):
        d = ddb.get_document(db_path, modul, doc_id)
        if not d or d.get("projekt") != projekt:
            return jsonify({"error": _md.nicht_gefunden('dokument')}), 404
        body = request.get_json(silent=True) or {}
        items = body.get("items")
        if not isinstance(items, dict):
            return jsonify({"error": _md.m('itemsMussEinObjektItemIdErfuelltKommenta')}), 400
        try:
            ist = ddb.set_checklist_status(db_path, modul, doc_id, items,
                                           updated_by=str(get_jwt_identity() or ""))
            _audit(modul, "checklist_updated", projekt=projekt, doc_id=doc_id,
                   anzahl=len(items))
            return jsonify({"ok": True, "status": ist})
        except Exception as e:
            return _log_500(e)

    @bp.get("/<projekt>/<int:doc_id>/checklist/prompt")
    @jwt_required()
    @require_permission(perm_read)
    def checklist_prompt(projekt, doc_id):
        """Copy/Paste-KI-Prompt zur Prüfung der Annex-Punkte (kein Auto-Setzen)."""
        d = ddb.get_document(db_path, modul, doc_id)
        if not d or d.get("projekt") != projekt:
            return jsonify({"error": _md.nicht_gefunden('dokument')}), 404
        soll = dcat.get_checklist(modul, d.get("doc_type", ""), _spr())
        if not soll:
            return jsonify({"error": _md.m('keineChecklisteFurDiesenDokumenttyp')}), 404
        spec = dcat.get_doc_spec(modul, d.get("doc_type", ""), _spr()) or {}
        punkte = "\n".join(f'- [{i["id"]}] {i["label"]} ({i.get("rechtsbezug","")})' for i in soll)
        if d.get("doc_mode") == "extern":
            inhalt = f"Externe Web-Doku: {d.get('external_url') or '(keine URL)'}\n" \
                     "(Inhalt der verlinkten Seite hier einfügen, falls verfügbar.)"
        else:
            inhalt = (d.get("content_html") or "(noch kein Inhalt)")
        prompt = (
            f"Du bist Compliance-Prüfer. Prüfe, ob das folgende Dokument "
            f"„{spec.get('titel') or d.get('doc_type')}\" die gesetzlich geforderten "
            f"Pflichtinhalte ({spec.get('rechtsgrundlage','')}) abdeckt.\n\n"
            f"PFLICHTINHALTE (jeweils mit ID):\n{punkte}\n\n"
            f"DOKUMENT-INHALT:\n{inhalt}\n\n"
            "Antworte ausschließlich als JSON: "
            '{\"items\": [{\"id\": \"<id>\", \"erfuellt\": true|false, '
            '\"begruendung\": \"...\"}]}. '
            "Setze erfuellt nur dann true, wenn der Punkt inhaltlich klar abgedeckt ist."
        )
        return jsonify({"prompt": prompt})

    # ── #1423: KI-Vollständigkeitsprüfung (API/Cloud oder lokale LLM) als SSE ──
    @bp.post("/<projekt>/<int:doc_id>/ki-check/stream")
    @jwt_required()
    @require_permission(perm_write)
    def ki_check_stream(projekt, doc_id):
        """Live-KI-Prüfung der Pflichtinhalte; schreibt Checklist-Status + liefert Lücken."""
        d = ddb.get_document(db_path, modul, doc_id)
        if not d or d.get("projekt") != projekt:
            return jsonify({"error": _md.nicht_gefunden('dokument')}), 404
        soll = dcat.get_checklist(modul, d.get("doc_type", ""), _spr())
        if not soll:
            return jsonify({"error": _md.m('keineChecklisteFurDiesenDokumenttyp')}), 404
        from shared.sse import stream_ai_sse
        from shared.documents import ki_check as kc
        titel = d.get("titel") or d.get("doc_type") or "Dokument"
        prompt = kc.build_check_prompt(titel, d.get("content_html") or "", soll)
        updated_by = str(get_jwt_identity() or "")

        def _finalize(full_text: str) -> dict:
            res = kc.parse_check_response(full_text, soll)
            ddb.set_checklist_status(db_path, modul, doc_id,
                                     kc.checklist_status_updates(res["items"]), updated_by=updated_by)
            _audit(modul, "ki_check", projekt=projekt, doc_id=doc_id,
                   pflicht_erfuellt=res["pflicht_erfuellt"], pflicht_gesamt=res["pflicht_gesamt"],
                   luecken=len(res["gaps"]))
            return {"gaps": res["gaps"], "erfuellt": res["erfuellt"], "gesamt": res["gesamt"],
                    "pflicht_erfuellt": res["pflicht_erfuellt"],
                    "pflicht_gesamt": res["pflicht_gesamt"], "items": res["items"]}

        return stream_ai_sse(kc._SYSTEM, prompt, finalize=_finalize, force_json=True,
                             temperature=0.1, num_predict=4096)  # #1588

    # ── Word-Vorlagen (#1997) ──────────────────────────────────────────────
    @bp.get("/<projekt>/vorlagen")
    @jwt_required()
    @require_permission(perm_read)
    def vorlagen_fuer_projekt(projekt):
        """Auswählbare Vorlagen je Dokumenttyp — samt Vorauswahl.

        Die Vorauswahl rechnet der **Server** (``dvorlage.vorauswahl``). Dieselbe
        Rangfolge im Frontend nachzubauen heißt, dass Anzeige und Export
        irgendwann verschiedene Vorlagen meinen (#1703/S9) — und am Dokument
        fällt das niemandem auf, weil beide gültig aussehen.

        Eine Abfrage je Dokumenttyp wäre N+1: Die Liste wird **einmal** geholt
        und danach gefiltert (#1703/S6).
        """
        try:
            fid = _resolve_firmen_id(db_path, modul, projekt)
            alle = dvorlage.vorlagen(modul, firmen_id=fid)
            aus: dict[str, Any] = {}
            for spec in (dcat.get_catalog(modul, _spr()) or []):
                dt = str(spec.get("doc_type") or "")
                if not dt:
                    continue
                passend = [v for v in alle if dvorlage.gilt_fuer(v["bericht_typ"], dt)]
                aus[dt] = {
                    "vorlagen": passend,
                    "vorlage_id": dvorlage.vorauswahl(modul, dt, firmen_id=fid,
                                                      alle=passend),
                }
            return jsonify({"modul": modul, "projekt": projekt,
                            "firmen_id": fid, "je_doc_type": aus,
                            "anzahl": len(alle)})
        except Exception as e:
            return _log_500(e)

    # ── Export DOCX/PDF ────────────────────────────────────────────────────
    @bp.post("/<projekt>/<int:doc_id>/export")
    @jwt_required()
    @require_permission(perm_export)
    def export_doc(projekt, doc_id):
        fmt = (request.args.get("format") or "pdf").lower()
        if fmt not in {"pdf", "docx"}:
            return jsonify({"error": _md.m('formatMussPdfDocxSein')}), 400
        d = ddb.get_document(db_path, modul, doc_id)
        if not d or d.get("projekt") != projekt:
            return jsonify({"error": _md.nicht_gefunden('dokument')}), 404
        # #2089: Das **gedruckte** Dokument folgt dem Mandanten, nicht dem
        # Bediener. ``_serialize`` nimmt die Anzeigesprache — richtig für die
        # Liste, falsch für ein Papier, das der Mandant herausgibt.
        inhalt_spr = ""
        try:
            from shared.sprache import inhalt_fuer_projekt
            inhalt_spr = inhalt_fuer_projekt(modul, projekt) or ""
        except Exception:
            inhalt_spr = ""
        spec_i = dcat.get_doc_spec(modul, d.get("doc_type", ""), inhalt_spr) or {}
        doc = {**d, "rechtsgrundlage": spec_i.get("rechtsgrundlage", ""),
               "katalog_titel": spec_i.get("titel", ""),
               "sprache": inhalt_spr}
        doc.setdefault("meta", {})["projekt"] = projekt
        name = (doc.get("titel") or "Dokument").replace(" ", "_").replace("/", "-")

        # #1997: Mit `template_id` läuft das Dokument durch die hinterlegte
        # Word-Vorlage. **Geprüft wird vor dem Lauf** — sonst wäre eine falsch
        # gewählte Vorlage ein 500 ohne Hinweis (dieselbe Verwechslung, die
        # #1741 behoben hat). 0/leer heißt unverändert: programmatischer Export.
        try:
            template_id = int(request.args.get("template_id") or 0)
        except (TypeError, ValueError):
            return jsonify({"error": "template_id muss eine Zahl sein"}), 400
        if template_id:
            try:
                dvorlage.pruefe(modul, template_id, str(doc.get("doc_type") or ""),
                                firmen_id=_resolve_firmen_id(db_path, modul, projekt))
            except VorlageFehlt as e:
                return jsonify({"error": str(e)}), 422

        try:
            from shared.documents import export as dx
            if fmt == "docx":
                data = (dvorlage.render_docx(modul, projekt, doc, template_id,
                                             module_db=db_path)
                        if template_id else dx.render_document_docx(doc))
                mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                fn = f"{name}.docx"
            else:
                try:
                    data = (dvorlage.render_pdf(modul, projekt, doc, template_id,
                                                module_db=db_path)
                            if template_id else dx.render_document_pdf(doc))
                except PDFConversionError as e:
                    # #1903: Diese Stelle war der gemeldete Fall. Vorher fing ein
                    # `except Exception` **jeden** Fehler und schrieb „Konverter
                    # nicht verfügbar" — während der Konverter lief und ein
                    # hängender LibreOffice jede Umwandlung ablehnte. Der Anwender
                    # bekam einen Weg genannt („nimm DOCX"), der die Ursache nicht
                    # berührt; der echte Grund stand nur im Log.
                    from server.api._common import pdf_fehler
                    return pdf_fehler(e, f"Dokument {modul}/{doc_id}")
                mime = "application/pdf"
                fn = f"{name}.pdf"
            _audit(modul, "exported", projekt=projekt, doc_id=doc_id, format=fmt,
                   vorlage=(dvorlage.vorlage_name(modul, template_id)
                            if template_id else ""))
            return send_file(io.BytesIO(data), mimetype=mime, as_attachment=True, download_name=fn)
        except dvorlage.VorlageUngeeignet as e:
            # Die Vorlage hat keinen Platz für die Prosa. Kein 500: Der Anwender
            # kann es beheben, und die Meldung sagt wie.
            return jsonify({"error": str(e)}), 422
        except Exception as e:
            return _log_500(e)

    return bp


# Modul-Konfiguration für die Registrierung in server/app.py
DOCUMENT_MODULES = [
    # (db_modul, url_mod, db_file, READ, WRITE, EXPORT)
    ("ai_act", "aiact", "ai_act.sqlite", Permission.AIACT_READ, Permission.AIACT_WRITE, Permission.AIACT_EXPORT),
    ("cra", "cra", "cra.sqlite", Permission.CRA_READ, Permission.CRA_WRITE, Permission.CRA_EXPORT),
    ("nis2", "nis2", "nis2.sqlite", Permission.NIS2_READ, Permission.NIS2_WRITE, Permission.NIS2_EXPORT),
    ("dsgvo", "dsgvo", "dsgvo.sqlite", Permission.DSGVO_READ, Permission.DSGVO_WRITE, Permission.DSGVO_EXPORT),
    ("wiba", "wiba", "wiba.sqlite", Permission.WIBA_READ, Permission.WIBA_WRITE, Permission.WIBA_EXPORT),
]


def register_document_blueprints(app, data_dir: Path) -> None:
    for modul, urlmod, dbfile, pr, pw, pe in DOCUMENT_MODULES:
        bp = make_documents_blueprint(
            modul, f"/api/{urlmod}-dokumente", Path(data_dir) / dbfile,
            perm_read=pr, perm_write=pw, perm_export=pe)
        app.register_blueprint(bp, url_prefix=f"/api/{urlmod}-dokumente")
