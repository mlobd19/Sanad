"""Registre des réclamations (convention de distribution, article 9 et annexe 2 ; reporting à la BCM).

Les réclamations sur la souscription ou le paiement sont traitées par Sanad ; celles sur les garanties ou les
sinistres, par la compagnie. Réponse dans COMPLAINT_ANSWER_DAYS jours (15). L'équipe les enregistre au
back-office, quel que soit le canal (téléphone, e-mail, courrier, application).
"""
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class Complaint(models.Model):
    class Category(models.TextChoices):
        SUBSCRIPTION = "subscription", _("Souscription")
        PAYMENT = "payment", _("Paiement ou remboursement")
        COVERAGE = "coverage", _("Garanties")
        CLAIM = "claim", _("Sinistre")
        OTHER = "other", _("Autre")

    class Channel(models.TextChoices):
        PHONE = "phone", _("Téléphone")
        EMAIL = "email", _("E-mail")
        APP = "app", _("Application")
        LETTER = "letter", _("Courrier ou visite")

    class Party(models.TextChoices):
        SANAD = "sanad", _("Sanad")
        INSURER = "insurer", _("Compagnie")

    class Status(models.TextChoices):
        OPEN = "open", _("Ouverte")
        ANSWERED = "answered", _("Répondue")

    # Article 9 : qui répond selon l'objet de la réclamation.
    INSURER_CATEGORIES = ("coverage", "claim")

    reference = models.CharField(max_length=20, unique=True, blank=True, editable=False, verbose_name=_("référence"))
    received_on = models.DateField(default=timezone.localdate, verbose_name=_("reçue le"))
    channel = models.CharField(max_length=10, choices=Channel.choices, verbose_name=_("canal"))
    category = models.CharField(max_length=15, choices=Category.choices, verbose_name=_("objet"))
    party = models.CharField(max_length=10, choices=Party.choices, editable=False, verbose_name=_("traitée par"))
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="complaints", verbose_name=_("client"))
    company = models.ForeignKey("companies.Company", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="complaints", verbose_name=_("entreprise"))
    policy = models.ForeignKey("policies.Policy", null=True, blank=True, on_delete=models.PROTECT,
                               related_name="complaints", verbose_name=_("police"))
    insurer = models.ForeignKey("catalog.Insurer", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="complaints", verbose_name=_("compagnie"),
                                help_text=_("Reprise de la police si elle est indiquée."))
    summary = models.TextField(verbose_name=_("objet de la réclamation"))
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True,
                              editable=False, verbose_name=_("statut"))
    answer = models.TextField(blank=True, editable=False, verbose_name=_("réponse"))
    answered_on = models.DateField(null=True, blank=True, editable=False, verbose_name=_("répondue le"))
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+", editable=False, verbose_name=_("enregistrée par"))
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("enregistrée le"))

    class Meta:
        verbose_name = _("réclamation")
        verbose_name_plural = _("réclamations")
        ordering = ["-received_on", "-pk"]

    def __str__(self):
        return self.reference or f"Réclamation #{self.pk}"

    @property
    def due_on(self):
        return self.received_on + timedelta(days=settings.COMPLAINT_ANSWER_DAYS)

    @property
    def answered_in_time(self) -> bool | None:
        if self.answered_on is None:
            return None
        return self.answered_on <= self.due_on
