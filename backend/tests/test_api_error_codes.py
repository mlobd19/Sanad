"""Refus de l'API en arabe (audit § 7.1) : chaque refus porte un code, et chaque code est traduit par l'app en
français ET en arabe (frontend/lib/i18n.tsx). Sinon un client arabophone lirait le texte français du serveur."""
import ast
import re
from pathlib import Path

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

ROOT = Path(__file__).resolve().parents[2]
APPS = ROOT / "backend" / "apps"
I18N = (ROOT / "frontend" / "lib" / "i18n.tsx").read_text(encoding="utf-8")
API_TS = (ROOT / "frontend" / "lib" / "api.ts").read_text(encoding="utf-8")

# Hors de l'API : back-office (Django admin, en français et arabe par ses propres traductions), commandes.
SKIPPED_PARTS = {"migrations", "management", "backoffice"}
SKIPPED_FILES = {"admin.py", "forms.py", "logos.py"}  # logos : déposés au back-office ou par import_logos

# Codes qui ne s'affichent jamais : l'app change d'écran (code PIN, conditions) ou les gère elle-même.
NOT_DISPLAYED = {"pin_required", "pin_setup", "pin_blocked", "terms_required", "callback_refused"}

# Codes de Django REST framework et des règles de mot de passe de Django, que l'app peut recevoir.
FRAMEWORK_CODES = {
    "invalid", "required", "blank", "null", "max_length", "min_length", "invalid_choice", "does_not_exist",
    "incorrect_type", "permission_denied", "not_authenticated", "authentication_failed", "not_found", "throttled",
    "method_not_allowed", "parse_error", "unsupported_media_type", "password_too_short", "password_too_common",
    "password_entirely_numeric", "password_too_similar",
}


def api_sources():
    for path in sorted(APPS.rglob("*.py")):
        if SKIPPED_PARTS & set(path.parts) or path.name in SKIPPED_FILES or path.name.startswith("test"):
            continue
        yield path, ast.parse(path.read_text(encoding="utf-8"))


def call_name(call: ast.Call) -> str:
    return getattr(call.func, "id", getattr(call.func, "attr", ""))


def has_code(call: ast.Call) -> bool:
    if any(k.arg == "code" for k in call.keywords):
        return True
    first = call.args[0] if call.args else None
    # Erreur par champ : {"nif": ValidationError("…", code="invalid_nif")}
    return isinstance(first, ast.Dict) and all(
        isinstance(v, ast.Call) and has_code(v) for v in first.values)


def status_of(call: ast.Call) -> int | None:
    for k in call.keywords:
        if k.arg == "status":
            if isinstance(k.value, ast.Constant):
                return k.value.value
            match = re.search(r"HTTP_(\d{3})", ast.unparse(k.value))
            return int(match.group(1)) if match else None
    return None


def test_no_refusal_without_a_code():
    missing = []
    for path, tree in api_sources():
        where = path.relative_to(ROOT)
        for node in ast.walk(tree):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                call, name = node.exc, call_name(node.exc)
                if name in ("ValidationError", "DjangoValidationError") and not has_code(call):
                    missing.append(f"{where}:{node.lineno} {ast.unparse(call)[:90]}")
                if name in ("LoginError", "OtpError") and len(call.args) + len(call.keywords) < 2:
                    missing.append(f"{where}:{node.lineno} {ast.unparse(call)[:90]}")
            if isinstance(node, ast.Call) and call_name(node) == "Response" and node.args:
                body, status = node.args[0], status_of(node)
                if isinstance(body, ast.Dict) and status and status >= 400:
                    keys = {k.value for k in body.keys if isinstance(k, ast.Constant)}
                    if "detail" in keys and "code" not in keys:
                        missing.append(f"{where}:{node.lineno} {ast.unparse(node)[:90]}")
    assert missing == [], "Refus sans code (traduit par l'app) :\n" + "\n".join(missing)


def codes_in_api() -> set[str]:
    codes = set(FRAMEWORK_CODES)
    for path, tree in api_sources():
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == "code" and isinstance(node.value, ast.Constant):
                codes.add(node.value.value)
            elif isinstance(node, ast.Dict):
                for k, v in zip(node.keys, node.values):
                    if isinstance(k, ast.Constant) and k.value == "code" and isinstance(v, ast.Constant):
                        codes.add(v.value)
            elif isinstance(node, ast.Call) and call_name(node) in ("LoginError", "OtpError") and len(node.args) > 1:
                if isinstance(node.args[1], ast.Constant):
                    codes.add(node.args[1].value)
        codes |= set(re.findall(r'"(otp_[a-z_]+)"', path.read_text(encoding="utf-8")))  # check_code
    return {c for c in codes if isinstance(c, str) and c} - NOT_DISPLAYED


def translated(code: str) -> bool:
    """Clé traduite (présente en français et en arabe) que lib/api.ts trouve pour ce code."""
    mapped = re.search(rf"^\s+{code}: \"(\w+)\"", API_TS, re.M)  # TRANSLATED_CODES
    keys = [mapped.group(1)] if mapped else []
    keys += [f"err_{code}", f"travelErr_{code}", f"claimErr_{code}", f"complaintErr_{code}"]
    return any(len(re.findall(rf"^\s+{key}:", I18N, re.M)) == 2 for key in keys)


