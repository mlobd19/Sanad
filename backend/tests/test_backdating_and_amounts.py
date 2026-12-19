"""Argent et dates d'effet : jamais de contrat qui couvre le passé (antidatage), jamais d'argent gardé quand
l'opérateur encaisse un autre montant que celui demandé. Le temps qui passe entre la création du brouillon et le
paiement est simulé en reculant les dates du brouillon (comme s'il avait été créé plus tôt)."""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.backoffice.monitoring import collect_alerts
from apps.payments import providers
from apps.payments.models import Payment, Refund
from apps.policies.models import Policy
from apps.settlements.models import SettlementLine

from .conftest import buy, simulate_callback
from .test_company import add_vehicles, company_client, order_offer
from .test_travel import add, buy_trip, new_trip, quotes

pytestmark = pytest.mark.django_db


def _age_draft(policy_id: int, days: int) -> Policy:
    """Brouillon « créé il y a `days` jours » : date d'effet (ou départ) reculée d'autant."""
    policy = Policy.objects.get(pk=policy_id)
    start = timezone.localdate() - timedelta(days=days)
    Policy.objects.filter(pk=policy_id).update(starts_on=start, ends_on=policy.ends_on - timedelta(days=days))
    return Policy.objects.get(pk=policy_id)


def _sms(outbox, phone):
    return [m["body"] for m in outbox if m["channel"] == "sms" and m["to"] == phone]


# --- Antidatage ---------------------------------------------------------------------------------------------

def test_old_auto_draft_is_redated_to_today_when_paid(customer_client, auto_insurer):
    """Brouillon créé il y a 10 jours, payé aujourd'hui : le contrat part d'aujourd'hui, pour 12 mois."""
    asset = customer_client.post("/api/assets", {"reference": "4455AB00", "attributes": {"fiscal_power": 8,
                                                                                         "usage": "personal"}},
                                 format="json").data
    quote = next(q for q in customer_client.post(f"/api/assets/{asset['id']}/quotes").data
                 if q["insurer_slug"] == "iman")
    policy = customer_client.post("/api/policies", {"quote_id": quote["id"]}, format="json").data
    _age_draft(policy["id"], 10)

    pay = customer_client.post(f"/api/policies/{policy['id']}/pay", {"provider": "simulated"}, format="json").data
    assert simulate_callback(APIClient(), pay["reference"], pay["amount"]).data["outcome"] == "succeeded"

    today = timezone.localdate()
    p = Policy.objects.get(pk=policy["id"])
    assert p.status == Policy.Status.ACTIVE and p.premium == quote["premium"]  # prime inchangée
    assert p.starts_on == today and p.ends_on == Policy.compute_end(today, 12)
    assert p.attestations.get().policy.starts_on == today
    assert AuditEvent.objects.filter(action="policy.redated", object_id=str(p.pk)).exists()


def test_accident_before_the_payment_is_not_covered(customer_client, auto_insurer):
    """La fraude visée : assurer après coup un accident survenu entre le brouillon et le paiement."""
    policy, _ = buy(customer_client, insurer="iman")  # paiement initié aujourd'hui (brouillon redaté)
    p = _age_draft(policy["id"], 10)
    pay = customer_client.post(f"/api/policies/{p.pk}/pay", {"provider": "simulated"}, format="json").data
    simulate_callback(APIClient(), pay["reference"], pay["amount"])

    claim = customer_client.post(f"/api/policies/{p.pk}/claims", {
        "kind": "accident", "occurred_on": (timezone.localdate() - timedelta(days=5)).isoformat(),
        "place": "Nouakchott", "description": "Accident avant le paiement"}, format="multipart")
    assert claim.status_code == 400 and claim.data["code"] == "outside_cover"


def test_payment_confirmed_days_after_it_was_started_is_redated_too(customer_client):
    """Paiement lancé, confirmé par l'opérateur plusieurs jours plus tard : même règle à la confirmation."""
    policy, pay = buy(customer_client)  # MAR : validation par l'agent, le contrat reste « payé »
    _age_draft(policy["id"], 3)
    assert simulate_callback(APIClient(), pay["reference"], pay["amount"]).data["outcome"] == "succeeded"
    p = Policy.objects.get(pk=policy["id"])
    assert p.status == Policy.Status.PAID and p.starts_on == timezone.localdate()


def test_trip_cannot_be_paid_once_departed(customer_client):
    trip = new_trip(customer_client, start=0, end=5)
    assert add(customer_client, trip).status_code == 201
    quote = next(q for q in quotes(customer_client, trip) if q["insurer_slug"] == "nasr")
    policy = customer_client.post("/api/policies", {"quote_id": quote["id"]}, format="json").data
    _age_draft(policy["id"], 1)  # départ hier

    resp = customer_client.post(f"/api/policies/{policy['id']}/pay", {"provider": "simulated"}, format="json")
    assert resp.status_code == 400 and resp.data["code"] == "travel_departed"
    assert not Payment.objects.filter(policy_id=policy["id"]).exists()
    assert Policy.objects.get(pk=policy["id"]).starts_on < timezone.localdate()  # jamais redaté : voyage daté


