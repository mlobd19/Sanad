"""Reporting à la Banque Centrale de Mauritanie : contrats, primes, sinistres et réclamations d'une période.

Note de présentation à la BCM : « un reporting régulier (contrats, primes, sinistres, réclamations), au format
défini par vos services ». Ce format n'est pas encore connu : en attendant, une archive ZIP de fichiers CSV
(séparateur « ; », lisibles dans Excel), une ligne par contrat, sinistre ou réclamation, plus une synthèse par
compagnie et par produit. **Aucune donnée personnelle** (ni nom, ni NNI, ni téléphone) : chaque ligne porte le
numéro de contrat Sanad, qui permet de répondre à une demande de détail.
"""
import io
import zipfile
from collections import defaultdict
from datetime import date

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .exports import csv_text

BRANCH_LABELS = {"auto": "Auto", "travel": "Voyage"}
NO_INSURER = "Sanad (aucune compagnie)"


def _client(policy) -> str:
    return "Entreprise" if policy.company_id else "Particulier"


def _event_ids(action: str, start: date, end: date) -> set[int]:
    """Objets visés par une action du journal d'audit dans la période (résiliations, clôtures…)."""
    from apps.audit.models import AuditEvent

    return {int(pk) for pk in AuditEvent.objects.filter(action=action, created_at__date__range=(start, end))
            .values_list("object_id", flat=True)}


def collect(start: date, end: date) -> dict[str, list[dict]]:
    """Lignes de chaque fichier pour la période [start, end] (dates incluses)."""
    from apps.complaints.models import Complaint
    from apps.payments.models import Payment, Refund
    from apps.policies.models import Claim, Policy
    from apps.settlements.models import Remittance, SettlementLine

    period = (start, end)
    accepted = (SettlementLine.objects.filter(kind=SettlementLine.Kind.ACCEPTED, booked_on__range=period)
                .select_related("policy__product__insurer", "policy__asset").order_by("booked_on", "pk"))
    contracts = [{
        "policy": line.policy_id, "insurer_reference": line.policy.insurer_reference,
        "insurer": line.insurer.name, "branch": BRANCH_LABELS.get(line.policy.product.branch, ""),
        "product": line.policy.product.name, "client": _client(line.policy), "accepted_on": line.booked_on,
        "starts_on": line.policy.starts_on, "ends_on": line.policy.ends_on, "premium": line.premium,
        "commission": line.commission, "status": line.policy.get_status_display(),
    } for line in accepted]

    payments = [{
        "date": timezone.localtime(p.confirmed_at).date(), "provider": p.provider, "amount": p.amount,
        "status": p.get_status_display(), "object": f"Police #{p.policy_id}" if p.policy_id else f"Commande #{p.order_id}",
        "operator_reference": p.external_ref,
    } for p in Payment.objects.filter(confirmed_at__date__range=period).order_by("confirmed_at")]

    accepted_ids = set(SettlementLine.objects.filter(kind=SettlementLine.Kind.ACCEPTED)
                       .values_list("policy_id", flat=True))
    refunds = [{
        "date": timezone.localtime(r.created_at).date(), "amount": r.amount, "status": r.get_status_display(),
        "reason": r.note, "policy": r.policy_id or "", "insurer": r.policy.product.insurer.name if r.policy_id else "",
        "on_statement": bool(r.policy_id and r.policy_id in accepted_ids),
    } for r in Refund.objects.filter(created_at__date__range=period).select_related("policy__product__insurer")
        .order_by("created_at")]

    closed_ids = _event_ids("claim.closed", start, end)
    claims_qs = (Claim.objects.filter(Q(created_at__date__range=period) | Q(pk__in=closed_ids))
                 .select_related("policy__product__insurer").order_by("created_at"))
    claims = [{
        "claim": c.pk, "policy": c.policy_id, "insurer": c.policy.product.insurer.name,
        "branch": BRANCH_LABELS.get(c.policy.product.branch, ""), "kind": c.get_kind_display(),
        "occurred_on": c.occurred_on, "declared_on": timezone.localtime(c.created_at).date(),
        "declared_in_period": start <= timezone.localtime(c.created_at).date() <= end,
        "closed_in_period": c.pk in closed_ids, "status": c.get_status_display(), "injuries": c.injuries,
    } for c in claims_qs]

    complaints = [{
        "reference": c.reference, "received_on": c.received_on, "channel": c.get_channel_display(),
        "category": c.get_category_display(), "party": c.get_party_display(),
        "insurer": c.insurer.name if c.insurer_id else "", "policy": c.policy_id or "",
        "status": c.get_status_display(), "answered_on": c.answered_on or "", "due_on": c.due_on,
        "in_time": c.answered_in_time if c.answered_on else "",
    } for c in Complaint.objects.filter(received_on__range=period).select_related("insurer")]

    remittances = [{
        "statement": r.statement.number, "insurer": r.statement.insurer.name, "paid_on": r.paid_on,
        "amount": r.amount, "reference": r.reference,
    } for r in Remittance.objects.filter(paid_on__range=period).select_related("statement__insurer")]

    return {
        "summary": _summary(start, end, contracts, refunds, claims, complaints, remittances),
        "contracts": contracts, "payments": payments, "refunds": refunds, "claims": claims,
        "complaints": complaints, "remittances": remittances,
    }


