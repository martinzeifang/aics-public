"""#2193 (Signatur S6) — Haus-/Org-Zertifikatsverwaltung & AES-PAdES."""
from __future__ import annotations

import io
import os
from pathlib import Path

import pytest

from shared.signatur import pades, zertifikate

DB = Path("data/db/signatur.sqlite")

os.environ.setdefault("JWT_SECRET_KEY", "pytest-signatur-key-0123456789abcdefghij")


def _pdf() -> bytes:
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(100, 750, "Gutachten")
    c.save()
    return b.getvalue()


def test_haus_ca_erzeugen_und_aes_signieren_verifizieren(pg):
    zid = zertifikate.erzeuge_haus_ca(DB, name="ProofSec Haus", organisation="ProofSec",
                                      erstellt_von="u1")
    assert isinstance(zid, int)
    signer = zertifikate.signer_fuer(DB, zid)
    signiert = pades.signiere(_pdf(), signer=signer, grund="Gutachten", name="Dr. A")
    r = pades.verifiziere(signiert, vertraue_signer_cert=True)
    assert r["intakt"] and r["gueltig"]


def test_p12_import_falsches_passwort_klare_meldung(pg):
    # Ein echtes p12 bauen, dann mit falschem Passwort importieren.
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID
    from datetime import datetime, timedelta, timezone

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nm = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Import Test")])
    cert = (x509.CertificateBuilder().subject_name(nm).issuer_name(nm)
            .public_key(key.public_key()).serial_number(1)
            .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(days=365))
            .sign(key, hashes.SHA256()))
    p12 = pkcs12.serialize_key_and_certificates(
        b"t", key, cert, None, serialization.BestAvailableEncryption(b"richtig"))

    with pytest.raises(ValueError) as exc:
        zertifikate.importiere_p12(DB, name="Falsch", p12=p12, passwort=b"falsch")
    assert "Passwort" in str(exc.value)

    # Mit richtigem Passwort geht es.
    zid = zertifikate.importiere_p12(DB, name="Richtig", p12=p12, passwort=b"richtig")
    assert isinstance(zid, int)


def test_liste_maskiert_passwort_und_pfad(pg):
    zertifikate.erzeuge_haus_ca(DB, name="Masken-Test", erstellt_von="u1")
    for z in zertifikate.liste(DB):
        # Wächter (#2001): kein Geheimnis-Feld trägt nach Maskierung einen Wert.
        assert "passwort_enc" not in z
        assert "p12_pfad" not in z
        assert z.get("passwort_gesetzt") is True
        # Haus-CA ist ehrlich als selbst ausgestellt markiert (#1805).
        if z["name"] == "Masken-Test":
            assert z["selbst_ausgestellt"] is True
