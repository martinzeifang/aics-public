"""#2191 (Signatur S4) — PAdES-Basis & lokale Versiegelung (SES/AES, pyHanko)."""
from __future__ import annotations

import io
import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from shared.signatur import archiv, db as sdb, engine, pades, siegel
from shared.signatur.anbieter.basis import Unterzeichner
from shared.signatur.anbieter.lokal import LokalAnbieter
from shared.signatur.modell import Stufe

DB = Path("data/db/signatur.sqlite")


def _pdf(text: str = "EU-Konformitätserklärung") -> bytes:
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(100, 750, text)
    c.save()
    return b.getvalue()


def _haus_signer():
    """Selbstsigniertes Haus-Zertifikat als pyHanko-Signer (für AES)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nm = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "ProofSec Haus-Siegel"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "ProofSec"),
    ])
    cert = (x509.CertificateBuilder().subject_name(nm).issuer_name(nm)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .sign(key, hashes.SHA256()))
    p12 = pkcs12.serialize_key_and_certificates(
        b"haus", key, cert, None, serialization.BestAvailableEncryption(b"pw"))
    fd, pfad = tempfile.mkstemp(suffix=".p12")
    os.write(fd, p12)
    os.close(fd)
    try:
        return pades.lade_signer(pfad, b"pw")
    finally:
        os.unlink(pfad)


def test_ses_rundlauf_hash_in_db_datei_im_archiv_ereignis(pg):
    proj = f"pytest-s4-{uuid.uuid4().hex[:8]}"
    pdf = _pdf()
    dok = sdb.erstelle_dokument(DB, herkunft_modul="cra",
                                original_sha256=archiv.sha256(pdf), stufe="SES",
                                projekt_name=proj, titel="EU-KE")
    erg = engine.versiegele_lokal(DB, dok, pdf, akteur="u1")

    assert erg["status"] == "signiert"
    assert erg["signiert_sha256"] == archiv.sha256(pdf)
    assert archiv.vorhanden(erg["signiert_pfad"])

    d = sdb.lade_dokument(DB, dok)
    assert d["status"] == "signiert"
    assert d["signiert_sha256"] == erg["signiert_sha256"]

    ereignisse = [e["ereignis"] for e in sdb.liste_ereignisse(DB, dok)]
    for e in ("erstellt", "status.vorbereitet", "status.ausstehend",
              "status.signiert"):
        assert e in ereignisse


def test_ses_manipulation_wird_erkannt(pg):
    proj = f"pytest-s4-{uuid.uuid4().hex[:8]}"
    pdf = _pdf()
    dok = sdb.erstelle_dokument(DB, herkunft_modul="cra",
                                original_sha256=archiv.sha256(pdf), stufe="SES",
                                projekt_name=proj)
    erg = engine.versiegele_lokal(DB, dok, pdf, akteur="u1")
    gelesen = archiv.lies(erg["signiert_pfad"])
    assert siegel.pruefe_integritaet(gelesen, erg["signiert_sha256"])
    assert not siegel.pruefe_integritaet(gelesen + b"x", erg["signiert_sha256"])


def test_aes_signiert_und_verifiziert(pg):
    signer = _haus_signer()
    a = LokalAnbieter(zertifikat=signer)
    assert a.faehigkeiten().kann_stufe("AES")
    assert a.faehigkeiten().personensignatur is True

    auftrag = a.auftrag_anlegen(_pdf(), [Unterzeichner(name="Dr. A")],
                                stufe=Stufe.AES, titel="Gutachten")
    signiert = a.signiertes_dokument(auftrag)
    r = pades.verifiziere(signiert, vertraue_signer_cert=True)
    assert r["signiert"] and r["intakt"] and r["gueltig"]
    assert "ProofSec" in str(r["unterzeichner"])


def test_aes_manipulation_bricht_intakt(pg):
    signer = _haus_signer()
    a = LokalAnbieter(zertifikat=signer)
    signiert = a.signiertes_dokument(
        a.auftrag_anlegen(_pdf(), [Unterzeichner(name="A")], stufe=Stufe.AES))
    # Ein Byte im signierten Bereich kippen → intakt False (oder nicht lesbar).
    manipuliert = bytearray(signiert)
    manipuliert[40] = manipuliert[40] ^ 0x01
    r = pades.verifiziere(bytes(manipuliert), vertraue_signer_cert=True)
    assert r["intakt"] is False


def test_aes_ohne_zertifikat_nicht_moeglich(pg):
    a = LokalAnbieter()  # kein Zertifikat → nur SES
    assert not a.faehigkeiten().kann_stufe("AES")
    with pytest.raises(ValueError):
        a.auftrag_anlegen(_pdf(), [], stufe=Stufe.AES)
