"""Inscription explicite des particuliers : numéro inconnu → 4 étapes (conditions + téléphone, code SMS, NNI, code
PIN) ; numéro connu → connexion (code SMS puis code PIN). Un NNI par compte particulier. Reprise d'une inscription
interrompue. Comptes pro et back-office inchangés."""
from datetime import timedelta

import pytest
from django.db import IntegrityError
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts import identity
from apps.accounts.models import AuthToken, IdentityCheck, User
from apps.accounts.terms import TERMS_VERSION
from apps.accounts.tokens import digest
from apps.audit.models import AuditEvent

from .conftest import TEST_PIN, login, sms_code
from .test_travel import add, new_trip

PHONE = "+22236000501"
TERMS = {"terms_version": TERMS_VERSION}


def ask(client, phone=PHONE, **extra):
    return client.post("/api/auth/otp/request", {"phone": phone, **extra}, format="json")


def verify(client, phone=PHONE, **extra):
    return client.post("/api/auth/otp/verify", {"phone": phone, "code": sms_code(), **extra}, format="json")


def sms_signup(phone=PHONE) -> tuple[APIClient, dict]:
    """Étapes 1 et 2 : conditions acceptées, code SMS ; le compte est créé, l'inscription continue dans l'app."""
    client = APIClient()
    assert ask(client, phone, **TERMS).status_code == 202
    data = verify(client, phone, **TERMS).data
    client.credentials(HTTP_AUTHORIZATION=f"Token {data['token']}")
    return client, data


def identity_step(client, nni):
    return client.post("/api/auth/signup/identity", {"nni": nni}, format="json")


def account(phone=PHONE) -> User:
    return User.objects.get(phone=phone, role=User.Role.CUSTOMER)


# --- Numéro inconnu → inscription ; numéro connu → connexion -------------------------------------------------

def test_unknown_number_goes_to_signup_known_number_to_login(demo, outbox):
    client = APIClient()
    resp = client.post("/api/auth/phone", {"phone": "36000501"}, format="json")
    assert resp.data == {"account": "new", "terms_version": TERMS_VERSION}
    assert not outbox  # aucun SMS avant l'acceptation des conditions
    login(APIClient(), PHONE)
    assert client.post("/api/auth/phone", {"phone": "36000501"}, format="json").data["account"] == "existing"
    assert client.post("/api/auth/phone", {"phone": "123"}, format="json").status_code == 400


def test_known_number_logs_in_without_the_signup_steps(demo):
    login(APIClient(), PHONE)  # inscription terminée (code PIN choisi)
    client = APIClient()
    assert ask(client).status_code == 202  # pas de conditions à renvoyer : déjà acceptées
    data = verify(client).data
    assert data["created"] is False and data["signup_step"] is None and data["pin"] == "verify"


# --- Conditions d'utilisation obligatoires -------------------------------------------------------------------

def test_terms_are_required_before_any_sms_for_a_new_number(demo, outbox):
    client = APIClient()
    for extra in ({}, {"terms_version": "2020-01"}):
        resp = ask(client, **extra)
        assert resp.status_code == 400 and resp.data["code"] == "terms_required"
    assert not outbox and not User.objects.filter(phone=PHONE).exists()
    assert ask(client, **TERMS).status_code == 202
    # Le code n'est pas consommé par une vérification sans conditions acceptées.
    assert verify(client).data["code"] == "terms_required"
    assert verify(client, **TERMS).status_code == 200


def test_new_account_records_the_terms_and_starts_the_signup(demo):
    _, data = sms_signup()
    assert data["created"] is True and data["signup_step"] == "identity" and data["pin"] == "setup"
    user = account()
    assert user.signup_pending and user.terms_version == TERMS_VERSION
    assert timezone.now() - user.terms_accepted_at < timedelta(seconds=10)
    event = AuditEvent.objects.get(action="terms.accepted", object_id=str(user.pk))
    assert event.data == {"version": TERMS_VERSION}


