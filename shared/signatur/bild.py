"""Das Unterschriftsbild — erzeugen, prüfen, beschriften (U2/U4, #2228/#2230).

Drei Herkünfte wie in DocuSign („Adopt signature"):

* **generiert** — der Name in einer Handschrift-Schrift. Die Schriften liegen
  unter ``schriften/`` (SIL Open Font License 1.1, Lizenztexte daneben) und
  werden **serverseitig** gerendert: Die Vorschau im Browser und das Bild im PDF
  stammen aus derselben Funktion, eine zweite Darstellung im Frontend könnte
  davon abweichen.
* **gezeichnet** — ein Canvas-PNG aus dem Browser.
* **hochgeladen** — PNG/JPEG der Person.

Gezeichnete und hochgeladene Bilder laufen durch :func:`normalisiere`: Magic
Bytes, Größen- und Pixelgrenze **vor** dem Dekodieren (Dekompressionsbombe),
Neukodierung als PNG ohne Metadaten, heller Hintergrund wird transparent und
der Rand beschnitten — sonst läge ein weißes Rechteck über dem Dokument.
"""
from __future__ import annotations

import base64
import io
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

SCHRIFTEN_DIR = Path(__file__).parent / "schriften"

#: Generator-Stile: Schlüssel → (Datei, Anzeigename). Reihenfolge = Anzeige.
STILE: dict[str, tuple[str, str]] = {
    "dancing": ("DancingScript.ttf", "Dancing Script"),
    "greatvibes": ("GreatVibes.ttf", "Great Vibes"),
    "allura": ("Allura.ttf", "Allura"),
    "caveat": ("Caveat.ttf", "Caveat"),
}
STANDARD_STIL = "dancing"

#: Tinte: ein dunkles Blau, wie ein Kugelschreiber — schwarz liest sich auf
#: einem Ausdruck wie gedruckter Text.
TINTE = (22, 38, 120, 255)

MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_PIXEL = 12_000_000
MAX_BREITE_PX = 1600
MAX_NAME = 80

#: Schwelle, ab der ein Pixel als Papier gilt (0..255 Helligkeit).
PAPIER_SCHWELLE = 235


def _pil():
    from PIL import Image, ImageDraw, ImageFont

    return Image, ImageDraw, ImageFont


def stile() -> list[dict[str, str]]:
    return [{"key": k, "name": v[1]} for k, v in STILE.items()]


def _png(bild: Any) -> bytes:
    puffer = io.BytesIO()
    bild.save(puffer, format="PNG", optimize=True)
    return puffer.getvalue()


def b64(daten: bytes) -> str:
    return base64.b64encode(daten).decode("ascii")


def aus_b64(text: str) -> bytes:
    roh = str(text or "")
    if roh.startswith("data:"):
        roh = roh.split(",", 1)[-1]
    try:
        return base64.b64decode(roh, validate=False)
    except Exception:  # noqa: BLE001
        raise ValueError("Bild nicht lesbar (Base64)") from None


def _beschneide(bild: Any, rand: int = 6) -> Any:
    """Auf den sichtbaren Inhalt beschneiden (Alpha > 0), mit kleinem Rand."""
    box = bild.getchannel("A").getbbox()
    if not box:
        raise ValueError("Das Bild ist leer — es enthält keine sichtbare Unterschrift")
    l, t, r, b = box
    l, t = max(0, l - rand), max(0, t - rand)
    r, b = min(bild.width, r + rand), min(bild.height, b + rand)
    return bild.crop((l, t, r, b))


def generiere(name: str, stil: str = STANDARD_STIL) -> bytes:
    """Den Namen als Unterschrift in einer Handschrift rendern → PNG (transparent)."""
    Image, ImageDraw, ImageFont = _pil()
    name = " ".join(str(name or "").split())[:MAX_NAME]
    if not name:
        raise ValueError("Für die generierte Unterschrift fehlt der Name")
    if stil not in STILE:
        raise ValueError(f"Unbekannter Stil {stil!r}")
    schrift = ImageFont.truetype(str(SCHRIFTEN_DIR / STILE[stil][0]), 140)
    l, t, r, b = schrift.getbbox(name)
    breite, hoehe = (r - l) + 60, (b - t) + 60
    bild = Image.new("RGBA", (max(breite, 10), max(hoehe, 10)), (0, 0, 0, 0))
    ImageDraw.Draw(bild).text((30 - l, 30 - t), name, font=schrift, fill=TINTE)
    return _png(_beschneide(bild))


