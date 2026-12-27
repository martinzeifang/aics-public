"""#2195/#2196/#2197/#2199 — Externe Anbieter (CSC/DocuSign/Adobe) + SSRF/Webhook.

Ohne Live-Zugänge: die Flow-Logik wird mit **gemocktem HTTP** geprüft — der CSC-
Rundlauf vollständig (gemockter QTSP signiert den ByteRange-Hash, Einbettung +
Verifikation), DocuSign/Adobe über Request-Konstruktion, Status, Rückholung und
Webhook-Signaturprüfung (fail-closed).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json as _json
from datetime import datetime, timedelta, timezone

import pytest

from shared.signatur import http as shttp, pades, verifikation
from shared.signatur.anbieter.basis import AnbieterAuftrag, Unterzeichner
from shared.signatur.modell import Stufe


def _pdf(text="QES"):
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(100, 750, text)
    c.save()
    return b.getvalue()


def _cert_key(cn="D-TRUST sign-me Test"):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nm = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    cert = (x509.CertificateBuilder().subject_name(nm).issuer_name(nm)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(days=365))
            .sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.DER), key


# ── S8: CSC / D-Trust sign-me, voller Rundlauf ──────────────────────────────

def test_csc_rundlauf_signiert_und_verifiziert():
    from cryptography.hazmat.primitives import hashes as H
    from cryptography.hazmat.primitives.asymmetric import padding, utils
    from shared.signatur.anbieter.dtrust_signme import DTrustSignMe

    cert_der, key = _cert_key()

    def mock(methode, url, *, erlaubte_basis, headers=None, json=None, data=None,
             timeout=30):
        if url.endswith("/oauth2/token"):
            return {"status": 200, "json": {"access_token": "T"}}
        if url.endswith("/credentials/list"):
            return {"status": 200, "json": {"credentialIDs": ["cred1"]}}
        if url.endswith("/credentials/info"):
            return {"status": 200, "json": {"cert": {"certificates": [
                base64.b64encode(cert_der).decode()]}}}
        if url.endswith("/credentials/authorize"):
            return {"status": 200, "json": {"transactionId": "tx1", "SAD": "sad1",
                                            "status": "pending"}}
        if url.endswith("/signatures/signHash"):
            h = base64.b64decode(json["hash"][0])  # der ByteRange-Hash
            sig = key.sign(h, padding.PKCS1v15(), utils.Prehashed(H.SHA256()))
            return {"status": 200, "json": {"signatures": [base64.b64encode(sig).decode()]}}
        return {"status": 404, "json": None}

    a = DTrustSignMe(basis_url="https://api.sign-me.de", client_id="c",
                     client_secret="s", sende=mock)
    assert a.faehigkeiten().kann_stufe("QES")
    assert "DE" in a.faehigkeiten().laender

    auftrag = a.auftrag_anlegen(_pdf(), [Unterzeichner(name="Dr. A")], stufe=Stufe.QES)
    assert auftrag.roh["credential_id"] == "cred1"
    signiert = a.signiertes_dokument(auftrag)

    r = verifikation.pruefe(signiert, vertraue_signer_cert=True)
    assert r["intakt"] is True
    # Über die EU-TL-Positivliste als QES erkannt (CN trägt „D-TRUST").
    assert r["stufe"] == "QES"
    assert r["qtsp"]["land"] == "DE"


# ── S9: DocuSign ─────────────────────────────────────────────────────────────

def test_docusign_envelope_status_dokument():
    from shared.signatur.anbieter.docusign import DocuSignAnbieter

    gesehen = {}

    def mock(methode, url, *, erlaubte_basis, headers=None, json=None, data=None,
             timeout=30):
        if url.endswith("/envelopes") and methode == "POST":
            gesehen["doc"] = json["documents"][0]["documentBase64"]
            return {"status": 201, "json": {"envelopeId": "env-1", "status": "sent"}}
        if url.endswith("/envelopes/env-1"):
            return {"status": 200, "json": {"status": "completed"}}
        if url.endswith("/documents/combined"):
            return {"status": 200, "text": "%PDF-1.7 signiert", "json": None}
        return {"status": 404, "json": None}

    a = DocuSignAnbieter(basis_url="https://demo.docusign.net", account_id="acct",
                         access_token="T", sende=mock)
    auftrag = a.auftrag_anlegen(_pdf(), [Unterzeichner(name="A", kennung="a@test")],
                                stufe=Stufe.AES, titel="Vertrag")
    assert auftrag.referenz == "env-1"
    assert a.status(auftrag).fertig is True
    assert a.signiertes_dokument(auftrag).startswith(b"%PDF")
    assert gesehen["doc"]  # Dokument wurde base64 mitgeschickt


def test_docusign_webhook_hmac_fail_closed():
    from shared.signatur.anbieter.docusign import DocuSignAnbieter

    a = DocuSignAnbieter(basis_url="https://demo.docusign.net", account_id="acct",
                         access_token="T", connect_secret="geheim")
    body = _json.dumps({"data": {"envelopeId": "env-9",
                                 "envelopeSummary": {"status": "completed"}}}).encode()
    gut = base64.b64encode(hmac.new(b"geheim", body, hashlib.sha256).digest()).decode()

    ev = a.webhook_pruefen(body, {"X-DocuSign-Signature-1": gut})
    assert ev is not None and ev.referenz == "env-9" and ev.status == "signiert"
    # Gefälschte Signatur → None (kein Statuswechsel).
    assert a.webhook_pruefen(body, {"X-DocuSign-Signature-1": "falsch"}) is None
    assert a.webhook_pruefen(body, {}) is None


# ── S10: Adobe ───────────────────────────────────────────────────────────────

def test_adobe_agreement_status_dokument_und_webhook():
    from shared.signatur.anbieter.adobe_sign import AdobeSignAnbieter

    def mock(methode, url, *, erlaubte_basis, headers=None, json=None, data=None,
             timeout=30):
        if url.endswith("/transientDocuments"):
            return {"status": 201, "json": {"transientDocumentId": "tid-1"}}
        if url.endswith("/agreements") and methode == "POST":
            return {"status": 201, "json": {"id": "agr-1"}}
        if url.endswith("/agreements/agr-1"):
            return {"status": 200, "json": {"status": "SIGNED"}}
        if url.endswith("/combinedDocument"):
            return {"status": 200, "text": "%PDF-1.7 signiert", "json": None}
        return {"status": 404, "json": None}

    a = AdobeSignAnbieter(basis_url="https://api.eu1.adobesign.com",
                          access_token="T", webhook_secret="geheim", sende=mock)
    assert "AATL" in a.faehigkeiten().trust_listen
    auftrag = a.auftrag_anlegen(_pdf(), [Unterzeichner(name="A", kennung="a@test")],
                                stufe=Stufe.AES, titel="Vertrag")
    assert auftrag.referenz == "agr-1"
    assert a.status(auftrag).fertig is True
    assert a.signiertes_dokument(auftrag).startswith(b"%PDF")

    body = _json.dumps({"event": "AGREEMENT_WORKFLOW_COMPLETED",
                        "agreement": {"id": "agr-1", "status": "SIGNED"}}).encode()
    gut = base64.b64encode(hmac.new(b"geheim", body, hashlib.sha256).digest()).decode()
    ev = a.webhook_pruefen(body, {"X-Adobe-Signature": gut})
    assert ev is not None and ev.status == "signiert"
    assert a.webhook_pruefen(body, {"X-Adobe-Signature": "falsch"}) is None


# ── S12: SSRF-Härtung ───────────────────────────────────────────────────────

def test_ssrf_positivliste():
    erlaubt = ["https://api.sign-me.de"]
    shttp.pruefe_url("https://api.sign-me.de/csc/v2/credentials/list", erlaubt)
    with pytest.raises(shttp.ZielNichtErlaubt):
        shttp.pruefe_url("https://evil.test/steal", erlaubt)
    with pytest.raises(shttp.ZielNichtErlaubt):
        shttp.pruefe_url("http://api.sign-me.de/x", erlaubt)  # nur https
    with pytest.raises(shttp.ZielNichtErlaubt):
        # Host-Verwechslung darf nicht durchrutschen.
        shttp.pruefe_url("https://evil.test/https://api.sign-me.de", erlaubt)
