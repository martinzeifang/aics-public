"""#1948: Der Angleicher ergänzt nur die fehlende Härtung — additiv, und er
lässt alles Instanz-Eigene (Image, Env, container_name, web.command) in Ruhe.
Reine Funktion, kein Portainer nötig.
"""
from __future__ import annotations

import copy

from scripts.ops.stack_drift import _lies_repo, vergleiche
from scripts.ops.stack_haerten import haerte


def _ungehaertete_live() -> dict:
    """Repo-Compose, aber mit abgezogener Härtung und Instanz-Eigenheiten —
    so, wie eine gedriftete Live-Datei aussieht."""
    live = copy.deepcopy(_lies_repo())
    for name in ("web", "nginx"):
        s = live["services"][name]
        for k in ("read_only", "security_opt", "cap_drop", "tmpfs"):
            s.pop(k, None)
        (s.get("deploy", {}).get("resources", {}).get("limits", {})).pop("pids", None)
    for name in ("postgres", "redis"):
        live["services"][name].pop("deploy", None)
        live["services"][name].get("healthcheck", {}).pop("start_period", None)
    live["services"]["gotenberg"].pop("cap_drop", None)
    live["services"]["gotenberg"]["command"] = ["gotenberg", "--api-timeout=120s"]
    # Instanz-Eigenheiten, die unberührt bleiben müssen:
    live["services"]["web"]["container_name"] = "aicsdev_web"
    live["services"]["web"]["command"] = ["gunicorn", "-w", "2", "wsgi:app"]
    return live


def test_haerten_schliesst_den_drift_bis_auf_webcommand():
    repo = _lies_repo()
    live = _ungehaertete_live()
    neu, aend = haerte(live, repo)
    assert aend, "es sollte etwas zu härten geben"
    rest = [b for b in vergleiche(repo, neu) if "web: command gesetzt" not in b]
    assert rest == [], f"Rest-Drift nach Härtung: {rest}"


def test_haerten_laesst_instanz_eigenes_in_ruhe():
    repo = _lies_repo()
    live = _ungehaertete_live()
    neu, _ = haerte(live, repo)
    w = neu["services"]["web"]
    assert w["container_name"] == "aicsdev_web"       # Name bleibt
    assert w["command"] == ["gunicorn", "-w", "2", "wsgi:app"]  # #1701 unberührt


def test_haerten_ist_idempotent():
    repo = _lies_repo()
    neu, _ = haerte(_ungehaertete_live(), repo)
    neu2, aend2 = haerte(neu, repo)
    assert aend2 == [], "ein zweiter Lauf darf nichts mehr ändern"


def test_vorhandenes_tuning_bleibt_pids_kommt_dazu():
    """deploy.resources mit Instanz-Tuning bleibt; nur pids kommt hinzu."""
    repo = _lies_repo()
    live = _ungehaertete_live()
    live["services"]["web"]["deploy"]["resources"]["limits"]["memory"] = "4G"
    neu, _ = haerte(live, repo)
    limits = neu["services"]["web"]["deploy"]["resources"]["limits"]
    assert limits["memory"] == "4G"      # Tuning bleibt
    assert limits["pids"] == 512          # Härtung kommt dazu
