"""Sprint #52 (#2226–#2233) — sichtbar unterschreiben wie DocuSign.

Getragen wird das von **Rundläufen über REST**: PDF anlegen → Felder setzen →
unterschreiben → Ergebnis rendern. Geprüft wird nicht, ob eine Funktion
gerufen wurde, sondern ob im fertigen PDF **an der gewählten Stelle** Tinte
steht und daneben nicht (Lehre #2218: Tests, die den echten Weg umgehen, sind
Behauptungen). Die Koordinaten-Umrechnung (oben links ↔ unten links,
Crop-Box) ist die Stelle, an der ein Fehler still eine Unterschrift neben die
Linie setzt — deshalb ist sie über Pixel geprüft.
"""
from __future__ import annotations

import base64
import io

import pytest


def _b64(d: bytes) -> str:
    return base64.b64encode(d).decode("ascii")


def _pdf(seiten: int = 2, *, crop: bool = False, linie: bool = False) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b, pagesize=A4)
    for i in range(seiten):
        if crop:
            # Crop-Box mit Versatz — die Umrechnung muss ihn berücksichtigen.
            c.setCropBox((50, 60, 545, 780))
        c.drawString(72, 700, f"Seite {i + 1}")
        if linie and i == seiten - 1:
            c.drawString(72, 200, "Ort, Datum: Berlin, 10.12.2026")
            c.drawString(72, 150, "_" * 40)
            c.drawString(72, 135, "Name, Funktion")
        c.showPage()
    c.save()
    return b.getvalue()


def _tinte(png: bytes, box: tuple[float, float, float, float]) -> int:
    """Dunkle Pixel im relativen Bereich (x, y, b, h) eines PNG."""
    from PIL import Image

    bild = Image.open(io.BytesIO(png)).convert("L")
    w, h = bild.size
    x, y, bb, hh = box
    ausschnitt = bild.crop((int(x * w), int(y * h), int((x + bb) * w), int((y + hh) * h)))
    return sum(1 for p in ausschnitt.getdata() if p < 160)


@pytest.fixture
def cfg_tmp(tmp_path, monkeypatch):
    from shared.signatur import konfig

    pfad = tmp_path / "signatur.config.json"
    orig_lade, orig_speichere = konfig.lade, konfig.speichere
    monkeypatch.setattr(konfig, "lade", lambda p=pfad: orig_lade(p))
    monkeypatch.setattr(konfig, "speichere", lambda cfg, p=pfad: orig_speichere(cfg, p))
    return pfad


def _anlegen(client, h, pdf: bytes, stufe: str = "SES") -> int:
    r = client.post("/api/signatur/vorgaenge", headers=h, json={
        "dokument_b64": _b64(pdf), "stufe": stufe, "titel": "pytest Unterschrift",
        "projekt_name": "pytest-2226"})
    assert r.status_code == 201, r.json
    return r.json["id"]


FELD = {"typ": "unterschrift", "seite": 2, "x": 0.1, "y": 0.6, "breite": 0.35, "hoehe": 0.08}


# ── U1 Seitenvorschau ───────────────────────────────────────────────────────

def test_kein_pdf_wird_beim_anlegen_abgewiesen(client, auth_headers, cfg_tmp, pg):
    r = client.post("/api/signatur/vorgaenge", headers=auth_headers, json={
        "dokument_b64": _b64(b"PK\x03\x04 ein docx"), "titel": "x"})
    assert r.status_code == 400
    assert "kein PDF" in r.json["error"]


def test_seiten_und_bild(client, auth_headers, cfg_tmp, pg):
    dok = _anlegen(client, auth_headers, _pdf(3))
    r = client.get(f"/api/signatur/vorgaenge/{dok}/seiten", headers=auth_headers)
    assert r.status_code == 200, r.json
    assert r.json["anzahl"] == 3
    assert round(r.json["seiten"][0]["breite_pt"]) == 595
    r = client.get(f"/api/signatur/vorgaenge/{dok}/seiten/2?breite=400", headers=auth_headers)
    assert r.status_code == 200
    from PIL import Image

    bild = Image.open(io.BytesIO(base64.b64decode(r.json["png_b64"])))
    assert bild.width == 400
    assert client.get(f"/api/signatur/vorgaenge/{dok}/seiten/9",
                      headers=auth_headers).status_code == 400
    # Breite wird gedeckelt — keine 20000-px-Renderings auf Zuruf.
    r = client.get(f"/api/signatur/vorgaenge/{dok}/seiten/1?breite=20000", headers=auth_headers)
    assert Image.open(io.BytesIO(base64.b64decode(r.json["png_b64"]))).width == 1600


