"""Gehärteter HTTP-Client für die externen Signatur-Anbieter (S12, #2199).

Externe TSP werden über eine **Positivliste** von Basis-URLs angesprochen
(``signatur.config.json → anbieter[].basis_url``). Eine eingetippte oder aus der
Antwort stammende URL wird **nicht** blind gefolgt: Umleitungen werden selbst
gegen die Positivliste geprüft, statt das ``requests`` entscheiden zu lassen
(Lehre #1770/#1761 — sonst bestimmt die Gegenstelle, wohin als Nächstes
gesprochen wird).

Alle Adapter (CSC, DocuSign, Adobe) gehen durch :func:`sende`; eine zweite
HTTP-Stelle wäre eine zweite Gelegenheit, die Härtung zu vergessen.
"""
from __future__ import annotations

from typing import Any, Optional
from urllib.parse import urlparse


class ZielNichtErlaubt(Exception):
    """Eine URL außerhalb der Positivliste. Fail-closed (#1770)."""


def _basis(url: str) -> tuple[str, str]:
    p = urlparse(url)
    return (p.scheme or "").lower(), (p.netloc or "").lower()


def pruefe_url(url: str, erlaubte_basis: list[str]) -> None:
    """Wirft :class:`ZielNichtErlaubt`, wenn ``url`` zu keiner erlaubten Basis passt.

    Verglichen werden Schema **und** Host (nicht nur ein Präfix als Zeichenkette —
    ``https://evil.test/https://gut.test`` darf nicht durchrutschen). Nur ``https``.
    """
    scheme, host = _basis(url)
    if scheme != "https":
        raise ZielNichtErlaubt(f"Nur https erlaubt, nicht {scheme!r}: {url}")
    for basis in erlaubte_basis:
        b_scheme, b_host = _basis(basis)
        if b_scheme == scheme and b_host and b_host == host:
            # zusätzlich: der Pfad muss unter der Basis liegen
            if url.startswith(basis.rstrip("/")) or _nur_host(basis):
                return
    raise ZielNichtErlaubt(f"Ziel nicht in der Positivliste: {url}")


def _nur_host(basis: str) -> bool:
    p = urlparse(basis)
    return not p.path or p.path == "/"


def sende(methode: str, url: str, *, erlaubte_basis: list[str],
          headers: Optional[dict[str, str]] = None, json: Any = None,
          data: Any = None, timeout: float = 30.0) -> dict[str, Any]:
    """Eine HTTP-Anfrage an einen erlaubten TSP. Gibt ``{status, json, text, headers}``.

    ``allow_redirects=False``: Eine Umleitung wird als Ergebnis zurückgegeben; der
    Aufrufer entscheidet und ruft :func:`sende` erneut, wobei die Ziel-URL wieder
    gegen die Positivliste läuft. So bestimmt nie die Gegenstelle das nächste Ziel.
    """
    pruefe_url(url, erlaubte_basis)
    import requests  # lazy

    resp = requests.request(methode.upper(), url, headers=headers, json=json,
                            data=data, timeout=timeout, allow_redirects=False)
    try:
        body = resp.json()
    except Exception:  # noqa: BLE001 — nicht jede Antwort ist JSON
        body = None
    if resp.is_redirect or resp.status_code in (301, 302, 303, 307, 308):
        ziel = resp.headers.get("Location", "")
        # Umleitung NICHT automatisch folgen — nur gegen die Positivliste melden.
        pruefe_url(ziel, erlaubte_basis)  # wirft, wenn unerlaubt
        return {"status": resp.status_code, "redirect": ziel, "json": body,
                "text": resp.text, "headers": dict(resp.headers)}
    return {"status": resp.status_code, "json": body, "text": resp.text,
            "headers": dict(resp.headers)}
