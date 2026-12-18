"""#1948: Der Drift-Wächter muss den fehlenden Schutz benennen — und das Repo
gegen sich selbst für sauber halten. Reine Funktion, kein Portainer nötig.
"""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

from scripts.ops.stack_drift import _lies_repo, haertungsprofil, vergleiche


def test_repo_gegen_sich_selbst_hat_keinen_drift():
    repo = _lies_repo()
    assert vergleiche(repo, copy.deepcopy(repo)) == []


def test_fehlendes_read_only_wird_benannt():
    repo = _lies_repo()
    live = copy.deepcopy(repo)
    live["services"]["web"].pop("read_only", None)
    befunde = vergleiche(repo, live)
    assert any("web: read_only fehlt" == b for b in befunde)


def test_fehlende_capability_und_securityopt():
    repo = _lies_repo()
    live = copy.deepcopy(repo)
    live["services"]["nginx"].pop("cap_drop", None)
    live["services"]["nginx"].pop("security_opt", None)
    befunde = vergleiche(repo, live)
    assert any("nginx: cap_drop fehlt" in b for b in befunde)
    assert any("nginx: security_opt fehlt" in b for b in befunde)


def test_fehlender_containername_postgres():
    repo = _lies_repo()
    live = copy.deepcopy(repo)
    live["services"]["postgres"].pop("container_name", None)
    befunde = vergleiche(repo, live)
    assert any("postgres: kein expliziter container_name" in b for b in befunde)


def test_abweichender_containername_ist_kein_drift():
    """Dev/Demo tragen bewusst aicsdev_*/aicsdemo_* (geteilter Docker-Daemon)."""
    repo = _lies_repo()
    live = copy.deepcopy(repo)
    live["services"]["postgres"]["container_name"] = "aicsdev_postgres"
    assert not any("container_name" in b for b in vergleiche(repo, live))


def test_gotenberg_grenzen_aus_1903():
    repo = _lies_repo()
    live = copy.deepcopy(repo)
    live["services"]["gotenberg"]["command"] = ["gotenberg"]
    befunde = vergleiche(repo, live)
    assert any("--libreoffice-idle-shutdown-timeout fehlt" in b for b in befunde)
    assert any("--api-timeout fehlt" in b for b in befunde)


def test_web_command_wird_als_zuviel_gemeldet_1701():
    """Ein Stack-command auf web unterdrückt die GUNICORN_*-Umgebung — das ist
    kein fehlender, sondern ein zu viel vorhandener Eintrag."""
    repo = _lies_repo()
    live = copy.deepcopy(repo)
    live["services"]["web"]["command"] = (
        "gunicorn -b 0.0.0.0:5000 -w 2 --threads 24 --timeout 1800 wsgi:app")
    befunde = vergleiche(repo, live)
    assert any("web: command gesetzt" in b for b in befunde)


def test_zusaetzliche_haertung_in_live_ist_kein_befund():
    """Einseitig: mehr Schutz live als im Repo ist in Ordnung."""
    repo = _lies_repo()
    live = copy.deepcopy(repo)
    live["services"]["redis"]["read_only"] = True  # Repo hat es dort nicht
    assert vergleiche(repo, live) == []


def test_fehlender_dienst_wird_benannt():
    repo = _lies_repo()
    live = copy.deepcopy(repo)
    live["services"].pop("gotenberg", None)
    befunde = vergleiche(repo, live)
    assert any("gotenberg: Dienst fehlt" in b for b in befunde)


def test_profil_extrahiert_die_pids_aus_deploy():
    svc = yaml.safe_load("deploy:\n  resources:\n    limits:\n      pids: 512\n")
    assert haertungsprofil(svc)["pids"] == 512