def test_trip_confirmed_after_departure_is_refused_and_refunded(customer_client, outbox,
                                                                 django_capture_on_commit_callbacks):
    trip = new_trip(customer_client, start=0, end=5)
    assert add(customer_client, trip).status_code == 201
    policy, pay = buy_trip(customer_client, trip)
    _age_draft(policy["id"], 1)  # le paiement est confirmé le lendemain du départ

    with django_capture_on_commit_callbacks(execute=True):
        assert simulate_callback(APIClient(), pay["reference"], pay["amount"]).data["outcome"] == "succeeded"
    p = Policy.objects.get(pk=policy["id"])
    assert p.status == Policy.Status.REFUSED and not p.attestations.exists()
    assert Refund.objects.get(payment__external_ref=pay["reference"]).amount == pay["amount"]
    assert not SettlementLine.objects.filter(policy=p).exists()  # jamais accepté : rien à reverser
    assert any("départ" in body for body in _sms(outbox, "+22236000001"))


def test_fleet_order_drafts_are_redated_when_paid(demo):
    client = company_client()
    ids = add_vehicles(client, "1212KL00", "3434MN00")
    _, order = order_offer(client, ids)
    for line in order["policies"]:
        _age_draft(line["id"], 4)
    pay = client.post(f"/api/company/orders/{order['id']}/pay", {"provider": "simulated"}, format="json")
    assert pay.status_code == 201, pay.data
    assert set(Policy.objects.filter(order_id=order["id"]).values_list("starts_on", flat=True)) == {
        timezone.localdate()}


# --- Montant encaissé différent du montant demandé ---------------------------------------------------------

def test_mismatched_amount_is_refunded_and_reported(customer_client, outbox, django_capture_on_commit_callbacks):
    policy, pay = buy(customer_client)
    with django_capture_on_commit_callbacks(execute=True):
        out = simulate_callback(APIClient(), pay["reference"], pay["amount"] - 1000)
    assert out.data["outcome"] == "amount_mismatch"

    payment = Payment.objects.get(external_ref=pay["reference"])
    refund = payment.refunds.get()
    assert refund.amount == pay["amount"] - 1000 and refund.status == Refund.Status.DONE  # ce qui a été reçu
    assert payment.status == Payment.Status.REFUNDED
    assert Policy.objects.get(pk=policy["id"]).status == Policy.Status.DRAFT  # rien d'activé
    assert not SettlementLine.objects.exists()
    assert any("rembours" in body for body in _sms(outbox, "+22236000001"))

    alerts = collect_alerts(timezone.now())
    assert any("Montant incohérent" in line and "remboursé" in line for line in alerts)
    assert not any("Montant incohérent" in line for line in collect_alerts(timezone.now() + timedelta(minutes=16)))


def test_more_than_asked_is_refunded_in_full_and_never_twice(customer_client):
    policy, pay = buy(customer_client)
    simulate_callback(APIClient(), pay["reference"], pay["amount"] + 5000)
    replay = simulate_callback(APIClient(), pay["reference"], pay["amount"] + 5000)
    late = simulate_callback(APIClient(), pay["reference"], pay["amount"])  # même référence, déjà rendue
    assert replay.data["outcome"] == late.data["outcome"] == "already_processed"
    payment = Payment.objects.get(external_ref=pay["reference"])
    assert [r.amount for r in payment.refunds.all()] == [pay["amount"] + 5000]
    assert Policy.objects.get(pk=policy["id"]).status == Policy.Status.DRAFT

    # Le client recommence le paiement, au bon montant cette fois : le contrat est payé.
    again = customer_client.post(f"/api/policies/{policy['id']}/pay", {"provider": "simulated"}, format="json").data
    assert simulate_callback(APIClient(), again["reference"], again["amount"]).data["outcome"] == "succeeded"
    assert Policy.objects.get(pk=policy["id"]).status == Policy.Status.PAID


def test_failed_refund_of_a_mismatched_amount_is_flagged_to_the_team(customer_client, monkeypatch):
    def down(self, payment, amount):
        raise RuntimeError("opérateur injoignable")

    monkeypatch.setattr(providers.SimulatedProvider, "refund", down)
    _, pay = buy(customer_client)
    simulate_callback(APIClient(), pay["reference"], 500)
    assert Payment.objects.get(external_ref=pay["reference"]).refunds.get().status == Refund.Status.FAILED
    assert any("REMBOURSEMENT EN ÉCHEC" in line for line in collect_alerts(timezone.now()))


def test_mismatch_on_a_fleet_order_warns_the_member_who_ordered(demo, outbox, django_capture_on_commit_callbacks):
    client = company_client()
    _, order = order_offer(client, add_vehicles(client, "5656OP00"))
    pay = client.post(f"/api/company/orders/{order['id']}/pay", {"provider": "simulated"}, format="json").data
    with django_capture_on_commit_callbacks(execute=True):
        assert simulate_callback(APIClient(), pay["reference"], 100).data["outcome"] == "amount_mismatch"
    assert any("rembours" in body for body in _sms(outbox, "+22246000001"))