# ── U2 Unterschriftsbild ────────────────────────────────────────────────────

def test_generator_alle_stile_mit_umlauten():
    from PIL import Image
    from shared.signatur import bild

    for s in bild.STILE:
        png = bild.generiere("Jürgen Müßig-Öztürk", s)
        im = Image.open(io.BytesIO(png))
        assert im.mode == "RGBA" and im.width > im.height
        assert im.getchannel("A").getextrema()[0] == 0  # transparent
    with pytest.raises(ValueError):
        bild.generiere("", "dancing")
    with pytest.raises(ValueError):
        bild.generiere("Max", "comic-sans")


def test_upload_wird_freigestellt_und_geprueft():
    from PIL import Image, ImageDraw
    from shared.signatur import bild

    im = Image.new("RGB", (600, 200), "white")
    ImageDraw.Draw(im).line((20, 150, 560, 40), fill=(10, 10, 80), width=8)
    puffer = io.BytesIO()
    im.save(puffer, format="JPEG")
    png = bild.normalisiere(puffer.getvalue())
    out = Image.open(io.BytesIO(png))
    assert out.mode == "RGBA"
    assert out.getpixel((0, 0))[3] == 0          # Papier ist transparent
    assert out.width < 600                       # Rand beschnitten

    leer = io.BytesIO()
    Image.new("RGB", (100, 50), "white").save(leer, format="PNG")
    with pytest.raises(ValueError, match="leer"):
        bild.normalisiere(leer.getvalue())
    with pytest.raises(ValueError, match="PNG oder JPEG"):
        bild.normalisiere(b"GIF89a....")
    with pytest.raises(ValueError, match="2 MB"):
        bild.normalisiere(b"\x89PNG\r\n\x1a\n" + b"0" * (3 * 1024 * 1024))


def test_pixelbombe_wird_vor_dem_dekodieren_abgewiesen():
    from PIL import Image
    from shared.signatur import bild

    puffer = io.BytesIO()
    Image.new("1", (5000, 5000), 1).save(puffer, format="PNG")  # 25 MP, winzige Datei
    with pytest.raises(ValueError, match="Pixel"):
        bild.normalisiere(puffer.getvalue())


def test_meine_unterschrift_speichern_lesen_loeschen(client, auth_headers, cfg_tmp, pg):
    r = client.put("/api/signatur/unterschrift/meine", headers=auth_headers,
                   json={"art": "generiert", "name": "Max Mustermann", "stil": "allura"})
    assert r.status_code == 200, r.json
    assert r.json["vorhanden"] and r.json["stil"] == "allura"
    r = client.get("/api/signatur/unterschrift/meine", headers=auth_headers)
    assert r.json["vorhanden"] and r.json["png_b64"]
    assert client.delete("/api/signatur/unterschrift/meine",
                         headers=auth_headers).json["geloescht"] is True
    assert client.get("/api/signatur/unterschrift/meine",
                      headers=auth_headers).json == {"vorhanden": False}


# ── U3 Felder ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("feld,grund", [
    ({**FELD, "x": 0.8}, "außerhalb"),
    ({**FELD, "seite": 3}, "Seite 3"),
    ({**FELD, "typ": "stempel"}, "Typ"),
    ({**FELD, "breite": 0.001}, "zu klein"),
    ({**FELD, "x": "abc"}, "nicht lesbar"),
])
def test_felder_werden_serverseitig_geprueft(client, auth_headers, cfg_tmp, pg, feld, grund):
    dok = _anlegen(client, auth_headers, _pdf(2))
    r = client.put(f"/api/signatur/vorgaenge/{dok}/felder", headers=auth_headers,
                   json={"felder": [feld]})
    assert r.status_code == 400
    assert grund in r.json["error"]


