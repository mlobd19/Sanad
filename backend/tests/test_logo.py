"""Logo « l'arche et l'élan » : même tracé partout, coupure par masque ou découpe, jamais par un trait du fond."""
import json
import re
from pathlib import Path

import pytest
from django.test import Client

from apps.attestations.logo import ARCH, ELAN, _area, elan_outline, symbol_svg

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
KHAIMA = "M12 74C28 66 36 44 48 16"  # ancien symbole : ne doit plus apparaître nulle part


def test_pdf_symbol_cuts_the_arch_with_a_clip_path_not_a_background_stroke():
    svg = symbol_svg("#ffffff").decode()
    assert f'd="{ARCH}" clip-path="url(#coupe)"' in svg and f'd="{ELAN}"' in svg
    assert 'r="7" fill="#f0a43a"' in svg  # point sable
    strokes = set(re.findall(r'stroke="([^"]+)"', svg))
    assert strokes == {"#ffffff"}  # aucun trait couleur du fond (vert profond) pour simuler la coupure
    assert "stroke-width=\"15\"" not in svg


def test_cut_outline_is_the_elan_thickened_to_15_with_opposite_winding():
    outline = elan_outline()
    # Chaque point du contour est à 7,5 de l'élan (le trait de 15 du masque de l'app).
    from apps.attestations.logo import ELAN_CURVES, _point

    samples = [_point(c, k / 200) for c in ELAN_CURVES for k in range(201)]
    for x, y in outline[::7]:
        nearest = min(((x - px) ** 2 + (y - py) ** 2) ** 0.5 for px, py in samples)
        assert abs(nearest - 7.5) < 0.2
    square = [(0, 0), (96, 0), (96, 96), (0, 96)]
    svg = symbol_svg("#ffffff").decode()
    hole = [tuple(map(float, p.split())) for p in re.search(r"Z M(.*?) Z", svg).group(1).split(" L")]
    assert (_area(hole) > 0) != (_area(square) > 0)  # sens inverse : un trou dans la découpe


def test_verification_page_and_backoffice_use_the_arch_with_a_mask():
    for template in ("apps/attestations/templates/attestations/verify.html",
                     "apps/backoffice/templates/admin/base_site.html"):
        html = (BACKEND / template).read_text()
        assert KHAIMA not in html
        mask = re.search(r'<mask id="([^"]+)">', html).group(1)
        assert f'd="{ARCH}" mask="url(#{mask})"' in html and f'd="{ELAN}" stroke="black" stroke-width="15"' in html


def test_backoffice_login_shows_the_new_logo():
    html = Client().get("/admin/login/").content.decode()
    assert ARCH in html and KHAIMA not in html


def test_app_icons_and_manifest():
    manifest = json.loads((FRONTEND / "public/manifest.webmanifest").read_text())
    icons = {(i["src"].split("?")[0], i["purpose"]) for i in manifest["icons"]}
    assert {("/icon-192.png", "any"), ("/icon-512.png", "any"), ("/icon-maskable-512.png", "maskable")} <= icons
    for src, _ in icons:
        assert (FRONTEND / "public" / src.lstrip("/")).exists(), src
    for name in ("icon.svg", "icon-maskable.svg"):
        svg = (FRONTEND / "public" / name).read_text()
        assert ARCH in svg and ELAN in svg and "#08603f" in svg and "#f0a43a" in svg and KHAIMA not in svg


def test_old_khaima_symbol_is_gone_everywhere():
    sources = [p for d in ("frontend/app", "frontend/components", "frontend/public", "backend/apps")
               for p in (ROOT / d).rglob("*") if p.suffix in {".tsx", ".ts", ".svg", ".html", ".py", ".css"}]
    assert sources
    leftovers = [str(p) for p in sources if KHAIMA in p.read_text(errors="ignore") or "KhaimaMark" in p.read_text(errors="ignore")]
    assert leftovers == []


