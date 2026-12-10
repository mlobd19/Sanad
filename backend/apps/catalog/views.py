"""Logo public d'une compagnie (catalog/logos.py)."""
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_GET

from .models import InsurerLogo


@require_GET
def insurer_logo(request, slug):
    """Logo enregistré en base. Public (comme le nom de la compagnie) et mis en cache : l'adresse porte la
    version (?v=), qui change à chaque nouveau logo. Jamais interprété comme une page (CSP, nosniff)."""
    logo = InsurerLogo.objects.select_related("insurer").filter(insurer__slug=slug).first()
    if logo is None:
        raise Http404
    response = HttpResponse(bytes(logo.data), content_type=logo.content_type)
    current = request.GET.get("v") == str(logo.insurer.logo_version)
    response["Cache-Control"] = "public, max-age=31536000, immutable" if current else "public, max-age=300"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    return response