def _cancelled(start, end) -> list[dict]:
    from apps.policies.models import Policy

    ids = _event_ids("policy.cancelled", start, end)
    return [{"insurer": p.product.insurer.name, "branch": BRANCH_LABELS.get(p.product.branch, "")}
            for p in Policy.objects.filter(pk__in=ids).select_related("product__insurer")]


def _summary(start, end, contracts, refunds, claims, complaints, remittances) -> list[dict]:
    """Une ligne par compagnie et par produit, puis une ligne par compagnie pour les reversements."""
    from apps.policies.models import Policy

    rows = defaultdict(lambda: defaultdict(int))
    for c in contracts:
        row = rows[(c["insurer"], c["branch"])]
        row["contracts"] += 1
        row["premiums"] += c["premium"]
        row["commission"] += c["commission"]
    refused = Policy.objects.filter(status=Policy.Status.REFUSED, decided_at__date__range=(start, end)) \
        .select_related("product__insurer")
    for p in refused:
        rows[(p.product.insurer.name, BRANCH_LABELS.get(p.product.branch, ""))]["refused"] += 1
    for p in _cancelled(start, end):
        rows[(p["insurer"], p["branch"])]["cancelled"] += 1
    for c in claims:
        row = rows[(c["insurer"], c["branch"])]
        row["claims_declared"] += int(c["declared_in_period"])
        row["claims_closed"] += int(c["closed_in_period"])
    for c in complaints:
        rows[(c["insurer"] or NO_INSURER, "")]["complaints"] += 1
    for r in refunds:
        row = rows[(r["insurer"] or NO_INSURER, "")]
        row["refunds"] += 1
        row["refunded"] += r["amount"]
    for r in remittances:
        rows[(r["insurer"], "")]["remitted"] += r["amount"]
    return [{"insurer": insurer, "branch": branch or "Toutes", **values}
            for (insurer, branch), values in sorted(rows.items())]


