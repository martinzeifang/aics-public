"""Lange Issues mit vielen Kommentaren müssen VOLLSTÄNDIG in die Neubewertung
einfließen — kein hartes Abschneiden mehr (Regression zum 5000-Zeichen-Cap).

Zwei Ebenen:
1. ``build_re_assessment_prompt`` schneidet den Issue-Kontext nicht mehr auf
   5000 Zeichen ab (sehr langer Kontext wird verlustfrei verdichtet, #1522).
2. ``fetch_github_issue_details`` / ``fetch_gitlab_issue_details`` holen ALLE
   Kommentar-Seiten, nicht nur die erste (GitHub 30, GitLab 100).

Beide Tests laufen netz- und DB-frei.
"""
from __future__ import annotations


def test_re_assessment_prompt_nimmt_langen_issue_kontext_vollstaendig():
    from risikobewertung.prompts import build_re_assessment_prompt

    risk = {"framework": "STRIDE", "risk_name": "R", "beschreibung": "B",
            "felder": {}, "bewertung": ""}
    marker_anfang = "ANFANG-MARKER-7f3a"
    marker_ende = "ENDE-MARKER-9c2b"
    # > alter 5000-Cap, aber < Verdichtungsschwelle (9000) → wird unverändert
    # übernommen, ohne dass dafür ein KI-Provider nötig ist.
    kommentare = "\n\n---\n\n".join(f"Kommentar {i}: " + ("x" * 80) for i in range(60))
    ctx = marker_anfang + "\n\n" + kommentare + "\n\n" + marker_ende
    assert 5000 < len(ctx) < 9000

    prompt = build_re_assessment_prompt(risk, ctx)

    # Früher wurde bei 5000 Zeichen hart abgeschnitten (+"...") → das Ende fehlte.
    assert marker_anfang in prompt
    assert marker_ende in prompt, "Issue-Kontext wurde abgeschnitten"
    assert "Kommentar 59:" in prompt


def test_github_issue_details_holt_alle_kommentar_seiten(monkeypatch):
    from shared import issue_sync

    gesehen: list[str] = []

    def fake_api(path: str):
        gesehen.append(path)
        if "/comments" not in path:
            return {"title": "T", "state": "open", "body": "B", "html_url": "u"}
        if "&page=1" in path:
            return [{"user": {"login": "a"}, "body": f"c{i}"} for i in range(100)]
        if "&page=2" in path:
            return [{"user": {"login": "a"}, "body": "letzter-kommentar"}]
        return []

    monkeypatch.setattr(issue_sync, "_gh_api_json", fake_api)
    d = issue_sync.fetch_github_issue_details(repo="o/r", number=5)

    assert len(d["comments"]) == 101            # nicht nur die erste Seite (30/100)
    assert d["comments"][-1]["body"] == "letzter-kommentar"
    assert any("&page=2" in p for p in gesehen)  # zweite Seite wurde geholt


def test_gitlab_issue_details_holt_alle_notes_seiten(monkeypatch):
    from shared import issue_sync

    class _Resp:
        def __init__(self, payload):
            self.status_code = 200
            self._p = payload
            self.headers = {"content-type": "application/json"}

        def json(self):
            return self._p

    gesehen: list[str] = []

    def fake_safe_get(url, **kw):
        gesehen.append(url)
        if "/notes" not in url:
            return _Resp({"title": "T", "state": "opened", "description": "D", "web_url": "u"})
        if "&page=1" in url:
            return _Resp([{"author": {"name": "a"}, "body": f"n{i}", "system": False}
                          for i in range(100)])
        if "&page=2" in url:
            return _Resp([{"author": {"name": "a"}, "body": "letzte-note", "system": False}])
        return _Resp([])

    monkeypatch.setattr(issue_sync, "safe_get", fake_safe_get)
    monkeypatch.setattr(issue_sync, "_gl_token", lambda env: "glpat-x")
    # _parse_gitlab_project / _gl_api bauen nur die URL — kein Netz.
    d = issue_sync.fetch_gitlab_issue_details(
        base_url="https://gl.example.com", token_env="GITLAB_TOKEN",
        project="grp/proj", iid=7)

    assert len(d["comments"]) == 101
    assert d["comments"][-1]["body"] == "letzte-note"
    assert any("&page=2" in u for u in gesehen)


def test_loesung_vorschlag_haengt_nicht_am_ki_feld_allein():
    """Der Vorschlag „gelöst" greift auch, wenn das Modell das optionale
    KI-Feld weglässt — bei reduziertem Risiko oder niedrigem Restrisiko. Er
    bleibt ein Vorschlag (der Mensch bestätigt, #1526/#1773)."""
    from server.api.risikobewertung import _loesung_vorschlag

    # Reduziert (Maßnahmen haben gewirkt) → Vorschlag, auch ohne KI-Feld.
    v, b = _loesung_vorschlag({}, 'Mittel', 'reduziert')
    assert v is True and b

    # Niedriges Restrisiko (z. B. Massenlauf ohne risiko_veraenderung) → Vorschlag.
    assert _loesung_vorschlag({}, 'Niedrig')[0] is True
    assert _loesung_vorschlag({}, 'Sehr niedrig')[0] is True

    # Unverändert + weiterhin mittel/hoch → KEIN Vorschlag.
    assert _loesung_vorschlag({}, 'Mittel', 'unveraendert')[0] is False
    assert _loesung_vorschlag({}, 'Hoch')[0] is False

    # Explizites KI-Feld gewinnt und liefert seine Begründung.
    v, b = _loesung_vorschlag({'loesung_vorschlag': True, 'loesung_begruendung': 'behoben'},
                              'Hoch', 'unveraendert')
    assert v is True and b == 'behoben'


def test_neubewertung_ohne_risiko_level_empfiehlt_geloest():
    """#2182: Vergibt die NEUBEWERTUNG kein Risiko-Level mehr (risikowert None →
    leeres Label), existiert das Risiko effektiv nicht mehr — das ist das
    stärkste „gelöst"-Signal und wird empfohlen (kein_level=True). In der
    erstmaligen Auto-Bewertung (kein_level=False) heißt „kein Level" dagegen oft
    nur Modellfehler → dort KEIN Vorschlag."""
    from server.api.risikobewertung import _loesung_vorschlag

    # Neubewertung, kein Level mehr, sonst kein Trigger → empfiehlt gelöst.
    v, b = _loesung_vorschlag({'loesung_vorschlag': False}, '', 'unveraendert',
                              kein_level=True)
    assert v is True
    assert 'Eintrittswahrscheinlichkeit' in b

    # Gleiche Lage ohne Neubewertungs-Kontext (Einzel-Bewertung) → kein Vorschlag.
    assert _loesung_vorschlag({'loesung_vorschlag': False}, '', 'unveraendert',
                              kein_level=False)[0] is False
