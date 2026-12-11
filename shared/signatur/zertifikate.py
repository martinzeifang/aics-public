"""Haus-/Org-Zertifikatsverwaltung für AES (S6, #2193).

Fortgeschrittene elektronische Signatur (eIDAS Art. 26): PAdES mit einem Haus-/
Org-Zertifikat. Zwei Wege — eine Haus-CA **erzeugen** oder ein vorhandenes
Zertifikat als PKCS#12 **importieren**.

**Der private Schlüssel verlässt den Server nicht.** Die ``.p12`` liegt
passwort-geschützt im Ablageort; das Passwort steht **at-rest verschlüsselt**
in der Datenbank (Muster GitHub-Token #1174, KI-Key #2001) und erscheint in
**keiner** API-Antwort und in keinem Backup/Support-Bundle (#1509/#1785). Jede
Erzeugung/jeder Import ist eine Handlung mit Revisionseintrag.

**Ehrliche Vertrauensanzeige:** Ein selbst ausgestelltes Haus-CA-Zertifikat zeigt
in Adobe „Gültigkeit unbekannt", bis die CA im Vertrauensspeicher liegt. Das wird
in der Oberfläche benannt (Lehre #1805), nicht als falsches Grün kaschiert — wer
automatisches Vertrauen will, nimmt das AATL-Org-Siegel (S11).
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from shared import crypto_at_rest
from shared.signatur import db as sdb

#: Umgebungsschlüssel für die At-rest-Verschlüsselung (wie bei den Nachbarn).
KEY_ENV = "JWT_SECRET_KEY"

P12_BASIS = Path("data/signatur/zertifikate")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _speichere_p12(zert_name: str, p12: bytes) -> Path:
    P12_BASIS.mkdir(parents=True, exist_ok=True)
    import re

    sicher = re.sub(r"[^A-Za-z0-9._-]+", "_", zert_name).strip("_") or "zert"
    pfad = P12_BASIS / f"{sicher}_{secrets.token_hex(6)}.p12"
    pfad.write_bytes(p12)
    try:
        pfad.chmod(0o600)
    except OSError:
        pass
    return pfad


def _cert_info(cert_pem: bytes) -> dict[str, Any]:
    from shared.cert_tools import parse_cert_info

    try:
        return parse_cert_info(cert_pem)
    except Exception:  # noqa: BLE001
        return {}


def _einfuegen(db_path: Path, *, name: str, typ: str, cert_pem: bytes,
               p12_pfad: Path, passwort: bytes, firmen_id: Optional[int],
               erstellt_von: str) -> int:
    sdb.ensure_db(db_path)
    info = _cert_info(cert_pem)
    con = sdb._connect(db_path)
    try:
        cur = con.execute(
            "INSERT INTO signatur_zertifikate "
            "(name, typ, subjekt, aussteller, gueltig_bis, cert_pem, p12_pfad, "
            " passwort_enc, firmen_id, erstellt_von, erstellt_am) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (name, typ, str(info.get("subject") or ""),
             str(info.get("issuer") or ""), str(info.get("not_after") or ""),
             cert_pem.decode("ascii", "ignore"), str(p12_pfad),
             crypto_at_rest.encrypt_field(passwort.decode("latin-1"),
                                          key_env=KEY_ENV),
             firmen_id, erstellt_von, _now()),
        )
        zid = int(cur.lastrowid)
        con.commit()
    finally:
        con.close()
    _audit("signatur.zertifikat.angelegt", zid, user_id=erstellt_von, typ=typ)
    return zid


def _audit(action: str, zert_id: int, **details: Any) -> None:
    try:
        from shared.audit import audit_event

        audit_event(action, module="signatur",
                    details={"zertifikat_id": zert_id, **details})
    except Exception:  # noqa: BLE001
        pass


def erzeuge_haus_ca(db_path: Path, *, name: str, organisation: str = "",
                    common_name: str = "", firmen_id: Optional[int] = None,
                    erstellt_von: str = "", gueltig_tage: int = 1095) -> int:
    """Eine Haus-CA/ein Haus-Siegel erzeugen und ablegen. Gibt die Zertifikats-ID."""
    from datetime import timedelta

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID

    # Ein **Signatur**-Zertifikat, kein Server-Zertifikat: der CN ist
    # menschenlesbar (Leerzeichen erlaubt), nicht ein Hostname — darum hier
    # direkt gebaut und nicht über cert_tools.generate_self_signed (das validiert
    # den CN als Hostname). Key-Usage: digitale Signatur + Nichtabstreitbarkeit.
    cn = (common_name or name).strip()
    attrs = [x509.NameAttribute(NameOID.COMMON_NAME, cn)]
    if organisation:
        attrs.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, organisation))
    subjekt = x509.Name(attrs)
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    jetzt = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(subjekt).issuer_name(subjekt)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(jetzt - timedelta(days=1))
            .not_valid_after(jetzt + timedelta(days=min(max(gueltig_tage, 1), 3650)))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .add_extension(x509.KeyUsage(
                digital_signature=True, content_commitment=True,
                key_encipherment=False, data_encipherment=False,
                key_agreement=False, key_cert_sign=False, crl_sign=False,
                encipher_only=False, decipher_only=False), True)
            .sign(key, hashes.SHA256()))
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    passwort = secrets.token_urlsafe(24).encode("latin-1")
    p12 = pkcs12.serialize_key_and_certificates(
        name.encode("utf-8"), key, cert, None,
        serialization.BestAvailableEncryption(passwort))
    pfad = _speichere_p12(name, p12)
    return _einfuegen(db_path, name=name, typ="haus_ca", cert_pem=cert_pem,
                      p12_pfad=pfad, passwort=passwort, firmen_id=firmen_id,
                      erstellt_von=erstellt_von)


def importiere_p12(db_path: Path, *, name: str, p12: bytes, passwort: bytes,
                   firmen_id: Optional[int] = None,
                   erstellt_von: str = "") -> int:
    """Ein vorhandenes Org-/Personen-Zertifikat (PKCS#12) importieren.

    Falsches Passwort → klare Meldung (``ValueError``), kein 500.
    """
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs12

    try:
        _key, cert, _chain = pkcs12.load_key_and_certificates(p12, passwort)
    except Exception as exc:  # noqa: BLE001 — meist falsches Passwort / kaputte Datei
        raise ValueError(
            "PKCS#12 konnte nicht gelesen werden — Passwort falsch oder Datei "
            f"beschädigt ({type(exc).__name__}).") from exc
    if cert is None:
        raise ValueError("PKCS#12 enthält kein Zertifikat")
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    pfad = _speichere_p12(name, p12)
    return _einfuegen(db_path, name=name, typ="import", cert_pem=cert_pem,
                      p12_pfad=pfad, passwort=passwort, firmen_id=firmen_id,
                      erstellt_von=erstellt_von)


def signer_fuer(db_path: Path, zertifikat_id: int) -> Any:
    """Einen pyHanko-Signer für das Zertifikat laden (Passwort entschlüsselt)."""
    z = _lade_roh(db_path, zertifikat_id)
    if not z:
        raise ValueError(f"Zertifikat {zertifikat_id} nicht gefunden")
    # Ein deaktiviertes Zertifikat signiert nicht — auch nicht, wenn es noch in
    # der Config als AES-Zertifikat steht (#2218).
    if not z.get("aktiv", 1):
        raise ValueError(f"Zertifikat {zertifikat_id} ist deaktiviert")
    from shared.signatur import pades

    passwort = crypto_at_rest.decrypt_field(z["passwort_enc"],
                                            key_env=KEY_ENV).encode("latin-1")
    signer = pades.lade_signer(z["p12_pfad"], passwort)
    # pyHanko gibt bei falscher Passphrase/Datei ``None`` zurück statt zu werfen.
    # Unbemerkt hieße das: AES ist still weg, und niemand erfährt, warum.
    if signer is None:
        raise ValueError(f"Zertifikat {zertifikat_id} nicht ladbar (Datei/Passwort)")
    return signer


def _lade_roh(db_path: Path, zertifikat_id: int) -> Optional[dict[str, Any]]:
    sdb.ensure_db(db_path)
    con = sdb._connect(db_path)
    try:
        r = con.execute("SELECT * FROM signatur_zertifikate WHERE id=?",
                        (zertifikat_id,)).fetchone()
        return dict(r) if r else None
    finally:
        con.close()


def _maskiere(z: dict[str, Any]) -> dict[str, Any]:
    """Für API/Anzeige: **ohne** Passwort, **ohne** p12-Pfad (beides Geheimnis)."""
    d = dict(z)
    d.pop("passwort_enc", None)
    d.pop("p12_pfad", None)
    d["passwort_gesetzt"] = bool(z.get("passwort_enc"))
    # Ehrliche Vertrauensanzeige (#1805): ein Haus-Siegel ist selbst ausgestellt.
    d["selbst_ausgestellt"] = (z.get("typ") == "haus_ca"
                               or z.get("subjekt") == z.get("aussteller"))
    return d


def liste(db_path: Path, *, firmen_id: Optional[int] = None,
          mit_inaktiven: bool = False) -> list[dict[str, Any]]:
    """Zertifikate, maskiert. ``mit_inaktiven`` zeigt auch deaktivierte (Verwaltung)."""
    sdb.ensure_db(db_path)
    con = sdb._connect(db_path)
    try:
        if firmen_id is None and mit_inaktiven:
            rows = con.execute("SELECT * FROM signatur_zertifikate "
                               "ORDER BY id DESC").fetchall()
        elif firmen_id is None:
            rows = con.execute("SELECT * FROM signatur_zertifikate WHERE aktiv=1 "
                               "ORDER BY id DESC").fetchall()
        elif mit_inaktiven:
            rows = con.execute("SELECT * FROM signatur_zertifikate "
                               "WHERE firmen_id=? ORDER BY id DESC",
                               (firmen_id,)).fetchall()
        else:
            rows = con.execute("SELECT * FROM signatur_zertifikate WHERE aktiv=1 "
                               "AND firmen_id=? ORDER BY id DESC",
                               (firmen_id,)).fetchall()
        return [_maskiere(dict(r)) for r in rows]
    finally:
        con.close()


def hole(db_path: Path, zertifikat_id: int) -> Optional[dict[str, Any]]:
    """Ein Zertifikat (maskiert) — auch ein deaktiviertes — oder ``None``.

    :func:`liste` zeigt nur aktive; wer „existiert nicht" von „deaktiviert"
    unterscheiden muss (Config-Prüfung, #2218), braucht diesen Weg.
    """
    z = _lade_roh(db_path, zertifikat_id)
    return _maskiere(z) if z else None


def setze_aktiv(db_path: Path, zertifikat_id: int, aktiv: bool, *,
                akteur: str = "") -> dict[str, Any]:
    """Zertifikat (de)aktivieren (#2217). Ein deaktiviertes signiert nicht mehr.

    Deaktivieren statt löschen: Mit dem Zertifikat signierte Dokumente verweisen
    darauf, und die Prüfkette soll nachvollziehbar bleiben. Reversibel.
    """
    if not _lade_roh(db_path, zertifikat_id):
        raise ValueError(f"Zertifikat {zertifikat_id} nicht gefunden")
    con = sdb._connect(db_path)
    try:
        con.execute("UPDATE signatur_zertifikate SET aktiv=? WHERE id=?",
                    (1 if aktiv else 0, zertifikat_id))
        con.commit()
    finally:
        con.close()
    _audit("signatur.zertifikat." + ("aktiviert" if aktiv else "deaktiviert"),
           zertifikat_id, user_id=akteur)
    return hole(db_path, zertifikat_id) or {}