COLUMNS = {
    "synthese": ("summary", [
        ("insurer", "Compagnie"), ("branch", "Produit"), ("contracts", "Contrats acceptés"),
        ("premiums", "Primes émises (MRU)"), ("commission", "Commission Sanad (MRU)"),
        ("refused", "Contrats refusés"), ("cancelled", "Contrats résiliés"), ("refunds", "Remboursements"),
        ("refunded", "Montant remboursé (MRU)"), ("remitted", "Primes reversées (MRU)"),
        ("claims_declared", "Sinistres déclarés"), ("claims_closed", "Sinistres clos"),
        ("complaints", "Réclamations reçues"),
    ]),
    "contrats": ("contracts", [
        ("policy", "N° de contrat Sanad"), ("insurer_reference", "N° de police de la compagnie"),
        ("insurer", "Compagnie"), ("branch", "Produit"), ("product", "Formule"), ("client", "Type de client"),
        ("accepted_on", "Accepté le"), ("starts_on", "Début"), ("ends_on", "Fin"), ("premium", "Prime (MRU)"),
        ("commission", "Commission Sanad (MRU)"), ("status", "Statut actuel"),
    ]),
    "encaissements": ("payments", [
        ("date", "Date"), ("provider", "Opérateur"), ("amount", "Montant (MRU)"), ("status", "Statut actuel"),
        ("object", "Objet"), ("operator_reference", "Référence de l'opérateur"),
    ]),
    "remboursements": ("refunds", [
        ("date", "Date"), ("amount", "Montant (MRU)"), ("status", "Statut"), ("reason", "Motif"),
        ("policy", "N° de contrat Sanad"), ("insurer", "Compagnie"),
        ("on_statement", "Imputé sur le reversement (contrat accepté)"),
    ]),
    "sinistres": ("claims", [
        ("claim", "N° de sinistre"), ("policy", "N° de contrat Sanad"), ("insurer", "Compagnie"),
        ("branch", "Produit"), ("kind", "Type"), ("occurred_on", "Date du sinistre"), ("declared_on", "Déclaré le"),
        ("declared_in_period", "Déclaré dans la période"), ("closed_in_period", "Clos dans la période"),
        ("status", "Statut actuel"), ("injuries", "Blessés"),
    ]),
    "reclamations": ("complaints", [
        ("reference", "Référence"), ("received_on", "Reçue le"), ("channel", "Canal"), ("category", "Objet"),
        ("party", "Traitée par"), ("insurer", "Compagnie"), ("policy", "N° de contrat Sanad"),
        ("status", "Statut"), ("due_on", "Réponse due le"), ("answered_on", "Répondue le"),
        ("in_time", "Dans le délai"),
    ]),
    "reversements": ("remittances", [
        ("statement", "Relevé"), ("insurer", "Compagnie"), ("paid_on", "Date du virement"),
        ("amount", "Montant (MRU)"), ("reference", "Référence du virement"),
    ]),
}


def _readme(start: date, end: date) -> str:
    demo = ("\nATTENTION : données de DÉMONSTRATION (primes fictives, aucun partenariat signé).\n"
            if settings.DEMO_MODE else "")
    return (
        f"Sanad : reporting du {start:%d/%m/%Y} au {end:%d/%m/%Y} (dates incluses), établi le "
        f"{timezone.localtime():%d/%m/%Y à %H:%M}.\n{demo}\n"
        "Format provisoire, à adapter au format défini par les services de la Banque Centrale de Mauritanie.\n"
        "Fichiers CSV, séparateur « ; », encodage UTF-8, montants en MRU. Aucune donnée personnelle : le numéro de "
        "contrat Sanad permet de demander le détail d'une ligne.\n\n"
        "- synthese.csv : par compagnie et par produit (contrats acceptés, primes, commission, refus, "
        "résiliations, remboursements, reversements, sinistres, réclamations).\n"
        "- contrats.csv : contrats acceptés par les compagnies dans la période.\n"
        "- encaissements.csv : paiements mobile money confirmés dans la période.\n"
        "- remboursements.csv : remboursements dans la période (refus de la compagnie, doubles paiements…).\n"
        "- sinistres.csv : sinistres déclarés ou clos dans la période.\n"
        "- reclamations.csv : réclamations reçues dans la période (délai de réponse : "
        f"{settings.COMPLAINT_ANSWER_DAYS} jours).\n"
        "- reversements.csv : virements de primes faits aux compagnies dans la période.\n"
    )


def bcm_zip(start: date, end: date) -> bytes:
    """Archive ZIP du reporting de la période."""
    data = collect(start, end)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("LISEZMOI.txt", _readme(start, end))
        for name, (key, columns) in COLUMNS.items():
            rows = [{k: (v.isoformat() if isinstance(v, date) else v) for k, v in row.items()} for row in data[key]]
            archive.writestr(f"{name}.csv", csv_text(columns, rows))
    return buffer.getvalue()


def filename(start: date, end: date) -> str:
    return f"sanad-reporting-{start:%Y%m%d}-{end:%Y%m%d}.zip"
