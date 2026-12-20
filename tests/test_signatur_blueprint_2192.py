"""#2192 (Signatur S5/S13) — REST: Vorgang anlegen, lokal signieren, verifizieren."""
from __future__ import annotations

import base64
import io

import pytest


def _pdf_b64() -> str:
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(100, 750, "EU-Konformitätserklärung")
    c.save()
    return base64.b64encode(b.getvalue()).decode("ascii")


def test_anbieter_katalog(client, auth_headers, pg):
    r = client.get("/api/signatur/anbieter", headers=auth_headers)
    assert r.status_code == 200
    namen = {a["name"] for a in r.json["anbieter"]}
    assert "lokal" in namen
    lokal = next(a for a in r.json["anbieter"] if a["name"] == "lokal")
    assert lokal["verfuegbar"] is True and "SES" in lokal["stufen"]
    assert r.json["default_anbieter"]["SES"] == "lokal"


def test_lokaler_rundlauf_ueber_rest(client, auth_headers, pg):
    # 1) Vorgang anlegen
    r = client.post("/api/signatur/vorgaenge", headers=auth_headers, json={
        "dokument_b64": _pdf_b64(), "stufe": "SES", "titel": "EU-KE",
        "herkunft_modul": "cra", "projekt_name": "pytest-rest"})
    assert r.status_code == 201, r.json
    dok_id = r.json["id"]
    assert r.json["status"] == "entwurf"

    # 2) lokal signieren
    r2 = client.post(f"/api/signatur/vorgaenge/{dok_id}/signieren", headers=auth_headers)
    assert r2.status_code == 200, r2.json
    assert r2.json["status"] == "signiert"
    assert r2.json["signiert_sha256"]

    # 3) Detail trägt den Revisionspfad
    r3 = client.get(f"/api/signatur/vorgaenge/{dok_id}", headers=auth_headers)
    assert r3.status_code == 200
    ereignisse = [e["ereignis"] for e in r3.json["ereignisse"]]
    assert "status.signiert" in ereignisse

    # 4) Dokument holen
    r4 = client.get(f"/api/signatur/vorgaenge/{dok_id}/dokument", headers=auth_headers)
    assert r4.status_code == 200
    assert r4.data.startswith(b"%PDF")


def test_verifizieren_ueber_rest(client, auth_headers, pg):
    pdf_b64 = _pdf_b64()
    from shared.signatur import archiv

    sha = archiv.sha256(base64.b64decode(pdf_b64))
    r = client.post("/api/signatur/verifizieren", headers=auth_headers,
                    json={"dokument_b64": pdf_b64, "erwarteter_sha256": sha})
    assert r.status_code == 200
    assert r.json["stufe"] == "SES"
    assert r.json["intakt"] is True


def test_webhook_unbekannter_anbieter_fail_closed(client, pg):
    # Ohne Signatur/aktiven Anbieter → 204, kein Statuswechsel, keine Details.
    r = client.post("/api/signatur/webhook/docusign", data=b"{}",
                    content_type="application/json")
    assert r.status_code == 204


def test_zertifikat_haus_ca_ueber_rest(client, auth_headers, pg):
    r = client.post("/api/signatur/zertifikate/haus-ca", headers=auth_headers,
                    json={"name": "REST Haus-CA", "organisation": "ProofSec"})
    assert r.status_code == 201, r.json
    liste = client.get("/api/signatur/zertifikate", headers=auth_headers)
    assert any(z["name"] == "REST Haus-CA" for z in liste.json)
    # Kein Geheimnis in der Liste.
    for z in liste.json:
        assert "passwort_enc" not in z and "p12_pfad" not in z
