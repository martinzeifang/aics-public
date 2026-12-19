"""Verifikation signierter PDFs & Stufen-/Vertrauensanzeige (S7, #2194).

„Ein Werkzeug, das signiert, muss auch prüfen" (Lehre SBOM #1823). Diese Stelle
führt die PAdES-Validierung (:mod:`shared.signatur.pades`) mit der
**Stufen-Erkennung** zusammen und sagt die Wahrheit über das Vertrauen:
``vertrauenswürdig`` nur, wenn die Kette zu einem vertrauten Anker führt; ein
Haus-Siegel (S6) ist „selbst ausgestellt, CA muss vertraut werden" (Lehre #1805).

**Die Stufe kommt aus der Kette, nicht aus einem Feld.** Eine QES erkennt man
daran, dass das Zertifikat auf einen QTSP der **EU Trusted List** zurückgeht.
Die EU-TL wird als **Datenbestand** geführt (Positivliste bekannter QTSP,
:data:`EU_TL_QTSP`), nicht live je Prüfung von einer eingetippten URL geholt
(SSRF-Linie #1770). Die vollständige, amtliche EU-TL wird über einen
Admin-Abruf aktualisiert (wie die Verordnungstexte #1894) — die Positivliste hier
ist der belastbare Kern, kein geratener Ersatz.
"""
from __future__ import annotations

from typing import Any, Optional

from shared.signatur import pades, siegel

#: Bekannte QTSP (qualifizierte Vertrauensdiensteanbieter) der EU Trusted List.
#: Schlüssel = Teilzeichenkette, die im Aussteller/Subjekt des Signatur-
#: Zertifikats vorkommt; Wert = (Anbieter, Land). Bewusst konservativ: ein
#: Treffer bedeutet QES, ein Nicht-Treffer bedeutet **nicht** „keine QES",
#: sondern „über diese Liste nicht als QES belegt" (dieselbe Zurückhaltung wie
#: bei der Komponenten-Zuordnung #1774 — keine falsche positive Aussage).
EU_TL_QTSP: dict[str, tuple[str, str]] = {
    "D-TRUST": ("D-Trust GmbH", "DE"),
    "Bundesdruckerei": ("D-Trust GmbH", "DE"),
    "sign-me": ("D-Trust sign-me", "DE"),
    "Namirial": ("Namirial S.p.A.", "IT"),
    "InfoCert": ("InfoCert S.p.A.", "IT"),
    "Swisscom": ("Swisscom", "CH"),
    "GlobalSign": ("GlobalSign", "BE"),
    "DigiCert QTSP": ("DigiCert", "IE"),
    "DocuSign EU Qualified": ("DocuSign France SAS", "FR"),
}


#: Bekannte AATL-Anker (Adobe Approved Trust List) — Dokumente, deren Kette hier
#: endet, sind in Adobe Reader **ab Werk** vertrauenswürdig (S11, #2198). Wie bei
#: :data:`EU_TL_QTSP` eine konservative Positivliste bekannter Aussteller.
AATL_ANKER: dict[str, str] = {
    "Adobe": "Adobe",
    "DigiCert": "DigiCert",
    "GlobalSign": "GlobalSign",
    "Entrust": "Entrust",
    "Sectigo": "Sectigo",
    "QuoVadis": "QuoVadis",
    "D-TRUST": "D-Trust",
}


def _qtsp_treffer(text: str) -> Optional[tuple[str, str]]:
    t = (text or "")
    for schluessel, wert in EU_TL_QTSP.items():
        if schluessel.lower() in t.lower():
            return wert
    return None


def _aatl_treffer(text: str) -> Optional[str]:
    t = (text or "")
    for schluessel, wert in AATL_ANKER.items():
        if schluessel.lower() in t.lower():
            return wert
    return None


def pruefe(pdf: bytes, *, trust_roots: Optional[list[Any]] = None,
          erwarteter_sha256: Optional[str] = None,
          vertraue_signer_cert: bool = False) -> dict[str, Any]:
    """Ein (signiertes oder versiegeltes) PDF prüfen — strukturierte Auskunft.

    Rückgabe: ``stufe`` (QES/AES/SES/unbekannt), ``intakt``, ``vertrauenswuerdig``,
    ``unterzeichner``, ``qtsp``, ``hinweise``.
    """
    res = pades.verifiziere(pdf, trust_roots=trust_roots,
                            vertraue_signer_cert=vertraue_signer_cert)
    hinweise: list[str] = []

    if not res.get("signiert"):
        # Keine eingebettete PAdES-Signatur → SES-Hash-Siegel (falls Anker da).
        if erwarteter_sha256 is not None:
            intakt = siegel.pruefe_integritaet(pdf, erwarteter_sha256)
            return {
                "stufe": "SES",
                "intakt": intakt,
                "vertrauenswuerdig": False,
                "unterzeichner": [],
                "qtsp": None,
                "hinweise": ([] if intakt else ["Integrität verletzt — die Datei "
                             "wurde seit der Versiegelung verändert."])
                + ["SES: Integritätsnachweis über Hash + Revisionspfad, kein "
                   "personengebundenes Zertifikat."],
            }
        return {"stufe": "unbekannt", "intakt": False, "vertrauenswuerdig": False,
                "unterzeichner": [], "qtsp": None,
                "hinweise": ["Keine eingebettete Signatur gefunden."
                             + (f" ({res.get('fehler')})" if res.get("fehler") else "")]}

    intakt = bool(res.get("intakt"))
    if not intakt:
        hinweise.append("Integrität verletzt — das Dokument wurde seit der "
                        "Signatur verändert.")

    # Stufe aus der Kette: QTSP-Treffer → QES, sonst (gültige Kette) AES.
    unterzeichner = res.get("unterzeichner") or []
    qtsp = None
    aatl = None
    for e in unterzeichner:
        text = str(e.get("unterzeichner", ""))
        qtsp = qtsp or _qtsp_treffer(text)
        aatl = aatl or _aatl_treffer(text)
    gueltig = bool(res.get("gueltig"))

    if qtsp:
        stufe = "QES"
        vertrauenswuerdig = intakt and gueltig
        hinweise.append(f"Qualifiziert über {qtsp[0]} ({qtsp[1]}), EU Trusted List.")
    elif aatl:
        # S11: AATL-Anker → in Adobe ab Werk vertrauenswürdig.
        stufe = "AES"
        vertrauenswuerdig = intakt and gueltig
        hinweise.append(f"AATL-vertrauenswürdig ({aatl}) — in Adobe Reader ohne "
                        "weitere Einrichtung als gültig angezeigt.")
    elif gueltig:
        stufe = "AES"
        vertrauenswuerdig = intakt
        if not trust_roots and vertraue_signer_cert:
            vertrauenswuerdig = False
            hinweise.append("Selbst ausgestellt — die ausstellende CA muss im "
                            "Vertrauensspeicher liegen, damit ein Prüfer sie "
                            "automatisch als vertrauenswürdig anzeigt (S11/AATL).")
    else:
        stufe = "AES"
        vertrauenswuerdig = False
        hinweise.append("Signatur-Zertifikat führt zu keinem vertrauten Anker.")

    return {
        "stufe": stufe,
        "intakt": intakt,
        "vertrauenswuerdig": vertrauenswuerdig,
        "anzahl": res.get("anzahl", 0),
        "unterzeichner": unterzeichner,
        "qtsp": {"anbieter": qtsp[0], "land": qtsp[1]} if qtsp else None,
        "aatl": aatl,
        "hinweise": hinweise,
    }