def test_old_account_accepts_the_terms_at_next_login(demo):
    User.objects.create_user(PHONE, pin="", terms_version="")  # créé avant les conditions
    client = APIClient()
    assert ask(client).status_code == 202
    data = verify(client).data
    assert data["signup_step"] is None  # pas d'étapes : connexion habituelle
    client.credentials(HTTP_AUTHORIZATION=f"Token {data['token']}")
    done = client.post("/api/auth/pin/setup", {"pin": TEST_PIN}, format="json")
    assert done.data["user"]["terms_ok"] is False
    resp = client.get("/api/me")
    assert resp.status_code == 403 and resp.data["code"] == "terms_required"
    assert client.post("/api/auth/terms", {"version": "2020-01"}, format="json").data["code"] == "terms_required"
    assert client.post("/api/auth/terms", {"version": TERMS_VERSION}, format="json").status_code == 200
    assert client.get("/api/me").data["terms_ok"] is True
    assert AuditEvent.objects.filter(action="terms.accepted").count() == 1


# --- Étape 3 : NNI → verify_eid -------------------------------------------------------------------------------

def test_valid_eid_welcomes_with_the_official_name(demo):
    client, _ = sms_signup()
    resp = identity_step(client, "1234567890")
    assert resp.data["outcome"] == "verified" and resp.data["step"] == "selfie"  # puis le selfie (test_selfie)
    assert (resp.data["full_name"], resp.data["full_name_ar"]) == ("Sidi Mohamed", "سيدي محمد")
    assert account().kyc_status == User.KycStatus.VERIFIED
    assert identity_step(client, "1234567890").data["outcome"] == "verified"  # retour depuis l'étape 4
    assert identity_step(client, "4567890123").data["code"] == "nni_locked"


def test_nni_not_found_must_be_corrected(demo):
    client, _ = sms_signup()
    resp = identity_step(client, "1110000000")
    assert resp.data["outcome"] == "nni_not_found" and resp.data["step"] == "identity"
    assert account().nni == ""  # l'inscription reste à l'étape du NNI
    assert identity_step(client, "12345").data["code"] == "invalid_nni"
    assert identity_step(client, "1234567890").data["step"] == "selfie"


def test_no_eid_lets_the_customer_continue_but_not_pay(demo):
    client, _ = sms_signup()
    resp = identity_step(client, "0001234567")
    assert resp.data["outcome"] == "no_eid" and resp.data["step"] == "pin"
    user = account()
    assert user.nni == "0001234567" and user.kyc_status == User.KycStatus.NONE  # paiement bloqué plus tard


def test_unreachable_anrpts_continues_and_retries_at_next_profile_opening(demo, monkeypatch):
    client, _ = sms_signup()
    resp = identity_step(client, "9991234567")
    assert resp.data["outcome"] == "unavailable" and resp.data["step"] == "pin"
    assert client.post("/api/auth/pin/setup", {"pin": TEST_PIN}, format="json").status_code == 200
    me = client.get("/api/me").data
    assert me["identity_pending"] is True and me["kyc_status"] == "none"
    # Ouverture suivante du profil : l'app relance la vérification, l'ANRPTS répond.
    monkeypatch.setattr(identity, "verify_eid", lambda nni: identity.EidResult(
        identity.EidStatus.VALID, provider="simulated", full_name="Aminetou Mint Cheikh", full_name_ar="أمينة بنت الشيخ"))
    assert client.post("/api/me/identity").data["outcome"] == "verified"
    assert client.get("/api/me").data["identity_pending"] is False


def test_identity_step_only_during_the_signup(demo):
    client, _ = sms_signup()
    identity_step(client, "1234567890")
    client.post("/api/auth/pin/setup", {"pin": TEST_PIN}, format="json")
    assert not account().signup_pending  # étape 4 faite : inscription terminée
    assert identity_step(client, "1234567890").data["code"] == "signup_closed"


# --- Un NNI vérifié, un seul compte particulier ----------------------------------------------------------------

