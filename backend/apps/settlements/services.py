"""Reversement des primes aux compagnies : lignes, relevés, virements (convention, articles 6 et 7).

Toute écriture passe par ici ; les vues (API du portail, back-office) ne font qu'appeler ces fonctions.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.audit.models import record

from .models import Remittance, SettlementLine, Statement


def _round(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


# --- Lignes : inscrites par les parcours de paiement et de validation ----------------------------------


def record_acceptance(policy, commission: int) -> SettlementLine:
    """Contrat accepté par la compagnie (police activée) : prime due à la compagnie, commission acquise à Sanad
    (article 7). Appelé par policies.services._activate, dans la même transaction."""
    return SettlementLine.objects.create(
        insurer=policy.product.insurer, policy=policy, kind=SettlementLine.Kind.ACCEPTED,
        booked_on=timezone.localdate(), premium=policy.premium, commission=commission,
    )


def record_refund(refund) -> SettlementLine | None:
    """Remboursement d'un contrat déjà accepté : imputé sur le reversement suivant (article 6), commission réduite
    dans la même proportion (article 7). Un contrat refusé (jamais accepté) n'a pas de ligne : sa prime n'a
    jamais été due à la compagnie. Appelé par payments.services._refund."""
    if not refund.policy_id or SettlementLine.objects.filter(refund=refund).exists():
        return None
    accepted = SettlementLine.objects.filter(policy_id=refund.policy_id, kind=SettlementLine.Kind.ACCEPTED).first()
    if accepted is None or accepted.premium <= 0:
        return None
    before = SettlementLine.objects.filter(policy_id=refund.policy_id, kind=SettlementLine.Kind.REFUND).aggregate(
        premium=Sum("premium", default=0), commission=Sum("commission", default=0))
    premium_left = accepted.premium + before["premium"]  # les remboursements sont négatifs
    commission_left = accepted.commission + before["commission"]
    amount = min(refund.amount, premium_left)
    if amount <= 0:
        return None
    commission = min(commission_left, _round(Decimal(accepted.commission) * amount / accepted.premium))
    return SettlementLine.objects.create(
        insurer=accepted.insurer, policy_id=refund.policy_id, kind=SettlementLine.Kind.REFUND,
        booked_on=timezone.localdate(), premium=-amount, commission=-commission, refund=refund,
    )


def totals(lines) -> dict:
    """Totaux d'un ensemble de lignes (queryset) : contrats, primes, commission, remboursements, net."""
    accepted, refund = Q(kind=SettlementLine.Kind.ACCEPTED), Q(kind=SettlementLine.Kind.REFUND)
    raw = lines.aggregate(  # alias distincts des noms de champs (sinon Django refuse l'agrégat)
        n_contracts=Count("pk", filter=accepted), s_premiums=Sum("premium", filter=accepted, default=0),
        s_commission=Sum("commission", filter=accepted, default=0), n_refunds=Count("pk", filter=refund),
        s_refunds=Sum("premium", filter=refund, default=0), s_refund_commission=Sum("commission", filter=refund, default=0),
    )
    t = {"contracts": raw["n_contracts"], "premiums": raw["s_premiums"], "commission": raw["s_commission"],
         "refund_count": raw["n_refunds"],
         "refunds": -raw["s_refunds"], "refund_commission": -raw["s_refund_commission"]}  # affichés en positif
    t["net"] = t["premiums"] - t["commission"] - (t["refunds"] - t["refund_commission"])
    return t


# --- Relevés -------------------------------------------------------------------------------------------


def unsettled(insurer=None, until: date | None = None):
    """Lignes pas encore relevées (d'une compagnie, jusqu'à une date)."""
    qs = SettlementLine.objects.filter(statement__isnull=True)
    if insurer is not None:
        qs = qs.filter(insurer=insurer)
    if until is not None:
        qs = qs.filter(booked_on__lte=until)
    return qs


