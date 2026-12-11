"""Der Vorlagen-Generator deckt jeden Berichtstyp ab (#1790).

Für Cyberwoks gab es zwei Vorlagen, beide **ohne** Berichtstyp und damit
modulweit. Seit #1777 wählt das Berichts-Center je Bericht; eine modulweite
liefert für alle sieben CRA-Dokumente dasselbe Papier — bis hin zur
EU-Konformitätserklärung, deren Aufbau dem Rechtstext gehört.

Geprüft wird das, was beim nächsten neuen Berichtstyp schiefgehen würde: dass
der Generator ihn kennt. Eine Vorlage, die es nicht gibt, fällt sonst erst auf,
wenn jemand den Bericht aufruft und das Standardpapier bekommt.
"""
from __future__ import annotations

import importlib

import pytest


def _katalog(modul: str, pfad: str) -> list:
    return importlib.import_module(pfad).catalog()


_PROVIDER = {
    "cra": "cra.berichte_provider",
    "compliance_audit": "compliance_audit.berichte_provider",
    "nis2": "nis2.berichte_provider",
    "aiact": "ai_act.berichte_provider",
    "dsgvo": "dsgvo.berichte_provider",
    "wiba": "wiba.berichte_provider",
    "risikobewertung": "risikobewertung.berichte_provider",
}


def test_jeder_berichtstyp_hat_einen_bauplan():
    from tools.vorlagen.cyberwoks_plaene import PLAENE

    fehlend = []
    for modul, pfad in _PROVIDER.items():
        for spec in _katalog(modul, pfad):
            if (modul, spec.key) not in PLAENE:
                fehlend.append(f"{modul}/{spec.key}")
    assert not fehlend, (
        "Für diese Berichtstypen fehlt ein Bauplan — der Bericht bekäme das "
        f"Standardpapier statt des Hausdesigns: {fehlend}")


def test_kein_bauplan_ohne_berichtstyp():
    """Die Gegenrichtung: ein Bauplan für einen Typ, den es nicht mehr gibt."""
    from tools.vorlagen.cyberwoks_plaene import PLAENE

    bekannt = {(m, s.key) for m, p in _PROVIDER.items() for s in _katalog(m, p)}
    ueberzaehlig = sorted(set(PLAENE) - bekannt)
    assert not ueberzaehlig, f"Baupläne ohne Berichtstyp: {ueberzaehlig}"


def test_pflichtdokumente_sind_als_solche_gebaut():
    """Für Nachweis und Erklärung sind Angaben vorgeschrieben (#1777).

    Fehlt eine, lässt sich die Vorlage nicht als Standard setzen — der Fehler
    fiele erst beim Einspielen auf.
    """
    from tools.vorlagen.cyberwoks_plaene import PLAENE

    for typ in ("konformitaetsnachweis", "konformitaetserklaerung"):
        assert ("cra", typ) in PLAENE


@pytest.mark.parametrize("modul,typ", [("cra", "gesamt"), ("cra", "konformitaetsnachweis"),
                                       ("dsgvo", "vvt"), ("wiba", "massnahmen")])
def test_bauplan_traegt_titel_und_rechtsgrundlage(modul, typ):
    from tools.vorlagen.cyberwoks_plaene import PLAENE

    dokumentart, titel, _zeile, untertitel, inhalt = PLAENE[(modul, typ)]
    assert dokumentart and not dokumentart.isupper(), "Dokumentart gehört lesbar gesetzt"
    assert "{{" in titel, "Der Titel muss aus den Projektdaten kommen"
    assert untertitel, "Die Rechtsgrundlage gehört unter den Titel"
    assert callable(inhalt)


def test_erklaerung_ohne_vertraulichkeitsvermerk():
    """Die EU-Konformitätserklärung ist ein öffentliches Dokument.

    Anhang II Nr. 6 i.V.m. Art. 13 Abs. 20 verlangt eine Adresse, unter der sie
    abrufbar bleibt. Die am 9. Dezember 2026 ausgestellte Erklärung trug in der
    Kopftabelle „Vertraulich — nur für den Empfänger bestimmt" und in jeder
    Fußzeile „Vertraulich": auf der Produktseite veröffentlicht, hätte sie sich
    selbst widersprochen.
    """
    from tools.vorlagen.cyberwoks_plaene import OEFFENTLICH, _infos

    assert ("cra", "konformitaetserklaerung") in OEFFENTLICH

    felder = dict(_infos("cra", "EU-Konformitätserklärung", oeffentlich=True))
    assert "Vertraulichkeit" not in felder
    # Die übrigen Angaben bleiben: der Vermerk fällt weg, nicht die Kopftabelle.
    assert felder["Dokument"] == "EU-Konformitätserklärung"
    assert "Stand" in felder

    # Gegenprobe: jedes andere Dokument behält den Vermerk.
    assert "Vertraulichkeit" in dict(_infos("cra", "CRA-Gesamtbericht"))


