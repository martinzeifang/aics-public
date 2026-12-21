"""Generischer CSC-API-v2-Adapter — der offene QES-Backbone (S8, #2195).

Der *Cloud Signature Consortium (CSC) API v2* ist der herstellerneutrale
Standard für qualifizierte Fernsignatur. **Ein** Adapter erreicht damit viele
QTSP (D-Trust sign-me, Namirial, InfoCert …) — ein weiterer QTSP ist nur eine
Konfigurationsdatei (z. B. :mod:`shared.signatur.anbieter.dtrust_signme`), kein
neuer Adapter. Das ist der Kern von „so offen wie möglich".

**Datensparsam:** Es wird der **Dokument-Hash** zur Signatur gesendet
(``signatures/signHash``), nicht das ganze Dokument — wichtig bei vertraulichen
Gutachten. Die qualifizierte Signatur wird dann lokal in das PDF eingebettet
(PAdES, external signing).

Der Flow ist **asynchron**: Der Unterzeichner gibt die Signatur beim QTSP frei
(OTP/App). ``auftrag_anlegen`` startet die Autorisierung und liefert die
``signier_url`` bzw. eine Referenz; ``status`` fragt nach; ``signiertes_dokument``
holt die Signatur und bettet sie ein.

Alle HTTP-Aufrufe gehen durch einen **injizierbaren** Transport (Vorgabe
:func:`shared.signatur.http.sende`), damit die Flow-Logik mit Mocks prüfbar ist.
"""
from __future__ import annotations

import functools

import base64
import hashlib
from typing import Any, Callable, Optional

from shared.signatur.anbieter.basis import (AnbieterAuftrag, AnbieterStatus,
                                            Faehigkeiten, SignaturAnbieter,
                                            Unterzeichner)
from shared.signatur.modell import Stufe

#: Abbildung der CSC-Signaturstatus auf die Modell-Zustände (S1).
_STATUS_MAP = {
    "created": "ausstehend",
    "pending": "ausstehend",
    "authorized": "ausstehend",
    "signed": "signiert",
    "completed": "signiert",
    "failed": "fehlgeschlagen",
    "rejected": "abgelehnt",
    "expired": "abgelaufen",
}


