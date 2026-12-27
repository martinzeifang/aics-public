"""#2300: Issue-Verknüpfungen aller Risiken in einer Anfrage.

Die Risiken-Tabelle im CRA lud die Verknüpfungen je Zeile (50 Risiken =
50 Anfragen). Die Sammel-Route liefert dieselben Einträge wie die
Einzel-Routen, gruppiert nach Objekt-ID.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from cra.db import delete_projekt, ensure_db, save_projekt
from server.api.cra import DB_PATH
from shared.issue_links import add_link, ensure_tables, list_links_je_objekt

CRA = "Links2300-CRA"


@pytest.fixture(autouse=True)
def _lizenz():
    from server import license_state
    cur = license_state._current
    prev = (cur.state, list(cur.modules))
    cur.state, cur.modules = 'ok', ['*']
    yield
    cur.state, cur.modules = prev


@pytest.fixture
def projekt():
    ensure_db(DB_PATH)
    save_projekt(DB_PATH, name=CRA, unternehmen="ACME", produkt="W", meta={})
    ensure_tables(DB_PATH)
    for oid, nr in (("7", 1), ("7", 2), ("9", 3)):
        add_link(DB_PATH, projekt_name=CRA, object_kind="risk", object_id=oid,
                 provider="github", repo="acme/app",
                 url=f"https://github.com/acme/app/issues/{nr}",
                 issue_number=nr, title=f"I{nr}")
    # Andere Objektart und anderes Projekt dürfen nicht mitkommen.
    add_link(DB_PATH, projekt_name=CRA, object_kind="requirement", object_id="7",
             provider="github", repo="acme/app",
             url="https://github.com/acme/app/issues/50", issue_number=50, title="R")
    add_link(DB_PATH, projekt_name="Fremd2300", object_kind="risk", object_id="7",
             provider="github", repo="acme/app",
             url="https://github.com/acme/app/issues/60", issue_number=60, title="F")
    yield
    from shared import db as sdb
    for p in (CRA, "Fremd2300"):
        with sdb.connect(DB_PATH) as con:
            con.execute("DELETE FROM linked_issues WHERE projekt_name=?", (p,))
            con.commit()
    delete_projekt(DB_PATH, CRA)


def test_gruppiert_nach_objekt(projekt):
    je = list_links_je_objekt(DB_PATH, projekt_name=CRA, object_kind="risk")
    assert sorted(je) == ["7", "9"]
    assert sorted(li.issue_number for li in je["7"]) == [1, 2]
    assert [li.issue_number for li in je["9"]] == [3]


def test_route_liefert_dasselbe_wie_die_einzelrouten(client, auth_headers, projekt):
    r = client.get(f"/api/cra/projekte/{CRA}/risiken/issue-links", headers=auth_headers)
    assert r.status_code == 200, r.get_data(as_text=True)
    alle = r.get_json()["links"]
    for oid in ("7", "9"):
        einzel = client.get(f"/api/cra/projekte/{CRA}/risiken/{oid}/issues",
                            headers=auth_headers).get_json()
        assert sorted(x["url"] for x in alle[oid]) == sorted(x["url"] for x in einzel)
        assert set(alle[oid][0]) == set(einzel[0])


def test_ohne_anmeldung_abgewiesen(client, projekt):
    r = client.get(f"/api/cra/projekte/{CRA}/risiken/issue-links")
    assert r.status_code in (401, 422)


def test_risiken_tabelle_nutzt_die_sammelabfrage():
    """Die Tabelle übergibt die Verknüpfungen über `vorgeladen`, statt je Zeile zu laden."""
    vue = Path("frontend/src/views/cra/PflichtDokuPanel.vue").read_text(encoding="utf-8")
    assert "/risiken/issue-links" in vue
    zeile = re.search(r'objekt-pfad="risiken"\s*:objekt-id="r\.id"\s*:vorgeladen="[^"]+"', vue)
    assert zeile, "IssueVerknuepfung in der Risiken-Tabelle ohne :vorgeladen"
