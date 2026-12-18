"""#2153 — Ein unlesbarer gespeicherter VCS-Token fällt NICHT mehr still auf
einen fremden Env-Token zurück.

Reproduziert den Betriebsfall: ``token_enc`` ist gespeichert, aber nach einem
At-Rest-Schlüsselwechsel nicht entschlüsselbar. Vorher lieferte ``vcs_token``
still ``None`` → ``token_umgebung`` setzte nichts → ``create_issue`` sendete den
vorhandenen ``GITLAB_TOKEN`` der Prozess-Umgebung (fremder Zugang) → 401, oder
ohne Env-Token ein begründungsloses 412. Jetzt: sichtbarer ``TokenUnlesbar``.
"""
from __future__ import annotations

import os

import pytest

from shared.crypto_at_rest import encrypt_field
from shared.vcs_repo_config import token_enc_unlesbar, vcs_token
from shared.issue_api import token_umgebung
from vcs.errors import IssueBackendFehlt, TokenUnlesbar


def _korrumpiere(blob: str) -> str:
    """Den verschlüsselten Blob so verändern, dass die Entschlüsselung scheitert
    (simuliert einen anderen/fehlenden At-Rest-Schlüssel)."""
    ersatz = "AAAAAA" if not blob.endswith("AAAAAA") else "BBBBBB"
    return blob[:-6] + ersatz


def test_token_enc_unlesbar_unterscheidet_lesbar_korrupt_leer():
    gut = {"token_enc": encrypt_field("geheim")}
    assert token_enc_unlesbar(gut) is False
    assert vcs_token(gut) == "geheim"

    korrupt = {"token_enc": _korrumpiere(encrypt_field("geheim"))}
    assert token_enc_unlesbar(korrupt) is True
    # Contract unverändert: vcs_token liefert weiter None (Repo-Kontext degradiert)
    assert vcs_token(korrupt) is None

    assert token_enc_unlesbar({}) is False
    assert token_enc_unlesbar({"token_env": "GITLAB_TOKEN"}) is False


def test_token_unlesbar_ist_issue_backend_fehlt():
    # Damit der zentrale Handler (#1815) ihn ohne neue Route in 412 übersetzt.
    assert issubclass(TokenUnlesbar, IssueBackendFehlt)


def test_token_umgebung_wirft_und_sendet_keinen_fremden_token(monkeypatch):
    monkeypatch.setenv("GITLAB_TOKEN", "fremder-env-token")
    vcs = {"provider": "gitlab", "token_enc": _korrumpiere(encrypt_field("echt"))}

    with pytest.raises(TokenUnlesbar):
        with token_umgebung("gitlab", vcs):
            pytest.fail("Body darf nicht erreicht werden — es gibt keinen gültigen Token")

    # Der fremde Env-Token bleibt unangetastet und wurde NICHT zum Projekt-Token
    # umgewidmet (vorher genau der Fehler → 401).
    assert os.environ["GITLAB_TOKEN"] == "fremder-env-token"


def test_lesbarer_token_wird_weiterhin_in_die_umgebung_gelegt(monkeypatch):
    monkeypatch.delenv("GITLAB_TOKEN", raising=False)
    vcs = {"provider": "gitlab", "token_enc": encrypt_field("projekt-token")}
    with token_umgebung("gitlab", vcs):
        assert os.environ.get("GITLAB_TOKEN") == "projekt-token"
    # nach dem Block wiederhergestellt
    assert os.environ.get("GITLAB_TOKEN") is None


def test_kein_token_konfiguriert_bleibt_wie_bisher(monkeypatch):
    # Kein token_enc, kein Env → token_umgebung läuft durch (kein TokenUnlesbar);
    # der leere Zustand wird später von create_issue als IssueBackendFehlt (412)
    # gemeldet — unverändertes Verhalten.
    monkeypatch.delenv("GITLAB_TOKEN", raising=False)
    with token_umgebung("gitlab", {"provider": "gitlab"}):
        assert os.environ.get("GITLAB_TOKEN") is None
