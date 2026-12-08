#!/usr/bin/env python3
"""#1948: Die Container-Härtung in eine **Live**-Stack-Datei angleichen.

Ergänzt je Dienst nur die sicherheits-/betriebsrelevanten Felder, die der
Wächter (`stack_drift.py`) vermisst — `read_only`, `security_opt`, `cap_drop`,
`tmpfs`, das `pids`-Limit, `deploy.resources` (nur wo keins ist),
`healthcheck.start_period` und die Gotenberg-Grenze aus #1903. **Unberührt
bleiben** Image, Umgebung, Ports, `container_name` und `command` — insbesondere
das `web.command` (#1701): es zu entfernen änderte die Worker-Zahl, das ist
Verhalten, keine Härtung.

    export PORTAINER_API_KEY=ptr_...
    python3 scripts/ops/stack_haerten.py --stack 63 --base https://docker01:9443
    python3 scripts/ops/stack_haerten.py --stack 63 --base https://docker01:9443 --apply

Vorgabe ist **Trockenlauf** (zeigt die Änderungen, schreibt nichts). `--apply`
PUTt die gehärtete Datei bei gleichem Image-Tag und wartet, bis `web`/`nginx`
wieder laufen. Die vorherige Datei wird vorher in den Scratch/CWD gesichert —
Rückweg ist ein erneutes PUT dieser Datei.

Riskant ist `read_only: true` auf `web`: Schreibt die App außerhalb der Volumes
und `tmpfs`, startet sie nicht. Darum Dev zuerst.
"""
from __future__ import annotations

import argparse
import copy
import sys
import time
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ops.stack_drift import GEPRUEFTE_DIENSTE, _lies_repo, vergleiche  # noqa: E402


def _union(live: Any, repo: Any) -> list[str]:
    def meng(v: Any) -> list[str]:
        if v is None:
            return []
        return [v] if isinstance(v, str) else list(v)
    out = meng(live)
    for x in meng(repo):
        if x not in out:
            out.append(x)
    return out


def haerte(live: dict, repo: dict) -> tuple[dict, list[str]]:
    """Gibt (gehärtete Kopie, Liste der Änderungen) zurück. Reine Funktion.

    Additiv: vorhandene Werte (Instanz-Tuning in `deploy.resources`, eigene
    `tmpfs`-Einträge) bleiben; es kommt nur dazu, was fehlt."""
    neu = copy.deepcopy(live)
    aend: list[str] = []
    rsvc = repo.get("services") or {}
    lsvc = neu.get("services") or {}

    for name in GEPRUEFTE_DIENSTE:
        if name not in rsvc or name not in lsvc:
            continue
        r, l = rsvc[name], lsvc[name]

        if r.get("read_only") and not l.get("read_only"):
            l["read_only"] = True
            aend.append(f"{name}: read_only=true")

        for feld in ("security_opt", "cap_drop", "tmpfs"):
            if feld in r:
                vorher = l.get(feld)
                vereint = _union(l.get(feld), r.get(feld))
                if vereint != (list(vorher) if isinstance(vorher, list) else vorher):
                    l[feld] = vereint
                    aend.append(f"{name}: {feld}={vereint}")

        # deploy: fehlt ganz → aus dem Repo übernehmen; vorhanden → nur das
        # pids-Limit ergänzen, das Instanz-Tuning (cpus/memory) bleibt.
        if "deploy" in r:
            if "deploy" not in l:
                l["deploy"] = copy.deepcopy(r["deploy"])
                aend.append(f"{name}: deploy.resources übernommen")
            else:
                rp = (((r.get("deploy") or {}).get("resources") or {})
                      .get("limits") or {}).get("pids")
                lim = l.setdefault("deploy", {}).setdefault("resources", {}).setdefault("limits", {})
                if rp is not None and lim.get("pids") != rp:
                    lim["pids"] = rp
                    aend.append(f"{name}: pids-Limit={rp}")

        rhc = r.get("healthcheck") or {}
        if "start_period" in rhc:
            lhc = l.setdefault("healthcheck", {})
            if "start_period" not in lhc:
                lhc["start_period"] = rhc["start_period"]
                aend.append(f"{name}: healthcheck.start_period={rhc['start_period']}")

        # Gotenberg-Grenzen aus #1903: fehlende Flags an das bestehende command
        # anhängen (nicht ersetzen — die Instanz kann eigene Flags tragen).
        if name == "gotenberg":
            cmd = l.get("command")
            if isinstance(cmd, list):
                for flag, voll in (("--libreoffice-idle-shutdown-timeout",
                                    "--libreoffice-idle-shutdown-timeout=30m"),):
                    if not any(str(c).startswith(flag) for c in cmd):
                        cmd.append(voll)
                        aend.append(f"{name}: command += {voll}")
    return neu, aend


