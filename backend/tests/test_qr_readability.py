"""QR code de l'écran de contrôle (carrés --qr-ink, vert très foncé, sur blanc) : toujours lisible par les
lecteurs courants, même sur un écran à luminosité réduite ou sur une photo un peu floue. Le code est dessiné
comme dans l'app (même contenu signé, même grille, 300 points de côté avec le liseré, fond de l'écran autour), à
la densité d'un téléphone (2 ou 3 pixels par point), puis lu par deux lecteurs indépendants : OpenCV et zxing-cpp.
Si le vert ne passait pas, revenir au noir.

Contenu signé fixe (clé, dates et numéro figés, adresse de production) : le QR code est le même à chaque
lancement, le résultat aussi. Sans cela, la clé de test tirée au hasard change le code à chaque fois.

Mesuré avant le choix du vert (19/12/2026), sur 60 contenus signés différents × 2 écrans × 2 densités :
- zxing-cpp lit tout, en noir comme en vert ;
- détecteur Aruco d'OpenCV : 0 échec sur image nette ou contrastée, ~5 % sur « floue et contraste −50 % »,
  autant en noir qu'en vert ;
- détecteur classique d'OpenCV (cv2.QRCodeDetector) : ~5 % d'échecs même sur une image nette noire, sur un code
  aussi dense (69 à 73 carrés) ; pas plus en vert (photo floue : 5 échecs en vert, 31 en noir). Non retenu.
Le vert ne retire donc rien à la lisibilité."""
import base64
import re
from pathlib import Path

import cv2
import numpy as np
import pytest
import zxingcpp
from PIL import Image, ImageEnhance, ImageFilter
from rest_framework.test import APIClient

from apps.attestations import signing
from apps.attestations.services import QR_BORDER, qr_matrix
from apps.policies.models import Policy

from .conftest import buy, simulate_callback

pytestmark = pytest.mark.django_db

CSS = Path(__file__).resolve().parents[2] / "frontend" / "app" / "globals.css"
FRAME_PX = 300  # .control .qr : min(300px, 80vw), soit 300 px à 390 px de large
RIM_PX = 2  # liseré --green
DENSITIES = (2, 3)  # pixels par point : Android d'entrée de gamme, puis la plupart des téléphones (390 × 844 : 3)
SLIGHT_BLUR = 0.25  # « photo légèrement floue » : flou gaussien d'un quart de carré
SCREENS = {"clair": ("#ffffff", "#08603f"), "sombre": ("#13201b", "#5fd39c")}  # (--card, --green)


def css_var(name: str) -> str:
    values = re.findall(rf"--{name}:\s*(#[0-9a-fA-F]{{6}})", CSS.read_text(encoding="utf-8"))
    assert len(values) == 1, f"--{name} doit être déclarée une seule fois (identique en clair et en sombre)"
    return values[0]


def rgb(hex_color: str) -> tuple[int, int, int]:
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))


def as_displayed(rows: list[str], ink: str, screen: str, density: int = 1) -> Image.Image:
    """Le QR tel que l'écran le montre : grille agrandie au plus proche (crispEdges), liseré, fond de l'écran ;
    `density` pixels par point."""
    size = len(rows)
    grid = Image.new("RGB", (size, size), rgb(css_var("qr-paper")))
    ink_rgb = rgb(ink)
    for y, row in enumerate(rows):
        for x, cell in enumerate(row):
            if cell == "1":
                grid.putpixel((x, y), ink_rgb)
    inner = FRAME_PX - 2 * RIM_PX
    code = grid.resize((inner, inner), Image.NEAREST)
    background, rim = SCREENS[screen]
    canvas = Image.new("RGB", (FRAME_PX + 80, FRAME_PX + 80), rgb(background))
    canvas.paste(Image.new("RGB", (FRAME_PX, FRAME_PX), rgb(rim)), (40, 40))
    canvas.paste(code, (40 + RIM_PX, 40 + RIM_PX))
    return canvas.resize((canvas.width * density, canvas.height * density), Image.NEAREST)


def blur(image: Image.Image, rows: list[str], density: int) -> Image.Image:
    module_px = (FRAME_PX - 2 * RIM_PX) * density / len(rows)
    return image.filter(ImageFilter.GaussianBlur(radius=module_px * SLIGHT_BLUR))


