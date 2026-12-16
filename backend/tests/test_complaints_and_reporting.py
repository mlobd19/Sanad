"""Registre des réclamations (convention, article 9) et reporting à la Banque Centrale (note de présentation)."""
import io
import zipfile
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.test import Client
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.backoffice import reporting
from apps.catalog.models import Insurer
from apps.complaints.models import Complaint
from apps.policies.models import Policy

from .conftest import buy, simulate_callback

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate


@pytest.fixture
def admin_client(db):
    staff = User.objects.create_user("+22230000000", password="Equipe-Sanad-2026", role=User.Role.STAFF,
                                     is_staff=True, is_superuser=True, full_name="Équipe Sanad")
    client = Client()
    client.force_login(staff)
    return client


def accepted_policy(customer_client, plate="1234AB00") -> Policy:
    policy, pay = buy(customer_client, plate=plate)
    simulate_callback(APIClient(), pay["reference"], pay["amount"])
    agent = APIClient()
    agent.force_authenticate(User.objects.get(phone="+22220000002", role=User.Role.INSURER_AGENT))
    agent.post(f"/api/insurer/policies/{policy['id']}/validate")
    return Policy.objects.get(pk=policy["id"])


# --- Réclamations ----------------------------------------------------------------------------------------


def test_complaint_registered_at_backoffice_goes_to_the_right_party(admin_client, customer_client):
    policy = accepted_policy(customer_client)
    resp = admin_client.post("/admin/complaints/complaint/add/", {
        "received_on": TODAY().isoformat(), "channel": "phone", "category": "claim", "policy": policy.pk,
        "summary": "Sinistre déclaré il y a trois semaines, aucune nouvelle.",
    })
    assert resp.status_code == 302, resp.content.decode()[:500]
    complaint = Complaint.objects.get()
    assert complaint.reference == f"REC-{TODAY():%Y}-{complaint.pk:06d}"
    assert complaint.party == "insurer" and complaint.insurer.slug == "mar"  # article 9 : sinistre → compagnie
    assert complaint.customer == policy.customer and complaint.due_on == TODAY() + timedelta(days=15)
    assert AuditEvent.objects.filter(action="complaint.registered").exists()


def test_complaint_on_coverage_needs_a_policy_or_an_insurer(admin_client, demo):
    resp = admin_client.post("/admin/complaints/complaint/add/", {
        "received_on": TODAY().isoformat(), "channel": "email", "category": "coverage", "summary": "Garantie ?",
    })
    assert resp.status_code == 200 and not Complaint.objects.exists()
    admin_client.post("/admin/complaints/complaint/add/", {
        "received_on": TODAY().isoformat(), "channel": "email", "category": "payment", "summary": "Payé deux fois",
    })
    assert Complaint.objects.get().party == "sanad"  # paiement → Sanad


def test_complaint_answer_is_required_and_kept(admin_client, demo):
    complaint = Complaint.objects.create(channel="phone", category="payment", party="sanad", summary="x",
                                         received_on=TODAY() - timedelta(days=20))
    page = admin_client.get("/admin/").content.decode()
    assert "Réclamations sans réponse" in page and "1 en retard" in page
    url = "/admin/complaints/complaint/"
    admin_client.post(url, {"action": "answer", "_selected_action": [complaint.pk], "sn_confirm": "1", "reason": ""})
    complaint.refresh_from_db()
    assert complaint.status == "open"
    admin_client.post(url, {"action": "answer", "_selected_action": [complaint.pk], "sn_confirm": "1",
                            "reason": "Remboursement du double paiement effectué."})
    complaint.refresh_from_db()
    assert complaint.status == "answered" and complaint.answered_on == TODAY()
    assert complaint.answered_in_time is False  # 20 jours après réception
    assert admin_client.post(f"{url}{complaint.pk}/delete/").status_code == 403  # registre gardé en entier


# --- Reporting BCM ---------------------------------------------------------------------------------------


def files(content: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {name: archive.read(name).decode("utf-8") for name in archive.namelist()}


def test_bcm_report_covers_contracts_premiums_claims_complaints_without_personal_data(customer_client):
    policy = accepted_policy(customer_client)
    customer = policy.customer
    customer_client.post(f"/api/policies/{policy.pk}/claims", {
        "kind": "accident", "occurred_on": TODAY().isoformat(), "place": "Nouakchott", "description": "Choc arrière",
    }, format="multipart")
    Complaint.objects.create(channel="phone", category="claim", party="insurer", summary="Lent",
                             insurer=Insurer.objects.get(slug="mar"), policy=policy, customer=customer,
                             reference="REC-TEST-1")

    content = files(reporting.bcm_zip(TODAY() - timedelta(days=1), TODAY()))

    assert set(content) == {"LISEZMOI.txt", "synthese.csv", "contrats.csv", "encaissements.csv",
                            "remboursements.csv", "sinistres.csv", "reclamations.csv", "reversements.csv"}
    assert f"\r\n{policy.pk};" in content["contrats.csv"] and str(policy.premium) in content["contrats.csv"]
    summary = content["synthese.csv"].splitlines()
    mar_auto = next(line for line in summary if line.startswith("MAR;Auto"))
    assert mar_auto.split(";")[2] == "1" and mar_auto.split(";")[3] == str(policy.premium)
    assert "REC-TEST-1" in content["reclamations.csv"]
    everything = "".join(content.values())
    for personal in (customer.phone, customer.phone[4:], customer.nni, customer.full_name):
        assert personal and personal not in everything  # ni téléphone, ni NNI, ni nom


def test_bcm_report_page_downloads_a_zip_and_is_audited(admin_client, demo):
    page = admin_client.get("/admin/reporting/bcm/")
    assert page.status_code == 200
    bad = admin_client.post("/admin/reporting/bcm/", {"start": TODAY().isoformat(), "end": TODAY().isoformat()})
    assert bad.status_code == 200 and "terminée" in bad.content.decode()  # période en cours refusée
    yesterday = (TODAY() - timedelta(days=1)).isoformat()
    resp = admin_client.post("/admin/reporting/bcm/", {"start": yesterday, "end": yesterday})
    assert resp["Content-Type"] == "application/zip" and "synthese.csv" in files(resp.content)
    assert AuditEvent.objects.filter(action="reporting.bcm_exported").count() == 1
    assert "Reporting à la Banque Centrale" in admin_client.get("/admin/").content.decode()


def test_bcm_report_is_reserved_to_the_team(customer_client):
    assert Client().get("/admin/reporting/bcm/").status_code == 302  # vers la connexion


def test_export_bcm_command(tmp_path, demo):
    out = tmp_path / "bcm.zip"
    call_command("export_bcm", "--du", "2026-11-01", "--au", "2026-11-30", "--sortie", str(out))
    assert "LISEZMOI.txt" in files(out.read_bytes())
