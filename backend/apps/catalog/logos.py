"""Logos officiels des compagnies, enregistrés dans la base.

Les fichiers restent hors du dépôt git (fournis par les compagnies) ; sur un hébergement à disque éphémère
(Render gratuit), un fichier déposé disparaît au redémarrage : le logo est donc gardé en base (InsurerLogo),
déposé au back-office ou par `import_logos`, et servi à une adresse publique mise en cache
(/api/insurers/<code>/logo?v=<version>). Le logo est public, comme la compagnie elle-même.

Type vérifié sur le contenu, jamais sur le nom : PNG, JPEG, WebP (Pillow) ou SVG nettoyé (liste blanche
d'éléments et d'attributs : ni script, ni événement, ni lien ou ressource externe, ni DOCTYPE à entités).
"""
import io
import re
import xml.etree.ElementTree as ET

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext_lazy as _
from PIL import Image, UnidentifiedImageError

from apps.audit.models import record

from .models import Insurer, InsurerLogo

LOGO_MAX_BYTES = 512 * 1024
RASTER_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
SVG_TYPE = "image/svg+xml"

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
XML_NS = "http://www.w3.org/XML/1998/namespace"
# Éléments de dessin seulement : ni script, ni style, ni image, ni foreignObject, ni lien, ni animation.
SVG_TAGS = {
    "svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "tspan", "defs",
    "linearGradient", "radialGradient", "stop", "clipPath", "mask", "title", "desc", "use", "symbol",
}
_SVG_START = re.compile(r"^\s*(<\?xml[^>]*\?>\s*)?(<!--.*?-->\s*)*(<!DOCTYPE[^>]*>\s*)?(<!--.*?-->\s*)*<svg[\s>]",
                        re.S | re.I)
# Ressource externe ou code dans une valeur : url(...) hors « url(#…) », @import, expression(), javascript:
_UNSAFE_VALUE = re.compile(r"url\(\s*['\"]?\s*(?!#)|@import|expression\s*\(|javascript:|data:", re.I)

FORMATS_MESSAGE = _("Format non reconnu : PNG, JPEG, WebP ou SVG.")


def read_logo(data: bytes) -> tuple[bytes, str]:
    """Contenu à enregistrer et son type ; ValidationError si le fichier n'est pas un logo acceptable."""
    if not data:
        raise ValidationError(_("Fichier vide."), code="logo_empty")
    if len(data) > LOGO_MAX_BYTES:
        raise ValidationError(_("Logo trop lourd : 512 Ko au plus."), code="logo_too_big")
    if _looks_like_svg(data):
        return clean_svg(data), SVG_TYPE
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt = img.format
            img.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError):
        fmt = None
    if fmt not in RASTER_TYPES:
        raise ValidationError(FORMATS_MESSAGE, code="logo_format")
    return data, RASTER_TYPES[fmt]


def _looks_like_svg(data: bytes) -> bool:
    head = data[:4096].lstrip(b"\xef\xbb\xbf").decode("utf-8", errors="ignore")
    return bool(_SVG_START.match(head))


def clean_svg(data: bytes) -> bytes:
    """SVG réécrit avec les seuls éléments et attributs de dessin (liste blanche)."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValidationError(FORMATS_MESSAGE, code="logo_format") from None
    if "<!ENTITY" in text:
        raise ValidationError(_("SVG refusé : entités interdites."), code="logo_svg_unsafe")
    text = re.sub(r"<!DOCTYPE[^>\[]*>", "", text, count=1)  # DOCTYPE simple des logiciels de dessin
    if "<!DOCTYPE" in text:
        raise ValidationError(_("SVG refusé : entités interdites."), code="logo_svg_unsafe")
    try:
        root = ET.fromstring(text)  # expat : aucune entité externe n'est chargée
    except ET.ParseError:
        raise ValidationError(FORMATS_MESSAGE, code="logo_format") from None
    if root.tag != f"{{{SVG_NS}}}svg":
        raise ValidationError(FORMATS_MESSAGE, code="logo_format")
    _clean_element(root)
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK_NS)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _split(name: str) -> tuple[str, str]:
    if name.startswith("{"):
        ns, local = name[1:].split("}", 1)
        return ns, local
    return "", name


def _clean_element(element) -> None:
    for child in list(element):
        ns, tag = _split(child.tag) if isinstance(child.tag, str) else ("", "")
        if ns != SVG_NS or tag not in SVG_TAGS:
            element.remove(child)
            continue
        _clean_element(child)
    for name in list(element.attrib):
        ns, local = _split(name)
        value = element.attrib[name]
        unsafe = (
            ns not in ("", XLINK_NS, XML_NS)
            or local.lower().startswith("on")
            or (local == "href" and not value.strip().startswith("#"))
            or _UNSAFE_VALUE.search(value)
        )
        if unsafe:
            del element.attrib[name]


def set_logo(insurer: Insurer, data: bytes, actor=None, source: str = "backoffice") -> InsurerLogo:
    """Enregistre le logo en base (remplace l'ancien) ; audit « insurer.logo_updated »."""
    content, content_type = read_logo(data)
    with transaction.atomic():
        logo, _created = InsurerLogo.objects.update_or_create(
            insurer=insurer, defaults={"data": content, "content_type": content_type})
        insurer.logo_type = content_type
        insurer.logo_version += 1  # nouvelle adresse : les navigateurs ne gardent pas l'ancien logo
        insurer.save(update_fields=["logo_type", "logo_version"])
        record("insurer.logo_updated", insurer, actor=actor, content_type=content_type, size=len(content),
               source=source)
    return logo


def clear_logo(insurer: Insurer, actor=None) -> None:
    """Retire le logo de la base : l'app revient au fichier éventuel, sinon au sigle."""
    with transaction.atomic():
        InsurerLogo.objects.filter(insurer=insurer).delete()
        insurer.logo_type = ""
        insurer.logo_version += 1
        insurer.save(update_fields=["logo_type", "logo_version"])
        record("insurer.logo_updated", insurer, actor=actor, removed=True, source="backoffice")


def logo_url(insurer: Insurer) -> str | None:
    """Adresse du logo : la base d'abord, puis le fichier (s'il existe encore), sinon None (l'app affiche le
    sigle). La version dans l'adresse permet une mise en cache longue."""
    if insurer.logo_type:
        return f"/api/insurers/{insurer.slug}/logo?v={insurer.logo_version}"
    if insurer.logo and insurer.logo.storage.exists(insurer.logo.name):
        return insurer.logo.url
    return None


def logo_bytes(insurer: Insurer) -> bytes | None:
    """Contenu du logo pour le PDF de l'attestation : la base d'abord, puis le fichier."""
    if insurer.logo_type:
        logo = InsurerLogo.objects.filter(insurer=insurer).first()
        if logo is not None:
            return bytes(logo.data)
    if insurer.logo:
        try:
            with insurer.logo.open("rb") as fh:
                return fh.read()
        except (OSError, ValueError):
            return None
    return None
