"""Wer darf welchen Signaturvorgang sehen? (V1, #2244)

Bis hierhin lieferte ``GET /api/signatur/vorgaenge`` **jedem** mit
``signatur:read`` alle Vorgänge aller Mandanten und Module, und die Einzelrouten
(Detail, Dokument, Seiten, Felder, Unterschreiben …) prüften gar nicht. Ein
Nutzer mit Firmen-Whitelist sah und lud damit die signierten Erklärungen fremder
Mandanten — dieselbe Lücke, die #1703/S4 für die Projektlisten geschlossen hat.

**Eine Regel, zwei Formen:** :func:`sql_bedingung` für die Liste (damit Seiten
und Zähler stimmen) und :func:`darf_sehen` für die Einzelroute (→ 404). Beide
lesen dieselbe :class:`Sicht`; eine zweite Fassung der Regel wäre die zweite
Wahrheit darüber, wer ein Dokument sehen darf (#1726/#1727).

Sichtbar ist ein Vorgang, wenn

* **Mandant:** keine Firmen-Whitelist (Admin) **oder** ``firmen_id`` in der
  Whitelist — **oder** man hat ihn selbst angelegt **oder** steht als
  Unterzeichner darin (wer unterschreiben soll, muss sehen, was);
* **Herkunft:** ``signatur`` (selbst hochgeladen) ist frei; ein Fachmodul nur
  mit einem Recht in diesem Modul (und ggf. in ``allowed_modules``); eine
  unbekannte Herkunft nur mit ``signatur:manage`` (fail-closed). Auch hier
  gilt: eigene und zu unterschreibende Vorgänge bleiben sichtbar.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

#: Herkunft für selbst hochgeladene Dokumente — ohne Modulbezug.
FREIE_HERKUNFT = "signatur"


@dataclass(frozen=True)
class Sicht:
    """Was die angemeldete Person sehen darf — einmal je Request berechnet."""

    uid: str
    email: str = ""
    #: ``None`` = keine Einschränkung (Admin); sonst die freigegebenen Firmen-IDs.
    firmen: Optional[frozenset[int]] = None
    #: Herkunftsmodule, deren Vorgänge sichtbar sind (inkl. ``signatur``).
    module: frozenset[str] = field(default_factory=frozenset)
    #: ``signatur:manage`` — sieht auch Vorgänge unbekannter Herkunft.
    verwalten: bool = False


def kanonisch(modul: str) -> str:
    """Herkunftsmodul auf den Rechte-Schlüssel abbilden (``ai_act`` → ``aiact``)."""
    m = str(modul or "").strip()
    if not m or m == FREIE_HERKUNFT:
        return FREIE_HERKUNFT
    try:
        from shared.licensing.modules import canonical

        return canonical(m) or m
    except Exception:  # noqa: BLE001
        return m.replace("-", "_")


def bekannte_module() -> frozenset[str]:
    from server.models.permission import MODULE_PERMISSIONS

    return frozenset(k for k in MODULE_PERMISSIONS if k != FREIE_HERKUNFT)


def sicht_aus_claims(claims: dict[str, Any], uid: str, email: str = "") -> Sicht:
    """Die Sicht aus den JWT-Claims — Rechte **aktuell** aus den Rollen (#2225)."""
    from server.models.permission import (MODULE_PERMISSIONS, Permission,
                                          resolve_permissions)

    rollen = claims.get("roles") or []
    extra = claims.get("extra_permissions") or []
    if not rollen and isinstance(claims.get("sub"), dict):   # Legacy wie require_permission
        rollen = claims["sub"].get("roles", []) or []
        extra = claims["sub"].get("extra_permissions", extra) or []
    rechte = set(resolve_permissions(rollen, extra))

    firmen: Optional[frozenset[int]] = None
    erlaubt = claims.get("allowed_firmen")
    if isinstance(erlaubt, list):
        ids = set()
        for x in erlaubt:
            try:
                ids.add(int(x))
            except (TypeError, ValueError):
                continue
        firmen = frozenset(ids)

    whitelist = claims.get("allowed_modules")
    module = {FREIE_HERKUNFT}
    for m, perms in MODULE_PERMISSIONS.items():
        if m == FREIE_HERKUNFT:
            continue
        if not any(p.value in rechte for p in perms):
            continue
        if isinstance(whitelist, list) and m not in whitelist:
            continue
        module.add(m)
    return Sicht(uid=str(uid or ""), email=str(email or "").strip().lower(),
                 firmen=firmen, module=frozenset(module),
                 verwalten=Permission.SIGNATUR_MANAGE.value in rechte)


def sicht_aus_request() -> Sicht:
    """Die Sicht der angemeldeten Person (Flask-Request mit JWT).

    **Bewusst ohne Merkzettel in ``flask.g``** (#2250): ``g`` hängt am
    App-Kontext, nicht am Request. Wo ein App-Kontext mehrere Requests
    überdauert (Testclient, Zeitplan-Jobs), bekam ein eingeschränkter Nutzer die
    gemerkte Sicht des vorherigen — in der CI sah so jeder alles. Die Kosten
    (eine Nutzerabfrage je Aufruf) sind kleiner als jede Rechteverwechslung.
    """
    from flask_jwt_extended import get_jwt, get_jwt_identity

    uid = str(get_jwt_identity() or "")
    email = ""
    try:
        from server.auth.users_db import get_user_by_id

        email = str((get_user_by_id(uid) or {}).get("email") or "")
    except Exception:  # noqa: BLE001
        email = ""
    return sicht_aus_claims(get_jwt() or {}, uid, email)


# ── Die Regel ───────────────────────────────────────────────────────────────

def darf_sehen(sicht: Sicht, vorgang: dict[str, Any],
               unterzeichner: Optional[list[dict[str, Any]]] = None) -> bool:
    """Einzelprüfung für eine Route. Dieselbe Regel wie :func:`sql_bedingung`."""
    if not vorgang:
        return False
    eigen = bool(sicht.uid) and str(vorgang.get("erstellt_von") or "") == sicht.uid
    signer = bool(sicht.email) and any(
        str(u.get("kennung") or "").strip().lower() == sicht.email
        for u in (unterzeichner or []))
    if eigen or signer:
        return True
    if sicht.firmen is not None:
        fid = vorgang.get("firmen_id")
        if fid is None or int(fid) not in sicht.firmen:
            return False
    herkunft = kanonisch(vorgang.get("herkunft_modul") or "")
    if herkunft == FREIE_HERKUNFT or herkunft in sicht.module:
        return True
    return sicht.verwalten and herkunft not in bekannte_module()


def sql_bedingung(sicht: Sicht, alias: str = "d") -> tuple[str, list[Any]]:
    """Die Regel als SQL-Bedingung über ``signatur_dokumente`` (Alias ``alias``)."""
    a = alias
    params: list[Any] = []
    eigen = f"{a}.erstellt_von = ?"
    params.append(sicht.uid or "\x00")
    signer = (f"{a}.id IN (SELECT dokument_id FROM signatur_unterzeichner "
              "WHERE LOWER(kennung) = ?)")
    params.append(sicht.email or "\x00")

    teile: list[str] = []
    if sicht.firmen is not None:
        if sicht.firmen:
            marken = ",".join("?" * len(sicht.firmen))
            teile.append(f"{a}.firmen_id IN ({marken})")
            params.extend(sorted(sicht.firmen))
        else:
            teile.append("1=0")
    sichtbar = sorted(sicht.module)
    marken = ",".join("?" * len(sichtbar))
    modul_bed = f"{a}.herkunft_modul IN ({marken})"
    params.extend(sichtbar)
    if sicht.verwalten:
        bekannt = sorted(bekannte_module())
        modul_bed = (f"({modul_bed} OR {a}.herkunft_modul NOT IN "
                     f"({','.join('?' * len(bekannt))}))")
        params.extend(bekannt)
    teile.append(modul_bed)
    return f"(({eigen}) OR ({signer}) OR ({' AND '.join(teile)}))", params


# ── Anlage ──────────────────────────────────────────────────────────────────

class KeinZugriff(PermissionError):
    """Anlage für eine Firma/ein Modul, auf das die Person keinen Zugriff hat."""


def firma_fuer(herkunft_modul: str, projekt_name: str) -> Optional[int]:
    """Firma eines Fachmodul-Projekts — **serverseitig** aufgelöst.

    Über ``shared/templates/schema.MODULE_DB`` und
    ``shared/firmen_link.projekt_firmen_id`` — dieselben Zuordnungen wie
    Vorlagen und Firmen-ACL, keine dritte Liste. Bei ``firmen`` ist das
    „Projekt" der Firmenname selbst.
    """
    modul = kanonisch(herkunft_modul)
    name = str(projekt_name or "").strip()
    if not name or modul == FREIE_HERKUNFT:
        return None
    try:
        if modul == "firmen":
            from firmen.db import DEFAULT_DB_PATH, load_firma

            f = load_firma(DEFAULT_DB_PATH, name) or {}
            return int(f["id"]) if f.get("id") is not None else None
        from shared.firmen_link import projekt_firmen_id
        from shared.templates.schema import MODULE_DB

        db = MODULE_DB.get(modul)
        return projekt_firmen_id(Path(db), name) if db else None
    except Exception:  # noqa: BLE001
        return None


def pruefe_anlage(sicht: Sicht, herkunft_modul: str,
                  firmen_id: Optional[int]) -> None:
    """Darf die Person einen Vorgang mit dieser Herkunft/Firma anlegen?

    Ohne diese Prüfung ließe sich ein Vorgang in einen fremden Mandanten
    „einschleusen" (er erschiene dort in der Liste) oder einem Modul zuordnen,
    in dem man gar nichts darf.
    """
    modul = kanonisch(herkunft_modul)
    if modul != FREIE_HERKUNFT:
        if modul not in bekannte_module():
            raise KeinZugriff(f"Unbekannte Herkunft {herkunft_modul!r}")
        if modul not in sicht.module:
            raise KeinZugriff(f"Kein Zugriff auf das Modul {modul!r}")
    if firmen_id is not None and sicht.firmen is not None \
            and int(firmen_id) not in sicht.firmen:
        raise KeinZugriff("Kein Zugriff auf diese Firma")
