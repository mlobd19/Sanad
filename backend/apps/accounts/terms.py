"""Conditions d'utilisation et politique de confidentialité (pages /conditions et /confidentialite de l'app).

TERMS_VERSION : version des textes en vigueur, la même que TERMS_VERSION dans frontend/lib/terms.ts (test).
La changer quand les textes changent : chaque particulier les accepte de nouveau à sa prochaine connexion.
Textes provisoires, « À valider par un juriste ».
"""
from django.utils import timezone

from apps.audit.models import record

from .models import User

TERMS_VERSION = "2026-12"


def needs_acceptance(user: User) -> bool:
    return user.role == User.Role.CUSTOMER and user.terms_version != TERMS_VERSION


def accept(user: User, version: str) -> None:
    """Enregistre l'acceptation (version et date) ; refuse une autre version que celle en vigueur."""
    from django.core.exceptions import ValidationError

    if version != TERMS_VERSION:
        raise ValidationError("Acceptez les conditions d'utilisation et la politique de confidentialité.",
                              code="terms_required")
    user.terms_version, user.terms_accepted_at = TERMS_VERSION, timezone.now()
    user.save(update_fields=["terms_version", "terms_accepted_at"])
    record("terms.accepted", user, actor=user, version=TERMS_VERSION)
