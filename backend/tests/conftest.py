import json
import re

import pytest
from django.core.cache import cache
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.accounts.terms import TERMS_VERSION
from apps.catalog.models import Insurer
from apps.notifications.backends import MemoryBackend
from apps.attestations.signing import generate_seed_b64
from apps.payments.providers import SimulatedProvider

TEST_SIGNING_KEY = generate_seed_b64()


@pytest.fixture(autouse=True)
def _settings(settings, tmp_path):
    settings.NOTIFICATION_BACKEND = "apps.notifications.backends.MemoryBackend"
    settings.PAYMENT_PROVIDERS = ["simulated"]
    settings.MEDIA_ROOT = tmp_path
    settings.PRIVATE_MEDIA_ROOT = tmp_path / "private"
    settings.ATTESTATION_SIGNING_KEY = TEST_SIGNING_KEY
    settings.ANTHROPIC_API_KEY = ""  # jamais d'appel réel à l'API Claude pendant les tests
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "DEFAULT_THROTTLE_CLASSES": []}
    # Les vues gardent leurs limites (fixées à l'import) : compteurs remis à zéro à chaque test.
    cache.clear()
    MemoryBackend.outbox.clear()


@pytest.fixture(autouse=True)
def _select_for_update_needs_a_transaction(monkeypatch):
    """Comme PostgreSQL (production, démo Render) : select_for_update() hors transaction est refusé.

    SQLite l'ignore, et chaque test tourne déjà dans une transaction ouverte par pytest-django : sans ce
    garde-fou, un @transaction.atomic oublié passe les tests et donne une erreur 500 en ligne. Seules comptent
    les transactions ouvertes par le code (celles du test portent _from_testcase)."""
    from django.db import connection
    from django.db.models import QuerySet
    from django.db.transaction import TransactionManagementError

    original = QuerySet.select_for_update

    def select_for_update(self, *args, **kwargs):
        if not any(not getattr(block, "_from_testcase", False) for block in connection.atomic_blocks):
            raise TransactionManagementError("select_for_update cannot be used outside of a transaction.")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(QuerySet, "select_for_update", select_for_update)


@pytest.fixture(autouse=True)
def _select_for_update_refuses_outer_joins(monkeypatch):
    """Comme PostgreSQL : FOR UPDATE refusé sur une jointure externe (select_related d'une clé nullable).

    SQLite ignore FOR UPDATE : sans ce garde-fou, select_for_update().select_related("policy") (Payment.policy
    nullable) passait les tests et donnait une erreur 500 à la confirmation du paiement sur la démo Render.
    select_for_update(of=("self",)) verrouille la seule table principale : PostgreSQL l'accepte, ici aussi."""
    from django.db import NotSupportedError
    from django.db.models.sql.compiler import SQLCompiler

    original = SQLCompiler.as_sql

    def as_sql(self, *args, **kwargs):
        sql, params = original(self, *args, **kwargs)
        query = self.query
        if query.select_for_update and not query.select_for_update_of and "LEFT OUTER JOIN" in sql:
            raise NotSupportedError("FOR UPDATE cannot be applied to the nullable side of an outer join")
        return sql, params

    monkeypatch.setattr(SQLCompiler, "as_sql", as_sql)


@pytest.fixture
def demo(db):
    call_command("seed_demo", verbosity=0)
    return {i.slug: i for i in Insurer.objects.all()}


@pytest.fixture
def auto_insurer(demo):
    """IMAN passe en validation automatique, comme un assureur intégré par API."""
    iman = demo["iman"]
    iman.auto_validate = True
    iman.save()
    return iman


@pytest.fixture
def outbox():
    return MemoryBackend.outbox


TEST_PIN = "2580"  # accepté : ni suite, ni répétition, ni année, ni fin d'un numéro de test


def sms_code() -> str:
    sms = [m for m in MemoryBackend.outbox if m["channel"] == "sms"][-1]
    return re.search(r"\b(\d{6})\b", sms["body"]).group(1)


