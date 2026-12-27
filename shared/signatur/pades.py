"""PAdES-Signatur & -Verifikation über pyHanko (S4/S6/S7, #2191/#2193/#2194).

Eine Stelle für das Einbetten und Prüfen von PDF-Signaturen (PAdES). SES
(#2191) kommt ohne personengebundenes Zertifikat aus (siehe
:mod:`shared.signatur.siegel`); AES (#2193) signiert mit einem Haus-/Org-
Zertifikat über :func:`signiere`. Die Verifikation (#2194) liefert ``intakt``
(Dokument seit der Signatur unverändert) getrennt von ``gueltig`` (Signatur gegen
die Vertrauensanker gültig) — zwei verschiedene Aussagen.
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Optional


def lade_signer(p12_pfad: str | Path, passwort: bytes) -> Any:
    """Einen pyHanko-Signer aus einer PKCS#12-Datei (Zertifikat + Schlüssel).

    Der Haus-/Org-Schlüssel liegt als verschlüsselte ``.p12`` in der
    Zertifikatsverwaltung (S6, #2193) — nie als loser PEM-Schlüssel im Klartext.
    """
    from pyhanko.sign import signers

    return signers.SimpleSigner.load_pkcs12(str(p12_pfad), passphrase=passwort)


def signiere(pdf: bytes, *, signer: Any, grund: str = "", name: str = "",
             ort: str = "", feldname: str = "Signatur1",
             zeitstempel_url: Optional[str] = None) -> bytes:
    """Ein PDF mit PAdES signieren (AES/QES-lokal). Gibt das signierte PDF.

    ``zeitstempel_url`` bindet optional einen RFC-3161-Zeitstempel ein (PAdES-T);
    ohne bleibt die Signatur ohne qualifizierten Zeitstempel.
    """
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers

    stamper = None
    if zeitstempel_url:
        from pyhanko.sign.timestamps import HTTPTimeStamper

        stamper = HTTPTimeStamper(zeitstempel_url)
    writer = IncrementalPdfFileWriter(io.BytesIO(pdf))
    meta = signers.PdfSignatureMetadata(
        field_name=feldname,
        reason=grund or None,
        name=name or None,
        location=ort or None,
    )
    ergebnis = signers.sign_pdf(writer, meta, signer=signer, timestamper=stamper)
    return ergebnis.getvalue()


def externe_signatur(pdf: bytes, *, cert_der: bytes,
                     sign_callback: Any, grund: str = "", name: str = "",
                     ort: str = "", feldname: str = "Signatur1") -> bytes:
    """PAdES-Signatur, bei der ein **externer** Dienst (QTSP) signiert (S8).

    pyHanko bereitet das PDF vor und liefert dem ``sign_callback`` den zu
    signierenden Datenblock samt Digest-Algorithmus; der Callback gibt den
    **rohen** Signaturwert zurück (bei CSC: über ``signatures/signHash`` des
    QTSP). pyHanko baut daraus die CMS-Struktur und bettet sie ein. So verlässt
    nur der Hash das Haus, nicht der private Schlüssel — der liegt beim QTSP.

    ``sign_callback(data: bytes, digest_algorithm: str, dry_run: bool) -> bytes``.
    """
    import asyncio

    from asn1crypto import x509 as _ax509
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers
    from pyhanko_certvalidator.registry import SimpleCertificateStore

    cert = _ax509.Certificate.load(cert_der)
    # Reservelänge aus der Schlüsselgröße (RSA: Bytes = Bits/8); großzügiger
    # Rückfall, falls nicht ermittelbar.
    try:
        reserve = cert.public_key.byte_size  # asn1crypto PublicKeyInfo
    except Exception:  # noqa: BLE001
        reserve = 512

    cb = sign_callback

    class _QtspSigner(signers.ExternalSigner):
        def __init__(self) -> None:
            super().__init__(signing_cert=cert,
                             cert_registry=SimpleCertificateStore(),
                             signature_value=int(reserve))

        async def async_sign_raw(self, data: bytes, digest_algorithm: str,
                                 dry_run: bool = False) -> bytes:
            if dry_run:
                return bytes(int(reserve))
            erg = cb(data, digest_algorithm, dry_run)
            if asyncio.iscoroutine(erg):
                erg = await erg
            return erg

    writer = IncrementalPdfFileWriter(io.BytesIO(pdf))
    meta = signers.PdfSignatureMetadata(
        field_name=feldname, reason=grund or None, name=name or None,
        location=ort or None)
    ergebnis = signers.PdfSigner(meta, signer=_QtspSigner()).sign_pdf(writer)
    return ergebnis.getvalue()


def verifiziere(pdf: bytes, *, trust_roots: Optional[list[Any]] = None,
                vertraue_signer_cert: bool = False) -> dict[str, Any]:
    """Signaturen eines PDF prüfen. ``intakt`` ≠ ``gueltig`` (S7).

    * ``intakt`` — der von der Signatur abgedeckte Bereich ist unverändert
      (nachträgliche Manipulation wird hier sichtbar).
    * ``gueltig`` — die Signatur validiert gegen die Vertrauensanker.

    ``vertraue_signer_cert`` nimmt das Signatur-Zertifikat selbst als Anker
    (für selbstsignierte Haus-Siegel; eine echte Trust-Liste gehört zu S7/S11).
    """
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext

    try:
        reader = PdfFileReader(io.BytesIO(pdf))
        sigs = list(reader.embedded_signatures)
    except Exception as exc:  # noqa: BLE001 — ein unlesbares PDF ist ein Befund, kein 500
        return {"signiert": False, "anzahl": 0, "intakt": False,
                "gueltig": False, "unterzeichner": [],
                "fehler": f"nicht lesbar: {exc}"}
    if not sigs:
        return {"signiert": False, "anzahl": 0, "intakt": False,
                "gueltig": False, "unterzeichner": []}

    eintraege: list[dict[str, Any]] = []
    for sig in sigs:
        roots = list(trust_roots or [])
        if vertraue_signer_cert:
            roots.append(sig.signer_cert)
        vc = ValidationContext(trust_roots=roots, allow_fetching=False)
        try:
            st = validate_pdf_signature(sig, vc)
            eintraege.append({
                "intakt": bool(st.intact),
                "gueltig": bool(st.valid),
                "unterzeichner": sig.signer_cert.subject.human_friendly,
            })
        except Exception as exc:  # noqa: BLE001 — eine kaputte Signatur ist ein Befund
            eintraege.append({"intakt": False, "gueltig": False,
                              "unterzeichner": f"Prüffehler: {exc}"})
    return {
        "signiert": True,
        "anzahl": len(sigs),
        "intakt": all(e["intakt"] for e in eintraege),
        "gueltig": all(e["gueltig"] for e in eintraege),
        "unterzeichner": eintraege,
    }