def _web_gesund(p: Any, endpoint: int) -> tuple[bool, str]:
    """web/nginx laufen? Health, falls der Container einen Healthcheck hat."""
    stand = []
    ok = True
    for c in p.container(endpoint):
        namen = " ".join(c.get("Names") or [])
        if "_web" not in namen and "_nginx" not in namen:
            continue
        state = c.get("State", "?")
        status = c.get("Status", "")
        kurz = namen.strip("/").split("/")[-1]
        stand.append(f"{kurz}={state} ({status})")
        if state != "running":
            ok = False
        if "unhealthy" in status:
            ok = False
    return ok, " · ".join(stand) or "keine web/nginx-Container gefunden"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stack", type=int, required=True)
    ap.add_argument("--base", default=None)
    ap.add_argument("--key", default=None)
    ap.add_argument("--apply", action="store_true", help="schreiben (sonst Trockenlauf)")
    a = ap.parse_args(argv)

    from shared.deploy.portainer import (DEFAULT_BASE, Portainer, VERBOTENE_STACKS,
                                          _basis, _key)
    if a.stack in VERBOTENE_STACKS:
        print(f"Stack {a.stack} gehört nicht zu AICS — abgebrochen.")
        return 2
    base = _basis(a.base) if a.base else DEFAULT_BASE
    p = Portainer(base, _key(a.key))

    repo = _lies_repo()
    s = p.stack(a.stack)
    endpoint = int(s.get("EndpointId"))
    name = s.get("Name")
    if s.get("Status") == 3:
        print("Es läuft bereits ein Deploy (Status=3) — abgewartet werden muss erst.")
        return 2
    roh = p.stack_datei(a.stack)
    live = yaml.safe_load(roh)

    neu, aend = haerte(live, repo)
    print(f"Portainer: {base}")
    print(f"Stack {a.stack} '{name}' (Endpoint {endpoint})")
    if not aend:
        print("Nichts zu härten — bereits gleichgezogen.")
        return 0
    print(f"{len(aend)} Änderung(en):")
    for x in aend:
        print(f"    + {x}")

    rest = vergleiche(repo, neu)
    rest = [b for b in rest if "web: command gesetzt" not in b]  # #1701 bewusst offen
    if rest:
        print("Rest-Drift nach Härtung (bewusst nicht angefasst):")
        for b in rest:
            print(f"    · {b}")

    if not a.apply:
        print("\nTrockenlauf — nichts geschrieben. Mit --apply ausführen.")
        return 0

    sich = Path.cwd() / f"stack_{a.stack}_vor_haertung.yml"
    sich.write_text(roh, encoding="utf-8")
    print(f"\nVorherige Datei gesichert: {sich}")

    env = s.get("Env") or []
    r = p.put(f"/stacks/{a.stack}", params={"endpointId": endpoint},
              json={"stackFileContent": yaml.safe_dump(neu, sort_keys=False, allow_unicode=True),
                    "env": env, "prune": False, "pullImage": False})
    if r.status_code >= 300:
        print(f"✘ PUT fehlgeschlagen: HTTP {r.status_code} {r.text[:300]}")
        return 2
    print(f"✔ PUT angenommen (HTTP {r.status_code}) — warte auf web/nginx …")

    letzte = ""
    for _ in range(30):  # ~150 s
        time.sleep(5)
        ok, letzte = _web_gesund(p, endpoint)
        if ok:
            print(f"✔ {letzte}")
            print("Härtung aktiv, web/nginx laufen.")
            return 0
    print(f"✘ web/nginx nach Timeout nicht gesund: {letzte}")
    print(f"Rückweg: Stack-Datei {sich} wieder einspielen "
          f"(PUT /stacks/{a.stack}).")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
