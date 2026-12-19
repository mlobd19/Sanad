"""Rappels des opérateurs de paiement : point d'entrée public (sans connexion), donc limité par adresse IP, contenu
plafonné, et journal borné (un inconnu ne doit pas pouvoir remplir la base)."""
import json

import pytest
from django.conf import settings
from django.core.cache import cache
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from apps.payments.api import CallbackView
from apps.payments.models import CallbackLog, Payment
from apps.payments.providers import InvalidCallback, SimulatedProvider
from apps.payments.services import CALLBACK_MAX_BYTES, REJECTED_BODY_KEPT, CallbackTooLarge, handle_callback

from .conftest import buy, simulate_callback

pytestmark = pytest.mark.django_db


def post(provider, body: bytes, signature="0" * 64):
    return APIClient().generic("POST", f"/api/payments/callback/{provider}", body, content_type="application/json",
                               HTTP_X_SIGNATURE=signature)


@pytest.mark.parametrize("provider", ["inconnu", "x" * 60])  # nom inventé, ou trop long pour le journal
def test_unknown_operator_is_refused_without_writing_anything(demo, provider):
    assert post(provider, b'{"reference": "R1"}').status_code == 400
    assert not CallbackLog.objects.exists()


def test_bad_signature_keeps_only_the_start_of_the_content(demo):
    body = json.dumps({"reference": "R1", "pad": "a" * 10_000}).encode()
    assert post("simulated", body).status_code == 400
    log = CallbackLog.objects.get()
    assert not log.signature_ok and len(log.body) == REJECTED_BODY_KEPT


def test_oversized_content_is_refused_before_being_read(demo):
    body = b"{" + b" " * CALLBACK_MAX_BYTES + b"}"
    assert post("simulated", body, SimulatedProvider.sign(body)).status_code == 413
    assert not CallbackLog.objects.exists()


def test_oversized_content_without_announced_size_is_refused_and_truncated(demo):
    """Envoi sans longueur annoncée (morceaux) : le contrôle du service prend le relais."""
    body = b"{" + b" " * CALLBACK_MAX_BYTES + b"}"
    with pytest.raises(CallbackTooLarge):
        handle_callback("simulated", body, {"X-Signature": SimulatedProvider.sign(body)})
    assert len(CallbackLog.objects.get().body) == REJECTED_BODY_KEPT
    assert issubclass(CallbackTooLarge, InvalidCallback)


def test_real_callback_still_confirms_the_payment(customer_client):
    policy, pay = buy(customer_client)
    assert simulate_callback(APIClient(), pay["reference"], pay["amount"]).data["outcome"] == "succeeded"
    assert Payment.objects.get(external_ref=pay["reference"]).status == Payment.Status.SUCCEEDED
    assert CallbackLog.objects.get().signature_ok


def test_callbacks_are_rate_limited_per_address(demo, monkeypatch):
    monkeypatch.setattr(ScopedRateThrottle, "THROTTLE_RATES",
                        {**settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], "payment_callback": "3/minute"})
    monkeypatch.setattr(CallbackView, "throttle_classes", [ScopedRateThrottle])
    cache.clear()
    codes = [post("simulated", b'{"reference": "R1"}').status_code for _ in range(5)]
    assert codes == [400, 400, 400, 429, 429]
    assert CallbackLog.objects.count() == 3  # les appels refusés par la limite ne sont pas journalisés
    assert "payment_callback" in settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
