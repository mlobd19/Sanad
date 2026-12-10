"""Selfie de contrôle de l'identité des particuliers : NNI (eID) puis selfie ; paiement sans attendre ;
contrôle a posteriori au back-office face à la photo d'identité de l'ANRPTS (jamais enregistrée)."""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts import identity, selfie
from apps.accounts.models import AuthToken, IdentityCheck, IdentitySelfie, User
from apps.attestations.models import Attestation
from apps.audit.models import AuditEvent
from apps.policies.models import Policy

from .conftest import TEST_PIN, buy, login, selfie_upload, simulate_callback
from .test_claims import active_policy
from .test_signup import account, identity_step, sms_signup

pytestmark = pytest.mark.django_db
CUSTOMER = "+22236000001"


def send(client, upload=None):
    return client.post("/api/me/selfie", {"photo": upload or selfie_upload()}, format="multipart")


def customer() -> User:
    return User.objects.get(phone=CUSTOMER, role=User.Role.CUSTOMER)


@pytest.fixture
def no_selfie(customer_client):
    """Client à l'identité vérifiée qui n'a pas encore pris de selfie."""
    IdentitySelfie.objects.all().delete()
    return customer_client


@pytest.fixture
def staff_client(db):
    staff = User.objects.create_user("+22230000001", password="Equipe-Sanad-2026", role=User.Role.STAFF,
                                     is_staff=True, is_superuser=True, full_name="Équipe Sanad")
    client = Client()
    client.force_login(staff)
    return client, staff


# --- Registre : photo d'identité ------------------------------------------------------------------------------

def test_simulated_registry_returns_a_fictional_identity_photo():
    photo = identity.SimulatedEid().verify_eid("1234567890").photo
    assert photo.startswith(b"\x89PNG")
    assert identity.SimulatedEid().verify_eid("0001234567").photo == b""  # pas d'eID : pas de photo


def test_traveler_check_never_returns_the_identity_photo(customer_client):
    resp = customer_client.post("/api/travelers/check", {"nni": "2345678901"}, format="json")
    assert resp.status_code == 200 and set(resp.data) == {"status", "full_name", "full_name_ar"}


# --- Parcours : NNI puis selfie ---------------------------------------------------------------------------------

def test_signup_asks_for_the_selfie_after_a_valid_eid(demo):
    client, _ = sms_signup()
    assert identity_step(client, "1234567890").data["step"] == "selfie"
    assert client.get("/api/auth/signup").data["selfie_status"] == "missing"
    resp = send(client)  # avant le code PIN : permis pendant l'inscription
    assert resp.status_code == 201 and resp.data["user"]["selfie_status"] == "pending"
    assert client.get("/api/auth/signup").data["step"] == "pin"
    assert client.post("/api/auth/pin/setup", {"pin": TEST_PIN}, format="json").status_code == 200
    assert AuditEvent.objects.filter(action="kyc.selfie_submitted", object_id=str(account().pk)).exists()


def test_no_selfie_step_without_a_verified_eid(demo):
    client, _ = sms_signup()
    assert identity_step(client, "0001234567").data["step"] == "pin"  # pas d'eID : rien à comparer
    resp = send(client)
    assert resp.status_code == 403  # pas d'inscription à l'étape du selfie : code PIN d'abord


def test_selfie_needs_a_verified_identity(customer_client):
    User.objects.filter(pk=customer().pk).update(kyc_status=User.KycStatus.NONE)
    IdentitySelfie.objects.all().delete()
    resp = send(customer_client)
    assert resp.status_code == 400 and resp.data["code"] == "kyc_required"


def test_selfie_needs_the_pin_outside_the_signup(no_selfie):
    AuthToken.objects.update(pin_open_at=None)  # application verrouillée
    resp = send(no_selfie)
    assert resp.status_code == 403 and resp.data["code"] == "pin_required"