def normalisiere(daten: bytes) -> bytes:
    """Gezeichnetes/hochgeladenes Bild prüfen und vereinheitlichen → PNG."""
    Image, _, _ = _pil()
    if not daten:
        raise ValueError("Kein Bild übergeben")
    if len(daten) > MAX_UPLOAD_BYTES:
        raise ValueError("Das Bild ist größer als 2 MB")
    if not (daten.startswith(b"\x89PNG\r\n\x1a\n") or daten.startswith(b"\xff\xd8\xff")):
        raise ValueError("Nur PNG oder JPEG werden angenommen")
    try:
        bild = Image.open(io.BytesIO(daten))
        # Größe aus dem Kopf — VOR dem Dekodieren der Pixel.
        if bild.width * bild.height > MAX_PIXEL:
            raise ValueError("Das Bild hat zu viele Pixel")
        bild.load()
    except ValueError:
        raise
    except Exception:  # noqa: BLE001
        raise ValueError("Das Bild ist nicht lesbar") from None
    from PIL import ImageChops

    rgba = bild.convert("RGBA")
    if rgba.width > MAX_BREITE_PX:
        hoehe = max(1, round(rgba.height * MAX_BREITE_PX / rgba.width))
        rgba = rgba.resize((MAX_BREITE_PX, hoehe), Image.LANCZOS)
    # Papier → transparent. Nur helle Pixel; die Tinte bleibt unberührt.
    # Über Kanaloperationen statt einer Pixelschleife (12 MP in Python = Sekunden).
    maske = rgba.convert("L").point(lambda v: 0 if v >= PAPIER_SCHWELLE else 255)
    rgba.putalpha(ImageChops.multiply(rgba.getchannel("A"), maske))
    return _png(_beschneide(rgba))


# ── Feldbilder für das Stempeln (U4) ────────────────────────────────────────

def _textschrift(groesse: int) -> Any:
    """Eine Schrift **mit Umlauten** für Name, Datum und Beschriftung.

    Pillows eingebaute Schrift (Aileron) kennt kein „ü" — aus „Müller" würde
    „M□ller". Vera kommt mit reportlab (ohnehin im Image) und deckt Latin-1 ab.
    """
    _, _, ImageFont = _pil()
    try:
        import reportlab

        pfad = Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"
        return ImageFont.truetype(str(pfad), groesse)
    except Exception:  # noqa: BLE001
        return ImageFont.load_default(size=groesse)


def _px(breite_pt: float, hoehe_pt: float) -> tuple[int, int]:
    """Pixelmaß für ein Feld: ~200 dpi, gedeckelt."""
    faktor = 200 / 72
    b = max(20, min(2400, round(breite_pt * faktor)))
    h = max(10, min(1600, round(hoehe_pt * faktor)))
    return b, h


def _einpassen(bild: Any, breite: int, hoehe: int) -> Any:
    """Bild proportional in (breite × hoehe) einpassen, links unten ausgerichtet."""
    Image, _, _ = _pil()
    faktor = min(breite / bild.width, hoehe / bild.height)
    neu = bild.resize((max(1, int(bild.width * faktor)),
                       max(1, int(bild.height * faktor))), Image.LANCZOS)
    leinwand = Image.new("RGBA", (breite, hoehe), (0, 0, 0, 0))
    leinwand.paste(neu, (0, hoehe - neu.height), neu)
    return leinwand


def text_bild(text: str, breite_pt: float, hoehe_pt: float) -> bytes:
    """Ein Textfeld (Name, Datum) als PNG, die Feldhöhe ausfüllend."""
    Image, ImageDraw, _ = _pil()
    b, h = _px(breite_pt, hoehe_pt)
    groesse = max(8, int(h * 0.7))
    schrift = _textschrift(groesse)
    while groesse > 8 and schrift.getlength(text) > b - 4:
        groesse -= 2
        schrift = _textschrift(groesse)
    bild = Image.new("RGBA", (b, h), (0, 0, 0, 0))
    l, t, r, bo = schrift.getbbox(text)
    ImageDraw.Draw(bild).text((2, (h - (bo - t)) / 2 - t), text, font=schrift,
                              fill=(20, 20, 20, 255))
    return _png(bild)