def test_stacked_logo_shows_only_the_name_of_the_chosen_language():
    # Sous le symbole : « Sanad » en français, « سند » en arabe, jamais les deux (bouton des langues).
    logo = (FRONTEND / "components" / "Logo.tsx").read_text(encoding="utf-8")
    stacked = logo[logo.index("export function StackedLogo"):]
    assert "useI18n()" in stacked and "{ar ? BRAND_AR : BRAND}" in stacked
    assert stacked.count("<span") == 2  # le cadre et un seul nom


# --- Icône d'onglet versionnée (les navigateurs gardent l'ancienne en cache) ------------------------------

ICON_PARTIAL = ROOT / "backend/apps/backoffice/templates/sanad/icons.html"


def icon_version() -> str:
    layout = (FRONTEND / "app" / "layout.tsx").read_text(encoding="utf-8")
    return re.search(r'const ICON_VERSION = "(\w+)";', layout).group(1)


def test_icon_addresses_carry_the_logo_version_everywhere():
    version = icon_version()
    layout = (FRONTEND / "app" / "layout.tsx").read_text(encoding="utf-8")
    assert "À changer à chaque nouveau logo" in layout
    for path in ("/manifest.webmanifest", "/favicon.ico", "/icon.svg", "/favicon-32.png", "/apple-touch-icon.png"):
        assert f'v("{path}")' in layout, path
    for name in ("public/manifest.webmanifest", "public/verifier/manifest.webmanifest"):  # app, app de contrôle
        manifest = json.loads((FRONTEND / name).read_text())
        assert all(i["src"].endswith(f"?v={version}") for i in manifest["icons"]), name
        for icon in manifest["icons"]:
            assert (FRONTEND / "public" / icon["src"].split("?")[0].lstrip("/")).exists(), icon["src"]
    verifier = (FRONTEND / "app/verifier/layout.tsx").read_text(encoding="utf-8")
    assert f'"/verifier/manifest.webmanifest?v={version}"' in verifier
    worker = (FRONTEND / "public/verifier-sw.js").read_text(encoding="utf-8")  # fichiers gardés hors ligne
    assert set(re.findall(r'\?v=(\w+)"', worker)) == {version}
    partial = ICON_PARTIAL.read_text(encoding="utf-8")
    links = re.findall(r'href="(/[^"]+)"', partial)
    assert sorted(links) == sorted(f"{p}?v={version}" for p in (
        "/favicon.ico", "/icon.svg", "/favicon-32.png", "/apple-touch-icon.png", "/manifest.webmanifest"))
    for link in links:
        assert (FRONTEND / "public" / link.split("?")[0].lstrip("/")).exists(), link


def test_django_pages_declare_the_icons():
    for template in ("apps/backoffice/templates/admin/base_site.html", "apps/attestations/templates/attestations/verify.html"):
        assert '{% include "sanad/icons.html" %}' in (ROOT / "backend" / template).read_text(encoding="utf-8"), template


@pytest.mark.django_db
def test_rendered_backoffice_and_public_check_pages_link_the_icons(client):
    version = icon_version()
    assert f'href="/icon.svg?v={version}"' in client.get("/admin/login/").content.decode()
    page = client.get("/v/jeton-inconnu").content.decode()
    assert f'href="/favicon.ico?v={version}"' in page and f'href="/apple-touch-icon.png?v={version}"' in page


def test_favicon_ico_is_the_new_logo_at_32_px():
    from PIL import Image

    ico = Image.open(FRONTEND / "public" / "favicon.ico")
    assert ico.format == "ICO" and (32, 32) in ico.info["sizes"]
    big = ico.ico.getimage((32, 32)).convert("RGBA")
    png = Image.open(FRONTEND / "public" / "favicon-32.png").convert("RGBA")
    assert big.tobytes() == png.tobytes()  # même image que favicon-32.png (nouveau logo)
