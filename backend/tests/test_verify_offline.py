"""App de contrôle des agents (/verifier) : clés publiques, annulations signées, annuaire, vérification hors
ligne et vecteurs de test partagés avec l'app. Données publiques : jamais de donnée personnelle."""
import base64
import json
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from nacl.signing import SigningKey
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from apps.attestations import offline, signing
from apps.attestations.api import VerifyKeysView
from apps.attestations.management.commands.export_verify_vectors import VECTORS_FILE, vectors_json
from apps.attestations.services import check
from apps.policies.models import Policy
from apps.policies.services import cancel_policy
from config.production import production_errors

from .conftest import buy, simulate_callback
from .test_production_settings import good_conf

pytestmark = pytest.mark.django_db
FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


@pytest.fixture
def active(customer_client, auto_insurer):
    policy, pay = buy(customer_client, insurer="iman")
    simulate_callback(APIClient(), pay["reference"], pay["amount"])
    return Policy.objects.get(pk=policy["id"])


def visitor() -> APIClient:
    return APIClient()  # aucun compte : l'app de contrôle est publique, comme /v/


# --- Clés --------------------------------------------------------------------------------------------------

def test_keys_list_the_current_key_by_id_and_are_cached(db):
    resp = visitor().get("/api/verify/keys")
    assert resp.status_code == 200 and resp.data["algorithm"] == "Ed25519"
    current = signing.public_key()
    assert resp.data["keys"] == {signing.key_id(current): base64.b64encode(bytes(current)).decode()}
    assert "max-age=3600" in resp["Cache-Control"] and "public" in resp["Cache-Control"]
    assert visitor().get("/api/verify/public-key").status_code == 200  # gardée telle quelle


def test_attestations_of_a_previous_key_stay_verifiable(active, settings):
    """Changement de clé : la nouvelle signe, l'ancienne reste vérifiable si sa clé publique est déclarée."""
    old_public = signing.encode_key(signing.public_key())
    token = active.attestations.get().token
    settings.ATTESTATION_SIGNING_KEY = signing.generate_seed_b64()  # nouvelle clé
    assert check(token)["status"] == "unknown_key"
    settings.ATTESTATION_PREVIOUS_PUBLIC_KEYS = [old_public]
    assert check(token)["status"] == "valid"
    assert len(visitor().get("/api/verify/keys").data["keys"]) == 2


def test_foreign_key_is_reported_online_as_unknown(db):
    other = SigningKey.generate()
    token = signing.sign({"v": 1, "n": "SN-2026-999999", "k": signing.key_id(other.verify_key)}, other)
    assert check(token)["status"] == "unknown_key"


def test_invalid_previous_public_key_refuses_to_start():
    assert any("ATTESTATION_PREVIOUS_PUBLIC_KEYS" in e
               for e in production_errors(good_conf(ATTESTATION_PREVIOUS_PUBLIC_KEYS=["pas-une-cle"])))
    good = signing.encode_key(SigningKey.generate().verify_key)
    assert production_errors(good_conf(ATTESTATION_PREVIOUS_PUBLIC_KEYS=[good])) == []


# --- Annulations -------------------------------------------------------------------------------------------

def _revoked(resp) -> dict:
    keys = visitor().get("/api/verify/keys").data["keys"]
    content = offline.verify_document(resp.data["document"], keys)
    assert content is not None, "liste non signée par une clé de Sanad"
    return content


def test_revoked_list_is_signed_and_holds_only_number_and_date(active):
    from apps.accounts.models import User  # agent IMAN : la compagnie résilie

    cancel_policy(active, User.objects.get(phone="+22220000004"), "Fausse déclaration")
    resp = visitor().get("/api/verify/revoked")
    assert resp.status_code == 200 and "max-age=60" in resp["Cache-Control"]
    content = _revoked(resp)
    number = active.attestations.get().number
    assert content["kind"] == "revoked" and content["since"] is None and content["generated_at"]
    assert [set(item) for item in content["revoked"]] == [{"n", "at"}]  # rien d'autre
    assert content["revoked"][0]["n"] == number
    assert "Fausse" not in resp.content.decode() and active.asset.reference not in resp.content.decode()


