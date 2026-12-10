"""Intergiciels propres à Sanad."""
from django.conf import settings

from .health import health

HEALTH_PATH = "/api/health"


class HealthCheckMiddleware:
    """Premier intergiciel : /api/health répond sans contrôle de l'en-tête Host ni redirection HTTPS. Le contrôle
    de santé de l'hébergeur (Render) appelle le service par son adresse interne, absente d'ALLOWED_HOSTS.
    La page ne dit que « base joignable ou non » : rien à protéger."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == HEALTH_PATH:
            return health(request)
        return self.get_response(request)


class NoIndexMiddleware:
    """Démonstration (DEMO_MODE) : aucune page ne doit être référencée (back-office, vérification publique,
    API, fichiers) ; l'app Next.js pose le même en-tête de son côté (next.config.ts, app/robots.ts)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if settings.DEMO_MODE:
            response["X-Robots-Tag"] = "noindex, nofollow"
        return response
