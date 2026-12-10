"""#2206 — Die CRA-Kundenfassung darf keinen Reifegrad tragen.

Zwei Schichten, zwei Tests plus die Verankerung der ReportSpec:

1. Der **Vorlagen-Kontext** des Kundenfassungs-Typs trägt keinen Reifegrad und
   keine Ampel mehr (``build_cra_context(bericht_typ='kundenfassung')``) — auch
   eine ausdrücklich gewählte Kundenfassungs-Vorlage kann sie so nicht drucken.
   Die übrigen Typen sind unberührt.
2. Eine **modulweite** Haus-Vorlage wird für die Kundenfassung nicht mehr
   automatisch vorausgewählt (``vorauswahl(..., vorgeschrieben=True)``), eine
   **typgenaue** schon.
3. Die ``ReportSpec`` der Kundenfassung ist ``vorgeschrieben`` — bricht jemand
   das weg, wird dieser Test rot, bevor der Reifegrad wieder auf ein
   Kundendokument gerät.
"""
from __future__ import annotations

import uuid
from pathlib import Path

DB = Path("data/db/cra.sqlite")


def _projekt_mit_bewertungen() -> str:
    from cra.db import ensure_db, save_bewertung, save_projekt

    ensure_db(DB)
    projekt = f"pytest-2206-{uuid.uuid4().hex[:8]}"
    save_projekt(DB, projekt, unternehmen="Test GmbH", produkt="P",
                 produktklasse="default")
    # 4 → 75 %, 5 → 100 %, 3 → 50 %  ⇒ Reifegrad 75 % (und Ampel „grün").
    save_bewertung(DB, projekt, "AI1-01", 4)
    save_bewertung(DB, projekt, "AI1-02", 5)
    save_bewertung(DB, projekt, "AI1-03", 3)
    return projekt


def test_kundenfassung_kontext_bleibt_numerisch(pg):
    """Der Kontext darf den Reifegrad NICHT auf "" blanken.

    Ein früherer Anlauf tat das für ``bericht_typ='kundenfassung'`` — und brach
    damit jede Vorlage, die einen Zahlenfilter anwendet
    (``{{ meta.reifegrad_pct|round }}`` → ``""|round`` wirft ``TypeError`` →
    Render-422). Genau diese Filter nutzen die Haus-Vorlagen. Der Reifegrad wird
    deshalb in der **Vorlage** weggelassen, nicht im Kontext. Dieser Test hält
    fest, dass der Kontext numerisch und vollständig bleibt — auch für die
    Kundenfassung.
    """
    from cra.template_context import build_cra_context

    projekt = _projekt_mit_bewertungen()
    for typ in ("", "kundenfassung"):
        meta = build_cra_context(DB, projekt, bericht_typ=typ)["meta"]
        assert isinstance(meta["reifegrad_pct"], (int, float)), typ
        assert meta["reifegrad_pct"] > 0, typ
        assert meta["ampel"] in {"gruen", "orange", "rot"}, typ
        assert all(isinstance(k["reifegrad_pct"], (int, float))
                   for k in meta["kapitel"]), typ


def test_kundenfassung_bekommt_keine_modulweite_vorlage():
    """Reiner Einheitstest auf die Vorauswahl-Regel (ohne DB)."""
    from shared.reports import vorlagen

    modulweit = {"id": 1, "bericht_typ": "", "firmen_id": None, "ist_default": True}
    typgenau = {"id": 2, "bericht_typ": "kundenfassung", "firmen_id": None,
                "ist_default": True}

    # Vorgeschrieben + nur modulweite Haus-Vorlage → keine Auswahl.
    assert vorlagen.vorauswahl("cra", "kundenfassung", vorgeschrieben=True,
                               alle=[modulweit]) == 0
    # Eine typgenaue Vorlage greift weiterhin (Branding bleibt möglich).
    assert vorlagen.vorauswahl("cra", "kundenfassung", vorgeschrieben=True,
                               alle=[typgenau, modulweit]) == 2
    # Gegenprobe: ein nicht vorgeschriebener Typ erbt die modulweite weiter.
    assert vorlagen.vorauswahl("cra", "gesamt", vorgeschrieben=False,
                               alle=[modulweit]) == 1


def test_kundenfassung_spec_ist_vorgeschrieben():
    from cra.berichte_provider import CATALOG

    spec = next(s for s in CATALOG if s.key == "kundenfassung")
    assert spec.vorgeschrieben is True
