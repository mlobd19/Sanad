"""Reversement des primes aux compagnies (convention de distribution, articles 6, 7 et 13).

Sanad encaisse la prime en qualité de mandataire de la compagnie, retient sa commission et reverse le solde.
- Une **ligne** est inscrite à chaque acceptation d'un contrat (prime, commission) et à chaque remboursement
  d'un contrat déjà accepté (montants négatifs, commission réduite dans la même proportion).
  Un contrat refusé n'en a aucune : sa prime n'a jamais été due à la compagnie.
- Un **relevé** regroupe, pour une compagnie, les lignes pas encore relevées jusqu'à une date d'arrêt ; ses
  totaux sont figés. Les remboursements arrivés après un relevé passent sur le suivant.
- Un **virement** enregistre un reversement fait à la compagnie (montant, date, référence bancaire).
"""
from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class Statement(models.Model):
    """Relevé de reversement d'une compagnie : contrats acceptés et remboursements jusqu'à la date d'arrêt."""

    class Status(models.TextChoices):
        TO_PAY = "to_pay", _("À reverser")
        PARTIAL = "partial", _("Reversé en partie")
        PAID = "paid", _("Reversé")

    number = models.CharField(max_length=20, unique=True, blank=True, verbose_name=_("numéro"))
    insurer = models.ForeignKey("catalog.Insurer", on_delete=models.PROTECT, related_name="statements",
                                verbose_name=_("compagnie"))
    period_start = models.DateField(verbose_name=_("du"))
    period_end = models.DateField(verbose_name=_("arrêté au"))
    # Totaux figés à l'émission (les lignes restent consultables).
    contracts = models.PositiveIntegerField(default=0, verbose_name=_("contrats acceptés"))
    premiums = models.IntegerField(default=0, verbose_name=_("primes (MRU)"))
    commission = models.IntegerField(default=0, verbose_name=_("commission de Sanad (MRU)"))
    refunds = models.IntegerField(default=0, verbose_name=_("primes remboursées (MRU)"))
    refund_commission = models.IntegerField(default=0, verbose_name=_("commission annulée (MRU)"))
    net = models.IntegerField(default=0, verbose_name=_("à reverser (MRU)"))
    remitted = models.IntegerField(default=0, verbose_name=_("reversé (MRU)"))
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.TO_PAY, db_index=True,
                              verbose_name=_("statut"))
    due_on = models.DateField(verbose_name=_("échéance"))
    issued_at = models.DateTimeField(auto_now_add=True, verbose_name=_("émis le"))
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+", verbose_name=_("émis par"))

    class Meta:
        verbose_name = _("relevé de reversement")
        verbose_name_plural = _("relevés de reversement")
        ordering = ["-period_end", "-pk"]

    def __str__(self):
        return self.number or f"Relevé #{self.pk}"

    @property
    def remaining(self) -> int:
        return self.net - self.remitted


class SettlementLine(models.Model):
    """Ligne d'un relevé : un contrat accepté (montants positifs) ou un remboursement (montants négatifs)."""

    class Kind(models.TextChoices):
        ACCEPTED = "accepted", _("Contrat accepté")
        REFUND = "refund", _("Remboursement")

    insurer = models.ForeignKey("catalog.Insurer", on_delete=models.PROTECT, related_name="settlement_lines",
                                verbose_name=_("compagnie"))
    policy = models.ForeignKey("policies.Policy", on_delete=models.PROTECT, related_name="settlement_lines",
                               verbose_name=_("police"))
    kind = models.CharField(max_length=10, choices=Kind.choices, verbose_name=_("type"))
    booked_on = models.DateField(db_index=True, verbose_name=_("date"))
    premium = models.IntegerField(help_text=_("MRU ; négatif pour un remboursement"), verbose_name=_("prime (MRU)"))
    commission = models.IntegerField(help_text=_("MRU ; négative pour un remboursement"),
                                     verbose_name=_("commission (MRU)"))
    refund = models.OneToOneField("payments.Refund", null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="settlement_line", verbose_name=_("remboursement"))
    statement = models.ForeignKey(Statement, null=True, blank=True, on_delete=models.PROTECT, related_name="lines",
                                  verbose_name=_("relevé"))
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("inscrite le"))

    class Meta:
        verbose_name = _("ligne de reversement")
        verbose_name_plural = _("lignes de reversement")
        ordering = ["booked_on", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["policy"], condition=models.Q(kind="accepted"),
                                    name="one_acceptance_line_per_policy"),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} · police #{self.policy_id}"

    @property
    def net(self) -> int:
        return self.premium - self.commission


class Remittance(models.Model):
    """Virement fait à la compagnie pour un relevé (plusieurs possibles : reversement en plusieurs fois)."""

    statement = models.ForeignKey(Statement, on_delete=models.PROTECT, related_name="remittances",
                                  verbose_name=_("relevé"))
    amount = models.PositiveIntegerField(verbose_name=_("montant (MRU)"))
    paid_on = models.DateField(verbose_name=_("date du virement"))
    reference = models.CharField(max_length=80, verbose_name=_("référence du virement"))
    note = models.CharField(max_length=255, blank=True, verbose_name=_("note"))
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+", verbose_name=_("enregistré par"))
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("enregistré le"))

    class Meta:
        verbose_name = _("virement à une compagnie")
        verbose_name_plural = _("virements aux compagnies")
        ordering = ["-paid_on", "-pk"]

    def __str__(self):
        return f"{self.reference} · {self.amount} MRU"
