"""Modul „Unterschrift“ an- und abschalten (#2288).

**Eine** Einstellung, nicht zwei: Der Schalter schreibt ``signatur`` in
``modules.disabled`` der Suite-Konfiguration — dieselbe Liste, aus der die
Navigation schon ausblendet (#388) und die ``/api/auth/profile`` jedem Konto
als ``disabled_modules`` mitgibt. Ein eigener Schlüssel daneben wäre eine
zweite Wahrheit über dieselbe Frage (#1731/#1735).

Anders als bei den übrigen Modulen ist das Abschalten hier **nicht nur
Anzeige**: Die Unterschrift wird von CRA, AI Act und dem Berichts-Center aus
benutzt. Ein ausgeblendetes Modul, dessen Knöpfe anderswo weiter
Signaturvorgänge anlegen, wäre nicht abgeschaltet. Darum sperrt der Server
die Vorgangs-Endpunkte (:data:`OFFEN_BEI_AUS` nennt die Ausnahmen).
"""
from __future__ import annotations

from typing import Any

MODUL = "signatur"

#: Pfade unter ``/api/signatur``, die auch bei abgeschaltetem Modul erreichbar
#: bleiben — und warum:
#: - ``/modul``: sonst ließe es sich nicht wieder einschalten.
#: - ``/config``, ``/anbieter``, ``/zertifikate``: Die Einrichtungsseite bleibt
#:   lesbar und pflegbar (Zugangsdaten entfernen, Zertifikate verwalten).
#: - ``/webhook``: Ein vor dem Abschalten extern gestarteter Vorgang meldet
#:   seinen Abschluss weiter; die Nutzlast wird ohnehin signaturgeprüft.
OFFEN_BEI_AUS = ("/modul", "/config", "/anbieter", "/zertifikate", "/webhook")


def _cfg() -> dict[str, Any]:
    from ai_compliance_suite.config import load_config
    return load_config()


def aktiv(cfg: dict[str, Any] | None = None) -> bool:
    """``True``, solange ``signatur`` nicht in ``modules.disabled`` steht.

    Fail-open beim Lesefehler: Eine unlesbare Konfiguration soll laufende
    Unterschriften nicht stilllegen — das Gegenteil wäre ein Ausfall, den
    niemand angeordnet hat.
    """
    try:
        c = cfg if cfg is not None else _cfg()
    except Exception:  # noqa: BLE001
        return True
    return MODUL not in ((c.get("modules") or {}).get("disabled") or [])


def setze(an: bool) -> bool:
    """Schalter setzen; liefert ``True``, wenn sich etwas geändert hat."""
    from ai_compliance_suite.config import save_config
    cfg = _cfg()
    mod = cfg.setdefault("modules", {})
    aus = [m for m in (mod.get("disabled") or []) if m != MODUL]
    if not an:
        aus.append(MODUL)
    vorher = list(mod.get("disabled") or [])
    if sorted(vorher) == sorted(aus):
        return False
    mod["disabled"] = aus
    save_config(cfg)
    return True


def gesperrt(pfad_im_blueprint: str) -> bool:
    """Ob ein Aufruf bei abgeschaltetem Modul abgewiesen wird."""
    return not any(pfad_im_blueprint == p or pfad_im_blueprint.startswith(p + "/")
                   for p in OFFEN_BEI_AUS)