def test_every_code_is_translated_in_french_and_arabic():
    missing = sorted(c for c in codes_in_api() if not translated(c))
    assert missing == [], "Codes sans traduction (err_<code> en français et en arabe) : " + ", ".join(missing)


def test_app_translates_codes_and_never_shows_french_in_arabic():
    assert "`err_${code}`" in API_TS and "err_generic" in API_TS
    assert len(re.findall(r"^\s+err_generic:", I18N, re.M)) == 2


# --- Réponses de l'API ------------------------------------------------------------------------------------------

pytestmark = pytest.mark.django_db


def test_vehicle_already_covered_carries_its_code(customer_client, auto_insurer):
    from .conftest import simulate_callback

    asset = customer_client.post("/api/assets", {"reference": "1234AB00", "attributes": {"fiscal_power": 8,
                                 "usage": "personal"}}, format="json").data

    def new_policy():
        quote = next(q for q in customer_client.post(f"/api/assets/{asset['id']}/quotes").data
                     if q["insurer_slug"] == "iman")
        return customer_client.post("/api/policies", {"quote_id": quote["id"]}, format="json")

    policy = new_policy().data
    pay = customer_client.post(f"/api/policies/{policy['id']}/pay", {"provider": "simulated"}, format="json").data
    simulate_callback(APIClient(), pay["reference"], pay["amount"])
    resp = new_policy()
    assert resp.status_code == 400 and resp.data["code"] == "vehicle_already_covered"


def test_payment_ceiling_carries_the_amount(customer_client, demo, settings):
    from apps.accounts.models import User

    from .conftest import give_selfie

    user = User.objects.get(phone="+22236000001")
    user.kyc_status = User.KycStatus.VERIFIED
    user.save(update_fields=["kyc_status"])
    give_selfie(user)
    settings.PAYMENT_MAX_AMOUNT = 10
    asset = customer_client.post("/api/assets", {"reference": "1234AB00", "attributes": {"fiscal_power": 8,
                                 "usage": "personal"}}, format="json").data
    quote = customer_client.post(f"/api/assets/{asset['id']}/quotes").data[0]
    policy = customer_client.post("/api/policies", {"quote_id": quote["id"]}, format="json").data
    resp = customer_client.post(f"/api/policies/{policy['id']}/pay", {"provider": "simulated"}, format="json")
    assert resp.data["code"] == "payment_ceiling" and resp.data["params"] == {"ceiling": 10}


def test_framework_refusals_carry_a_code(customer_client, demo, monkeypatch, settings):
    resp = customer_client.post("/api/assets", {"attributes": {}}, format="json")  # immatriculation absente
    assert resp.status_code == 400 and resp.data["code"] in {"required", "plate_invalid"}
    assert APIClient().get("/api/policies").data["code"] == "not_authenticated"

    from apps.accounts.api import PhoneView

    monkeypatch.setattr(ScopedRateThrottle, "THROTTLE_RATES",
                        {**settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], "otp": "1/hour"})
    monkeypatch.setattr(PhoneView, "throttle_classes", [ScopedRateThrottle])
    cache.clear()
    client = APIClient()
    client.post("/api/auth/phone", {"phone": "36000002"}, format="json")
    resp = client.post("/api/auth/phone", {"phone": "36000002"}, format="json")
    assert resp.status_code == 429 and resp.data["code"] == "throttled" and resp.data["params"]["minutes"] >= 1


def test_wrong_sms_code_and_pro_login_carry_codes(demo):
    client = APIClient()
    client.post("/api/auth/otp/request", {"phone": "36000003", "terms_version": _terms()}, format="json")
    resp = client.post("/api/auth/otp/verify", {"phone": "36000003", "code": "000000", "terms_version": _terms()},
                       format="json")
    assert resp.status_code == 400 and resp.data["code"] in {"otp_wrong", "otp_expired"}
    resp = client.post("/api/auth/pro/login", {"email": "inconnu@exemple.mr", "password": "x"}, format="json")
    assert resp.data["code"] == "bad_credentials"


def test_fleet_import_rows_carry_codes(demo):
    from django.core.files.uploadedfile import SimpleUploadedFile

    from .test_company import add_vehicles, company_client

    client = company_client()
    add_vehicles(client, "2002BB00")
    upload = SimpleUploadedFile("flotte.csv", b"immatriculation;marque;cv;usage\n2002BB00;Doublon;9;commercial\n"
                                b";Sans plaque;8;personnel\n", content_type="text/csv")
    errors = client.post("/api/company/fleet/import", {"file": upload}, format="multipart").data["errors"]
    assert errors[0]["code"] == "plate_in_fleet" and errors[0]["params"] == {"plate": "2002BB00"}
    assert errors[1]["code"] == "plate_invalid"


def _terms() -> str:
    from apps.accounts.terms import TERMS_VERSION

    return TERMS_VERSION

