"""Démo en ligne (DEMO_MODE, DEBUG faux, hébergement Render gratuit) : numéros de démonstration seulement, code
SMS fixe, aucun envoi réel, adresse IP du téléphone derrière deux relais Render, pages jamais référencées."""
import logging

import pytest
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.forms.models import model_to_dict
from rest_framework.test import APIClient

from apps.accounts import services as accounts
from apps.accounts.models import OtpCode, User
from apps.accounts.terms import TERMS_VERSION
from apps.catalog.models import Insurer, Product, TariffFactor
from apps.companies.models import Company, Membership
from apps.notifications.models import NotificationFailure
from apps.notifications.service import notify

DEMO_CODE = "482915"
DEMO_PHONE = "+22220000042"  # préfixe 2000 : numéro de démonstration
REAL_PHONE = "+22236000001"


@pytest.fixture
def online_demo(settings):
    """Réglages de la démo en ligne, tels que production.py les accepte."""
    settings.DEMO_MODE = True
    settings.DEMO_PHONES_ONLY = True
    settings.DEMO_PHONE_PREFIX = "2000"
    settings.DEMO_OTP_CODE = DEMO_CODE
    settings.DEMO_PASSWORD = "Mot-de-passe-demo-2026"
    return settings


def ask_code(client, phone):
    return client.post("/api/auth/otp/request", {"phone": phone, "terms_version": TERMS_VERSION}, format="json")


# --- Numéros de démonstration et code fixe -----------------------------------------------------------

@pytest.mark.django_db
def test_number_outside_demo_prefix_is_refused_with_a_neutral_message(online_demo):
    client = APIClient()
    for path in ("/api/auth/phone", "/api/auth/otp/request"):
        resp = client.post(path, {"phone": REAL_PHONE, "terms_version": TERMS_VERSION}, format="json")
        assert resp.status_code == 400, path
        assert resp.data == {"detail": "Seuls les numéros de démonstration sont acceptés", "code": "demo_phone_only"}
        assert "2000" not in resp.data["detail"]  # le préfixe n'est pas dévoilé
    assert not OtpCode.objects.exists()


@pytest.mark.django_db
def test_demo_number_logs_in_with_the_fixed_code(online_demo, outbox):
    client = APIClient()
    assert client.post("/api/auth/phone", {"phone": DEMO_PHONE}, format="json").data["account"] == "new"
    assert ask_code(client, DEMO_PHONE).status_code == 202
    resp = client.post("/api/auth/otp/verify", {"phone": DEMO_PHONE, "code": DEMO_CODE,
                                                "terms_version": TERMS_VERSION}, format="json")
    assert resp.status_code == 200, resp.data
    assert resp.data["created"] is True


@pytest.mark.django_db
def test_fixed_code_never_used_outside_demo_mode(settings, monkeypatch):
    settings.DEMO_MODE, settings.DEMO_PHONES_ONLY, settings.DEMO_OTP_CODE = False, False, DEMO_CODE
    monkeypatch.setattr(accounts.secrets, "randbelow", lambda n: 731864)
    assert ask_code(APIClient(), DEMO_PHONE).status_code == 202
    with pytest.raises(accounts.OtpError):
        accounts.check_code(DEMO_PHONE, DEMO_CODE, OtpCode.Purpose.CUSTOMER)
    accounts.check_code(DEMO_PHONE, "731864", OtpCode.Purpose.CUSTOMER)  # code aléatoire habituel


@pytest.mark.django_db
def test_local_development_keeps_every_number(settings, outbox):
    """DEBUG avec DEMO_MODE (le .env local) : tous les numéros, code aléatoire dans la console."""
    settings.DEMO_MODE, settings.DEMO_PHONES_ONLY = True, False
    assert ask_code(APIClient(), REAL_PHONE).status_code == 202
    assert outbox and outbox[-1]["to"] == REAL_PHONE


@pytest.mark.django_db
def test_pro_account_outside_demo_prefix_cannot_receive_its_code(online_demo):
    User.objects.create_user(REAL_PHONE, password="Mot-de-passe-pro-2026", role=User.Role.INSURER_AGENT,
                             email="agent@ailleurs.test")
    resp = APIClient().post("/api/auth/pro/login", {"email": "agent@ailleurs.test",
                                                    "password": "Mot-de-passe-pro-2026"}, format="json")
    assert resp.status_code == 400
    assert resp.data["code"] == "demo_phone_only"


