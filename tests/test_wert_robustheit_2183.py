"""#2183: KI-Feldwerte außerhalb des Schemas robust behandeln.

Die KI lieferte bei der Neubewertung von #45 (OCTAVE) ``octave_prob="Sehr
Niedrig"`` — außerhalb der Skala (nur Niedrig/Mittel/Hoch) → ``berechne_risiko``
gab ``(None,'','')`` → Risiko „unbewertet". ``_wert`` toleriert jetzt
Groß/Klein und Verstärker als Rückfall; exakte Treffer bleiben unverändert.

DB-frei: ``risikobewertung.frameworks`` ist reine Rechenlogik.
"""
from risikobewertung.frameworks import _wert, berechne_risiko

_S = [("Niedrig", 1), ("Mittel", 2), ("Hoch", 3)]


def test_exakter_treffer_unveraendert():
    assert _wert(_S, "Niedrig") == 1
    assert _wert(_S, "Hoch") == 3


def test_gross_klein_egal():
    assert _wert(_S, "niedrig") == 1
    assert _wert(_S, "HOCH") == 3


def test_verstaerker_wird_auf_gueltiges_level_abgebildet():
    # Der gemeldete Fall: "Sehr Niedrig" existiert in der Skala nicht.
    assert _wert(_S, "Sehr Niedrig") == 1
    assert _wert(_S, "Sehr Hoch") == 3
    assert _wert(_S, "very low".replace("low", "Niedrig")) == 1  # "very Niedrig"
    assert _wert(_S, "extrem Hoch") == 3


def test_unbekannt_bleibt_none():
    # Robustheit heißt nicht raten: ein echt fremder Wert bleibt None.
    assert _wert(_S, "Unbekannt") is None
    assert _wert(_S, "") is None
    assert _wert(_S, "Sehr Grün") is None


def test_feineres_schema_matcht_sehr_niedrig_exakt_zuerst():
    # Wo "Sehr niedrig" ein GÜLTIGER Wert ist, greift der exakte Treffer —
    # der Verstärker-Rückfall darf ihn nicht überstimmen.
    fein = [("Sehr niedrig", 1), ("Niedrig", 2), ("Mittel", 3)]
    assert _wert(fein, "Sehr niedrig") == 1
    assert _wert(fein, "Niedrig") == 2


def test_octave_45_rechnet_statt_unbewertet():
    """Der #45-Datensatz: 'Sehr Niedrig' + niedrige Impacts ergibt jetzt ein
    echtes niedriges Level statt (None,'')."""
    felder = {
        "octave_actor": "Intern", "octave_motive": "Absichtlich",
        "octave_access": "Anwendungsebene", "octave_prob": "Sehr Niedrig",
        "impact_rep": "Niedrig", "impact_fin": "Niedrig",
        "impact_prod": "Niedrig", "impact_safety": "Kein Einfluss",
        "impact_fines": "Niedrig",
    }
    score, label, _ = berechne_risiko("OCTAVE", felder)
    assert score == 4
    assert label == "Niedrig"