def test_nni_already_used_by_another_account_is_refused_neutrally(demo):
    login(APIClient(), "+22236000502")
    User.objects.filter(phone="+22236000502").update(nni="1234567890", kyc_status=User.KycStatus.VERIFIED)
    client, _ = sms_signup()
    resp = identity_step(client, "1234567890")
    assert resp.status_code == 400 and resp.data == {
        "detail": "Ce NNI est déjà associé à un compte. Contactez l'assistance Sanad.", "code": "nni_taken"}
    assert "36000502" not in str(resp.data) and account().nni == ""
    check = IdentityCheck.objects.get(user=account(), outcome=IdentityCheck.Outcome.NNI_TAKEN)
    assert check.nni == "1234567890"
    # Même règle depuis le profil.
    other = APIClient()
    login(other, "+22236000503")
    resp = other.patch("/api/me", {"nni": "1234567890"}, format="json")
    assert resp.status_code == 400 and resp.data["code"] == "nni_taken"


def test_database_refuses_two_verified_customer_accounts_with_the_same_nni(demo):
    User.objects.create_user("+22236000504", nni="4567890123", kyc_status=User.KycStatus.VERIFIED)
    with pytest.raises(IntegrityError):
        User.objects.create_user("+22236000505", nni="4567890123", kyc_status=User.KycStatus.VERIFIED)


def test_a_typed_nni_reserves_nothing(demo):
    """Saisir le NNI de quelqu'un ne le bloque pas : le vrai titulaire s'inscrit quand même, et celui qui l'avait
    saisi le perd quand le titulaire le vérifie (sinon n'importe qui bloquerait n'importe qui)."""
    squatter = User.objects.create_user("+22236000509", nni="4567890123")  # saisi, jamais vérifié
    client, _ = sms_signup()
    resp = identity_step(client, "4567890123")
    assert resp.status_code == 200 and resp.data["outcome"] == "verified"
    squatter.refresh_from_db()
    assert squatter.nni == "" and squatter.kyc_status == User.KycStatus.NONE
    assert AuditEvent.objects.filter(action="kyc.nni_released", object_id=str(squatter.pk)).exists()


def test_empty_nni_and_travelers_are_not_concerned(customer_client):
    User.objects.create_user("+22236000506", nni="")
    User.objects.create_user("+22236000507", nni="")  # NNI vide : pas de contrainte
    # Un voyageur peut porter le NNI d'un compte (un parent assure son enfant, qui a son propre compte).
    User.objects.create_user("+22236000508", nni="4567890124")
    trip = new_trip(customer_client)
    assert add(customer_client, trip, nni="4567890124").status_code == 201


# --- Reprise d'une inscription interrompue -------------------------------------------------------------------

def test_interrupted_signup_resumes_where_it_stopped(demo):
    client, data = sms_signup()
    # Application fermée à l'étape du NNI, retour plus tard : la connexion d'après le SMS a expiré.
    AuthToken.objects.filter(digest=digest(data["token"])).update(pin_setup_until=timezone.now() - timedelta(seconds=1))
    assert client.get("/api/auth/signup").status_code == 401
    # Numéro connu (le compte existe) : code SMS, puis reprise à l'étape 3.
    client, data = APIClient(), None
    assert ask(client).status_code == 202
    data = verify(client).data
    assert data["created"] is False and data["signup_step"] == "identity"
    client.credentials(HTTP_AUTHORIZATION=f"Token {data['token']}")
    assert client.get("/api/auth/pin").data["signup_step"] == "identity"
    identity_step(client, "0001234567")
    # Fermée de nouveau avant le code PIN : reprise à l'étape 4.
    client = APIClient()
    ask(client)
    data = verify(client).data
    assert data["signup_step"] == "pin"
    client.credentials(HTTP_AUTHORIZATION=f"Token {data['token']}")
    assert client.get("/api/auth/signup").data == {"step": "pin", "nni": "0001234567", "kyc_status": "none",
                                                   "full_name": "", "full_name_ar": "", "selfie_status": "missing"}
    assert client.post("/api/auth/pin/setup", {"pin": TEST_PIN}, format="json").status_code == 200
    assert client.get("/api/me").status_code == 200  # inscription terminée


def test_signup_window_after_sms_is_30_minutes(demo):
    from apps.accounts import pin

    _, data = sms_signup()
    left = AuthToken.objects.get(digest=digest(data["token"])).pin_setup_until - timezone.now()
    assert pin.SETUP_WINDOW == timedelta(minutes=30) and timedelta(minutes=29) < left <= timedelta(minutes=30)
