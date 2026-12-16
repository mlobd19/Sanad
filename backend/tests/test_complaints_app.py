"""Réclamations déposées par le client dans l'app (convention, article 9) : qui répond, sur quel contrat,
accusé de réception et réponse par SMS."""
import pytest
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.complaints.models import Complaint
from apps.notifications.backends import MemoryBackend
from apps.policies.models import Policy

from .conftest import buy, login, simulate_callback

pytestmark = pytest.mark.django_db

URL = "/api/complaints"


def paid_policy(client, plate="1234AB00") -> Policy:
    policy, pay = buy(client, plate=plate)
    simulate_callback(APIClient(), pay["reference"], pay["amount"])
    return Policy.objects.get(pk=policy["id"])


def file(client, **body):
    return client.post(URL, {"category": "payment", "summary": "J'ai été débité deux fois.", **body}, format="json")


def test_customer_files_a_payment_complaint_answered_by_sanad(customer_client, django_capture_on_commit_callbacks):
    MemoryBackend.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        resp = file(customer_client)
    assert resp.status_code == 201, resp.data
    complaint = Complaint.objects.get()
    assert complaint.channel == "app" and complaint.party == "sanad" and complaint.insurer is None
    assert complaint.customer.role == User.Role.CUSTOMER and complaint.reference == resp.data["reference"]
    assert resp.data["due_on"] == complaint.due_on.isoformat()
    sms = MemoryBackend.outbox[-1]
    assert complaint.reference in sms["body"] and "Sanad vous répond sous 15 jours" in sms["body"]


def test_claim_complaint_needs_one_of_the_customers_contracts(customer_client, demo):
    assert file(customer_client, category="claim").data["code"] == "policy_required"
    policy = paid_policy(customer_client)
    resp = file(customer_client, category="claim", policy=policy.pk, summary="Aucune nouvelle de mon sinistre.")
    assert resp.status_code == 201
    assert resp.data["party"] == "insurer" and resp.data["insurer"] == "MAR" and resp.data["policy_id"] == policy.pk

    other = APIClient()
    login(other, "+22236000077")
    assert file(other, category="claim", policy=policy.pk).data["code"] == "policy_not_found"  # pas le sien
    assert file(other, policy="abc").data["code"] == "policy_not_found"
    assert other.get(URL).data == []  # ne voit pas les réclamations des autres


@pytest.mark.parametrize("body, code", [
    ({"category": "nimporte"}, "invalid_category"),
    ({"summary": "court"}, "summary_required"),
    ({"summary": "x" * 2001}, "summary_too_long"),
])
def test_invalid_complaints_are_refused_with_a_code(customer_client, body, code):
    resp = file(customer_client, **body)
    assert resp.status_code == 400 and resp.data["code"] == code
    assert not Complaint.objects.exists()


def test_answer_from_backoffice_is_shown_in_the_app_and_sent_by_sms(customer_client,
                                                                   django_capture_on_commit_callbacks):
    reference = file(customer_client).data["reference"]
    staff = User.objects.create_user("+22230000000", password="Equipe-Sanad-2026", role=User.Role.STAFF,
                                     is_staff=True, is_superuser=True)
    admin = Client()
    admin.force_login(staff)
    MemoryBackend.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        admin.post("/admin/complaints/complaint/", {
            "action": "answer", "_selected_action": [Complaint.objects.get().pk], "sn_confirm": "1",
            "reason": "Le double paiement vous a été remboursé."})
    item = customer_client.get(URL).data[0]
    assert item["status"] == "answered" and item["answer"] == "Le double paiement vous a été remboursé."
    assert reference in MemoryBackend.outbox[-1]["body"]


def test_complaints_are_reserved_to_customers_and_rate_limited(customer_client, agent_client, settings, monkeypatch):
    from django.core.cache import cache
    from rest_framework.throttling import ScopedRateThrottle

    from apps.complaints.api import ComplaintListView

    assert agent_client.get(URL).status_code == 403
    assert APIClient().get(URL).status_code in (401, 403)
    # Limites coupées par conftest pour les autres tests : posées ici sur la vue.
    monkeypatch.setattr(ScopedRateThrottle, "THROTTLE_RATES",
                        {**settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], "complaint": "2/day"})
    monkeypatch.setattr(ComplaintListView, "throttle_classes", [ScopedRateThrottle])
    cache.clear()
    assert [file(customer_client).status_code for _ in range(3)] == [201, 201, 429]
    assert customer_client.get(URL).status_code == 200  # la liste n'est jamais limitée