@transaction.atomic
def issue_statements(cutoff: date, actor=None) -> tuple[list[Statement], list]:
    """Établit un relevé par compagnie avec ses lignes pas encore relevées jusqu'à `cutoff` (inclus).

    `cutoff` est au plus tard la veille : la journée en cours n'est pas finie. Échéance : `cutoff` +
    REMITTANCE_DAYS (7 jours, article 6). Une compagnie dont le solde n'est pas positif (remboursements plus
    élevés que les nouveaux contrats) n'a pas de relevé : ses lignes passent sur le suivant.
    Renvoie (relevés émis, compagnies reportées)."""
    if cutoff >= timezone.localdate():
        raise ValidationError("La date d'arrêt doit être passée (au plus tard hier).", code="cutoff_not_past")
    lines = unsettled(until=cutoff).select_for_update()
    by_insurer = defaultdict(list)
    for line in lines.select_related("insurer").order_by("insurer_id", "booked_on", "pk"):
        by_insurer[line.insurer].append(line)
    issued, carried = [], []
    for insurer, group in by_insurer.items():
        t = totals(SettlementLine.objects.filter(pk__in=[line.pk for line in group]))
        if t["net"] <= 0:
            carried.append(insurer)
            continue
        statement = Statement.objects.create(
            insurer=insurer, period_start=min(line.booked_on for line in group), period_end=cutoff,
            contracts=t["contracts"], premiums=t["premiums"], commission=t["commission"], refunds=t["refunds"],
            refund_commission=t["refund_commission"], net=t["net"],
            due_on=cutoff + timedelta(days=settings.REMITTANCE_DAYS), issued_by=actor,
        )
        statement.number = f"RV-{cutoff:%Y}-{statement.pk:06d}"
        statement.save(update_fields=["number"])
        SettlementLine.objects.filter(pk__in=[line.pk for line in group]).update(statement=statement)
        record("settlement.statement_issued", statement, actor=actor, insurer=insurer.slug, net=statement.net,
               cutoff=cutoff.isoformat())
        issued.append(statement)
    return issued, carried


@transaction.atomic
def record_remittance(statement: Statement, *, amount: int, paid_on: date, reference: str, actor=None,
                      note: str = "") -> Remittance:
    """Virement fait à la compagnie pour ce relevé. Plusieurs virements possibles, jamais plus que le solde."""
    statement = Statement.objects.select_for_update().get(pk=statement.pk)
    reference = (reference or "").strip()
    if not reference:
        raise ValidationError("La référence du virement est obligatoire.", code="transfer_reference_required")
    if amount is None or amount <= 0:
        raise ValidationError("Le montant doit être positif.", code="amount_not_positive")
    if amount > statement.remaining:
        raise ValidationError(f"Le montant dépasse le solde du relevé ({statement.remaining} MRU).", code="amount_above_balance", params={"remaining": statement.remaining})
    if paid_on > timezone.localdate():
        raise ValidationError("La date du virement ne peut pas être dans le futur.", code="transfer_in_future")
    remittance = Remittance.objects.create(statement=statement, amount=amount, paid_on=paid_on, reference=reference,
                                           note=(note or "").strip()[:255], recorded_by=actor)
    statement.remitted += amount
    statement.status = Statement.Status.PAID if statement.remaining == 0 else Statement.Status.PARTIAL
    statement.save(update_fields=["remitted", "status"])
    record("settlement.remittance_recorded", statement, actor=actor, amount=amount, reference=reference,
           paid_on=paid_on.isoformat())
    return remittance


def overdue_statements(today: date | None = None):
    """Relevés pas entièrement reversés dont l'échéance est passée."""
    today = today or timezone.localdate()
    return Statement.objects.exclude(status=Statement.Status.PAID).filter(due_on__lt=today)


# --- Détail par contrat (article 6 : numéro, souscripteur, produit, prime, commission) ------------------


def subscriber(policy) -> str:
    """Souscripteur : l'entreprise titulaire, sinon le client (nom officiel de l'eID)."""
    if policy.company_id:
        return policy.company.legal_name
    return policy.customer.full_name or ""


def line_rows(lines) -> list[dict]:
    """Une ligne de relevé par contrat ou remboursement, pour le portail et l'export CSV."""
    rows = []
    for line in lines.select_related("policy__product", "policy__company", "policy__customer", "policy__asset"):
        policy = line.policy
        rows.append({
            "id": line.pk, "kind": line.kind, "booked_on": line.booked_on, "policy_id": policy.pk,
            "insurer_reference": policy.insurer_reference, "subscriber": subscriber(policy),
            "product": policy.product.name, "branch": policy.product.branch, "reference": policy.asset.reference,
            "premium": line.premium, "commission": line.commission, "net": line.net,
        })
    return rows


CSV_COLUMNS = [
    ("booked_on", "Date"), ("kind", "Type"), ("policy_id", "N° de contrat Sanad"),
    ("insurer_reference", "N° de police de la compagnie"), ("subscriber", "Souscripteur"), ("product", "Produit"),
    ("reference", "Véhicule ou destinations"), ("premium", "Prime (MRU)"), ("commission", "Commission Sanad (MRU)"),
    ("net", "Net à reverser (MRU)"),
]
KIND_LABELS = {"accepted": "Contrat accepté", "refund": "Remboursement"}


