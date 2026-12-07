"""#2164 — Zertifikat aus den Einstellungen anwenden: der aktive TLS-Key
`server.key` muss fuer den nginx-Container (eigener Container, UID 101, mountet
das Volume read-only) lesbar sein. 0600 + fremder Eigentuemer ergab
`[emerg] cannot load certificate key ... Permission denied` → kein HTTPS nach
Neustart. Dieser Waechter laesst rot werden, wer server.key wieder auf 0600
schreibt.
"""
from __future__ import annotations

import stat

from flask import Flask


def test_apply_schreibt_server_key_nginx_lesbar(monkeypatch, tmp_path):
    from server.api import certificates as C
    from shared import cert_tools as ct

    out = ct.generate_self_signed(
        common_name="example.test", dns_names=["example.test"],
        ip_addresses=[], validity_days=30, key_size=2048,
    )
    monkeypatch.setattr(C, "_CERT_DIR", tmp_path)
    # kein CERT_RELOAD_CMD → reiner Schreibpfad
    monkeypatch.delenv("CERT_RELOAD_CMD", raising=False)

    app = Flask(__name__)
    with app.app_context():
        resp, code = C._do_apply(out["cert_pem"], out["key_pem"])
    assert code == 200

    server_key = tmp_path / "server.key"
    server_crt = tmp_path / "server.crt"
    private_key = tmp_path / "private.key"
    assert server_key.exists() and server_crt.exists() and private_key.exists()

    m_server = stat.S_IMODE(server_key.stat().st_mode)
    # nginx (UID 101, fremder Eigentuemer) muss lesen koennen → World-Read-Bit.
    assert m_server & 0o004, f"server.key nicht nginx-lesbar: {oct(m_server)} (Bug #2164)"
    assert m_server == 0o644, f"server.key sollte 0644 sein (wie entrypoint #1476), ist {oct(m_server)}"
    # server.crt ohnehin lesbar
    assert stat.S_IMODE(server_crt.stat().st_mode) & 0o004
    # lokaler Dev-Key bleibt eng (gleicher Container/User liest ihn)
    assert stat.S_IMODE(private_key.stat().st_mode) == 0o600
