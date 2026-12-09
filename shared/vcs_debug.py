"""Ausführliche Verbindungsdiagnose für die VCS-Anbindung (GitHub/GitLab) — #2153.

Ein Verbindungstest, der **möglichst viel sichtbar macht**: aufgelöstes Ziel,
DNS, TLS-Zertifikat (Herkunft/Aussteller/Gültigkeit — zeigt Let's Encrypt vs.
self-signed), HTTP-Status, **Response-Header** (``Server``/``Via``/
``WWW-Authenticate``/``X-*`` verraten einen Reverse-Proxy oder eine WAF, die
*vor* dem eigentlichen Dienst sitzt), Redirect-Kette, Body-Auszug und im
Fehlerfall die genaue Ausnahmeklasse. Geheimnisse (Authorization/PRIVATE-TOKEN)
werden in der Ausgabe maskiert.

Das Ergebnis ist ein JSON-serialisierbares Dict und wird 1:1 an das Frontend
zurückgegeben, damit der Bearbeiter beim Kunden genau sieht, *wo* es klemmt —
statt zu raten.
"""

from __future__ import annotations

import socket
import ssl
import time
from typing import Any
from urllib.parse import urlparse

# Response-Header, die eine vorgeschaltete Schicht (Proxy/WAF/Gateway) verraten
# und daher besonders interessant sind — werden hervorgehoben.
_INTERESSANTE_HEADER = [
    "server", "via", "x-powered-by", "www-authenticate", "location",
    "x-request-id", "x-gitlab-meta", "x-runtime", "cf-ray", "x-cache",
    "x-served-by", "x-proxy", "content-type", "retry-after",
]

_GEHEIM_HEADER = {"authorization", "private-token", "x-api-key", "cookie"}


def _maskiere_header(h: dict[str, str]) -> dict[str, str]:
    out = {}
    for k, v in (h or {}).items():
        out[k] = "***" if k.lower() in _GEHEIM_HEADER else v
    return out