DEGRADATIONS = {  # (image, grille, densité) → image dégradée
    "net": lambda im, rows, d: im,
    "contraste -50 %": lambda im, rows, d: ImageEnhance.Contrast(im).enhance(0.5),
    "contraste -50 % et luminosité -40 %": lambda im, rows, d: ImageEnhance.Brightness(
        ImageEnhance.Contrast(im).enhance(0.5)).enhance(0.6),
    "photo légèrement floue": lambda im, rows, d: blur(im, rows, d),
    "floue et contraste -50 %": lambda im, rows, d: ImageEnhance.Contrast(blur(im, rows, d)).enhance(0.5),
}


def read_opencv(image: Image.Image) -> str:
    """OpenCV, détecteur Aruco (le plus fiable des deux détecteurs QR d'OpenCV, voir en tête)."""
    gray = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2GRAY)
    text, _, _ = cv2.QRCodeDetectorAruco().detectAndDecode(gray)
    return text


def read_zxing(image: Image.Image) -> str:
    found = zxingcpp.read_barcodes(np.array(image))
    return found[0].text if found else ""


READERS = {"OpenCV": read_opencv, "zxing-cpp": read_zxing}


FIXED_KEY = base64.b64encode(bytes(range(32))).decode()  # clé de test figée (jamais celle de la production)


@pytest.fixture
def attestation(customer_client, auto_insurer, settings):
    """Vraie attestation (parcours complet), puis contenu signé figé : mêmes champs, même longueur qu'en
    production, avec dates et numéro fixes, signée par une clé fixe."""
    settings.ATTESTATION_SIGNING_KEY = FIXED_KEY
    settings.ATTESTATION_VERIFY_BASE_URL = "https://sanad-web.onrender.com/v/"
    policy, pay = buy(customer_client, insurer="iman")
    simulate_callback(APIClient(), pay["reference"], pay["amount"])
    att = Policy.objects.get(pk=policy["id"]).attestations.get()
    att.payload = {**att.payload, "n": "SN-2026-000001", "f": "2026-12-19", "t": "2027-12-18"}
    att.token = signing.sign(att.payload)
    att.save(update_fields=["payload", "token"])
    return att


def test_control_screen_qr_ink_is_dark_green_on_white_in_both_themes():
    assert css_var("qr-ink").lower() == "#062f22"
    assert css_var("qr-paper").lower() == "#ffffff"  # jamais de fond coloré ni de QR inversé


@pytest.mark.parametrize("density", DENSITIES)
@pytest.mark.parametrize("screen", SCREENS)
@pytest.mark.parametrize("degradation", DEGRADATIONS)
@pytest.mark.parametrize("reader", READERS)
def test_dark_green_qr_is_read_by_two_readers(attestation, density, screen, degradation, reader):
    rows = qr_matrix(attestation)
    image = DEGRADATIONS[degradation](as_displayed(rows, css_var("qr-ink"), screen, density), rows, density)
    assert READERS[reader](image) == attestation.verify_url, f"{reader} · {screen} · ×{density} · {degradation}"


def test_grid_api_serves_the_same_signed_content_with_a_white_margin(customer_client, attestation):
    resp = customer_client.get(f"/api/attestations/{attestation.pk}/qr")
    assert resp.status_code == 200 and resp.data["border"] == QR_BORDER == 4
    rows = resp.data["rows"]
    assert rows == qr_matrix(attestation) and len(rows) == len(rows[0])
    margin = rows[:4] + rows[-4:] + [row[:4] + row[-4:] for row in rows]
    assert all(set(line) == {"0"} for line in margin)  # marge blanche de 4 carrés au moins
    assert read_zxing(as_displayed(rows, "#000000", "clair", 2)) == attestation.verify_url  # même contenu que qr.png


def test_grid_is_only_for_the_holder(attestation):
    other = APIClient()
    assert other.get(f"/api/attestations/{attestation.pk}/qr").status_code in (401, 403)
    from .conftest import login

    login(other, "+22236000078")
    assert other.get(f"/api/attestations/{attestation.pk}/qr").status_code == 404
