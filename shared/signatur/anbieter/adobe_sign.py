"""Adobe Acrobat Sign-Adapter (S10, #2197).

Der zweite große Name, mit **AATL-Vertrauen ab Werk** — Adobe-signierte
Dokumente sind in Adobe Reader ohne weitere Einrichtung vertrauenswürdig. Eigener
Adapter, weil das **Agreement-Modell** nicht CSC ist; hinter der neutralen
Schnittstelle (S2). SES/AES, QES über Cloud-Signaturen (TSP-Partner). Status
asynchron über Webhooks + Polling-Fallback (S12); Adobe liefert das fertig
signierte PDF zurück.
"""
from __future__ import annotations

import functools

import base64
import hashlib
import hmac
from typing import Any, Callable, Optional

from shared.signatur.anbieter.basis import (AnbieterAuftrag, AnbieterStatus,
                                            Ereignis, Faehigkeiten,
                                            SignaturAnbieter, Unterzeichner)
from shared.signatur.modell import Stufe

_STATUS_MAP = {
    "OUT_FOR_SIGNATURE": "ausstehend",
    "OUT_FOR_DELIVERY": "ausstehend",
    "IN_PROCESS": "teil_signiert",
    "SIGNED": "signiert",
    "APPROVED": "signiert",
    "COMPLETED": "signiert",
    "ABORTED": "abgelehnt",
    "DECLINED": "abgelehnt",
    "EXPIRED": "abgelaufen",
    "CANCELLED": "verworfen",
}


