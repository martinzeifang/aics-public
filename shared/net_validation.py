"""Network safety validation helpers.

Risk #199 mitigation (local LLM):
- prevent accidental usage of non-local Ollama endpoints unless explicitly allowed.

#741 (WP-08, SSRF / OWASP A10):
- validate every outbound URL before fetching (block loopback / RFC1918 /
  link-local / reserved / cloud-metadata 169.254.169.254 etc.)
- re-validate on EVERY redirect hop (no DNS-rebinding via redirect)
- cloud LLM base-url against a provider allowlist
"""

from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urljoin, urlparse


class SSRFError(ValueError):
    """Raised when an outbound URL targets a forbidden / private destination."""


# Erlaubte Schemata für ausgehende Web-Requests (Crawler/Fetch).
_ALLOWED_URL_SCHEMES = frozenset({"http", "https"})

# Provider-Allowlist für Cloud-LLM-Base-URLs (#741). Nur diese Hosts (oder
# Subdomains davon) dürfen als Cloud-Endpoint konfiguriert werden.
_CLOUD_LLM_HOST_ALLOWLIST = frozenset({
    "api.openai.com",
    "api.anthropic.com",
    "api.mistral.ai",
    "generativelanguage.googleapis.com",
    "api.groq.com",
    "openrouter.ai",
})


def is_loopback_host(host: str) -> bool:
    h = (host or "").strip().lower()
    if h in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    return ip.is_loopback


def _onprem_allowed_hosts(extra: "list[str] | None" = None) -> set[str]:
    """Explizite Host-Allowlist für den lokalen LLM-Provider (#1691 Teil B).

    Erlaubt neben Loopback genau die benannten internen Hosts (z. B. den
    Ollama-Sidecar ``ollama``) — ein *gezielter* Ersatz für das pauschale
    ``AICS_ALLOW_NONLOCAL_LLM=1``, das jeden Nicht-Loopback-Host zuließ.
    Quelle: Env ``AICS_ONPREM_LLM_HOSTS`` (kommagetrennt) + optional ``extra``.
    """
    hosts = {h.strip().lower() for h in (extra or []) if h and h.strip()}
    env = os.environ.get("AICS_ONPREM_LLM_HOSTS", "")
    hosts |= {h.strip().lower() for h in env.split(",") if h.strip()}
    return hosts


def enforce_loopback_base_url(
    base_url: str,
    *,
    context: str,
    allow_nonlocal: bool = False,
    allowed_hosts: "list[str] | None" = None,
) -> None:
    """Raise ValueError if base_url is not loopback / not on the on-prem allowlist.

    #1691 Teil B: Statt pauschal jeden Nicht-Loopback-Host über
    ``AICS_ALLOW_NONLOCAL_LLM`` zu erlauben, wird zusätzlich eine explizite
    Host-Allowlist (``AICS_ONPREM_LLM_HOSTS`` + ``allowed_hosts``) unterstützt —
    so bleibt der Ollama-Sidecar (``ollama``) erreichbar, ohne Egress an beliebige
    interne Hosts zu öffnen (sichere Standardkonfiguration).
    """
    allow_env = os.environ.get("AICS_ALLOW_NONLOCAL_LLM", "").strip().lower() in {"1", "true", "yes", "on"}
    if allow_nonlocal or allow_env:
        return

    u = urlparse((base_url or "").strip())
    host = (u.hostname or "").strip()
    if not host:
        raise ValueError(f"Ungültige LLM Base-URL ({context}): {base_url!r}")
    if is_loopback_host(host):
        return
    if host.lower() in _onprem_allowed_hosts(allowed_hosts):
        return
    raise ValueError(
        "Lokales LLM darf standardmäßig nur über Loopback (localhost/127.0.0.1) "
        "oder einen explizit erlaubten On-Prem-Host erreichbar sein.\n"
        f"Kontext: {context}\nURL: {base_url}\n\n"
        "Erlaubte Hosts gezielt freigeben (empfohlen):\n"
        "- Env: AICS_ONPREM_LLM_HOSTS=ollama (kommagetrennt)\n"
        "oder — weniger restriktiv — jeden Nicht-Loopback-Host zulassen:\n"
        "- Config: allow_nonlocal_base_url=true (pro Provider) oder\n"
        "- Env: AICS_ALLOW_NONLOCAL_LLM=1"
    )


# ============================================================
# SSRF-Schutz für ausgehende Web-Requests (#741 / OWASP A10)
# ============================================================

