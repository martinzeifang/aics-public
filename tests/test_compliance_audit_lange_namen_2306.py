"""Wächter #2306: Lange Projektnamen verschieben die Anzeige des Compliance-Audits nicht.

Ein natives ``<select>`` wird so breit wie seine längste Option. Mit ``flex: 1``
und ohne ``min-width: 0`` schob ein Projektname wie „Frage 5: Entspricht die
Bereitstellung … ISO/IEC 27001:2022“ die Firmenauswahl aus dem Bild. Geprüft
wird die ausgelieferte Datei, nicht die Absicht.
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
VIEW = REPO / 'frontend/src/views/compliance-audit/ComplianceAuditView.vue'
SIDEBAR = REPO / 'frontend/src/components/sidebars/ProjektSidebar.vue'


def _regel(text: str, selektor: str) -> str:
    m = re.search(re.escape(selektor) + r'\s*\{([^}]*)\}', text)
    assert m, f'CSS-Regel {selektor} fehlt'
    return re.sub(r'/\*.*?\*/', '', m.group(1), flags=re.S)


def test_auswahlfeld_waechst_nicht_mit_dem_namen():
    css = _regel(VIEW.read_text(encoding='utf-8'), '.proj-selector select')
    assert re.search(r'min-width:\s*0', css)
    assert 'text-overflow: ellipsis' in css
    assert re.search(r'white-space:\s*nowrap', css)


def test_auswahlfeld_und_kachel_zeigen_den_vollen_namen():
    s = VIEW.read_text(encoding='utf-8')
    assert re.search(r'<select v-model="store\.selectedProjekt"[^>]*:title=', s)
    assert re.search(r'class="proj-tile"[^>]*:title="p\.name"', s, flags=re.S)


def test_kachel_bricht_um_statt_zu_wachsen():
    css = _regel(VIEW.read_text(encoding='utf-8'), '.proj-tile')
    assert 'max-width' in css
    assert 'overflow-wrap: anywhere' in css


def test_sidebar_kuerzt_und_nennt_den_vollen_namen():
    s = SIDEBAR.read_text(encoding='utf-8')
    assert 'class="proj-name" :title="getName(item)"' in s
    css = _regel(s, '.proj-name')
    assert 'text-overflow: ellipsis' in css