def test_vorschlag_findet_die_unterschriftslinie(client, auth_headers, cfg_tmp, pg):
    dok = _anlegen(client, auth_headers, _pdf(2, linie=True))
    v = client.get(f"/api/signatur/vorgaenge/{dok}/felder/vorschlag",
                   headers=auth_headers).json["vorschlaege"]
    assert v, "Die Linie wurde nicht gefunden"
    erster = v[0]
    assert erster["seite"] == 2 and erster["anker"] == "linie"
    # Die Linie steht bei y=150pt von unten → ~0.82 von oben; das Feld endet knapp darüber.
    assert 0.70 < erster["y"] + erster["hoehe"] < 0.84
    # Ohne Linie kein Vorschlag — geraten wird nicht.
    dok2 = _anlegen(client, auth_headers, _pdf(1))
    assert client.get(f"/api/signatur/vorgaenge/{dok2}/felder/vorschlag",
                      headers=auth_headers).json["vorschlaege"] == []


# ── U4 Stempeln + Versiegeln ────────────────────────────────────────────────

@pytest.mark.parametrize("crop", [False, True])
def test_rundlauf_ses_tinte_steht_an_der_gewaehlten_stelle(client, auth_headers, cfg_tmp,
                                                           pg, crop):
    dok = _anlegen(client, auth_headers, _pdf(2, crop=crop))
    felder = [FELD, {"typ": "datum", "seite": 2, "x": 0.55, "y": 0.6,
                     "breite": 0.2, "hoehe": 0.03}]
    r = client.post(f"/api/signatur/vorgaenge/{dok}/unterschreiben", headers=auth_headers,
                    json={"zustimmung": True, "felder": felder, "speichern": True,
                          "bild": {"art": "generiert", "name": "Max Mustermann",
                                   "stil": "dancing"}})
    assert r.status_code == 200, r.json
    assert r.json["status"] == "signiert" and r.json["felder"] == 2

    def seite(fassung: str, nr: int) -> bytes:
        rr = client.get(f"/api/signatur/vorgaenge/{dok}/seiten/{nr}?breite=600&fassung={fassung}",
                        headers=auth_headers)
        assert rr.status_code == 200, rr.json
        return base64.b64decode(rr.json["png_b64"])

    box = (FELD["x"], FELD["y"], FELD["breite"], FELD["hoehe"])
    import os
    if os.environ.get("AICS_UNTERSCHRIFT_PNG"):
        open(os.environ["AICS_UNTERSCHRIFT_PNG"] + f"_{crop}.png", "wb").write(seite("signiert", 2))
    assert _tinte(seite("", 2), box) == 0                 # Original unverändert
    assert _tinte(seite("signiert", 2), box) > 200        # Unterschrift steht da
    assert _tinte(seite("signiert", 2), (0.55, 0.3, 0.35, 0.08)) == 0  # nicht woanders
    assert _tinte(seite("signiert", 1), box) == 0         # nicht auf Seite 1

    # Unterzeichner + Revisionspfad
    d = client.get(f"/api/signatur/vorgaenge/{dok}", headers=auth_headers).json
    assert [u["status"] for u in d["unterzeichner"]] == ["signiert"]
    assert any(e["ereignis"] == "unterschrift.gestempelt" for e in d["ereignisse"])
    # SES: das ausgelieferte Dokument ist das versiegelte (Hash stimmt)
    pdf = client.get(f"/api/signatur/vorgaenge/{dok}/dokument", headers=auth_headers).data
    import hashlib

    assert hashlib.sha256(pdf).hexdigest() == d["vorgang"]["signiert_sha256"]
    # „speichern" hat die Unterschrift für die nächste Unterschrift gemerkt
    assert client.get("/api/signatur/unterschrift/meine",
                      headers=auth_headers).json["vorhanden"]
    # Nach dem Signieren sind die Felder eingefroren
    assert client.put(f"/api/signatur/vorgaenge/{dok}/felder", headers=auth_headers,
                      json={"felder": [FELD]}).status_code == 400
    client.delete("/api/signatur/unterschrift/meine", headers=auth_headers)


def test_ohne_zustimmung_428_und_nichts_passiert(client, auth_headers, cfg_tmp, pg):
    dok = _anlegen(client, auth_headers, _pdf(2))
    r = client.post(f"/api/signatur/vorgaenge/{dok}/unterschreiben", headers=auth_headers,
                    json={"felder": [FELD], "bild": {"art": "generiert", "name": "M"}})
    assert r.status_code == 428
    d = client.get(f"/api/signatur/vorgaenge/{dok}", headers=auth_headers).json
    assert d["vorgang"]["status"] == "entwurf" and not d["unterzeichner"]