def test_revoked_list_by_difference_since_last_update(active):
    from apps.accounts.models import User

    cancel_policy(active, User.objects.get(phone="+22220000004"), "Résiliation")
    later = (timezone.now() + timedelta(minutes=30)).isoformat()
    assert _revoked(visitor().get("/api/verify/revoked", {"since": later}))["revoked"] == []
    recent = (timezone.now() - timedelta(minutes=1)).isoformat()
    assert len(_revoked(visitor().get("/api/verify/revoked", {"since": recent}))["revoked"]) == 1
    assert visitor().get("/api/verify/revoked", {"since": "hier"}).status_code == 400


def test_modified_revoked_list_is_rejected(active):
    from apps.accounts.models import User

    cancel_policy(active, User.objects.get(phone="+22220000004"), "Résiliation")
    document = visitor().get("/api/verify/revoked").data["document"]
    body, sig = document.split(".")
    content = json.loads(signing._b64d(body))
    content["revoked"] = []  # quelqu'un efface une annulation sur le téléphone
    forged = f"{signing._b64e(signing.canonical(content))}.{sig}"
    assert offline.verify_document(forged, offline.public_keys()) is None


# --- Annuaire ----------------------------------------------------------------------------------------------

def test_directory_gives_names_and_assistance_without_personal_data(demo):
    resp = visitor().get("/api/verify/directory")
    assert resp.status_code == 200 and "max-age=3600" in resp["Cache-Control"]
    nasr = resp.data["insurers"]["nasr"]
    assert nasr["name"] == "NASR" and nasr["products"]["monde-entier"] == "Monde entier"
    assert set(nasr) == {"name", "assistance_phone", "products"}
    assert nasr["assistance_phone"]


def test_offline_data_is_rate_limited(db, monkeypatch):
    monkeypatch.setattr(ScopedRateThrottle, "THROTTLE_RATES",
                        {**settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], "verify_sync": "2/minute"})
    monkeypatch.setattr(VerifyKeysView, "throttle_classes", [ScopedRateThrottle])
    cache.clear()
    assert [visitor().get("/api/verify/keys").status_code for _ in range(3)] == [200, 200, 429]


# --- Règle hors ligne et vecteurs partagés -----------------------------------------------------------------

def test_real_attestation_checks_offline_like_online(active):
    att = active.attestations.get()
    today = timezone.localdate()
    result = offline.offline_check(att.verify_url, offline.public_keys(), set(), today)
    assert result["status"] == check(att.token)["status"] == "valid"
    assert result["plate"] == active.asset.reference and result["number"] == att.number
    assert offline.offline_check(att.token, offline.public_keys(), {att.number}, today)["status"] == "revoked"


def test_vectors_file_is_up_to_date():
    """Fichier partagé avec l'app : régénérer avec `python manage.py export_verify_vectors`."""
    assert VECTORS_FILE.read_text(encoding="utf-8") == vectors_json()


def test_vectors_cover_every_offline_result():
    vectors = json.loads(VECTORS_FILE.read_text(encoding="utf-8"))
    statuses = {case["expected"]["status"] for case in vectors["cases"]}
    assert statuses == {"valid", "expired", "not_yet_valid", "revoked", "forged", "unknown_key"}
    assert any(case["expected"].get("branch") == "travel" for case in vectors["cases"])
    for doc in vectors["documents"]:
        assert (offline.verify_document(doc["document"], vectors["keys"]) is not None) == doc["authentic"]


@pytest.mark.skipif(not shutil.which("node") or not (FRONTEND / "node_modules" / "@noble" / "ed25519").exists(),
                    reason="app non installée (npm ci) : vérifiée par la CI du frontend")
def test_app_gives_exactly_the_expected_results():
    """La logique du téléphone (frontend/lib/verifyCore.ts) sur les mêmes vecteurs."""
    run = subprocess.run(["node", "--test", "tests/verify.test.ts"], cwd=FRONTEND, capture_output=True, text=True,
                         timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr
