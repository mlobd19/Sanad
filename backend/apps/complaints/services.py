"""Réclamations : enregistrement et réponse (toujours ici, jamais dans le back-office directement)."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.models import record
from apps.notifications.service import notify

from .models import Complaint

SUMMARY_MIN, SUMMARY_MAX = 10, 2000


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
        raise ValidationError("Réclamation sur les garanties ou un sinistre : indiquez la police ou la compagnie.", code="complaint_policy_or_insurer")
    if complaint.received_on and complaint.received_on > timezone.localdate():
        raise ValidationError("La date de réception ne peut pas être dans le futur.", code="received_in_future")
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
        raise ValidationError("La réponse est obligatoire.", code="answer_required")
    if complaint.status == Complaint.Status.ANSWERED:
        raise ValidationError("Cette réclamation a déjà une réponse.", code="already_answered")
    complaint.status, complaint.answer, complaint.answered_on = Complaint.Status.ANSWERED, text, timezone.localdate()
    complaint.save(update_fields=["status", "answer", "answered_on"])
    record("complaint.answered", complaint, actor=actor, in_time=complaint.answered_in_time)
    customer = complaint.customer
    if complaint.channel == Complaint.Channel.APP and customer is not None:  # réponse à lire dans l'app
        transaction.on_commit(lambda: notify("sms", customer.phone, "complaint_answered",
                                             {"reference": complaint.reference}, language=customer.language))
    return complaint


@transaction.atomic
def file_by_customer(customer, *, category: str, summary: str, policy_id=None) -> Complaint:
    """Réclamation déposée par un particulier dans l'app. Le contrat, s'il est indiqué, doit être le sien ;
    une réclamation sur les garanties ou un sinistre en exige un (la compagnie qui répond en dépend).
    Accusé de réception par SMS : qui répond, et sous quel délai."""
    from apps.policies.models import Policy

    if category not in Complaint.Category.values:
        raise ValidationError("Objet de la réclamation inconnu.", code="invalid_category")
    summary = (summary or "").strip()
    if len(summary) < SUMMARY_MIN:
        raise ValidationError("Décrivez votre réclamation en quelques mots.", code="summary_required")
    if len(summary) > SUMMARY_MAX:
        raise ValidationError("Réclamation trop longue (2 000 caractères au plus).", code="summary_too_long")
    policy = None
    if policy_id not in (None, ""):
        policy = (Policy.objects.select_related("product__insurer")
                  .filter(pk=policy_id, customer=customer, company__isnull=True)
                  .exclude(status=Policy.Status.DRAFT).first() if str(policy_id).isdigit() else None)
        if policy is None:
            raise ValidationError("Contrat introuvable.", code="policy_not_found")
    if category in Complaint.INSURER_CATEGORIES and policy is None:
        raise ValidationError("Indiquez le contrat concerné.", code="policy_required")
    complaint = register(Complaint(channel=Complaint.Channel.APP, category=category, summary=summary,
                                   customer=customer, policy=policy), actor=customer)
    by_insurer = complaint.party == Complaint.Party.INSURER
    context = {"reference": complaint.reference, "days": settings.COMPLAINT_ANSWER_DAYS,
               "who": complaint.insurer.name if by_insurer else "Sanad",
               "who_ar": complaint.insurer.name if by_insurer else "سند"}
    transaction.on_commit(lambda: notify("sms", customer.phone, "complaint_received", context,
                                         language=customer.language))
    return complaint
