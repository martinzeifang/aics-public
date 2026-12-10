"""Konfiguration der Signatur-Anbieter (S13, #2200).

Der Kunde wählt seinen Anbieter — global je Stufe und, wo nötig, je Mandant.
``signatur.config.json`` hält den Default-Anbieter je Stufe, die Anbieter-Liste
mit **Basis-URLs** (Positivliste für die SSRF-Härtung aus S12) und den
**verschlüsselten** Zugangsdaten. Ein Per-Firma-Override (Muster Vorlagen je
Firma #1778) greift **vor** dem globalen Default.

Zugangsdaten stehen at-rest verschlüsselt (Muster #1174/#2001) und erscheinen in
**keiner** API-Antwort im Klartext. Die Auswahl selbst ist fähigkeits-getrieben
(S2): welche Anbieter eine Stufe können, sagt die Registry — hier liegen nur die
**Entscheidung** des Kunden und die Zugangsdaten.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from shared import crypto_at_rest
from shared.config_io import module_config_path

#: Neben der Suite-Konfiguration (#1721), im Container also ``/app/data/``.
#: Bis 8.9.0-beta.5 stand hier ``Path("signatur.config.json")`` — CWD-relativ,
#: im gehärteten Container (``/app`` read-only, #1948) nie schreibbar: **jedes**
#: Speichern der Signatur-Einrichtung endete in ``OSError: Read-only file
#: system`` (HTTP 500). Lokal fiel das nicht auf, weil das Arbeitsverzeichnis
#: dort beschreibbar ist (#2222).
CONFIG_PFAD = module_config_path("signatur.config.json")
KEY_ENV = "JWT_SECRET_KEY"

#: Feldnamen, die als Geheimnis gelten (verschlüsselt + maskiert).
SENSITIVE_FELDER: frozenset[str] = frozenset({
    "client_secret", "integration_key", "integrator_key", "private_key",
    "rsa_private_key", "api_key", "secret", "webhook_secret", "passwort",
    "access_token", "refresh_token", "connect_secret",
})

DEFAULT: dict[str, Any] = {
    "default_anbieter": {"SES": "lokal", "AES": "lokal", "QES": "dtrust_signme"},
    "anbieter": {
        "dtrust_signme": {"basis_url": "https://api.sign-me.de", "aktiv": False},
        "docusign": {"basis_url": "https://demo.docusign.net", "aktiv": False,
                     "oauth_basis_url": "https://account-d.docusign.com"},
        "adobe": {"basis_url": "https://api.eu1.adobesign.com", "aktiv": False},
    },
    # {firmen_id(str): {stufe: anbieter}}
    "firma_override": {},
}


def lade(pfad: Path = CONFIG_PFAD) -> dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT))  # tiefe Kopie
    if Path(pfad).exists():
        try:
            geladen = json.loads(Path(pfad).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 — eine kaputte Datei darf nicht crashen
            geladen = {}
        _merge(cfg, geladen)
    return cfg


def _merge(ziel: dict[str, Any], quelle: dict[str, Any]) -> None:
    for k, v in (quelle or {}).items():
        if isinstance(v, dict) and isinstance(ziel.get(k), dict):
            _merge(ziel[k], v)
        else:
            ziel[k] = v


def _verschluessle_geheimnisse(cfg: dict[str, Any]) -> None:
    for name, acfg in (cfg.get("anbieter") or {}).items():
        if not isinstance(acfg, dict):
            continue
        for feld, wert in list(acfg.items()):
            if feld in SENSITIVE_FELDER and wert and isinstance(wert, str):
                if not crypto_at_rest.is_encrypted_field(wert):
                    acfg[feld] = crypto_at_rest.encrypt_field(wert, key_env=KEY_ENV)


def speichere(cfg: dict[str, Any], pfad: Path = CONFIG_PFAD) -> None:
    """Config schreiben — Geheimnisfelder werden vorher verschlüsselt."""
    _verschluessle_geheimnisse(cfg)
    Path(pfad).write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                          encoding="utf-8")


def default_anbieter(stufe: str, *, firmen_id: Optional[int] = None,
                     cfg: Optional[dict[str, Any]] = None) -> str:
    """Welcher Anbieter gilt für diese Stufe (Per-Firma-Override vor Default)?"""
    cfg = cfg or lade()
    if firmen_id is not None:
        ov = (cfg.get("firma_override") or {}).get(str(firmen_id)) or {}
        if ov.get(stufe):
            return str(ov[stufe])
    return str((cfg.get("default_anbieter") or {}).get(stufe) or "lokal")


def anbieter_config(name: str, *, cfg: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    cfg = cfg or lade()
    return dict((cfg.get("anbieter") or {}).get(name) or {})


def geheimnis(name: str, feld: str, *, cfg: Optional[dict[str, Any]] = None) -> str:
    """Ein entschlüsseltes Geheimnisfeld eines Anbieters (für den Adapter)."""
    wert = anbieter_config(name, cfg=cfg).get(feld) or ""
    if wert and crypto_at_rest.is_encrypted_field(wert):
        return crypto_at_rest.decrypt_field(wert, key_env=KEY_ENV)
    return str(wert)


def basis_urls(cfg: Optional[dict[str, Any]] = None) -> list[str]:
    """Positivliste aller konfigurierten Anbieter-Basis-URLs (SSRF, S12)."""
    cfg = cfg or lade()
    urls: list[str] = []
    for acfg in (cfg.get("anbieter") or {}).values():
        if isinstance(acfg, dict):
            for feld in ("basis_url", "oauth_basis_url"):
                if acfg.get(feld):
                    urls.append(str(acfg[feld]))
    return urls


def maskiere(cfg: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Für API/Anzeige: Geheimnisfelder durch ``***`` + ``<feld>_gesetzt`` ersetzen."""
    cfg = json.loads(json.dumps(cfg or lade()))
    for acfg in (cfg.get("anbieter") or {}).values():
        if not isinstance(acfg, dict):
            continue
        for feld in list(acfg.keys()):
            if feld in SENSITIVE_FELDER:
                gesetzt = bool(acfg.get(feld))
                acfg[feld] = "***" if gesetzt else ""
                acfg[f"{feld}_gesetzt"] = gesetzt
    return cfg


def egress_erlaubt(name: str, *, cfg: Optional[dict[str, Any]] = None) -> bool:
    """Ist der Datenausgang an diesen externen Anbieter freigeschaltet? (S3)"""
    return bool(anbieter_config(name, cfg=cfg).get("egress_erlaubt"))
