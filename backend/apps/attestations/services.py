import io

import qrcode
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.models import record
from apps.catalog.services import is_specimen
from apps.policies.models import format_plate

from . import signing
from .models import Attestation, AttestationCounter


def _next_number() -> str:
    year = timezone.localdate().year
    counter, _ = AttestationCounter.objects.select_for_update().get_or_create(year=year)
    counter.last += 1
    counter.save(update_fields=["last"])
    return f"{settings.ATTESTATION_NUMBER_PREFIX}-{year}-{counter.last:06d}"


@transaction.atomic
def issue_attestation(policy) -> Attestation:
    number = _next_number()
    payload = {
        "v": 1,
        "n": number,
        "p": policy.asset.reference.upper(),
        "i": policy.product.insurer.slug,
        "g": policy.product.code,
        "f": policy.starts_on.isoformat(),
        "t": policy.ends_on.isoformat(),
        "k": signing.key_id(),
    }
    attestation = Attestation.objects.create(
        policy=policy, number=number, payload=payload, token=signing.sign(payload),
        specimen=is_specimen(policy.product.insurer),
    )
    record("attestation.issued", attestation, number=number)
    return attestation


@transaction.atomic
def issue_travel_attestations(policy) -> list[Attestation]:
    """Voyage : une attestation signée par voyageur, même numérotation que l'auto.

    Le jeton ne porte que le strict nécessaire (fin du passeport, destinations, dates) : le nom et la
    date de naissance restent en base, et la vérification publique les masque.
    """
    trip = policy.asset.trip
    issued = []
    for traveler in trip.travelers.all():
        number = _next_number()
        payload = {
            "v": 1,
            "n": number,
            "b": "travel",
            "pp": traveler.passport_number[-3:],
            "d": trip.destinations,
            "i": policy.product.insurer.slug,
            "g": policy.product.code,
            "f": policy.starts_on.isoformat(),
            "t": policy.ends_on.isoformat(),
            "k": signing.key_id(),
        }
        attestation = Attestation.objects.create(
            policy=policy, traveler=traveler, number=number, payload=payload, token=signing.sign(payload),
            specimen=is_specimen(policy.product.insurer),
        )
        record("attestation.issued", attestation, number=number, traveler=traveler.pk)
        issued.append(attestation)
    return issued


def revoke_attestations(policy, reason: str, actor=None):
    now = timezone.now()
    for att in policy.attestations.filter(status=Attestation.Status.VALID):
        att.status = Attestation.Status.REVOKED
        att.revoked_at = now
        att.revoked_reason = reason[:255]
        att.save(update_fields=["status", "revoked_at", "revoked_reason"])
        record("attestation.revoked", att, actor=actor, reason=reason)


def mask_name(full_name: str) -> str:
    parts = (full_name or "").split()
    if not parts:
        return "—"
    return " ".join(p[0].upper() + "***" for p in parts)


def check(token: str) -> dict:
    """Vérification complète : signature, puis statut en base (révocation, dates)."""
    try:
        payload = signing.verify(token)
    except signing.UnknownKey:
        return {"authentic": False, "status": "unknown_key", "message": "Clé de signature inconnue."}
    except signing.InvalidToken:
        return {"authentic": False, "status": "invalid", "message": "Attestation non authentique."}

    att = (
        Attestation.objects.select_related("policy__product__insurer", "policy__customer", "policy__asset", "traveler")
        .filter(token=token)
        .first()
    )
    if att is None:
        return {"authentic": True, "status": "unknown", "message": "Signature valide mais attestation inconnue."}

    today = timezone.localdate()
    policy = att.policy
    if att.status == Attestation.Status.REVOKED:
        status, message = "revoked", "Attestation révoquée."
    elif today < policy.starts_on:
        status, message = "not_yet_valid", "Attestation pas encore en vigueur."
    elif today > policy.ends_on:
        status, message = "expired", "Attestation expirée."
    else:
        status, message = "valid", "Attestation valide."

    if att.traveler_id:
        from apps.policies.travel import country_names, mask_passport

        traveler = att.traveler
        return {
            "authentic": True,
            "status": status,
            "message": message,
            "product": "travel",
            "number": payload["n"],
            "insurer": policy.product.insurer.name,
            "cover": policy.product.name,
            "valid_from": payload["f"],
            "valid_to": payload["t"],
            "holder": mask_name(traveler.full_name),
            "passport": mask_passport(traveler.passport_number),
            "destinations": country_names(payload["d"], "fr"),
            "destinations_ar": country_names(payload["d"], "ar"),
        }
    return {
        "authentic": True,
        "status": status,
        "message": message,
        "product": "auto",
        "number": payload["n"],
        "plate": format_plate(payload["p"]),
        "insurer": policy.product.insurer.name,
        "cover": policy.product.name,
        "valid_from": payload["f"],
        "valid_to": payload["t"],
        "holder": mask_name(policy.customer.full_name),
    }


QR_BORDER = 4  # marge blanche autour du code, en carrés (minimum de la norme)


def _qr(attestation: Attestation) -> qrcode.QRCode:
    """Un seul réglage pour l'image et la grille : contenu signé, correction d'erreur M, marge de 4 carrés."""
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=QR_BORDER)
    code.add_data(attestation.verify_url)
    code.make(fit=True)
    return code


def qr_png(attestation: Attestation) -> bytes:
    """QR code en noir sur blanc (carte du contrat dans l'app)."""
    buffer = io.BytesIO()
    _qr(attestation).make_image().save(buffer, format="PNG")
    return buffer.getvalue()


def qr_matrix(attestation: Attestation) -> list[str]:
    """Grille du QR code, marge comprise : une chaîne par ligne, « 1 » pour un carré foncé. L'écran de contrôle
    la dessine lui-même (couleur --qr-ink sur blanc), sans recalculer le code."""
    return ["".join("1" if dark else "0" for dark in row) for row in _qr(attestation).get_matrix()]


# --- PDF ------------------------------------------------------------------------


class AttestationRevoked(ValidationError):
    pass


def attestation_for(user, attestation_id: int) -> Attestation:
    """Attestation visible par ce compte : son titulaire (client ou entreprise), ou un agent de la compagnie.

    Attestation.DoesNotExist pour tout autre compte (on ne révèle pas qu'elle existe).
    """
    qs = Attestation.objects.select_related(
        "policy__customer", "policy__asset", "policy__product__insurer", "traveler"
    ).filter(pk=attestation_id)
    if user.role == user.Role.INSURER_AGENT and user.insurer_id:
        return qs.get(policy__product__insurer_id=user.insurer_id)
    if user.role == user.Role.COMPANY_MEMBER:
        membership = getattr(user, "membership", None)
        if membership is None:
            raise Attestation.DoesNotExist
        return qs.get(policy__company_id=membership.company_id)
    return qs.get(policy__customer=user, policy__company__isnull=True)


def attestation_pdf(attestation: Attestation, actor=None) -> bytes:
    """PDF A4 bilingue (voyage : français, arabe et anglais). Une attestation révoquée ne se télécharge plus."""
    from .pdf import render
    from .pdf_travel import render as render_travel

    if attestation.status != Attestation.Status.VALID:
        raise AttestationRevoked("Cette attestation a été révoquée : elle ne peut plus être téléchargée.")
    record("attestation.pdf_downloaded", attestation, actor=actor)
    if attestation.traveler_id:
        return render_travel(attestation, specimen=attestation.specimen)
    return render(attestation, specimen=attestation.specimen)