def test_fusszeile_oeffentlicher_dokumente_ohne_vertraulich():
    """Der Vermerk stand auch in der Fußzeile — auf jeder einzelnen Seite."""
    from tools.vorlagen.cyberwoks_plaene import OEFFENTLICH, PLAENE
    from tools.vorlagen.erzeuge_cyberwoks import fusszeile

    rechtsgrundlage = "Art. 28 i.V.m. Anhang V · Verordnung (EU) 2024/2847"

    offen = fusszeile(rechtsgrundlage, oeffentlich=True)
    assert "Vertraulich" not in offen
    assert offen.startswith("{{ projekt.unternehmen }}")
    assert rechtsgrundlage in offen

    zu = fusszeile(rechtsgrundlage, oeffentlich=False)
    assert zu.startswith("Vertraulich · ")

    # Nur die Erklärung ist öffentlich; alles andere behält den Vermerk.
    assert set(OEFFENTLICH) <= set(PLAENE)
    assert OEFFENTLICH == {("cra", "konformitaetserklaerung")}


def _inhalt_in_leeres_dokument(inhalt) -> bytes:
    """Eine ``inhalt``-Funktion aus den Plänen in ein leeres Dokument schreiben.

    Ohne Rohling — die Formatvorlagen fallen auf die Vorgaben zurück
    (``stil_finden`` liefert ``None``). So braucht der Test das Hausbriefpapier
    nicht, prüft aber denselben Textkörper, den der Generator erzeugt.
    """
    import io

    from docx import Document

    doc = Document()
    inhalt(doc)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _body_text(docx_bytes: bytes) -> str:
    import io
    import re
    import zipfile

    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as z:
        body = z.read("word/document.xml").decode("utf-8", "replace")
    return " ".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", body, re.S))


def test_kundenfassung_vorlage_ohne_reifegrad():
    """#2206: Die CRA-Kundenfassung führt keinen Reifegrad/Prozentwert.

    Der Kontext bleibt numerisch (``cra/template_context.py``); die **Vorlage**
    darf die Zahl nicht zeigen. Ein voll konformes Produkt — jede Anforderung auf
    der Schwelle „erfüllt" = 4 = 75 % — läse sich sonst wie „nicht fertig". Betraf
    zwei Stellen: die Kennzahl „Umsetzungsgrad" und die Kapitel-Aufzählung.
    """
    from tools.vorlagen.cyberwoks_plaene import cra_kundenfassung

    text = _body_text(_inhalt_in_leeres_dokument(cra_kundenfassung))
    assert "reifegrad_pct" not in text
    assert "Umsetzungsgrad" not in text
    # Die sachliche Anzahl geprüfter Anforderungen (kein Prozentwert) bleibt.
    assert "geprüfte Anforderungen" in text


def test_euke_vorlage_zeigt_ce_gegatet(tmp_path):
    """#2207: Die EU-KE führt das CE-Zeichen, gegatet über ``doc.ce.darf``.

    Der Vorlagen-Pfad bettet ``ce_mark`` nicht selbst ein (das tut nur der
    programmatische Renderer), also muss die Vorlage das Zeichen führen. Geprüft
    wird über den **echten** App-Renderer: angebracht → Bild + Fundstelle; nicht
    angebracht → kein Bild, sondern die Begründung.
    """
    import io
    import zipfile

    pytest.importorskip("docxtpl")
    from tools.vorlagen.cyberwoks_plaene import cra_konformitaetserklaerung
    from shared.templates.engine import render_docx_from_path

    vorlage = _inhalt_in_leeres_dokument(cra_konformitaetserklaerung)

    # Struktur: Bild eingebettet, Gate samt else-Zweig vorhanden.
    with zipfile.ZipFile(io.BytesIO(vorlage)) as z:
        assert any(n.startswith("word/media/") for n in z.namelist()), \
            "Die CE-Grafik muss eingebettet sein"
    body = _body_text(vorlage)
    assert "if doc.ce.darf" in body
    assert "doc.ce.grund" in body

    pfad = tmp_path / "euke.docx"
    pfad.write_bytes(vorlage)

    def gerendert(doc_ctx: dict) -> tuple[bool, str]:
        out = render_docx_from_path(pfad, {"doc": doc_ctx})
        with zipfile.ZipFile(io.BytesIO(out)) as z:
            doc_xml = z.read("word/document.xml").decode("utf-8", "replace")
        return "<w:drawing" in doc_xml, _body_text(out)

    # 1) CE angebracht → Bild + Fundstelle.
    bild_an, text_an = gerendert({"ce": {
        "darf": True, "grund": "", "angebracht_am": "2026-12-09",
        "ort": "Musterstadt", "nachweis": "x"}})
    assert bild_an, "Bei angebrachter Kennzeichnung muss das CE-Bild erscheinen"
    assert "angebracht (seit 2026-12-09, Musterstadt)" in text_an

    # 2) Nicht angebracht, aber Begründung → kein Bild, Begründung + Überschrift.
    bild_aus, text_aus = gerendert({"ce": {
        "darf": False, "grund": "CE-Kennzeichnung noch nicht angebracht",
        "angebracht_am": "", "ort": "", "nachweis": ""}})
    assert not bild_aus, "Ohne Kennzeichnung darf kein CE-Bild erscheinen"
    assert "noch nicht angebracht" in text_aus
    assert "CE-Kennzeichnung" in text_aus

    # 3) Gar kein doc.ce (z. B. ältere Instanz ohne den #2207-Kontext) → der ganze
    # Block verschwindet, keine leere „CE-Kennzeichnung"-Überschrift bleibt stehen.
    bild_leer, text_leer = gerendert({})
    assert not bild_leer
    assert "CE-Kennzeichnung" not in text_leer