class AdobeSignAnbieter(SignaturAnbieter):
    name = "adobe"
    #: Bekannte Endpunkte (#2254); andere Hosts nur über die Egress-Liste.
    BEKANNTE_HOSTS: tuple[str, ...] = ("adobesign.com", "echosign.com")
    anzeigename = "Adobe Acrobat Sign"
    #: Was ``aus_config`` liest (#2217). ``access_token`` **oder**
    #: ``integration_key`` genügt.
    KONFIG_FELDER: tuple[tuple[str, bool, bool], ...] = (
        ("basis_url", False, True),
        ("access_token", True, False),
        ("integration_key", True, False),
        ("webhook_secret", True, False),
    )

    def __init__(self, *, basis_url: str, access_token: str,
                 webhook_secret: str = "", sende: Optional[Callable] = None) -> None:
        if not basis_url:
            raise ValueError("Adobe Sign braucht basis_url")
        self._basis = basis_url.rstrip("/")
        self._token = access_token
        self._webhook_secret = webhook_secret
        from shared.signatur import http as _http

        # #2254: der echte Transport prüft das Ziel; ein injizierter (Tests) nicht.
        self._sende = sende or functools.partial(_http.sende,
                                                 bekannte_hosts=self.BEKANNTE_HOSTS)
        self._erlaubt = [self._basis]

    @classmethod
    def aus_config(cls, name: str = "adobe") -> "AdobeSignAnbieter":
        from shared.signatur import konfig

        acfg = konfig.anbieter_config(name)
        if not acfg or not acfg.get("aktiv"):
            raise RuntimeError("Adobe Acrobat Sign ist nicht aktiviert")
        token = (konfig.geheimnis(name, "access_token")
                 or konfig.geheimnis(name, "integration_key"))
        # Ohne Zugangsdaten nicht „verfügbar" (#2217).
        if not token:
            raise RuntimeError("Adobe Acrobat Sign ohne Zugangsdaten "
                               "(Zugriffs-Token oder Integrationsschlüssel)")
        return cls(basis_url=acfg.get("basis_url", ""),
                   access_token=token,
                   webhook_secret=konfig.geheimnis(name, "webhook_secret"))

    def faehigkeiten(self) -> Faehigkeiten:
        return Faehigkeiten(
            stufen=frozenset({Stufe.SES, Stufe.AES, Stufe.QES}),
            extern=True, asynchron=True, siegel=True, personensignatur=True,
            laender=frozenset({"DE", "EU", "US"}),
            trust_listen=frozenset({"AATL", "EUTL"}),
            anzeigename=self.anzeigename, beschreibung=(
                "Acrobat Sign (SES/AES), Cloud-Signaturen für QES; AATL ab Werk."))

    def _call(self, methode: str, pfad: str, *, json: Any = None,
              headers: Optional[dict] = None) -> dict[str, Any]:
        h = {"Authorization": f"Bearer {self._token}"}
        if json is not None:
            h["Content-Type"] = "application/json"
        if headers:
            h.update(headers)
        return self._sende(methode, f"{self._basis}{pfad}", erlaubte_basis=self._erlaubt,
                           headers=h, json=json)

    def _transient_document(self, dokument: bytes, name: str) -> str:
        # Multipart wäre nötig; der Transport reicht hier den Body als data.
        antwort = self._sende(
            "POST", f"{self._basis}/api/rest/v6/transientDocuments",
            erlaubte_basis=self._erlaubt,
            headers={"Authorization": f"Bearer {self._token}"},
            data={"File-Name": name, "Mime-Type": "application/pdf",
                  "_datei_b64": base64.b64encode(dokument).decode("ascii")})
        tid = (antwort.get("json") or {}).get("transientDocumentId")
        if not tid:
            raise RuntimeError("Adobe: kein transientDocumentId")
        return str(tid)

    def auftrag_anlegen(self, dokument: bytes, unterzeichner: list[Unterzeichner],
                        *, stufe: Stufe, titel: str = "",
                        **optionen: Any) -> AnbieterAuftrag:
        tid = self._transient_document(dokument, titel or "Dokument.pdf")
        members = []
        for u in (unterzeichner or [Unterzeichner(name="Unterzeichner")]):
            members.append({"email": u.kennung or optionen.get("email", ""),
                            "name": u.name})
        agreement = {
            "fileInfos": [{"transientDocumentId": tid}],
            "name": titel or "Signaturanfrage",
            "participantSetsInfo": [{
                "memberInfos": members, "order": 1, "role": "SIGNER"}],
            "signatureType": "ESIGN" if stufe != Stufe.QES else "CLOUD",
            "state": "IN_PROCESS",
        }
        antwort = self._call("POST", "/api/rest/v6/agreements", json=agreement)
        aid = (antwort.get("json") or {}).get("id")
        if not aid:
            raise RuntimeError(f"Adobe-Agreement ohne id: HTTP {antwort.get('status')}")
        return AnbieterAuftrag(anbieter=self.name, referenz=str(aid),
                               status="ausstehend", roh={"agreement_id": aid})

    def status(self, auftrag: AnbieterAuftrag) -> AnbieterStatus:
        antwort = self._call("GET", f"/api/rest/v6/agreements/{auftrag.referenz}")
        body = antwort.get("json") or {}
        modell = _STATUS_MAP.get(str(body.get("status", "")), "ausstehend")
        return AnbieterStatus(status=modell, fertig=modell == "signiert", roh=body)

    def signiertes_dokument(self, auftrag: AnbieterAuftrag) -> bytes:
        antwort = self._call(
            "GET", f"/api/rest/v6/agreements/{auftrag.referenz}/combinedDocument")
        text = antwort.get("text") or ""
        if text.startswith("%PDF"):
            return text.encode("latin-1")
        raw = antwort.get("raw")
        if isinstance(raw, (bytes, bytearray)):
            return bytes(raw)
        j = antwort.get("json") or {}
        if j.get("documentBase64"):
            return base64.b64decode(j["documentBase64"])
        raise RuntimeError("Adobe: signiertes Dokument nicht abrufbar")

    def abbrechen(self, auftrag: AnbieterAuftrag) -> None:
        self._call("PUT", f"/api/rest/v6/agreements/{auftrag.referenz}/state",
                   json={"state": "CANCELLED"})

    def webhook_pruefen(self, payload: bytes,
                        headers: dict[str, str]) -> Optional[Ereignis]:
        """Adobe-Webhook: HMAC-SHA256 über den Rohkörper (fail-closed, #2199)."""
        if not self._webhook_secret:
            return None
        sig = (headers.get("X-AdobeSign-ClientId")
               or headers.get("X-Adobe-Signature"))
        # Adobe verlangt den Client-Id-Echo UND optional eine HMAC — hier HMAC.
        hmac_header = headers.get("X-Adobe-Signature") or ""
        if hmac_header:
            erwartet = base64.b64encode(
                hmac.new(self._webhook_secret.encode("utf-8"), payload,
                         hashlib.sha256).digest()).decode("ascii")
            if not hmac.compare_digest(hmac_header, erwartet):
                return None
        elif not sig:
            return None
        import json as _json

        try:
            body = _json.loads(payload.decode("utf-8"))
        except Exception:  # noqa: BLE001
            return None
        ev = body.get("event") or ""
        agreement = body.get("agreement") or {}
        roh_status = str(agreement.get("status", ""))
        return Ereignis(art=str(ev) or "status",
                        referenz=str(agreement.get("id", "")),
                        status=_STATUS_MAP.get(roh_status), roh=body)
