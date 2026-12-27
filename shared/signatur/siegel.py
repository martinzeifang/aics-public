"""SES-Versiegelung — Integrität über Hash + Revisionspfad (S4, #2191).

Stufe 1 (SES, eIDAS Art. 3 Nr. 10): „einfache elektronische Signatur" mit
Integritätsnachweis. **Kein personengebundenes Zertifikat** — der Nachweis ist
der kryptografisch verankerte Hash (hier) plus der append-only Revisionspfad
(S1). Das Dokument selbst bleibt unverändert: Die Versiegelung ist die *Aussage*
über seinen Zustand zu einem Zeitpunkt, nicht eine Veränderung daran.

Optional lässt sich ein **Dokument-Zeitstempel** (RFC 3161, PAdES) einbetten —
das beweist zusätzlich, dass das Dokument zu einem Zeitpunkt in genau diesem
Zustand vorlag, ohne einen Unterzeichner zu benennen. Ohne konfigurierte TSA
bleibt es beim Hash-Siegel.
"""
from __future__ import annotations

from typing import Optional

from shared.signatur.archiv import sha256


def versiegele_ses(pdf: bytes, *, zeitstempel_url: Optional[str] = None) -> tuple[bytes, str]:
    """SES-Versiegelung. Gibt ``(versiegeltes_pdf, sha256_des_originals)``.

    Ohne TSA bleibt das PDF unverändert (Hash-Siegel). Mit TSA wird ein
    zertifikatsloser Dokument-Zeitstempel eingebettet (PAdES document timestamp).
    Der zurückgegebene Hash ist der des **Originals** — er ist der Anker im
    Revisionspfad und in der Verifikation (S7).
    """
    original_hash = sha256(pdf)
    if not zeitstempel_url:
        return pdf, original_hash
    # PAdES-Dokument-Zeitstempel (ohne Unterzeichner-Zertifikat).
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers, timestamps

    import io

    writer = IncrementalPdfFileWriter(io.BytesIO(pdf))
    stamper = timestamps.HTTPTimeStamper(zeitstempel_url)
    ergebnis = signers.PdfTimeStamper(stamper).timestamp_pdf(
        writer, "sha256", in_place=False)
    return ergebnis.getvalue(), original_hash


def pruefe_integritaet(daten: bytes, erwarteter_sha256: str) -> bool:
    """SES-Integritätsprüfung: Hash des Inhalts gegen den verankerten Hash.

    Für das Hash-Siegel ist das die Manipulationsprüfung (S7): Stimmt der Hash
    nicht, wurde die Datei nach der Versiegelung verändert.
    """
    return bool(erwarteter_sha256) and sha256(daten) == erwarteter_sha256