@pytest.mark.django_db
def test_company_signup_outside_demo_prefix_creates_nothing(online_demo):
    resp = APIClient().post("/api/company/signup", {
        "legal_name": "Société réelle", "nif": "12345678", "rc_number": "NKC-1", "full_name": "Gérant",
        "email": "gerant@societe.test", "phone": REAL_PHONE, "password": "Mot-de-passe-pro-2026",
    }, format="json")
    assert resp.status_code == 400
    assert resp.data["code"] == "demo_phone_only"
    assert not Company.objects.exists() and not User.objects.filter(email="gerant@societe.test").exists()


@pytest.mark.django_db
def test_demo_accounts_receive_their_codes_online(online_demo):
    """Agents et entreprise démo : numéros du préfixe de démonstration, connexion pro possible en ligne."""
    call_command("seed_demo", verbosity=0)
    client = APIClient()
    for email in ("agent@nasr.test", "entreprise@demo.test"):
        resp = client.post("/api/auth/pro/login", {"email": email, "password": online_demo.DEMO_PASSWORD},
                           format="json")
        assert resp.status_code == 200, (email, resp.data)
        verified = client.post("/api/auth/pro/verify", {"challenge": resp.data["challenge"], "code": DEMO_CODE},
                               format="json")
        assert verified.status_code == 200, (email, verified.data)


# --- Rien ne part, rien n'est journalisé -------------------------------------------------------------

@pytest.mark.django_db
def test_demo_sms_backend_sends_nothing_and_logs_no_code(online_demo, caplog):
    online_demo.NOTIFICATION_BACKEND = "apps.notifications.backends.DemoBackend"
    with caplog.at_level(logging.DEBUG):
        assert ask_code(APIClient(), DEMO_PHONE).status_code == 202
        assert notify("sms", DEMO_PHONE, "attestation_issued", {"number": "SN-2026-000001",
                                                                "url": "https://demo.test/v/jeton"})
    assert DEMO_CODE not in caplog.text and "https://" not in caplog.text and DEMO_PHONE not in caplog.text
    assert not NotificationFailure.objects.exists()  # pas un échec : rien n'est censé partir


@pytest.mark.django_db
def test_demo_email_backend_sends_nothing_and_logs_no_link(settings, caplog):
    settings.EMAIL_BACKEND = "apps.notifications.backends.DemoEmailBackend"
    mail.outbox = []
    with caplog.at_level(logging.DEBUG):
        assert notify("email", "agent@demo.test", "password_reset",
                      {"name": "Agent", "link": "https://demo.test/mot-de-passe?token=secret"})
    assert "token=secret" not in caplog.text and "agent@demo.test" not in caplog.text
    assert mail.outbox == []  # le backend de démonstration ne garde rien non plus
    assert not NotificationFailure.objects.exists()


# --- Adresse IP du téléphone : téléphone → Render → Next.js → Render → Django ---------------------------

NEXT_EGRESS = "35.160.10.20"  # sortie publique du service Next.js, ajoutée par le 2e passage chez Render
RENDER_PROXY = "10.204.3.7"  # dernier relais Render vu par Django (REMOTE_ADDR)


def via_render_and_next(client, phone_ip, spoofed=""):
    """X-Forwarded-For tel que Django le reçoit : [en-tête du client] + téléphone (1er passage chez Render),
    rien de plus par Next.js (il relaie l'en-tête tel quel), + sortie de Next.js (2e passage chez Render)."""
    chain = ", ".join(filter(None, [spoofed, phone_ip, NEXT_EGRESS]))
    return client.post("/api/auth/phone", {"phone": DEMO_PHONE}, format="json",
                       HTTP_X_FORWARDED_FOR=chain, REMOTE_ADDR=RENDER_PROXY)


@pytest.fixture
def ip_limit(settings, monkeypatch):
    """Limite par adresse IP des codes SMS ramenée à 2 par heure ; NUM_PROXIES réglé par le test."""
    from rest_framework.throttling import ScopedRateThrottle

    from apps.accounts.api import PhoneView

    rates = {**settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], "otp": "2/hour"}
    # Limites lues à l'import (et coupées par conftest pour les autres tests) : posées ici sur la vue.
    monkeypatch.setattr(ScopedRateThrottle, "THROTTLE_RATES", rates)
    monkeypatch.setattr(PhoneView, "throttle_classes", [ScopedRateThrottle])
    cache.clear()

    def set_proxies(n):
        settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": n}

    return set_proxies


