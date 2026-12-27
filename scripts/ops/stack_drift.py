#!/usr/bin/env python3
"""#1948: Wächter gegen Stack-Drift.

Hält die **Live**-Compose-Datei jeder Instanz gegen das Repo-``docker-compose.yml``
und benennt, wo die Container-Härtung (#744/#1476), die Gotenberg-Grenzen (#1903)
oder die festen Containernamen fehlen. Vergleicht **nicht** Umgebung, Image-Tags
oder Ports — die unterscheiden sich je Instanz mit Recht; verglichen werden nur
die sicherheits- und betriebsrelevanten Tatsachen, die im Repo stehen und in der
CRA-Akte als umgesetzt geführt werden.

    export PORTAINER_API_KEY=ptr_...
    python3 scripts/ops/stack_drift.py                 # alle vier Instanzen
    python3 scripts/ops/stack_drift.py --stack 63      # nur Dev
    python3 scripts/ops/stack_drift.py --datei live.yml --stack 0   # aus Datei

Exit 0 = kein Drift, 1 = Drift gefunden, 2 = Abruf-/Lesefehler. So taugt es für
einen Zeitplan: Driftet eine Installation wieder, fällt es auf, bevor die Akte
weiter eine Härtung behauptet, die nicht läuft.

Der eigentliche Angleich bleibt `portainer_redeploy.py` + ein `PUT` der
Stack-Datei; dieser Wächter **ändert nichts**, er misst nur.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# Die vier Instanzen am Portainer auf docker01 (intern); Endpoint-IDs sind für
# den reinen Lese-Vergleich unerheblich — die Stack-Datei hängt am Stack.
STANDARD_STACKS = {63: "Dev", 45: "Test", 56: "Demo", 50: "Prod"}

#: Dienste, deren Härtung die Akte führt. `ollama` steht bewusst **nicht** drin:
#: Opt-in-Profil seit #2141, auf den Installationen ist Cloud der wirksame
#: Anbieter — ein Alarm für einen abgewählten Dienst wäre Rauschen (#1774/#1877).
GEPRUEFTE_DIENSTE = ("web", "nginx", "gotenberg", "postgres", "redis")


def _liste(v: Any) -> set[str]:
    if v is None:
        return set()
    if isinstance(v, str):
        return {v}
    return {str(x) for x in v}


def _pids(svc: dict) -> Any:
    return (((svc.get("deploy") or {}).get("resources") or {})
            .get("limits") or {}).get("pids")


def haertungsprofil(svc: dict) -> dict[str, Any]:
    """Die sicherheits-/betriebsrelevanten Tatsachen eines Dienstes — nur die,
    die verglichen werden. Umgebung, Image und Ports bleiben bewusst außen vor."""
    hc = svc.get("healthcheck") or {}
    return {
        "read_only": bool(svc.get("read_only")),
        "security_opt": _liste(svc.get("security_opt")),
        "cap_drop": _liste(svc.get("cap_drop")),
        "tmpfs": _liste(svc.get("tmpfs")),
        "pids": _pids(svc),
        "hat_resources": bool((svc.get("deploy") or {}).get("resources")),
        "start_period": bool(hc.get("start_period")),
        "container_name": svc.get("container_name"),
        "command": svc.get("command"),
    }


def vergleiche(repo: dict, live: dict) -> list[str]:
    """Benennt den Drift der Live-Datei gegenüber dem Repo. Leere Liste = gleich.

    Geprüft wird **einseitig**: Was das Repo an Härtung erklärt, muss die
    Live-Datei mindestens auch tragen. Umgekehrt ist eine zusätzliche Härtung
    in der Live-Datei kein Befund. Reine Funktion, damit sie ohne Portainer
    testbar ist (die Lehre aus #1785: der Vergleich, nicht die Behauptung)."""
    befunde: list[str] = []
    rsvc = (repo or {}).get("services") or {}
    lsvc = (live or {}).get("services") or {}

    for name in GEPRUEFTE_DIENSTE:
        if name not in rsvc:
            continue
        if name not in lsvc:
            befunde.append(f"{name}: Dienst fehlt in der Live-Datei")
            continue
        r = haertungsprofil(rsvc[name])
        l = haertungsprofil(lsvc[name])

        if r["read_only"] and not l["read_only"]:
            befunde.append(f"{name}: read_only fehlt")
        for feld in ("security_opt", "cap_drop", "tmpfs"):
            fehlt = r[feld] - l[feld]
            if fehlt:
                befunde.append(f"{name}: {feld} fehlt {sorted(fehlt)}")
        if r["pids"] is not None and l["pids"] != r["pids"]:
            befunde.append(f"{name}: pids-Limit {r['pids']} fehlt (live: {l['pids']})")
        if r["hat_resources"] and not l["hat_resources"]:
            befunde.append(f"{name}: deploy.resources fehlt")
        if r["start_period"] and not l["start_period"]:
            befunde.append(f"{name}: healthcheck.start_period fehlt")
        # container_name: nur „gar kein expliziter Name" ist Drift (dann heißt
        # der Container `ai-compliance-suite-<svc>-1`). Ein **abweichender**
        # Name ist kein Fehler — Dev und Demo tragen bewusst `aicsdev_*`/
        # `aicsdemo_*`, weil sie sich einen Docker-Daemon mit Test bzw. Prod
        # teilen und ein fester `aics_web` dort kollidieren würde. Ein Wächter,
        # der das anmahnt, meldete dauerhaft einen „Fehler", der keiner ist
        # (#1774/#1877).
        if r["container_name"] and not l["container_name"]:
            befunde.append(f"{name}: kein expliziter container_name "
                           f"(Repo: '{r['container_name']}')")
        # Gotenberg-Grenzen aus #1903 — der ganze Zweck war der verwaiste
        # LibreOffice-Prozess; ein fehlendes Flag ist dort kein Kosmetikpunkt.
        if name == "gotenberg":
            rc = " ".join(r["command"] or []) if isinstance(r["command"], list) else str(r["command"] or "")
            lc = " ".join(l["command"] or []) if isinstance(l["command"], list) else str(l["command"] or "")
            for flag in ("--api-timeout", "--libreoffice-idle-shutdown-timeout"):
                if flag in rc and flag not in lc:
                    befunde.append(f"{name}: {flag} fehlt im command")
        # #1701/#1948: Ein Stack-`command:` auf web unterdrückt die
        # GUNICORN_*-Umgebung (Warnung im entrypoint.sh) — das Repo steuert
        # Threads/Timeout über die Umgebung. Ein command hier ist also kein
        # fehlender, sondern ein **zu viel** vorhandener Eintrag.
        if name == "web" and l["command"]:
            befunde.append("web: command gesetzt — unterdrückt GUNICORN_*-Umgebung "
                           "(#1701); gehört entfernt, Threads/Timeout kommen aus der Env")
    return befunde


def _lies_repo() -> dict:
    repo = Path(__file__).resolve().parents[2] / "docker-compose.yml"
    return yaml.safe_load(repo.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stack", type=int, action="append",
                    help="nur diese Stack-ID(s); sonst alle vier Instanzen")
    ap.add_argument("--datei", help="Live-Compose aus einer Datei statt aus Portainer "
                                    "(für einen Offline-Vergleich; --stack 0)")
    ap.add_argument("--base", default=None, help="Portainer-URL (sonst PORTAINER_URL/docker01)")
    ap.add_argument("--key", default=None, help="sonst PORTAINER_API_KEY")
    a = ap.parse_args(argv)

    repo = _lies_repo()

    if a.datei:
        live = yaml.safe_load(Path(a.datei).read_text(encoding="utf-8"))
        befunde = vergleiche(repo, live)
        _druck(a.datei, befunde)
        return 1 if befunde else 0

    from shared.deploy.portainer import DEFAULT_BASE, Portainer, _basis, _key
    base = _basis(a.base) if a.base else DEFAULT_BASE
    p = Portainer(base, _key(a.key))
    stacks = {s: f"Stack {s}" for s in a.stack} if a.stack else STANDARD_STACKS

    drift = False
    fehler = False
    for sid, label in stacks.items():
        try:
            live = yaml.safe_load(p.stack_datei(sid))
        except Exception as e:  # noqa: BLE001
            print(f"✘ {label} (Stack {sid}): nicht lesbar — {e}")
            fehler = True
            continue
        befunde = vergleiche(repo, live)
        _druck(f"{label} (Stack {sid})", befunde)
        drift = drift or bool(befunde)
    if fehler:
        return 2
    return 1 if drift else 0


def _druck(label: str, befunde: list[str]) -> None:
    if not befunde:
        print(f"✔ {label}: kein Drift")
        return
    print(f"✘ {label}: {len(befunde)} Abweichung(en)")
    for b in befunde:
        print(f"    · {b}")


if __name__ == "__main__":
    raise SystemExit(main())
