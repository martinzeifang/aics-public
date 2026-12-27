"""DocuSign-Adapter — eSignature + EU Qualified Signature (S9, #2196).

DocuSign ist der Anbieter, nach dem der Nutzer ausdrücklich gefragt hat. Eigener
Adapter, weil das **Envelope-Modell** nicht CSC ist — die neutrale Schnittstelle
aus S2 kapselt den Unterschied. eSignature deckt SES/AES; QES läuft über
DocuSigns **EU Qualified Signature** (QTSP-Partner, Identitätsprüfung im Flow).

Status kommt asynchron über **DocuSign Connect** (Webhook, HMAC-signiert) mit
Polling-Fallback (S12). Ein gefälschter Webhook ändert **nichts** (fail-closed).
DocuSign liefert das **fertig signierte** PDF zurück — kein lokales Einbetten.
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
    "created": "vorbereitet",
    "sent": "ausstehend",
    "delivered": "ausstehend",
    "signed": "teil_signiert",
    "completed": "signiert",
    "declined": "abgelehnt",
    "voided": "verworfen",
}


class DocuSignAnbieter(SignaturAnbieter):
    name = "docusign"
    #: Bekannte Endpunkte (#2254); andere Hosts nur über die Egress-Liste.
    BEKANNTE_HOSTS: tuple[str, ...] = ("docusign.net", "docusign.com")
    anzeigename = "DocuSign"
    #: Was ``aus_config`` liest (#2217). ``access_token`` **oder**
    #: ``integration_key`` genügt — deshalb keins von beiden als Pflicht.
    KONFIG_FELDER: tuple[tuple[str, bool, bool], ...] = (
        ("basis_url", False, True),
        ("oauth_basis_url", False, False),
        ("account_id", False, True),
        ("access_token", True, False),
        ("integration_key", True, False),
        ("connect_secret", True, False),
    )

    def __init__(self, *, basis_url: str, account_id: str, access_token: str,
                 connect_secret: str = "", sende: Optional[Callable] = None,
                 token_callback: Optional[Callable] = None) -> None:
        if not basis_url or not account_id:
            raise ValueError("DocuSign braucht basis_url und account_id")
        self._basis = basis_url.rstrip("/")
        self._account = account_id
        self._token = access_token
        self._connect_secret = connect_secret
        self._token_callback = token_callback  # JWT-Grant-Erneuerung (S18)
        from shared.signatur import http as _http

        # #2254: der echte Transport prüft das Ziel; ein injizierter (Tests) nicht.
        self._sende = sende or functools.partial(_http.sende,
                                                 bekannte_hosts=self.BEKANNTE_HOSTS)
        self._erlaubt = [self._basis]

    @classmethod
    def aus_config(cls, name: str = "docusign") -> "DocuSignAnbieter":
        from shared.signatur import konfig

        acfg = konfig.anbieter_config(name)
        if not acfg or not acfg.get("aktiv"):
            raise RuntimeError("DocuSign ist nicht aktiviert")
        if not acfg.get("account_id"):
            raise RuntimeError("DocuSign ohne account_id")
        token = (konfig.geheimnis(name, "access_token")
                 or konfig.geheimnis(name, "integration_key"))
        # Ohne Zugangsdaten nicht „verfügbar" (#2217) — sonst zeigte die
        # Verwaltung „bereit", und der erste Start scheiterte mit 401.
        if not token:
            raise RuntimeError("DocuSign ohne Zugangsdaten "
                               "(Zugriffs-Token oder Integrationsschlüssel)")
        return cls(
            basis_url=acfg.get("basis_url", ""),
            account_id=acfg.get("account_id", ""),
            access_token=token,
            connect_secret=konfig.geheimnis(name, "connect_secret"),
        )

    def faehigkeiten(self) -> Faehigkeiten:
        return Faehigkeiten(
            stufen=frozenset({Stufe.SES, Stufe.AES, Stufe.QES}),
            extern=True, asynchron=True, siegel=True, personensignatur=True,
            laender=frozenset({"DE", "FR", "EU"}),
            trust_listen=frozenset({"EUTL"}),
            anzeigename=self.anzeigename, beschreibung=(
                "DocuSign eSignature (SES/AES) und EU Qualified Signature (QES)."),
        )

    def _call(self, methode: str, pfad: str, *, json: Any = None,
              roh: bool = False) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._token}",
                   "Content-Type": "application/json"}
        url = f"{self._basis}{pfad}"
        return self._sende(methode, url, erlaubte_basis=self._erlaubt,
                           headers=headers, json=json)

    def auftrag_anlegen(self, dokument: bytes, unterzeichner: list[Unterzeichner],
                        *, stufe: Stufe, titel: str = "",
                        **optionen: Any) -> AnbieterAuftrag:
        signers_payload = []
        for i, u in enumerate(unterzeichner or [Unterzeichner(name="Unterzeichner")], 1):
            signers_payload.append({
                "email": u.kennung or optionen.get("email", ""),
                "name": u.name, "recipientId": str(i),
                "routingOrder": str(u.reihenfolge or i),
                "tabs": {"signHereTabs": [{"anchorString": "/sig/",
                                           "anchorUnits": "pixels"}]},
            })
        envelope = {
            "emailSubject": titel or "Signaturanfrage",
            "status": "sent",
            "documents": [{
                "documentBase64": base64.b64encode(dokument).decode("ascii"),
                "name": titel or "Dokument", "fileExtension": "pdf",
                "documentId": "1"}],
            "recipients": {"signers": signers_payload},
        }
        if stufe == Stufe.QES:
            # EU Qualified Signature verlangt eine qualifizierte Identitätsprüfung.
            envelope["recipients"]["signers"][0]["identityVerification"] = {
                "workflowId": optionen.get("qes_workflow_id", "")}
        antwort = self._call("POST",
                             f"/restapi/v2.1/accounts/{self._account}/envelopes",
                             json=envelope)
        body = antwort.get("json") or {}
        env_id = body.get("envelopeId")
        if not env_id:
            raise RuntimeError(f"DocuSign-Envelope ohne envelopeId: HTTP {antwort.get('status')}")
        return AnbieterAuftrag(
            anbieter=self.name, referenz=str(env_id),
            status=_STATUS_MAP.get(str(body.get("status", "sent")), "ausstehend"),
            roh={"envelope_id": env_id})

    def status(self, auftrag: AnbieterAuftrag) -> AnbieterStatus:
        antwort = self._call(
            "GET", f"/restapi/v2.1/accounts/{self._account}/envelopes/{auftrag.referenz}")
        body = antwort.get("json") or {}
        modell = _STATUS_MAP.get(str(body.get("status", "sent")), "ausstehend")
        return AnbieterStatus(status=modell, fertig=modell == "signiert", roh=body)

    def signiertes_dokument(self, auftrag: AnbieterAuftrag) -> bytes:
        antwort = self._call(
            "GET", f"/restapi/v2.1/accounts/{self._account}/envelopes/"
                   f"{auftrag.referenz}/documents/combined")
        # Das kombinierte Dokument kommt als PDF-Bytes (base64 in text, je nach Transport).
        text = antwort.get("text") or ""
        if antwort.get("json") and isinstance(antwort["json"], dict) \
                and antwort["json"].get("documentBase64"):
            return base64.b64decode(antwort["json"]["documentBase64"])
        if text.startswith("%PDF"):
            return text.encode("latin-1")
        raw = antwort.get("raw")
        if isinstance(raw, (bytes, bytearray)):
            return bytes(raw)
        raise RuntimeError("DocuSign: signiertes Dokument nicht abrufbar")

    def abbrechen(self, auftrag: AnbieterAuftrag) -> None:
        self._call("PUT",
                   f"/restapi/v2.1/accounts/{self._account}/envelopes/{auftrag.referenz}",
                   json={"status": "voided",
                         "voidedReason": "Durch die Anwendung abgebrochen"})

    def webhook_pruefen(self, payload: bytes,
                        headers: dict[str, str]) -> Optional[Ereignis]:
        """DocuSign Connect: HMAC-SHA256 über den Rohkörper mit dem Connect-Secret.

        Fail-closed: ohne Secret oder bei falscher Signatur → ``None`` (kein
        Statuswechsel, Lehre #2199). Der Header ``X-DocuSign-Signature-1`` trägt
        die Base64-HMAC.
        """
        if not self._connect_secret:
            return None
        sig = headers.get("X-DocuSign-Signature-1") or headers.get("x-docusign-signature-1")
        if not sig:
            return None
        erwartet = base64.b64encode(
            hmac.new(self._connect_secret.encode("utf-8"), payload,
                     hashlib.sha256).digest()).decode("ascii")
        if not hmac.compare_digest(sig, erwartet):
            return None
        import json as _json

        try:
            body = _json.loads(payload.decode("utf-8"))
        except Exception:  # noqa: BLE001
            return None
        env = (body.get("data") or {}).get("envelopeSummary") or body
        env_id = (body.get("data") or {}).get("envelopeId") or env.get("envelopeId")
        roh_status = str(env.get("status", ""))
        return Ereignis(art="status", referenz=str(env_id or ""),
                        status=_STATUS_MAP.get(roh_status), roh=body)
