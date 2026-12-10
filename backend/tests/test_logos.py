"""Logos des compagnies enregistrés en base : déposés au back-office ou par import_logos, type vérifié sur le
contenu (PNG, JPEG, WebP, SVG nettoyé), taille limitée, servis publiquement et mis en cache, audités."""
import io

import pytest
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import Client
from PIL import Image

from apps.accounts.models import User
from apps.attestations.pdf import _logo_bytes
from apps.audit.models import AuditEvent
from apps.backoffice.permissions import staff_group
from apps.catalog.logos import LOGO_MAX_BYTES, clean_svg, logo_url, read_logo, set_logo
from apps.catalog.models import InsurerLogo


def raster(fmt: str, size=(40, 20)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (8, 96, 63)).save(buffer, format=fmt)
    return buffer.getvalue()


SVG = b"""<?xml version="1.0"?>
<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10"
     onload="alert(1)">
  <script>alert(2)</script>
  <style>@import url(https://pistage.test/x.css);</style>
  <defs><linearGradient id="g"><stop offset="0" stop-color="#08603F"/></linearGradient>
        <path id="p" d="M0 0h5v5z"/></defs>
  <rect width="10" height="10" fill="url(#g)" onclick="alert(3)"/>
  <rect width="5" height="5" fill="url(https://pistage.test/pixel)"/>
  <use xlink:href="#p"/>
  <use xlink:href="https://pistage.test/sprite.svg#a"/>
  <a href="javascript:alert(4)"><text>NASR</text></a>
  <image href="https://pistage.test/photo.png"/>
  <foreignObject><div xmlns="http://www.w3.org/1999/xhtml">x</div></foreignObject>
</svg>"""


@pytest.fixture
def nasr(demo):
    return demo["nasr"]


# --- Type vérifié sur le contenu, taille limitée ------------------------------------------------------------