def test_ohne_unterschriftsfeld_400(client, auth_headers, cfg_tmp, pg):
    dok = _anlegen(client, auth_headers, _pdf(2))
    r = client.post(f"/api/signatur/vorgaenge/{dok}/unterschreiben", headers=auth_headers,
                    json={"zustimmung": True, "felder": [{**FELD, "typ": "datum"}],
                          "bild": {"art": "generiert", "name": "M"}})
    assert r.status_code == 400
    assert "Unterschriftsfeld" in r.json["error"]


def test_meine_ohne_gespeicherte_400(client, auth_headers, cfg_tmp, pg):
    client.delete("/api/signatur/unterschrift/meine", headers=auth_headers)
    dok = _anlegen(client, auth_headers, _pdf(2))
    r = client.post(f"/api/signatur/vorgaenge/{dok}/unterschreiben", headers=auth_headers,
                    json={"zustimmung": True, "felder": [FELD], "bild": {"art": "meine"}})
    assert r.status_code == 400


def test_aes_rundlauf_sichtbar_und_signatur_intakt(client, auth_headers, cfg_tmp, pg):
    """AES: Die PAdES-Signatur deckt das Dokument MIT sichtbarer Unterschrift ab."""
    zid = client.post("/api/signatur/zertifikate/haus-ca", headers=auth_headers,
                      json={"name": "pytest 2226", "organisation": "pytest"}).json["zertifikat_id"]
    client.put("/api/signatur/config", headers=auth_headers,
               json={"anbieter": {"lokal": {"zertifikat_id": zid}}})
    dok = _anlegen(client, auth_headers, _pdf(2), stufe="AES")
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (500, 160), "white")
    ImageDraw.Draw(im).ellipse((20, 20, 480, 140), outline=(0, 0, 90), width=10)
    p = io.BytesIO()
    im.save(p, format="PNG")
    r = client.post(f"/api/signatur/vorgaenge/{dok}/unterschreiben", headers=auth_headers,
                    json={"zustimmung": True, "felder": [FELD],
                          "bild": {"art": "hochgeladen", "png_b64": _b64(p.getvalue())}})
    assert r.status_code == 200, r.json
    pdf = client.get(f"/api/signatur/vorgaenge/{dok}/dokument", headers=auth_headers).data
    v = client.post("/api/signatur/verifizieren", headers=auth_headers,
                    json={"dokument_b64": _b64(pdf)}).json
    assert v["intakt"] is True, v
    assert "Keine eingebettete Signatur gefunden." not in v["hinweise"]


def test_externer_anbieter_wird_abgewiesen(pg, tmp_path):
    from shared.signatur import archiv, db as sdb, engine

    db = sdb.DB_PATH
    dok = sdb.erstelle_dokument(db, herkunft_modul="signatur", original_sha256=archiv.sha256(b"x"),
                                stufe="QES", titel="extern", anbieter="docusign")
    with pytest.raises(ValueError, match="lokalen Anbieter"):
        engine.unterschreiben(db, dok, _pdf(1), signatur_png=b"", person="X")


def test_gedrehte_seite_wird_benannt():
    from shared.signatur import stempel

    with pytest.raises(ValueError, match="gedreht"):
        stempel.nutzerbox(FELD, {"l": 0, "b": 0, "r": 595, "t": 842, "drehung": 90})


# ── #2235: ein Entwurf wird nicht unterzeichnet ─────────────────────────────

def _entwurf_pdf(marker: str) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b, pagesize=A4)
    c.drawString(72, 700, "EU-Konformitätserklärung")
    c.drawString(72, 680, marker)   # Helvetica/WinAnsi kennt den Gedankenstrich
    c.drawString(72, 150, "_" * 40)
    c.save()
    return b.getvalue()


@pytest.mark.parametrize("marker", ["ENTWURF — nicht ausgestellt", "DRAFT — not issued"])
def test_entwurf_wird_beim_anlegen_abgewiesen(client, auth_headers, cfg_tmp, pg, marker):
    r = client.post("/api/signatur/vorgaenge", headers=auth_headers, json={
        "dokument_b64": _b64(_entwurf_pdf(marker)), "titel": "Entwurf"})
    assert r.status_code == 409, r.json
    assert "Entwurf" in r.json["error"]