@pytest.mark.parametrize("upload, code", [
    (SimpleUploadedFile("selfie.pdf", b"%PDF-1.4 faux", content_type="application/pdf"), "selfie_invalid"),
    (SimpleUploadedFile("selfie.jpg", b"pas une image", content_type="image/jpeg"), "selfie_invalid"),
])
def test_selfie_type_is_checked_on_the_content(no_selfie, upload, code):
    resp = send(no_selfie, upload)
    assert resp.status_code == 400 and resp.data["code"] == code


def test_selfie_is_stored_privately_and_only_once(no_selfie, settings):
    assert send(no_selfie).status_code == 201
    stored = IdentitySelfie.objects.get()
    assert stored.nni == "1234567890" and stored.photo.name.startswith("selfies/")
    assert str(settings.PRIVATE_MEDIA_ROOT) in stored.photo.path
    with pytest.raises(ValueError):
        stored.photo.url  # jamais d'URL publique
    resp = send(no_selfie)
    assert resp.status_code == 400 and resp.data["code"] == "selfie_done"


# --- Paiement : selfie envoyé, sans attendre le contrôle -----------------------------------------------------

def test_payment_needs_a_selfie_but_not_its_review(no_selfie):
    asset = no_selfie.post("/api/assets", {"reference": "1234AB00", "attributes": {"fiscal_power": 8,
                                                                                    "usage": "personal"}},
                           format="json").data
    quote = no_selfie.post(f"/api/assets/{asset['id']}/quotes").data[0]
    policy = no_selfie.post("/api/policies", {"quote_id": quote["id"]}, format="json").data
    resp = no_selfie.post(f"/api/policies/{policy['id']}/pay", {"provider": "simulated"}, format="json")
    assert resp.status_code == 400 and resp.data["code"] == "selfie_required"
    send(no_selfie)  # en attente de contrôle : le client paie tout de suite
    resp = no_selfie.post(f"/api/policies/{policy['id']}/pay", {"provider": "simulated"}, format="json")
    assert resp.status_code == 201


# --- Back-office : contrôle a posteriori ----------------------------------------------------------------------

def test_review_page_shows_both_faces_and_logs_the_anrpts_query(customer_client, staff_client):
    client, staff = staff_client
    pending = IdentitySelfie.objects.get()
    page = client.get(f"/admin/accounts/identityselfie/{pending.pk}/change/")
    assert page.status_code == 200
    html = page.content.decode()
    assert "data:image/png;base64," in html  # photo de l'ANRPTS affichée sans être enregistrée
    assert f"/admin/accounts/identityselfie/{pending.pk}/photo/" in html
    check = IdentityCheck.objects.get(purpose=IdentityCheck.Purpose.REVIEW)
    assert check.user == customer() and check.nni == "1234567890"
    assert AuditEvent.objects.filter(action="kyc.reference_photo_viewed", actor=staff).exists()
    photo = client.get(f"/admin/accounts/identityselfie/{pending.pk}/photo/")
    assert photo.status_code == 200 and "no-store" in photo["Cache-Control"]
    assert AuditEvent.objects.filter(action="kyc.selfie_viewed", actor=staff).exists()


def test_selfie_photo_is_closed_to_customers_and_visitors(customer_client):
    pending = IdentitySelfie.objects.get()
    assert Client().get(f"/admin/accounts/identityselfie/{pending.pk}/photo/").status_code == 302  # connexion


def test_pending_selfies_are_on_the_dashboard(customer_client, staff_client):
    client, _ = staff_client
    todo = client.get("/admin/").context["todo"]
    assert next(item for item in todo if item["label"] == "Selfies à contrôler")["count"] == 1


def test_approve(customer_client, staff_client):
    client, staff = staff_client
    pending = IdentitySelfie.objects.get()
    client.post(f"/admin/accounts/identityselfie/{pending.pk}/valider/")
    pending.refresh_from_db()
    assert pending.status == IdentitySelfie.Status.APPROVED and pending.reviewed_by == staff
    assert customer_client.get("/api/me").data["selfie_status"] == "approved"