@pytest.mark.parametrize("fmt,content_type", [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")])
def test_raster_logos_are_recognised_by_their_content(fmt, content_type):
    data = raster(fmt)
    assert read_logo(data) == (data, content_type)


@pytest.mark.parametrize("data", [b"", b"%PDF-1.7 ...", b"<html><script>alert(1)</script></html>",
                                  raster("GIF"), raster("BMP")])
def test_other_files_are_refused(data):
    with pytest.raises(Exception) as exc:
        read_logo(data)
    assert getattr(exc.value, "code", "") in {"logo_empty", "logo_format"}


def test_too_heavy_logo_is_refused():
    with pytest.raises(Exception) as exc:
        read_logo(raster("PNG") + b"0" * LOGO_MAX_BYTES)
    assert exc.value.code == "logo_too_big"


def test_svg_is_cleaned_of_scripts_events_and_external_resources():
    content, content_type = read_logo(SVG)
    text = content.decode()
    assert content_type == "image/svg+xml"
    for unsafe in ("script", "alert", "onload", "onclick", "@import", "pistage.test", "<style", "javascript",
                   "foreignObject", "<image", "<a "):
        assert unsafe not in text, unsafe
    # Le dessin et ses références internes restent.
    assert 'fill="url(#g)"' in text and 'xlink:href="#p"' in text and "linearGradient" in text and "NASR" not in text


def test_svg_with_entities_is_refused():
    bomb = b"""<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>
<svg xmlns="http://www.w3.org/2000/svg">&b;</svg>"""
    with pytest.raises(Exception) as exc:
        clean_svg(bomb)
    assert exc.value.code == "logo_svg_unsafe"


# --- En base, servi publiquement, en cache -------------------------------------------------------------------

def test_logo_in_database_comes_first_then_file_then_acronym(nasr):
    assert logo_url(nasr) is None  # sigle
    nasr.logo.save("nasr.png", ContentFile(raster("PNG")))
    assert logo_url(nasr) == nasr.logo.url  # fichier (développement local)
    set_logo(nasr, raster("WEBP"))
    assert logo_url(nasr) == "/api/insurers/nasr/logo?v=1"  # la base d'abord


def test_logo_is_served_publicly_and_cached(nasr):
    data = raster("PNG")
    set_logo(nasr, data)
    client = Client()  # aucun compte : le logo est public
    resp = client.get("/api/insurers/nasr/logo?v=1")
    assert resp.status_code == 200 and resp.content == data and resp["Content-Type"] == "image/png"
    assert resp["Cache-Control"] == "public, max-age=31536000, immutable"
    assert resp["X-Content-Type-Options"] == "nosniff" and "sandbox" in resp["Content-Security-Policy"]
    # Nouveau logo : nouvelle version, l'ancienne adresse n'est plus gardée longtemps.
    set_logo(nasr, raster("JPEG"))
    assert client.get("/api/insurers/nasr/logo?v=1")["Cache-Control"] == "public, max-age=300"
    assert client.get("/api/insurers/mar/logo").status_code == 404  # pas de logo en base


def test_quotes_carry_the_database_logo(customer_client, nasr):
    from .conftest import buy

    set_logo(nasr, raster("PNG"))
    policy, _ = buy(customer_client, insurer="nasr")
    assert policy["insurer_logo"] == "/api/insurers/nasr/logo?v=1"


def test_attestation_pdf_uses_the_database_logo(nasr):
    data = raster("PNG")
    set_logo(nasr, data)
    assert _logo_bytes(nasr).getvalue() == data


def test_logo_update_is_audited(nasr):
    set_logo(nasr, raster("PNG"), source="import_logos")
    event = AuditEvent.objects.get(action="insurer.logo_updated")
    assert event.object_id == str(nasr.pk)
    assert event.data["content_type"] == "image/png" and event.data["source"] == "import_logos"


# --- Back-office : fiche compagnie -----------------------------------------------------------------------------

@pytest.fixture
def team_client(demo):
    member = User.objects.create_user("+22230000009", password="Equipe-Sanad-2026", role=User.Role.STAFF,
                                      is_staff=True, full_name="Membre équipe")
    member.groups.add(staff_group())
    client = Client()
    client.force_login(member)
    return client, member


def insurer_form(insurer, **extra):
    return {"name": insurer.name, "legal_name": insurer.legal_name, "slug": insurer.slug,
            "contact_email": "", "assistance_phone": insurer.assistance_phone, "integration": insurer.integration,
            "commission_rate": str(insurer.commission_rate), "is_active": "on", **extra}


def test_team_uploads_a_logo_from_the_insurer_page(team_client, nasr):
    client, member = team_client
    url = f"/admin/catalog/insurer/{nasr.pk}/change/"
    upload = ContentFile(raster("PNG"), name="nasr-officiel.png")
    resp = client.post(url, insurer_form(nasr, logo_upload=upload))
    assert resp.status_code == 302, resp.content.decode()[:500]
    nasr.refresh_from_db()
    assert nasr.logo_type == "image/png" and InsurerLogo.objects.filter(insurer=nasr).exists()
    assert AuditEvent.objects.get(action="insurer.logo_updated").actor == member
    assert "/api/insurers/nasr/logo?v=1" in client.get(url).content.decode()  # aperçu sur la fiche

    resp = client.post(url, insurer_form(nasr, logo_remove="on"))
    assert resp.status_code == 302
    nasr.refresh_from_db()
    assert nasr.logo_type == "" and not InsurerLogo.objects.filter(insurer=nasr).exists()


def test_backoffice_refuses_a_file_that_is_not_a_logo(team_client, nasr):
    client, _ = team_client
    upload = ContentFile(b"<html><script>alert(1)</script></html>", name="logo.png")
    resp = client.post(f"/admin/catalog/insurer/{nasr.pk}/change/", insurer_form(nasr, logo_upload=upload))
    assert resp.status_code == 200 and "PNG, JPEG, WebP ou SVG" in resp.content.decode()
    nasr.refresh_from_db()
    assert nasr.logo_type == ""


# --- import_logos (développement local, ou base en ligne depuis le Mac) ---------------------------------------

def test_import_logos_fills_the_database(demo, tmp_path):
    (tmp_path / "nasr.png").write_bytes(raster("PNG"))
    (tmp_path / "mar.svg").write_bytes(SVG)
    (tmp_path / "iman.png").write_bytes(b"pas une image")
    call_command("import_logos", str(tmp_path), verbosity=0)
    nasr, mar, iman = (demo[slug] for slug in ("nasr", "mar", "iman"))
    for insurer in (nasr, mar, iman):
        insurer.refresh_from_db()
    assert nasr.logo_type == "image/png" and nasr.logo  # en base et en fichier
    assert mar.logo_type == "image/svg+xml" and not mar.logo  # SVG : en base seulement
    assert iman.logo_type == ""  # fichier illisible : ignoré