def test_entwurf_wird_auch_beim_versiegeln_abgewiesen(pg):
    """Zweiter Boden: Auch ein Vorgang, der am Anlegen vorbei entstand, wird nicht versiegelt."""
    from shared.signatur import archiv, db as sdb, engine, seiten

    db = sdb.DB_PATH
    pdf = _entwurf_pdf("ENTWURF — nicht ausgestellt")
    dok = sdb.erstelle_dokument(db, herkunft_modul="cra", original_sha256=archiv.sha256(pdf),
                                stufe="SES", titel="Entwurf direkt", anbieter="lokal")
    with pytest.raises(seiten.EntwurfNichtSignierbar):
        engine.versiegele_lokal(db, dok, pdf)
    with pytest.raises(seiten.EntwurfNichtSignierbar):
        engine.unterschreiben(db, dok, pdf, signatur_png=b"", person="X", felder=[FELD | {"seite": 1}])
    v = sdb.lade_dokument(db, dok)
    assert v["status"] == "entwurf" and not v["signiert_sha256"]
    assert sdb.liste_unterzeichner(db, dok) == []      # keine Nebenwirkung


def test_entwurfsmarker_kommen_aus_den_erklaerungsmodulen():
    """Keine abgeschriebene Liste (#1731): Die Marker stammen aus doc_export.TEXTE."""
    from cra import doc_export as cra_doc
    from ai_act import doc_export as ai_doc
    from shared.signatur import seiten

    erwartet = {t["entwurf_marker"] for t in cra_doc.TEXTE.values()} | \
               {t["entwurf_marker"] for t in ai_doc.TEXTE.values()}
    assert set(seiten._entwurf_marker()) == erwartet


def test_echte_cra_entwurfserklaerung_wird_erkannt(pg):
    """Gegen das echte Erzeugnis, nicht gegen einen nachgebauten Text."""
    from cra import db as cdb, doc_export
    from shared.signatur import seiten

    name = "pytest-Unterschrift-Entwurf-2235"
    cdb.ensure_db(doc_export.DB_PATH)
    cdb.delete_projekt(doc_export.DB_PATH, name)
    cdb.save_projekt(doc_export.DB_PATH, name, unternehmen="Pytest GmbH", produkt="P")
    try:
        try:
            pdf = doc_export.build(name, fmt="pdf")
        except Exception as exc:  # noqa: BLE001 — ohne Konverter kein PDF
            pytest.skip(f"PDF-Konverter nicht verfügbar: {exc}")
        with pytest.raises(seiten.EntwurfNichtSignierbar):
            seiten.pruefe_kein_entwurf(pdf)
    finally:
        cdb.delete_projekt(doc_export.DB_PATH, name)


def test_vorschlag_ueberdeckt_die_zeile_darueber_nicht():
    """#2240: In der EU-KE steht „Ort, Datum" knapp über der Linie — das Feld
    darf diese Zeile nicht überdecken (sonst wird über Ort und Datum gestempelt)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from shared.signatur import vorschlag

    b = io.BytesIO()
    c = canvas.Canvas(b, pagesize=A4)
    c.drawString(72, 182, "Laichingen, 2026-10-22")      # ~32 pt über der Linie
    c.drawString(72, 150, "_" * 40)
    c.save()
    v = vorschlag.vorschlaege(b.getvalue())[0]
    h = 841.89
    feld_oben_pt = v["y"] * h
    text_unten_pt = h - 182 + 3        # Grundlinie + Unterlänge, von oben
    assert feld_oben_pt >= text_unten_pt - 1, (feld_oben_pt, text_unten_pt)
    assert v["hoehe"] * h >= vorschlag.MIN_HOEHE_PT - 0.5
    # Ohne Text darüber bleibt es bei der vollen Höhe.
    b2 = io.BytesIO()
    c = canvas.Canvas(b2, pagesize=A4)
    c.drawString(72, 150, "_" * 40)
    c.save()
    assert abs(vorschlag.vorschlaege(b2.getvalue())[0]["hoehe"] * h - vorschlag.FELD_HOEHE_PT) < 0.5