def statement_csv(statement: Statement) -> str:
    """Détail du relevé au format CSV (séparateur « ; », lisible par Excel en français), avec ses totaux."""
    from apps.backoffice.exports import csv_text

    rows = [{**row, "kind": KIND_LABELS[row["kind"]], "booked_on": row["booked_on"].isoformat()}
            for row in line_rows(statement.lines.all())]
    footer = [
        [], ["Relevé", statement.number], ["Compagnie", statement.insurer.name],
        ["Période", f"{statement.period_start.isoformat()} au {statement.period_end.isoformat()}"],
        ["Contrats acceptés", statement.contracts], ["Primes (MRU)", statement.premiums],
        ["Commission Sanad (MRU)", statement.commission], ["Primes remboursées (MRU)", statement.refunds],
        ["Commission annulée (MRU)", statement.refund_commission], ["Net à reverser (MRU)", statement.net],
        ["Reversé (MRU)", statement.remitted], ["Échéance", statement.due_on.isoformat()],
    ]
    return csv_text(CSV_COLUMNS, rows, footer=footer)


# --- Portail assureur : toujours filtré sur la compagnie de l'agent ------------------------------------


def insurer_settlements(agent) -> dict:
    """Ce qui sera sur le prochain relevé, les relevés émis et le suivi mensuel (article 13)."""
    from apps.policies.services import COMMISSION_RATES_INDICATIVE, agent_insurer

    insurer = agent_insurer(agent)
    return {
        "indicative": COMMISSION_RATES_INDICATIVE,
        "remittance_days": settings.REMITTANCE_DAYS,
        "pending": totals(unsettled(insurer)),
        "statements": Statement.objects.filter(insurer=insurer).prefetch_related("remittances"),
        "months": monthly(insurer),
    }


def insurer_statement(agent, statement_id: int) -> Statement:
    """Relevé de la compagnie de l'agent ; Statement.DoesNotExist pour toute autre compagnie."""
    from apps.policies.services import agent_insurer

    return Statement.objects.prefetch_related("remittances").get(pk=statement_id, insurer=agent_insurer(agent))


def monthly(insurer, months: int = 12) -> list[dict]:
    """Suivi mensuel d'une compagnie (article 13) : contrats, primes, commissions, remboursements, reversé,
    sinistres déclarés et réclamations reçues, mois par mois (les plus récents d'abord)."""
    from django.db.models.functions import TruncMonth

    from apps.complaints.models import Complaint
    from apps.policies.models import Claim

    def by_month(qs, field, **aggregates):
        return {row["m"].strftime("%Y-%m"): row
                for row in qs.annotate(m=TruncMonth(field)).values("m").annotate(**aggregates).order_by()}

    lines = SettlementLine.objects.filter(insurer=insurer)
    accepted = by_month(lines.filter(kind=SettlementLine.Kind.ACCEPTED), "booked_on", n_contracts=Count("pk"),
                        s_premiums=Sum("premium"), s_commission=Sum("commission"))
    refunds = by_month(lines.filter(kind=SettlementLine.Kind.REFUND), "booked_on", s_refunds=Sum("premium"),
                       s_refund_commission=Sum("commission"))
    remitted = by_month(Remittance.objects.filter(statement__insurer=insurer), "paid_on", s_remitted=Sum("amount"))
    claims = by_month(Claim.objects.filter(policy__product__insurer=insurer), "created_at", n_claims=Count("pk"))
    complaints = by_month(Complaint.objects.filter(insurer=insurer), "received_on", n_complaints=Count("pk"))
    keys = sorted(set(accepted) | set(refunds) | set(remitted) | set(claims) | set(complaints), reverse=True)
    result = []
    for key in keys[:months]:
        a, r = accepted.get(key, {}), refunds.get(key, {})
        premiums, commission = a.get("s_premiums") or 0, a.get("s_commission") or 0
        refunded, refund_commission = -(r.get("s_refunds") or 0), -(r.get("s_refund_commission") or 0)
        result.append({
            "period": key, "contracts": a.get("n_contracts") or 0, "premiums": premiums, "commission": commission,
            "refunds": refunded, "net": premiums - commission - (refunded - refund_commission),
            "remitted": remitted.get(key, {}).get("s_remitted") or 0,
            "claims": claims.get(key, {}).get("n_claims") or 0,
            "complaints": complaints.get(key, {}).get("n_complaints") or 0,
        })
    return result