def test_retake_blocks_the_next_payment_until_a_new_selfie(customer_client, staff_client, outbox,
                                                           django_capture_on_commit_callbacks):
    client, _ = staff_client
    pending = IdentitySelfie.objects.get()
    with django_capture_on_commit_callbacks(execute=True):
        resp = client.post(f"/admin/accounts/identityselfie/{pending.pk}/nouveau/",
                           {"sn_confirm": "1", "reason": "Photo trop sombre"})
    assert resp.status_code == 302
    assert IdentitySelfie.objects.get().status == IdentitySelfie.Status.RETAKE
    assert "nouveau" in outbox[-1]["body"] and outbox[-1]["to"] == CUSTOMER
    assert selfie.needed(customer())
    assert send(customer_client).status_code == 201  # nouveau selfie : de nouveau à contrôler
    assert not selfie.needed(customer())


def test_reason_is_required(customer_client, staff_client):
    client, _ = staff_client
    pending = IdentitySelfie.objects.get()
    client.post(f"/admin/accounts/identityselfie/{pending.pk}/usurpation/", {"sn_confirm": "1", "reason": " "})
    assert IdentitySelfie.objects.get().status == IdentitySelfie.Status.PENDING


def test_identity_fraud_cancels_contracts_and_frees_the_nni(customer_client, auto_insurer, staff_client, outbox,
                                                            django_capture_on_commit_callbacks):
    client, staff = staff_client
    active = active_policy(customer_client, insurer="iman")
    assert active.status == Policy.Status.ACTIVE
    paid, pay = buy(customer_client, plate="5678CD00")  # MAR : payé, en attente de l'assureur
    simulate_callback(APIClient(), pay["reference"], pay["amount"])
    assert Policy.objects.get(pk=paid["id"]).status == Policy.Status.PAID

    pending = IdentitySelfie.objects.get()
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"/admin/accounts/identityselfie/{pending.pk}/usurpation/",
                    {"sn_confirm": "1", "reason": "Visage différent de la photo d'identité"})

    assert IdentitySelfie.objects.get().status == IdentitySelfie.Status.REJECTED
    active.refresh_from_db()
    assert active.status == Policy.Status.CANCELLED
    assert not active.attestations.filter(status=Attestation.Status.VALID).exists()
    refused = Policy.objects.get(pk=paid["id"])
    assert refused.status == Policy.Status.REFUSED and refused.payments.get().refunded_amount == refused.premium
    user = customer()
    assert (user.nni, user.full_name, user.kyc_status, user.is_active) == ("", "", User.KycStatus.NONE, False)
    assert not AuthToken.objects.filter(user=user).exists()
    assert customer_client.get("/api/me").status_code == 401
    bodies = [m["body"] for m in outbox if m["to"] == CUSTOMER]
    assert any("identité n'a pas pu être confirmée" in b for b in bodies)
    assert any("Identité non confirmée" in b for b in bodies)  # remboursement du contrat payé
    assert AuditEvent.objects.filter(action="kyc.selfie_rejected", actor=staff).exists()
    # Le vrai titulaire peut maintenant vérifier ce NNI depuis son propre compte.
    owner = APIClient()
    login(owner, "+22236000777")
    owner.patch("/api/me", {"nni": "1234567890"}, format="json")
    assert owner.post("/api/me/identity").data["outcome"] == "verified"


def test_decided_selfie_cannot_be_decided_again(customer_client, staff_client):
    client, _ = staff_client
    pending = IdentitySelfie.objects.get()
    client.post(f"/admin/accounts/identityselfie/{pending.pk}/valider/")
    client.post(f"/admin/accounts/identityselfie/{pending.pk}/usurpation/", {"sn_confirm": "1", "reason": "x"})
    assert IdentitySelfie.objects.get().status == IdentitySelfie.Status.APPROVED
    assert customer().is_active