def unterschrift_bild(signatur_png: bytes, breite_pt: float, hoehe_pt: float,
                      beschriftung: str) -> bytes:
    """Das Unterschriftsfeld: Unterschrift oben, Beschriftungszeile darunter.

    Die Zeile („Elektronisch unterschrieben · Name · Datum · Vorgang #n") macht
    das Bild **zurechenbar**: Ohne sie ist eine eingefügte Unterschrift von
    einem eingescannten Bild nicht zu unterscheiden.
    """
    Image, ImageDraw, _ = _pil()
    b, h = _px(breite_pt, hoehe_pt)
    zeilen = [z for z in beschriftung.split("\n") if z.strip()] or [""]
    # Zwei kurze Zeilen statt einer langen: eine lange schrumpft auf
    # Fußnotengröße, und die Zurechnung soll man lesen können.
    zeile_h = max(10, int(h * 0.15))
    unten = zeile_h * len(zeilen)
    sig = Image.open(io.BytesIO(signatur_png)).convert("RGBA")
    bild = Image.new("RGBA", (b, h), (0, 0, 0, 0))
    oben = _einpassen(sig, b, max(10, h - unten - 4))
    bild.paste(oben, (0, 0), oben)
    zeichnen = ImageDraw.Draw(bild)
    # Linie wie auf Papier, darunter die Beschriftung.
    linie_y = h - unten - 2
    zeichnen.line((0, linie_y, b, linie_y), fill=(90, 90, 90, 255),
                  width=max(1, h // 120))
    groesse = max(8, int(zeile_h * 0.8))
    schrift = _textschrift(groesse)
    while groesse > 8 and max(schrift.getlength(z) for z in zeilen) > b - 2:
        groesse -= 1
        schrift = _textschrift(groesse)
    for i, z in enumerate(zeilen):
        zeichnen.text((1, linie_y + 2 + i * zeile_h), z, font=schrift,
                      fill=(70, 70, 70, 255))
    return _png(bild)


# ── Texte ───────────────────────────────────────────────────────────────────

def datum_text(zeitpunkt: datetime, sprache: str = "de") -> str:
    return (zeitpunkt.strftime("%d.%m.%Y") if sprache != "en"
            else zeitpunkt.strftime("%Y-%m-%d"))


def beschriftung(*, name: str, zeitpunkt: datetime, stufe: str, vorgang_id: int,
                 sprache: str = "de") -> str:
    zeit = (zeitpunkt.strftime("%d.%m.%Y %H:%M") if sprache != "en"
            else zeitpunkt.strftime("%Y-%m-%d %H:%M"))
    zone = zeitpunkt.tzname() or ""
    if sprache == "en":
        return (f"Electronically signed ({stufe}) · Process #{vorgang_id}\n"
                f"{name} · {zeit} {zone}".strip())
    return (f"Elektronisch unterschrieben ({stufe}) · Vorgang #{vorgang_id}\n"
            f"{name} · {zeit} {zone}".strip())


def jetzt() -> datetime:
    """Zeitpunkt in Europe/Berlin (Zielmarkt DACH; Kürzel steht in der Beschriftung).

    In UTC stünde bei einer Unterschrift um 0:30 Uhr der Vortag im Dokument.
    Bewusst **keine** Umgebungsvariable: Eine, die ``docker-compose.yml`` nicht
    durchreicht, wäre ein Schalter ohne Wirkung (#2238, Wächter #1951).
    """
    from zoneinfo import ZoneInfo

    try:
        zone = ZoneInfo("Europe/Berlin")
    except Exception:  # noqa: BLE001 — ohne tzdata lieber UTC als ein Absturz
        zone = ZoneInfo("UTC")
    return datetime.now(zone)


def vorschau_dict(eintrag: Optional[dict[str, Any]]) -> dict[str, Any]:
    """„Meine Unterschrift" für die API — ohne interne Felder."""
    if not eintrag:
        return {"vorhanden": False}
    return {"vorhanden": True, "art": eintrag.get("art", ""),
            "name": eintrag.get("name", ""), "stil": eintrag.get("stil", ""),
            "png_b64": eintrag.get("png_b64", ""),
            "aktualisiert_am": eintrag.get("aktualisiert_am", "")}
