"""Einstiegspunkt für Fachmodule in die Unterschrift (S14/S15, #2201/#2202).

Ein Fachmodul (Gutachten §130a ZPO, CRA EU-Konformitätserklärung, DSGVO-
Jahresbericht, Berichts-Center) erzeugt ein PDF und will es unterschreiben
lassen. Statt die Signatur-Interna zu kennen, ruft es **eine** Funktion:
:func:`vorgang_aus_pdf`. Sie legt den Signaturvorgang an, legt das Original ins
Archiv und wählt den Anbieter nach Stufe/Mandant (S13). Von da an läuft alles
über das gemeinsame REST/Frontend (S5/S16).

So bleibt die Zuordnung (welches Dokument welchen Vorgang hat) an **einer**
Stelle, und ein neues Fachmodul braucht keinen eigenen Signatur-Code.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from shared.signatur import archiv, db as sdb, konfig
from shared.signatur.modell import Stufe

#: Empfohlene Stufe je Dokumentart (S17). Ein Gerichtsgutachten braucht QES
#: (§130a ZPO, rechtlich der Unterschrift gleichgestellt); interne Nachweise SES.
STUFE_EMPFEHLUNG: dict[str, Stufe] = {
    "gerichtsgutachten": Stufe.QES,
    "privatgutachten": Stufe.AES,
    "eu_konformitaetserklaerung": Stufe.AES,
    "dsgvo_jahresbericht": Stufe.AES,
    "bericht": Stufe.SES,
}


def empfohlene_stufe(dokumentart: str) -> str:
    return STUFE_EMPFEHLUNG.get(dokumentart, Stufe.SES).value


def vorgang_aus_pdf(*, herkunft_modul: str, projekt_name: str, titel: str,
                    pdf: bytes, stufe: Optional[str] = None,
                    dokumentart: str = "", firmen_id: Optional[int] = None,
                    herkunft_id: str = "", erstellt_von: str = "",
                    anbieter: Optional[str] = None,
                    db_path: Path = sdb.DB_PATH) -> int:
    """Einen Signaturvorgang aus einem fertigen PDF eines Fachmoduls anlegen.

    Gibt die Vorgangs-ID. ``stufe`` ergibt sich aus der Dokumentart, wenn nicht
    angegeben; der Anbieter aus der Konfiguration (Per-Firma-Override vor Default).
    """
    gewaehlte_stufe = (stufe or empfohlene_stufe(dokumentart) if dokumentart
                       else (stufe or "SES"))
    name = anbieter or konfig.default_anbieter(gewaehlte_stufe, firmen_id=firmen_id)
    dok_id = sdb.erstelle_dokument(
        db_path, herkunft_modul=herkunft_modul,
        original_sha256=archiv.sha256(pdf), stufe=gewaehlte_stufe,
        projekt_name=projekt_name, firmen_id=firmen_id, titel=titel,
        herkunft_id=herkunft_id, anbieter=name, erstellt_von=erstellt_von)
    pfad, _ = archiv.speichere(projekt_name, dok_id, pdf, suffix="orig.pdf")
    sdb.aktualisiere_dokument(db_path, dok_id, {"storage_pfad": pfad})
    return dok_id


def vorgaenge_fuer(herkunft_modul: str, herkunft_id: str,
                   db_path: Path = sdb.DB_PATH) -> list:
    """Alle Signaturvorgänge zu einem Fach-Artefakt (für die Anzeige im Modul)."""
    return [v for v in sdb.liste_dokumente(db_path, herkunft_modul=herkunft_modul)
            if str(v.get("herkunft_id") or "") == str(herkunft_id)]
