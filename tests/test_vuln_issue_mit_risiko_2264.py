"""#2264 — Ein Issue an einer CRA-Schwachstelle hängt auch am zugehörigen Risiko.

Zuordnung nur über die Provenienz (``felder._source='cra-cve'`` +
``_source_id`` = ``cve_id``), wie sie der CVE-Import (#887) und die
Pentest-Übernahme (#1601) schreiben. Die Testdaten enthalten deshalb je einen
Gegenkandidaten für jede Regel, die eine falsche Verknüpfung verhindert:
andere CVE, gleiche ID mit anderer Quelle, gleiche CVE aus einem fremden
CRA-Projekt. Fiele eine Regel weg, würde der jeweilige Kandidat mitverknüpft.

VCS gemockt (kein Netz).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from server.api.cra import DB_PATH
from cra.db import ensure_db, save_projekt, delete_projekt, upsert_vuln, list_vuln
from risikobewertung.db import save_projekt as rb_save, save_risiko
from shared import issue_api
from shared.issue_links import add_link, list_links, list_project_links

CRA_PROJ = "Vuln2264-CRA"
RB_PROJ = "Vuln2264-RB"
RB_DB = Path("data/db/risikobewertung.sqlite")
CVE = "PT-2264-F-01"


class _FakeCreated:
    def __init__(self, number, url):
        self.number = number
        self.url = url


@pytest.fixture(autouse=True)
def _full_license():
    from server import license_state
    cur = license_state._current
    prev = (cur.state, list(cur.modules))
    cur.state, cur.modules = 'ok', ['*']
    yield
    cur.state, cur.modules = prev[0], prev[1]


def _risiko(nr, name, felder):
    return save_risiko(RB_DB, {
        "projekt_name": RB_PROJ, "nr": nr, "risk_name": name, "beschreibung": "",
        "framework": "STRIDE", "felder": felder})


@pytest.fixture
def daten():
    ensure_db(DB_PATH)
    rb_save(RB_DB, RB_PROJ, framework="STRIDE", beschreibung="")
    passend = _risiko(1, "passt", {"_source": "cra-cve", "_source_id": CVE,
                                    "_source_projekt": CRA_PROJ})
    andere_cve = _risiko(2, "andere CVE", {"_source": "cra-cve",
                                            "_source_id": "PT-2264-F-010",
                                            "_source_projekt": CRA_PROJ})
    andere_quelle = _risiko(3, "andere Quelle", {"_source": "pentest",
                                                  "_source_id": CVE,
                                                  "_source_projekt": CRA_PROJ})
    fremdes_projekt = _risiko(4, "fremdes Projekt", {"_source": "cra-cve",
                                                      "_source_id": CVE,
                                                      "_source_projekt": "Anderes-CRA"})
    save_projekt(DB_PATH, name=CRA_PROJ, unternehmen="ACME", produkt="Widget",
                 meta={"linked_risk_projekt": RB_PROJ})
    upsert_vuln(DB_PATH, CRA_PROJ, {'cve_id': CVE, 'titel': 'SSRF', 'schwere': 'high',
                                    'cvss_score': 7.7, 'status': 'open'})
    vid = next(v['id'] for v in list_vuln(DB_PATH, CRA_PROJ) if v['cve_id'] == CVE)
    yield {"vid": vid, "passend": passend,
           "nicht": [andere_cve, andere_quelle, fremdes_projekt]}
    delete_projekt(DB_PATH, CRA_PROJ)


def _risk_links(rid):
    return list_links(DB_PATH, projekt_name=CRA_PROJ, object_kind="risk",
                      object_id=str(rid))


def test_verknuepfen_haengt_das_issue_auch_ans_risiko(client, auth_headers, daten):
    url = "https://github.com/acme/app/issues/2260"
    r = client.post(f"/api/cra/projekte/{CRA_PROJ}/vulns/{daten['vid']}/issues/link",
                    json={"url": url}, headers=auth_headers)
    assert r.status_code == 201, r.get_json()
    assert r.get_json()["mitverknuepft"] == [
        {"object_kind": "risk", "object_id": str(daten["passend"])}]
    assert [li.url for li in _risk_links(daten["passend"])] == [url]
    for rid in daten["nicht"]:
        assert _risk_links(rid) == [], rid

    # Idempotent: zweimal verknüpfen ergibt keine zweite Risiko-Verknüpfung.
    r = client.post(f"/api/cra/projekte/{CRA_PROJ}/vulns/{daten['vid']}/issues/link",
                    json={"url": url}, headers=auth_headers)
    assert r.get_json()["mitverknuepft"] == []
    assert len(_risk_links(daten["passend"])) == 1


def test_anlegen_haengt_das_issue_auch_ans_risiko(client, auth_headers, monkeypatch, daten):
    client.put(f"/api/cra/projekte/{CRA_PROJ}/repo-config",
               json={"vcs_publish": {"provider": "github", "repo": "acme/app"}},
               headers=auth_headers)
    monkeypatch.setattr(
        "vcs.github_issues.create_issue",
        lambda *, repo, title, body: _FakeCreated(
            2261, f"https://github.com/{repo}/issues/2261"))
    r = client.post(f"/api/cra/projekte/{CRA_PROJ}/vulns/{daten['vid']}/issues",
                    json={}, headers=auth_headers)
    assert r.status_code == 201, r.get_json()
    links = _risk_links(daten["passend"])
    assert len(links) == 1
    assert links[0].url.endswith("/issues/2261") and links[0].issue_number == 2261


def test_loesen_an_der_schwachstelle_laesst_das_risiko_stehen(client, auth_headers, daten):
    url = "https://github.com/acme/app/issues/2262"
    r = client.post(f"/api/cra/projekte/{CRA_PROJ}/vulns/{daten['vid']}/issues/link",
                    json={"url": url}, headers=auth_headers)
    lid = r.get_json()["link_id"]
    d = client.delete(f"/api/cra/projekte/{CRA_PROJ}/vulns/{daten['vid']}/issues/{lid}",
                      headers=auth_headers)
    assert d.status_code in (200, 204), d.get_json()
    assert len(_risk_links(daten["passend"])) == 1


def test_abgleich_zieht_den_bestand_nach(monkeypatch, daten):
    """Bestandsverknüpfungen aus der Zeit vor #2264 bekommen das Risiko beim Abgleich."""
    from shared import issue_abgleich as ia
    url = "https://github.com/acme/app/issues/2263"
    add_link(DB_PATH, projekt_name=CRA_PROJ, object_kind="vuln",
             object_id=str(daten["vid"]), provider="github", repo="acme/app",
             url=url, issue_number=2263)
    monkeypatch.setattr(ia, "abgleiche_und_markiere",
                        lambda *a, **k: ia.AbgleichErgebnis())
    erg = issue_api.abgleiche_projekt("cra", CRA_PROJ)
    assert erg["mitverknuepft"] == 1
    assert [li.url for li in _risk_links(daten["passend"])] == [url]
    # Der nachgezogene Link ist im selben Lauf schon im Abgleich.
    arten = {li.object_kind for li in list_project_links(DB_PATH, projekt_name=CRA_PROJ)}
    assert arten == {"vuln", "risk"}
    assert erg["total"] == 2
    # Zweiter Lauf: nichts mehr nachzuziehen.
    assert issue_api.abgleiche_projekt("cra", CRA_PROJ)["mitverknuepft"] == 0


def test_ohne_verknuepfte_risikobewertung_kein_fehler(client, auth_headers, daten):
    save_projekt(DB_PATH, name=CRA_PROJ, unternehmen="ACME", produkt="Widget", meta={})
    r = client.post(f"/api/cra/projekte/{CRA_PROJ}/vulns/{daten['vid']}/issues/link",
                    json={"url": "https://github.com/acme/app/issues/1"},
                    headers=auth_headers)
    assert r.status_code == 201, r.get_json()
    assert r.get_json()["mitverknuepft"] == []