@pytest.mark.django_db
def test_ip_limits_apply_to_the_phone_not_to_nextjs(ip_limit):
    ip_limit(2)  # render.yaml : deux passages chez Render, aucun ajout par Next.js
    client = APIClient()
    assert via_render_and_next(client, "41.188.1.1").status_code == 200
    assert via_render_and_next(client, "41.188.1.1").status_code == 200
    assert via_render_and_next(client, "41.188.1.1").status_code == 429  # ce téléphone a épuisé sa limite
    # Un autre téléphone, derrière le même Next.js et le même relais Render : sa propre limite.
    assert via_render_and_next(client, "41.188.2.2").status_code == 200
    # Un X-Forwarded-For inventé par le téléphone ne change pas l'adresse retenue.
    assert via_render_and_next(client, "41.188.1.1", spoofed="1.2.3.4").status_code == 429


@pytest.mark.django_db
def test_one_proxy_would_make_every_phone_share_the_nextjs_address(ip_limit):
    """Contre-épreuve : avec NUM_PROXIES=1, tous les téléphones partageraient la limite de Next.js."""
    ip_limit(1)
    client = APIClient()
    for _ in range(2):
        assert via_render_and_next(client, "41.188.1.1").status_code == 200
    assert via_render_and_next(client, "41.188.2.2").status_code == 429


# --- Référencement et contrôle de santé ----------------------------------------------------------------

@pytest.mark.django_db
def test_demo_pages_are_never_indexed(settings, client):
    settings.DEMO_MODE = True
    assert client.get("/admin/login/")["X-Robots-Tag"] == "noindex, nofollow"
    settings.DEMO_MODE = False
    assert "X-Robots-Tag" not in client.get("/admin/login/")


@pytest.mark.django_db
def test_health_check_answers_whatever_the_host(settings, client):
    """Le contrôle de santé de Render n'envoie pas forcément un Host autorisé ni HTTPS."""
    settings.ALLOWED_HOSTS = ["sanad-api.onrender.com"]
    settings.SECURE_SSL_REDIRECT = True
    resp = client.get("/api/health", HTTP_HOST="10.0.0.12:10000")
    assert resp.status_code == 200 and resp.json() == {"status": "ok", "database": "ok"}
    assert client.get("/admin/login/", HTTP_HOST="10.0.0.12:10000").status_code == 400  # le reste : refusé


# --- seed_demo à chaque démarrage : deux exécutions, même état ---------------------------------------------

def snapshot() -> dict:
    """État de la démo, sans les clés techniques (les facteurs tarifaires sont recréés à chaque passage)."""
    def rows(model, *exclude):
        return sorted(repr(sorted((k, v) for k, v in model_to_dict(obj).items() if k not in ("id", *exclude)))
                      for obj in model.objects.all())

    return {
        "insurers": rows(Insurer, "logo"), "products": rows(Product),
        "factors": rows(TariffFactor, "product") + [str(f.product_id) for f in TariffFactor.objects.all()],
        "users": rows(User, "password", "last_login", "groups", "user_permissions"),
        "passwords": sorted(u.password for u in User.objects.all()),
        "companies": rows(Company, "verified_at"), "memberships": rows(Membership),
    }


@pytest.mark.django_db
def test_seed_demo_is_idempotent(online_demo):
    call_command("seed_demo", verbosity=0)
    first = snapshot()
    call_command("seed_demo", verbosity=0)
    assert snapshot() == first


# --- Logos sur un disque éphémère (offre gratuite) ----------------------------------------------------------

@pytest.mark.django_db
def test_logo_whose_file_disappeared_falls_back_to_the_acronym(demo, settings):
    from django.core.files.base import ContentFile

    from apps.policies.api import logo_url

    nasr = demo["nasr"]
    nasr.logo.save("nasr.png", ContentFile(b"\x89PNG\r\n\x1a\n" + b"0" * 64))
    assert logo_url(nasr) == nasr.logo.url
    nasr.logo.storage.delete(nasr.logo.name)  # redémarrage du service : fichier perdu, chemin resté en base
    assert logo_url(nasr) is None