class CscAnbieter(SignaturAnbieter):
    """CSC-v2-Fernsignatur. Konkrete QTSP konfigurieren die Unterklassen."""

    name = "csc"
    #: Bekannte Endpunkte (#2254); andere Hosts nur über die Egress-Liste.
    BEKANNTE_HOSTS: tuple[str, ...] = ()
    #: Was ``aus_config`` liest — Schlüssel, geheim, Pflicht (#2217). Die
    #: Verwaltungsoberfläche baut ihre Eingabefelder daraus, statt eine zweite
    #: Liste zu führen; ein Wächter hält beide Seiten zusammen.
    KONFIG_FELDER: tuple[tuple[str, bool, bool], ...] = (
        ("basis_url", False, True),
        ("client_id", False, True),
        ("client_secret", True, True),
        ("scope", False, False),
    )
    #: Anzeigename/Land setzt die Unterklasse (dtrust_signme etc.).
    anzeigename = "CSC-Fernsignatur (QES)"
    laender: frozenset[str] = frozenset()

    def __init__(self, *, basis_url: str, client_id: str, client_secret: str,
                 scope: str = "service", sende: Optional[Callable] = None) -> None:
        if not basis_url:
            raise ValueError("CSC-Anbieter braucht eine basis_url (Positivliste)")
        self._basis = basis_url.rstrip("/")
        self._client_id = client_id
        self._client_secret = client_secret
        self._scope = scope
        from shared.signatur import http as _http

        # #2254: der echte Transport prüft das Ziel; ein injizierter (Tests) nicht.
        self._sende = sende or functools.partial(_http.sende,
                                                 bekannte_hosts=self.BEKANNTE_HOSTS)
        self._erlaubt = [self._basis]

    # ── Fabrik aus der Konfiguration (Registry, S2/S13) ────────────────────
    @classmethod
    def aus_config(cls, name: str = "csc") -> "CscAnbieter":
        from shared.signatur import konfig

        acfg = konfig.anbieter_config(name)
        if not acfg or not acfg.get("aktiv"):
            raise RuntimeError(f"CSC-Anbieter {name!r} ist nicht aktiviert")
        basis = acfg.get("basis_url") or ""
        if not basis:
            raise RuntimeError(f"CSC-Anbieter {name!r} ohne basis_url")
        client_id = konfig.geheimnis(name, "client_id") or acfg.get("client_id", "")
        client_secret = konfig.geheimnis(name, "client_secret")
        # Ohne Zugangsdaten ist der Anbieter nicht „verfügbar" (#2217): sonst
        # zeigte die Verwaltung „bereit", und der erste Start scheiterte am Anbieter.
        if not client_id or not client_secret:
            raise RuntimeError(f"CSC-Anbieter {name!r} ohne Zugangsdaten "
                               "(client_id und client_secret)")
        return cls(
            basis_url=basis,
            client_id=client_id,
            client_secret=client_secret,
            scope=acfg.get("scope", "service"),
        )

    # ── Fähigkeiten ────────────────────────────────────────────────────────
    def faehigkeiten(self) -> Faehigkeiten:
        return Faehigkeiten(
            stufen=frozenset({Stufe.QES, Stufe.AES}),
            extern=True, asynchron=True, siegel=False, personensignatur=True,
            laender=self.laender, trust_listen=frozenset({"EUTL"}),
            formate=frozenset({"pdf"}),
            anzeigename=self.anzeigename,
            beschreibung=("Qualifizierte Fernsignatur über den offenen "
                          "CSC-API-v2-Standard (EU Trusted List)."),
        )

    # ── Interner HTTP-Helfer ────────────────────────────────────────────────
    def _call(self, methode: str, pfad: str, *, token: str = "",
              json: Any = None) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        url = f"{self._basis}{pfad}"
        return self._sende(methode, url, erlaubte_basis=self._erlaubt,
                           headers=headers, json=json)

    def _token(self) -> str:
        antwort = self._call("POST", "/oauth2/token", json={
            "grant_type": "client_credentials",
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "scope": self._scope,
        })
        body = antwort.get("json") or {}
        tok = body.get("access_token")
        if not tok:
            raise RuntimeError(f"CSC-OAuth ohne access_token: HTTP {antwort.get('status')}")
        return str(tok)

    # ── Schnittstelle ────────────────────────────────────────────────────────
    def _cert_der(self, token: str, credential_id: str) -> bytes:
        info = self._call("POST", "/csc/v2/credentials/info", token=token,
                          json={"credentialID": credential_id, "certificates": "single"})
        zerts = ((info.get("json") or {}).get("cert") or {}).get("certificates") or []
        if not zerts:
            raise RuntimeError("credentials/info ohne Zertifikat")
        return base64.b64decode(zerts[0])

    def auftrag_anlegen(self, dokument: bytes, unterzeichner: list[Unterzeichner],
                        *, stufe: Stufe, titel: str = "",
                        **optionen: Any) -> AnbieterAuftrag:
        token = self._token()
        creds = self._call("POST", "/csc/v2/credentials/list", token=token,
                           json={"userID": optionen.get("user_id", "")})
        liste = (creds.get("json") or {}).get("credentialIDs") or []
        if not liste:
            raise RuntimeError("Keine Signatur-Credentials beim QTSP vorhanden")
        credential_id = optionen.get("credential_id") or liste[0]
        cert_der = self._cert_der(token, credential_id)

        # Asynchrone Autorisierung anstoßen (der Unterzeichner gibt beim QTSP
        # frei, OTP/App). Der tatsächliche ByteRange-Hash wird erst beim
        # Einbetten (signHash) gebildet — darum hier hash-agnostisch (numSignatures).
        auth = self._call("POST", "/csc/v2/credentials/authorize", token=token,
                          json={"credentialID": credential_id, "numSignatures": 1})
        abody = auth.get("json") or {}
        return AnbieterAuftrag(
            anbieter=self.name,
            referenz=str(abody.get("transactionId") or credential_id),
            status=_STATUS_MAP.get(str(abody.get("status", "pending")), "ausstehend"),
            signier_url=abody.get("authURL") or auth.get("redirect"),
            roh={"credential_id": credential_id, "token": token,
                 "sad": abody.get("SAD", ""), "cert_der": cert_der,
                 "original": dokument},
        )

    def status(self, auftrag: AnbieterAuftrag) -> AnbieterStatus:
        token = auftrag.roh.get("token") or self._token()
        antwort = self._call("POST", "/csc/v2/signatures/status", token=token,
                            json={"transactionId": auftrag.referenz})
        body = antwort.get("json") or {}
        roh_status = str(body.get("status", "pending"))
        modell = _STATUS_MAP.get(roh_status, "ausstehend")
        return AnbieterStatus(status=modell, fertig=modell == "signiert", roh=body)

    def signiertes_dokument(self, auftrag: AnbieterAuftrag) -> bytes:
        """PAdES-Signatur einbetten — der QTSP signiert je ByteRange-Hash (signHash).

        pyHanko bereitet das PDF vor und liefert den zu signierenden Datenblock;
        der Callback bildet dessen Hash und schickt ihn an ``signatures/signHash``.
        So verlässt nur der Hash das Haus (datensparsam), der Schlüssel bleibt
        beim QTSP.
        """
        original = auftrag.roh.get("original")
        if not isinstance(original, (bytes, bytearray)):
            raise ValueError("Original-PDF fehlt im Auftrag (roh['original'])")
        cert_der = auftrag.roh.get("cert_der")
        if not cert_der:
            raise ValueError("QTSP-Zertifikat fehlt im Auftrag (roh['cert_der'])")
        token = auftrag.roh.get("token") or self._token()

        def _cb(data: bytes, digest_algorithm: str, dry_run: bool = False) -> bytes:
            h = hashlib.new(digest_algorithm, data).digest()
            sig = self._call("POST", "/csc/v2/signatures/signHash", token=token, json={
                "credentialID": auftrag.roh.get("credential_id"),
                "SAD": auftrag.roh.get("sad", ""),
                "hash": [base64.b64encode(h).decode("ascii")],
                "signAlgo": "1.2.840.113549.1.1.11",
            })
            werte = (sig.get("json") or {}).get("signatures") or []
            if not werte:
                raise RuntimeError("signHash ohne Signaturwert")
            return base64.b64decode(werte[0])

        from shared.signatur import pades

        return pades.externe_signatur(bytes(original), cert_der=cert_der,
                                      sign_callback=_cb, grund="QES (Fernsignatur)")

    # CSC/sign-me arbeitet mit Polling, nicht mit Webhooks.
    def webhook_pruefen(self, payload: bytes, headers: dict[str, str]):
        return None
