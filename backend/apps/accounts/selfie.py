"""Selfie de contrôle de l'identité des particuliers (décision du porteur, 07/12/2026).

Parcours : le client saisit son NNI (eID vérifiée auprès de l'ANRPTS), puis prend un selfie. Il paie sans
attendre : le selfie doit seulement avoir été envoyé. L'équipe le compare ensuite, au back-office, à la photo
d'identité renvoyée par l'ANRPTS (demandée au moment du contrôle, jamais enregistrée) :
- « Valider » : rien ne change pour le client ;
- « Nouveau selfie » (photo floue, sombre…) : paiement bloqué jusqu'au nouveau selfie, SMS au client ;
- « Identité usurpée » : contrats payés refusés et remboursés, contrats actifs résiliés (attestations
  révoquées), compte désactivé, NNI libéré pour son vrai titulaire, SMS au client.
Selfie en stockage privé (accounts/storage.py), jamais d'URL publique ; chaque consultation est journalisée.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.models import record
from apps.notifications.service import notify

from . import identity
from .models import AuthToken, IdentityCheck, IdentitySelfie, User
from .storage import detect_document_type

MAX_BYTES = 8 * 1024 * 1024
MISSING = "missing"
# Selfie envoyé et pas (encore) refusé : le client peut payer.
SENT = (IdentitySelfie.Status.PENDING, IdentitySelfie.Status.APPROVED)


def current(user: User) -> IdentitySelfie | None:
    """Dernier selfie pris pour le NNI vérifié du compte (un selfie d'un autre NNI ne compte pas)."""
    if not user.nni:
        return None
    return user.selfies.filter(nni=user.nni).first()


def status(user: User) -> str:
    """« missing », « pending », « approved », « retake » ou « rejected »."""
    selfie = current(user)
    return selfie.status if selfie else MISSING


def needed(user: User) -> bool:
    """Particulier à l'identité vérifiée qui doit (encore) prendre un selfie avant de payer."""
    return user.kyc_status == User.KycStatus.VERIFIED and status(user) not in SENT


def submit(user: User, upload) -> IdentitySelfie:
    if user.kyc_status != User.KycStatus.VERIFIED:
        raise ValidationError("Vérifiez d'abord votre identité avec votre NNI.", code="kyc_required")
    if status(user) in SENT:
        raise ValidationError("Votre selfie est déjà envoyé.", code="selfie_done")
    if upload is None:
        raise ValidationError("Prenez un selfie.", code="selfie_missing")
    if upload.size > MAX_BYTES:
        raise ValidationError("Photo trop lourde (8 Mo maximum).", code="selfie_too_large")
    ext = detect_document_type(upload)  # sur le contenu, jamais sur le nom ni le type annoncé
    if ext not in ("jpg", "png"):
        raise ValidationError("Formats acceptés : JPEG, PNG.", code="selfie_invalid")
    upload.name = f"selfie.{ext}"
    selfie = IdentitySelfie.objects.create(user=user, nni=user.nni, photo=upload)
    record("kyc.selfie_submitted", user, actor=user, selfie=selfie.pk)
    return selfie


def reference_photo(selfie: IdentitySelfie, staff) -> bytes:
    """Photo d'identité de l'ANRPTS pour le contrôle : demandée à chaque ouverture, jamais enregistrée.
    Vide si l'ANRPTS ne la fournit pas ou ne répond pas. Chaque demande est journalisée."""
    result = identity.verify_eid(selfie.nni)
    IdentityCheck.objects.create(user=selfie.user, purpose=IdentityCheck.Purpose.REVIEW, provider=result.provider,
                                 nni=selfie.nni, outcome=result.status, reference=result.reference)
    record("kyc.reference_photo_viewed", selfie.user, actor=staff, selfie=selfie.pk, provided=bool(result.photo))
    return result.photo if result.status == identity.EidStatus.VALID else b""


def _pending(selfie: IdentitySelfie) -> IdentitySelfie:
    selfie = IdentitySelfie.objects.select_for_update().select_related("user").get(pk=selfie.pk)
    if selfie.status != IdentitySelfie.Status.PENDING:
        raise ValidationError("Ce selfie a déjà été contrôlé.", code="selfie_already_reviewed")
    return selfie


def _decide(selfie: IdentitySelfie, staff, new_status: str, reason: str = "") -> None:
    selfie.status, selfie.reason = new_status, reason[:255]
    selfie.reviewed_by, selfie.reviewed_at = staff, timezone.now()
    selfie.save(update_fields=["status", "reason", "reviewed_by", "reviewed_at"])


@transaction.atomic
def approve(selfie: IdentitySelfie, staff) -> IdentitySelfie:
    selfie = _pending(selfie)
    _decide(selfie, staff, IdentitySelfie.Status.APPROVED)
    record("kyc.selfie_approved", selfie.user, actor=staff, selfie=selfie.pk)
    return selfie


@transaction.atomic
def ask_retake(selfie: IdentitySelfie, staff, reason: str) -> IdentitySelfie:
    """Photo inexploitable : le client en prend une autre (paiement bloqué d'ici là)."""
    if not (reason or "").strip():
        raise ValidationError("Le motif est obligatoire.", code="reason_required")
    selfie = _pending(selfie)
    _decide(selfie, staff, IdentitySelfie.Status.RETAKE, reason.strip())
    record("kyc.selfie_retake", selfie.user, actor=staff, selfie=selfie.pk, reason=selfie.reason)
    user = selfie.user
    transaction.on_commit(lambda: notify("sms", user.phone, "selfie_retake", {}, language=user.language))
    return selfie


@transaction.atomic
def reject(selfie: IdentitySelfie, staff, reason: str) -> IdentitySelfie:
    """Identité usurpée : le visage n'est pas celui de l'eID."""
    from apps.policies.services import cancel_for_identity_fraud

    if not (reason or "").strip():
        raise ValidationError("Le motif est obligatoire.", code="reason_required")
    selfie = _pending(selfie)
    _decide(selfie, staff, IdentitySelfie.Status.REJECTED, reason.strip())
    user = User.objects.select_for_update().get(pk=selfie.user_id)
    contracts = cancel_for_identity_fraud(user, staff, reason.strip())
    # Le nom et le NNI sont ceux d'une autre personne : retirés, et le NNI redevient libre pour son titulaire.
    user.nni, user.full_name, user.full_name_ar = "", "", ""
    user.kyc_status = User.KycStatus.NONE
    user.is_active = False
    user.save(update_fields=["nni", "full_name", "full_name_ar", "kyc_status", "is_active"])
    closed = AuthToken.objects.filter(user=user).delete()[0]
    record("kyc.selfie_rejected", user, actor=staff, selfie=selfie.pk, reason=selfie.reason,
           contracts=contracts, closed=closed)
    transaction.on_commit(lambda: notify("sms", user.phone, "identity_rejected", {}, language=user.language))
    return selfie
