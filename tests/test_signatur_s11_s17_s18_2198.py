"""#2198/#2201/#2202/#2204/#2205 — AATL, Integration, Rechtskatalog, Sicherheit."""
from __future__ import annotations

import io
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shared.signatur import integration, konfig, pades, recht, verifikation

os.environ.setdefault("JWT_SECRET_KEY", "pytest-signatur-key-0123456789abcdefghij")
DB = Path("data/db/signatur.sqlite")


def _pdf():
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(100, 750, "Dokument")
    c.save()
    return b.getvalue()


def _signer(cn):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nm = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    cert = (x509.CertificateBuilder().subject_name(nm).issuer_name(nm)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(days=365))
            .sign(key, hashes.SHA256()))
    p12 = pkcs12.serialize_key_and_certificates(
        b"t", key, cert, None, serialization.BestAvailableEncryption(b"pw"))
    fd, pfad = tempfile.mkstemp(suffix=".p12")
    os.write(fd, p12)
    os.close(fd)
    try:
        return pades.lade_signer(pfad, b"pw")
    finally:
        os.unlink(pfad)


# ── S11: AATL ────────────────────────────────────────────────────────────────

def test_aatl_anker_erkannt_und_vertrauenswuerdig():
    signiert = pades.signiere(_pdf(), signer=_signer("DigiCert Signing"),
                              grund="Test")
    r = verifikation.pruefe(signiert, vertraue_signer_cert=True)
    assert r["aatl"] == "DigiCert"
    assert r["vertrauenswuerdig"] is True
    assert any("AATL" in h for h in r["hinweise"])


# ── S14/S15: Integration ─────────────────────────────────────────────────────

def test_integration_vorgang_aus_pdf(pg):
    dok_id = integration.vorgang_aus_pdf(
        herkunft_modul="gutachten", projekt_name="GG-1",
        titel="Gerichtsgutachten", pdf=_pdf(), dokumentart="gerichtsgutachten",
        herkunft_id="42", erstellt_von="u1", db_path=DB)
    from shared.signatur import db as sdb
    v = sdb.lade_dokument(DB, dok_id)
    assert v["stufe"] == "QES"  # Gerichtsgutachten → QES (§130a)
    assert v["storage_pfad"]
    # Rückverweis aufs Fach-Artefakt.
    vs = integration.vorgaenge_fuer("gutachten", "42", db_path=DB)
    assert any(x["id"] == dok_id for x in vs)


def test_empfohlene_stufe():
    assert integration.empfohlene_stufe("gerichtsgutachten") == "QES"
    assert integration.empfohlene_stufe("bericht") == "SES"
    assert integration.empfohlene_stufe("unbekannt") == "SES"


# ── S17: Rechtskatalog ───────────────────────────────────────────────────────

def test_rechtskatalog():
    qes = recht.einordnung("QES")
    assert "130a" in qes["wirkung"]
    assert qes["qtsp"] is True
    assert "Art. 25" in qes["eidas"]
    stufen = {e["stufe"] for e in recht.alle()}
    assert stufen == {"SES", "AES", "QES"}


# ── S18: Sicherheit (Querschnitt) ────────────────────────────────────────────

def test_config_maskiert_geheimnisse(tmp_path):
    pfad = tmp_path / "signatur.config.json"
    cfg = konfig.lade(pfad)
    cfg["anbieter"]["docusign"]["access_token"] = "geheim-token-123"
    cfg["anbieter"]["docusign"]["aktiv"] = True
    konfig.speichere(cfg, pfad)

    # In der Datei at-rest verschlüsselt (kein Klartext).
    roh = pfad.read_text(encoding="utf-8")
    assert "geheim-token-123" not in roh

    # Maskiert in der API-Ausgabe.
    mask = konfig.maskiere(konfig.lade(pfad))
    ds = mask["anbieter"]["docusign"]
    assert ds["access_token"] == "***"
    assert ds["access_token_gesetzt"] is True

    # Entschlüsselung liefert den Klartext zurück (für den Adapter).
    assert konfig.geheimnis("docusign", "access_token", cfg=konfig.lade(pfad)) \
        == "geheim-token-123"


def test_ssrf_bleibt_scharf():
    from shared.signatur import http as shttp

    import pytest
    with pytest.raises(shttp.ZielNichtErlaubt):
        shttp.pruefe_url("https://nicht-erlaubt.test/x", ["https://api.sign-me.de"])