def _tls_zertifikat(host: str, port: int, steps: list[str]) -> dict[str, Any] | None:
    """Zertifikat der Gegenstelle abrufen (ohne Prüfung, nur zur Anzeige), damit
    man Aussteller (z. B. „Let's Encrypt" vs. selbstsigniert) und Laufzeit sieht."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((host, port), timeout=10) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                der = ssock.getpeercert(binary_form=True)
        # getpeercert() ist bei CERT_NONE leer — das DER-Zertifikat aber nicht.
        # Mit cryptography parsen, damit Aussteller (z. B. „Let's Encrypt" vs.
        # selbstsigniert) und Laufzeit zuverlässig sichtbar werden.
        info: dict[str, Any] = {"cert_vorhanden": bool(der)}
        try:
            from cryptography import x509
            cert = x509.load_der_x509_certificate(der)

            def _cn(name) -> str:
                try:
                    from cryptography.x509.oid import NameOID
                    attrs = name.get_attributes_for_oid(NameOID.COMMON_NAME)
                    if attrs:
                        return attrs[0].value
                except Exception:
                    pass
                return name.rfc4514_string()

            def _org(name) -> str:
                try:
                    from cryptography.x509.oid import NameOID
                    attrs = name.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
                    if attrs:
                        return attrs[0].value
                except Exception:
                    pass
                return _cn(name)

            info["subject"] = _cn(cert.subject)
            info["issuer_org"] = _org(cert.issuer)
            info["issuer_cn"] = _cn(cert.issuer)
            info["not_after"] = cert.not_valid_after_utc.isoformat()
            info["selbstsigniert"] = (cert.subject == cert.issuer)
            try:
                san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
                info["san"] = san.value.get_values_for_type(x509.DNSName)
            except Exception:
                info["san"] = []
        except Exception as e:  # noqa: BLE001 — cryptography fehlt o. Parsefehler
            info["issuer_org"] = "(nicht parsebar)"
            info["parse_fehler"] = f"{type(e).__name__}: {e}"
        steps.append(f"TLS: Zertifikat erhalten, Aussteller={info.get('issuer_org')!r}, "
                     f"gültig bis {info.get('not_after')}"
                     + (" (SELBSTSIGNIERT)" if info.get("selbstsigniert") else ""))
        return info
    except Exception as e:  # noqa: BLE001
        steps.append(f"TLS: Zertifikat konnte nicht gelesen werden ({type(e).__name__}: {e})")
        return {"fehler": f"{type(e).__name__}: {e}"}


def diagnose(url: str, headers: dict[str, str] | None = None, *,
             verify: Any = True, method: str = "GET", timeout: int = 15,
             body_max: int = 600) -> dict[str, Any]:
    """Eine HTTP-Anfrage mit voller Diagnose ausführen. Erzeugt KEINE Seiteneffekte
    beim Dienst, solange ``method='GET'`` ist."""
    import requests

    steps: list[str] = []
    ergebnis: dict[str, Any] = {"ok": False, "url": url, "method": method,
                                "verify": (verify if isinstance(verify, bool) else "CA-Datei"),
                                "steps": steps, "gesendete_header": _maskiere_header(headers or {})}

    pu = urlparse(url)
    host = pu.hostname or ""
    port = pu.port or (443 if pu.scheme == "https" else 80)
    ergebnis["ziel"] = {"scheme": pu.scheme, "host": host, "port": port, "pfad": pu.path}
    steps.append(f"Ziel: {method} {url}")

    # 1) DNS
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
        ips = sorted({ai[4][0] for ai in infos})
        ergebnis["dns"] = ips
        steps.append(f"DNS: {host} → {', '.join(ips)}")
    except Exception as e:  # noqa: BLE001
        ergebnis["dns"] = {"fehler": f"{type(e).__name__}: {e}"}
        steps.append(f"DNS: FEHLER — {type(e).__name__}: {e}")
        ergebnis["diagnose"] = "DNS-Auflösung fehlgeschlagen — Name/Netz prüfen."
        return ergebnis

    # 2) TLS-Zertifikat (nur bei https, nur zur Anzeige)
    if pu.scheme == "https":
        ergebnis["tls"] = _tls_zertifikat(host, port, steps)

    # 3) Die eigentliche Anfrage, wie die App sie macht (mit dem echten verify)
    t0 = time.monotonic()
    try:
        r = requests.request(method, url, headers=headers or {}, timeout=timeout,
                             verify=verify, allow_redirects=True)
    except requests.exceptions.SSLError as e:
        steps.append(f"TLS-Handshake SCHEITERTE: {e}")
        ergebnis["fehler"] = {"klasse": "SSLError", "text": str(e)[:400]}
        ergebnis["diagnose"] = ("Zertifikatsprüfung fehlgeschlagen. Bei öffentlicher CA "
                                "(z. B. Let's Encrypt) sollte das nicht passieren — dann "
                                "fehlt der CA-Bundle im Container. Bei interner CA die CA "
                                "hinterlegen (Feld CA-Zertifikat) oder Prüfung abschalten.")
        return ergebnis
    except requests.exceptions.ConnectTimeout as e:
        ergebnis["fehler"] = {"klasse": "ConnectTimeout", "text": str(e)[:300]}
        ergebnis["diagnose"] = "Verbindungs-Timeout — Firewall/Routing zwischen App und Ziel."
        steps.append("Verbindung: TIMEOUT")
        return ergebnis
    except requests.exceptions.ConnectionError as e:
        ergebnis["fehler"] = {"klasse": "ConnectionError", "text": str(e)[:300]}
        ergebnis["diagnose"] = "Verbindung abgewiesen/unterbrochen — Port/Proxy/Firewall prüfen."
        steps.append("Verbindung: FEHLER")
        return ergebnis
    except requests.RequestException as e:
        ergebnis["fehler"] = {"klasse": type(e).__name__, "text": str(e)[:300]}
        steps.append(f"Anfrage: FEHLER — {type(e).__name__}")
        return ergebnis

    elapsed = int((time.monotonic() - t0) * 1000)
    ergebnis["status"] = r.status_code
    ergebnis["reason"] = r.reason
    ergebnis["elapsed_ms"] = elapsed
    steps.append(f"HTTP {r.status_code} {r.reason} in {elapsed} ms")

    # Redirect-Kette (zeigt, wenn ein Login-/Proxy-Portal dazwischenfunkt)
    if r.history:
        kette = [{"status": h.status_code, "location": h.headers.get("Location")} for h in r.history]
        ergebnis["redirects"] = kette
        steps.append("Redirects: " + " → ".join(f"{h['status']}→{h['location']}" for h in kette))

    # Response-Header: erst die verräterischen, dann alle
    resp_headers = {k: v for k, v in r.headers.items()}
    ergebnis["response_header"] = resp_headers
    hervor = {k: resp_headers[k] for k in resp_headers if k.lower() in _INTERESSANTE_HEADER}
    if hervor:
        steps.append("Auffällige Header: " + ", ".join(f"{k}: {v}" for k, v in hervor.items()))

    body = (r.text or "")[:body_max]
    ergebnis["body_auszug"] = body

    # Deutung
    srv = (r.headers.get("Server") or "").lower()
    if r.status_code == 200:
        ergebnis["ok"] = True
        ergebnis["diagnose"] = "Verbindung und Authentifizierung erfolgreich."
    elif r.status_code == 401:
        hinweis = ""
        if "gitlab" not in srv and r.headers.get("WWW-Authenticate"):
            hinweis = (" Achtung: `WWW-Authenticate` gesetzt und `Server` nennt nicht GitLab — "
                       "die 401 kommt vermutlich von einem vorgeschalteten Proxy/Portal, "
                       "nicht von GitLab selbst.")
        ergebnis["diagnose"] = ("Authentifizierung abgelehnt (401). Token ungültig/abgelaufen, "
                                "falscher Scope (GitLab braucht `api`) oder falsche Instanz." + hinweis)
    elif r.status_code == 404:
        ergebnis["diagnose"] = ("404 — Projektpfad/Instanz prüfen. Bei einer unerwarteten "
                                "HTML-Antwort steht hier evtl. eine Portal-/Parkseite statt der API.")
    else:
        ergebnis["diagnose"] = f"Unerwarteter Status {r.status_code}."
    return ergebnis