def login(client: APIClient, phone: str, pin: str | None = TEST_PIN) -> dict:
    """Connexion d'un particulier : code SMS (inscription d'un numéro inconnu, conditions acceptées) puis code
    PIN, choisi ou saisi (pin=None : s'arrête après le SMS). Conditions acceptées si le compte ne l'a pas fait."""
    body = {"phone": phone, "terms_version": TERMS_VERSION}
    assert client.post("/api/auth/otp/request", body, format="json").status_code == 202
    resp = client.post("/api/auth/otp/verify", {**body, "code": sms_code()}, format="json")
    assert resp.status_code == 200, resp.data
    client.credentials(HTTP_AUTHORIZATION=f"Token {resp.data['token']}")
    if pin is not None:
        # Compte sans code : il le choisit ; compte qui a déjà un code : il le saisit (nouvel appareil).
        step = "setup" if resp.data["pin"] == "setup" else "unlock"
        done = client.post(f"/api/auth/pin/{step}", {"pin": pin}, format="json")
        assert done.status_code == 200, done.data
        if not done.data["user"]["terms_ok"]:  # compte créé avant les conditions
            assert client.post("/api/auth/terms", {"version": TERMS_VERSION}, format="json").status_code == 200
    return resp.data


@pytest.fixture
def customer_client(demo):
    client = APIClient()
    login(client, "+22236000001")
    # Identité vérifiée (eID, nom renvoyé par l'ANRPTS) : condition pour payer (parcours dans test_identity).
    User.objects.filter(phone="+22236000001", role=User.Role.CUSTOMER).update(
        nni="1234567890", full_name="Sidi Mohamed", full_name_ar="سيدي محمد", kyc_status=User.KycStatus.VERIFIED)
    give_selfie(User.objects.get(phone="+22236000001", role=User.Role.CUSTOMER))  # selfie envoyé (test_selfie)
    return client


def selfie_upload(name="selfie.jpg"):
    """Petite photo JPEG valide, comme celle de l'appareil photo du téléphone."""
    import io

    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (32, 40), (180, 150, 120)).save(buffer, format="JPEG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/jpeg")


def give_selfie(user, status="pending"):
    """Selfie de contrôle déjà envoyé (condition pour payer, avec l'identité vérifiée)."""
    from apps.accounts.models import IdentitySelfie

    return IdentitySelfie.objects.create(user=user, nni=user.nni, photo=selfie_upload(), status=status)


@pytest.fixture
def agent_client(demo):
    client = APIClient()
    agent = User.objects.get(phone="+22220000002")
    client.force_authenticate(agent)
    return client


def simulate_callback(client, reference, amount, status="success", tamper=False):
    body = json.dumps({"reference": reference, "status": status, "amount": amount}).encode()
    signature = SimulatedProvider.sign(body)
    if tamper:
        signature = "0" * len(signature)
    return client.generic(
        "POST", "/api/payments/callback/simulated", body, content_type="application/json", HTTP_X_SIGNATURE=signature
    )


def buy(client, plate="1234AB00", fiscal_power=8, usage="personal", product_code="tiers-etendu", insurer="mar",
        provider="simulated"):
    """Parcours client jusqu'au paiement initié. Renvoie (police, paiement)."""
    asset = client.post(
        "/api/assets", {"reference": plate, "attributes": {"fiscal_power": fiscal_power, "usage": usage}},
        format="json",
    ).data
    quotes = client.post(f"/api/assets/{asset['id']}/quotes").data
    quote = next(q for q in quotes if q["product_code"] == product_code and q["insurer_slug"] == insurer)
    policy = client.post("/api/policies", {"quote_id": quote["id"]}, format="json")
    assert policy.status_code == 201, policy.data
    payment = client.post(f"/api/policies/{policy.data['id']}/pay", {"provider": provider}, format="json")
    assert payment.status_code == 201, payment.data
    return policy.data, payment.data