def _ip_is_forbidden(ip: ipaddress._BaseAddress) -> bool:
    """True, wenn die IP auf ein nicht-öffentliches/reserviertes Ziel zeigt.

    Deckt Loopback (127/8, ::1), private (RFC1918, fc00::/7), Link-Local
    (169.254/16 inkl. Cloud-Metadata 169.254.169.254, fe80::/10), Multicast,
    reservierte und 'unspecified' (0.0.0.0/::) Adressen ab.
    """
    # IPv4-mapped IPv6 (::ffff:a.b.c.d) auf die eingebettete IPv4 reduzieren.
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _resolve_host_ips(host: str) -> list[ipaddress._BaseAddress]:
    """Alle A/AAAA-Records eines Hosts auflösen. Leere Liste bei Fehler."""
    # Host kann bereits eine IP sein → direkt parsen (kein DNS).
    try:
        return [ipaddress.ip_address(host)]
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError):
        return []
    ips: list[ipaddress._BaseAddress] = []
    for info in infos:
        addr = info[4][0]
        # IPv6-Scope-ID (z.B. 'fe80::1%eth0') abschneiden.
        addr = addr.split("%")[0]
        try:
            ips.append(ipaddress.ip_address(addr))
        except ValueError:
            continue
    return ips


def _load_egress_allowlist() -> tuple[set[str], list]:
    """Admin-konfigurierte Egress-Allowlist aus der Config (#2160).

    `integrations.egress_allowlist` ist eine Liste von Einträgen, jeweils ein
    Hostname/-Suffix (`gitlab.firma.de`, `*.firma.de`) ODER eine IP/CIDR
    (`10.233.230.12`, `10.233.230.0/24`). Bewusst **ohne** Cache: Diese Prüfung
    läuft nur bei expliziten Integrationsaktionen (Test/Sync/Scan), und ein Cache
    wäre über mehrere gunicorn-Worker hinweg nach einer Änderung stale.
    """
    hosts: set[str] = set()
    nets: list = []
    try:
        from ai_compliance_suite.config import load_config
        entries = ((load_config().get("integrations") or {}).get("egress_allowlist") or [])
    except Exception:
        entries = []
    for entry in entries:
        s = str(entry or "").strip().lower()
        if not s:
            continue
        try:
            nets.append(ipaddress.ip_network(s, strict=False))
        except ValueError:
            hosts.add(s.lstrip("*."))  # '*.firma.de' / '.firma.de' → 'firma.de' (Suffix)
    return hosts, nets


def _host_allowlisted(host: str, hosts: set[str]) -> bool:
    h = (host or "").strip().lower()
    return any(h == a or h.endswith("." + a) for a in hosts)


def _ip_in_networks(ip, nets) -> bool:
    return any(ip in n for n in nets)


def validate_outbound_url(url: str, *, allow_private: bool = False) -> str:
    """Validiert eine URL für einen ausgehenden Request (SSRF-Schutz, #741).

    Prüft Schema (nur http/https), löst den Host per DNS auf und lehnt ab,
    sobald *irgendeine* aufgelöste IP auf ein privates/reserviertes/loopback/
    link-local-Ziel (inkl. 169.254.169.254 Cloud-Metadata) zeigt.

    ``allow_private=True`` (#2158): Nur Schema/Host prüfen, den Privat-/Reserviert-
    Riegel **überspringen**. Für **admin-konfigurierte** Ziele gedacht (z. B. ein
    on-prem-GitLab unter einer RFC1918-Adresse): Die repo-config wird mit
    Schreibrecht gesetzt, und der Schreib-/Anlage-Pfad prüft ``base_url`` ohnehin
    nicht — ohne diese Option wäre das Lesen/Sync strenger als das Schreiben und
    on-prem-GitLab unbenutzbar. Nicht für frei im Request getippte URLs verwenden.

    Returns die normalisierte URL; raises SSRFError bei Verstoß.
    """
    u = urlparse((url or "").strip())
    if u.scheme.lower() not in _ALLOWED_URL_SCHEMES:
        raise SSRFError(f"Nicht erlaubtes URL-Schema: {u.scheme!r} (nur http/https)")
    host = (u.hostname or "").strip()
    if not host:
        raise SSRFError(f"URL ohne Host: {url!r}")

    if allow_private:
        return u.geturl()

    ips = _resolve_host_ips(host)
    if not ips:
        raise SSRFError(f"Host nicht auflösbar oder ungültig: {host!r}")
    # #2160: admin-konfigurierte Egress-Allowlist — ein sonst verbotenes internes
    # Ziel ist erlaubt, wenn der Host oder die aufgelöste IP ausdrücklich gelistet
    # ist. Für alles andere bleibt der SSRF-Riegel scharf.
    _hosts, _nets = _load_egress_allowlist()
    host_ok = _host_allowlisted(host, _hosts)
    for ip in ips:
        if _ip_is_forbidden(ip):
            if host_ok or _ip_in_networks(ip, _nets):
                continue
            raise SSRFError(
                f"Ziel-Adresse nicht erlaubt (privat/reserviert/Loopback/"
                f"Link-Local): {host} → {ip}. Falls das ein legitimes internes "
                f"Ziel ist, in Einstellungen → „Erlaubte Ziele (Egress)\" eintragen."
            )
    return u.geturl()


