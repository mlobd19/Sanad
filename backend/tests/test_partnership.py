"""Partenariat signé par compagnie (audit § 9.2) : mention « SPÉCIMEN » par attestation, et vente réelle limitée
aux compagnies partenaires au tarif officiel (jamais une prime indicative hors démonstration)."""
import pytest
from rest_framework.test import APIClient

from apps.attestations.models import Attestation
from apps.attestations.services import attestation_pdf
from apps.audit.models import AuditEvent
from apps.catalog.models import Product

from .conftest import buy, simulate_callback
from .test_attestation_pdf import pdf_text
from .test_logos import insurer_form, team_client  # noqa: F401 (fixture)

pytestmark = pytest.mark.django_db


def vehicle(client, plate="1234AB00"):
    return client.post("/api/assets", {"reference": plate, "attributes": {"fiscal_power": 8, "usage": "personal"}},
                       format="json").data


def quotes(client, asset):
    resp = client.post(f"/api/assets/{asset['id']}/quotes")
    assert resp.status_code in (200, 201), resp.data
    return {(q["insurer_slug"], q["product_code"]) for q in resp.data}


def sign(insurer, official=("tiers-etendu",)):
    insurer.partnership_signed = True
    insurer.save(update_fields=["partnership_signed"])
    Product.objects.filter(insurer=insurer, code__in=official).update(is_indicative=False)


def real_sales(settings):
    settings.REAL_SALES = True  # comme en production : ni DEBUG ni DEMO_MODE
    settings.DEMO_MODE = False


# --- Vente ----------------------------------------------------------------------------------------------------

def test_demo_catalog_is_sold_in_demo_and_development(customer_client, demo, settings):
    asset = vehicle(customer_client)
    assert len(quotes(customer_client, asset)) > 4  # développement : tout le catalogue, primes « Indicatif »
    settings.REAL_SALES, settings.DEMO_MODE = True, True
    assert len(quotes(customer_client, asset)) > 4  # démonstration en ligne : idem


def test_real_sales_offer_only_signed_insurers_at_official_tariffs(customer_client, demo, settings):
    asset = vehicle(customer_client)
    real_sales(settings)
    assert quotes(customer_client, asset) == set()  # catalogue de démonstration : rien à vendre pour de vrai

    sign(demo["mar"])  # convention signée, grille officielle de « tiers étendu » seulement
    demo["nasr"].partnership_signed = True  # signée, mais tarifs encore indicatifs
    demo["nasr"].save(update_fields=["partnership_signed"])
    Product.objects.filter(insurer=demo["iman"]).update(is_indicative=False)  # tarif officiel, pas de convention
    assert quotes(customer_client, asset) == {("mar", "tiers-etendu")}


def test_payment_refused_when_the_offer_can_no_longer_be_sold(customer_client, demo, settings):
    asset = vehicle(customer_client)
    quote = next(q for q in customer_client.post(f"/api/assets/{asset['id']}/quotes").data
                 if q["insurer_slug"] == "mar" and q["product_code"] == "tiers-etendu")
    policy = customer_client.post("/api/policies", {"quote_id": quote["id"]}, format="json").data
    real_sales(settings)  # devis obtenu avant : la vente réelle refuse quand même le paiement

    resp = customer_client.post(f"/api/policies/{policy['id']}/pay", {"provider": "simulated"}, format="json")
    assert resp.status_code == 400 and resp.data["code"] == "product_not_sellable"
    assert "tarif indicatif" in str(resp.data)

    sign(demo["mar"])
    resp = customer_client.post(f"/api/policies/{policy['id']}/pay", {"provider": "simulated"}, format="json")
    assert resp.data.get("code") != "product_not_sellable"


def test_company_order_payment_follows_the_same_rule(settings, demo):
    from apps.catalog.services import check_sellable
    from django.core.exceptions import ValidationError

    product = Product.objects.get(insurer=demo["mar"], code="tiers-etendu")
    real_sales(settings)
    with pytest.raises(ValidationError) as refused:
        check_sellable(product)
    assert refused.value.code == "product_not_sellable"
    sign(demo["mar"])
    product.refresh_from_db()
    check_sellable(product)  # partenaire, tarif officiel : rien à redire

    import inspect
    from apps.payments import services
    assert "check_sellable(policy.product)" in inspect.getsource(services.initiate_order_payment)


# --- Mention « SPÉCIMEN » --------------------------------------------------------------------------------------

def issued(client, demo, plate="4321AB01") -> Attestation:
    from .test_attestation_pdf import agent

    policy, pay = buy(client, plate=plate, insurer="mar")
    simulate_callback(APIClient(), pay["reference"], pay["amount"])
    agent("+22220000002").post(f"/api/insurer/policies/{policy['id']}/validate")
    return Attestation.objects.get(policy_id=policy["id"])


def test_specimen_until_the_partnership_is_signed_then_frozen(customer_client, demo):
    before = issued(customer_client, demo)
    assert before.specimen and "SPÉCIMEN" in pdf_text(attestation_pdf(before))

    sign(demo["mar"])
    after = issued(customer_client, demo, plate="5555AB01")
    assert not after.specimen and "SPÉCIMEN" not in pdf_text(attestation_pdf(after))
    before.refresh_from_db()
    assert before.specimen  # émise avant la signature : reste un spécimen

    demo["mar"].partnership_signed = False  # fin du partenariat
    demo["mar"].save(update_fields=["partnership_signed"])
    after.refresh_from_db()
    assert not after.specimen  # émise pendant le partenariat : inchangée


def test_demo_attestations_are_always_specimens(customer_client, demo, settings):
    sign(demo["mar"])
    settings.DEMO_MODE = True
    assert issued(customer_client, demo).specimen


# --- Back-office ------------------------------------------------------------------------------------------------

def test_signing_a_partnership_in_the_backoffice_is_audited(team_client, demo):  # noqa: F811
    client, member = team_client
    mar = demo["mar"]
    url = f"/admin/catalog/insurer/{mar.pk}/change/"
    assert "partnership_signed" in client.get(url).content.decode()
    assert client.post(url, insurer_form(mar, partnership_signed="on")).status_code == 302
    mar.refresh_from_db()
    assert mar.partnership_signed
    event = AuditEvent.objects.get(action="insurer.partnership_changed")
    assert event.actor == member and event.data == {"signed": True}

    assert client.post(url, insurer_form(mar)).status_code == 302  # même fiche sans changement de la case : rien
    assert client.post(url, insurer_form(mar)).status_code == 302
    assert AuditEvent.objects.filter(action="insurer.partnership_changed").count() == 2  # décochée une fois


def test_app_translates_the_refusal():
    from pathlib import Path

    frontend = Path(__file__).resolve().parents[2] / "frontend" / "lib"
    assert 'product_not_sellable: "productNotSellable"' in (frontend / "api.ts").read_text(encoding="utf-8")
    assert (frontend / "i18n.tsx").read_text(encoding="utf-8").count("productNotSellable:") == 2  # FR + AR
