"""Paiement de démonstration : en DEMO_MODE, l'écran propose Bankily, Masrvi et Sedad (libellés réels), tous
branchés sur le simulateur ; hors DEMO_MODE, rien ne change (simulateur seul en développement, interdit en
production par config/production.py)."""
import json

import pytest
from rest_framework.test import APIClient

from apps.payments.models import Payment, Refund
from apps.payments.providers import SimulatedProvider
from apps.policies.models import Policy

from .conftest import buy

OPERATORS = [{"code": "bankily", "label": "Bankily"}, {"code": "masrvi", "label": "Masrvi"},
             {"code": "sedad", "label": "Sedad"}]


@pytest.fixture
def demo_mode(settings):
    settings.DEMO_MODE = True
    settings.ENABLE_PAYMENT_SIMULATOR = True
    return settings


def operator_callback(provider, reference, amount):
    body = json.dumps({"reference": reference, "status": "success", "amount": amount}).encode()
    return APIClient().generic("POST", f"/api/payments/callback/{provider}", body, content_type="application/json",
                               HTTP_X_SIGNATURE=SimulatedProvider.sign(body))


def test_demo_mode_offers_the_real_operators(customer_client, demo_mode):
    assert customer_client.get("/api/payments/providers").data == OPERATORS


def test_outside_demo_mode_only_the_simulator(customer_client, settings):
    settings.DEMO_MODE = False
    assert customer_client.get("/api/payments/providers").data == [
        {"code": "simulated", "label": "Simulateur (développement)"}]


@pytest.mark.parametrize("operator", ["bankily", "masrvi", "sedad"])
def test_demo_operator_payment_is_confirmed_by_the_demo_button(customer_client, demo_mode, operator):
    policy, pay = buy(customer_client, provider=operator)
    assert pay["simulator"] == "demo"  # l'app affiche « Confirmer le paiement (démonstration) »
    assert pay["reference"].startswith("DEMO-")
    payment = Payment.objects.get(pk=pay["payment_id"])
    assert payment.provider == operator  # le nom de l'opérateur reste sur le paiement (portail, back-office)
    resp = customer_client.post(f"/api/payments/{pay['payment_id']}/simulate-confirm")
    assert resp.status_code == 200 and resp.data["outcome"] == "succeeded"
    assert Policy.objects.get(pk=policy["id"]).status == Policy.Status.PAID


def test_demo_operator_refund_goes_through_the_simulator(customer_client, agent_client, demo_mode):
    policy, pay = buy(customer_client, provider="bankily")  # chez MAR, l'assureur de agent_client
    assert operator_callback("bankily", pay["reference"], pay["amount"]).data["outcome"] == "succeeded"
    resp = agent_client.post(f"/api/insurer/policies/{policy['id']}/refuse", {"reason": "Démonstration"},
                             format="json")
    assert resp.status_code == 200, resp.data
    refund = Refund.objects.get(policy_id=policy["id"])
    assert refund.status == Refund.Status.DONE and refund.external_ref.startswith("SIMREF-")


def test_operator_names_are_refused_outside_demo_mode(customer_client, settings):
    settings.DEMO_MODE = False
    policy, pay = buy(customer_client)  # simulateur, développement
    assert pay["simulator"] == "dev"  # « Simuler la confirmation (développement) »
    other = customer_client.post(f"/api/policies/{policy['id']}/pay", {"provider": "bankily"}, format="json")
    assert other.status_code == 400
    # Un callback « bankily » signé avec le secret du simulateur n'est jamais accepté hors démonstration.
    assert operator_callback("bankily", pay["reference"], pay["amount"]).status_code == 400


def test_real_payment_is_never_confirmed_by_the_app(customer_client, demo_mode):
    """Un paiement qui ne passe pas par le simulateur n'a pas de bouton de confirmation (404)."""
    policy, pay = buy(customer_client, provider="sedad")
    demo_mode.DEMO_MODE = False  # Sedad redevient l'opérateur réel (adaptateur non écrit)
    assert customer_client.post(f"/api/payments/{pay['payment_id']}/simulate-confirm").status_code == 404


@pytest.mark.django_db
def test_select_for_update_outside_a_transaction_fails_like_postgresql():
    """Garde-fou des tests (conftest) : sans lui, un @transaction.atomic oublié passait sous SQLite et donnait
    une erreur 500 au paiement sur PostgreSQL (démo Render)."""
    from django.db import transaction
    from django.db.transaction import TransactionManagementError

    from apps.catalog.models import Insurer

    with pytest.raises(TransactionManagementError):
        list(Insurer.objects.select_for_update())
    with transaction.atomic():
        list(Insurer.objects.select_for_update())


@pytest.mark.django_db
def test_select_for_update_on_an_outer_join_fails_like_postgresql():
    """Garde-fou des tests (conftest) : sans lui, select_for_update().select_related("policy") (clé nullable)
    passait sous SQLite et donnait une erreur 500 à la confirmation du paiement sur PostgreSQL (démo Render)."""
    from django.db import NotSupportedError, transaction

    from apps.payments.models import Payment

    with transaction.atomic():
        with pytest.raises(NotSupportedError):
            list(Payment.objects.select_for_update().select_related("policy"))
        list(Payment.objects.select_for_update(of=("self",)).select_related("policy"))
        list(Payment.objects.select_for_update())