# HTTP-Statuscodes, bei denen requests einem Location-Header folgen würde.
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})


def safe_get(url: str, *, max_redirects: int = 5, allow_private: bool = False, **kwargs):
    """SSRF-sicherer Ersatz für requests.get mit manueller Redirect-Kette.

    Validiert die Start-URL UND jeden Redirect-Hop neu (DNS-Rebinding-/
    Redirect-zu-intern-Schutz). ``allow_redirects`` wird ignoriert — die
    Umleitung wird hier kontrolliert nachverfolgt.

    ``allow_private=True`` (#2158): für admin-konfigurierte Ziele (on-prem GitLab
    unter privater Adresse) — siehe :func:`validate_outbound_url`.
    """
    import requests  # lokal, damit das Modul ohne requests importierbar bleibt

    kwargs.pop("allow_redirects", None)
    current = validate_outbound_url(url, allow_private=allow_private)
    resp = None
    for _ in range(max_redirects + 1):
        resp = requests.get(current, allow_redirects=False, **kwargs)
        if resp.status_code in _REDIRECT_CODES and resp.headers.get("Location"):
            nxt = urljoin(current, resp.headers["Location"])
            current = validate_outbound_url(nxt, allow_private=allow_private)  # JEDER Hop neu geprüft
            resp.close()
            continue
        return resp
    raise SSRFError(f"Zu viele Redirects (> {max_redirects}) ab {url}")


def is_allowed_cloud_llm_host(base_url: str) -> bool:
    """True, wenn der Host der Cloud-LLM-Base-URL auf der Allowlist steht (#741)."""
    host = (urlparse((base_url or "").strip()).hostname or "").strip().lower()
    if not host:
        return False
    return any(host == a or host.endswith("." + a) for a in _CLOUD_LLM_HOST_ALLOWLIST)


def enforce_cloud_llm_base_url(base_url: str, *, context: str,
                               allow_custom_host: bool = False) -> None:
    """Raise ValueError, wenn die Cloud-LLM-Base-URL nicht erlaubt ist (#741/#1596/#2142).

    Standard (Allowlist aus): HTTPS + Host auf der Provider-Allowlist.

    Mit ``allow_custom_host`` (ein Admin trägt bewusst sein eigenes Gateway ein)
    gilt der Host als vertrauenswürdig: **keine** Allowlist, **keine** IP-Prüfung,
    und auch ``http`` ist erlaubt — der KI-Endpunkt darf im internen Netz liegen
    oder von aussen gar nicht auflösbar sein (#2142). Geprüft wird nur noch, dass
    überhaupt ein http(s)-Host dasteht. Die Verantwortung für die Adresse trägt
    der Administrator, der den Haken gesetzt hat — anders als bei einer vom
    Anwender eingegebenen Crawler-URL ist das keine SSRF-Angriffsfläche.
    """
    u = urlparse((base_url or "").strip())
    if allow_custom_host:
        if u.scheme.lower() not in _ALLOWED_URL_SCHEMES:
            raise ValueError(
                f"Cloud-LLM-Base-URL braucht http(s) ({context}): {base_url!r}")
        if not (u.hostname or "").strip():
            raise ValueError(
                f"Cloud-LLM-Base-URL ohne Host ({context}): {base_url!r}")
        return
    if u.scheme.lower() != "https":
        raise ValueError(
            f"Cloud-LLM-Base-URL muss HTTPS sein ({context}): {base_url!r}"
        )
    if not is_allowed_cloud_llm_host(base_url):
        raise ValueError(
            f"Cloud-LLM-Host nicht in der Allowlist ({context}): {base_url!r}\n"
            f"Erlaubt sind die bekannten Anbieter: {sorted(_CLOUD_LLM_HOST_ALLOWLIST)}.\n"
            "Für ein eigenes, selbst gehostetes Gateway (auch im internen Netz) "
            "setzen Sie im Abschnitt „Cloud\" den Haken „Eigenen Cloud-Host "
            "erlauben\" (ai.cloud.allow_custom_host) — dann ist jede Adresse "
            "erlaubt, die Verantwortung für den Host liegt beim Administrator."
        )
