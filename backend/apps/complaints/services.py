"""Réclamations : enregistrement et réponse (toujours ici, jamais dans le back-office directement)."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.models import record

from .models import Complaint


def prepare(complaint: Complaint) -> Complaint:
    """Avant l'enregistrement : partie qui répond (article 9) et compagnie, client et entreprise repris de la
    police."""
    complaint.party = (Complaint.Party.INSURER if complaint.category in Complaint.INSURER_CATEGORIES
                       else Complaint.Party.SANAD)
    if complaint.policy_id:
        policy = complaint.policy
        complaint.insurer = policy.product.insurer
        complaint.customer = complaint.customer or policy.customer
        complaint.company = complaint.company or policy.company
    if complaint.party == Complaint.Party.INSURER and not complaint.insurer_id:
        raise ValidationError("Réclamation sur les garanties ou un sinistre : indiquez la police ou la compagnie.")
    if complaint.received_on and complaint.received_on > timezone.localdate():
        raise ValidationError("La date de réception ne peut pas être dans le futur.")
    return complaint


@transaction.atomic
def register(complaint: Complaint, actor) -> Complaint:
    """Nouvelle réclamation : référence REC-AAAA-NNNNNN, audit."""
    prepare(complaint)
    complaint.created_by = actor
    complaint.save()
    complaint.reference = f"REC-{complaint.received_on:%Y}-{complaint.pk:06d}"
    complaint.save(update_fields=["reference"])
    record("complaint.registered", complaint, actor=actor, category=complaint.category, party=complaint.party)
    return complaint


@transaction.atomic
def answer(complaint: Complaint, actor, text: str) -> Complaint:
    """Réponse apportée au réclamant (par Sanad, ou par la compagnie et reportée ici)."""
    complaint = Complaint.objects.select_for_update().get(pk=complaint.pk)
    text = (text or "").strip()
    if not text:
        raise ValidationError("La réponse est obligatoire.")
    if complaint.status == Complaint.Status.ANSWERED:
        raise ValidationError("Cette réclamation a déjà une réponse.")
    complaint.status, complaint.answer, complaint.answered_on = Complaint.Status.ANSWERED, text, timezone.localdate()
    complaint.save(update_fields=["status", "answer", "answered_on"])
    record("complaint.answered", complaint, actor=actor, in_time=complaint.answered_in_time)
    return complaint
