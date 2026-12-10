"""#2194 (Signatur S7) — Verifikation signierter PDFs & Vertrauensanzeige."""
from __future__ import annotations

import io
import os
import tempfile
from datetime import datetime, timedelta, timezone

from shared.signatur import archiv, pades, verifikation

os.environ.setdefault("JWT_SECRET_KEY", "pytest-signatur-key-0123456789abcdefghij")


def _pdf(text: str = "EU-Konformitätserklärung") -> bytes:
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(100, 750, text)
    c.save()
    return b.getvalue()


def _signer(common_name: str = "ProofSec Haus-Siegel"):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nm = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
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


def test_ses_erkannt_und_integritaet():
    pdf = _pdf()
    sha = archiv.sha256(pdf)
    r = verifikation.pruefe(pdf, erwarteter_sha256=sha)
    assert r["stufe"] == "SES"
    assert r["intakt"] is True

    r2 = verifikation.pruefe(pdf + b"x", erwarteter_sha256=sha)
    assert r2["stufe"] == "SES"
    assert r2["intakt"] is False
    assert any("Integrität verletzt" in h for h in r2["hinweise"])


def test_aes_erkannt_selbst_ausgestellt_benannt():
    signiert = pades.signiere(_pdf(), signer=_signer(), grund="Test", name="Haus")
    r = verifikation.pruefe(signiert, vertraue_signer_cert=True)
    assert r["stufe"] == "AES"
    assert r["intakt"] is True
    # Ehrliche Anzeige: selbst ausgestellt → nicht automatisch vertrauenswürdig.
    assert r["vertrauenswuerdig"] is False
    assert any("Vertrauensspeicher" in h for h in r["hinweise"])


def test_qes_ueber_eu_tl_erkannt():
    # Ein Zertifikat, dessen Name einen bekannten QTSP trägt → QES-Erkennung.
    signiert = pades.signiere(_pdf(), signer=_signer("D-TRUST Test CA"),
                              grund="QES", name="D-Trust")
    r = verifikation.pruefe(signiert, vertraue_signer_cert=True)
    assert r["stufe"] == "QES"
    assert r["qtsp"] is not None
    assert r["qtsp"]["land"] == "DE"


def test_manipuliertes_pdf_meldet_integritaet_verletzt():
    signiert = bytearray(pades.signiere(_pdf(), signer=_signer()))
    signiert[45] = signiert[45] ^ 0x01
    r = verifikation.pruefe(bytes(signiert), vertraue_signer_cert=True)
    assert r["intakt"] is False
