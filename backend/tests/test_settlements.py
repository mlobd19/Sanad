"""Reversement des primes aux compagnies (convention, articles 6, 7 et 13) : Sanad encaisse, retient sa
commission et reverse le solde ; relevés, virements, portail assureur, back-office."""
from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import Client
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.payments.models import Payment
from apps.payments.services import _refund
from apps.policies.models import Commission, Policy
from apps.settlements import services
from apps.settlements.models import SettlementLine, Statement

from .conftest import buy, simulate_callback

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate
LAST_WEEK = lambda: TODAY() - timedelta(days=7)  # noqa: E731


def agent(phone: str) -> APIClient:
    client = APIClient()
    client.force_authenticate(User.objects.get(phone=phone, role=User.Role.INSURER_AGENT))
    return client


@pytest.fixture
def mar_agent(demo):
    return agent("+22220000002")


@pytest.fixture
def nasr_agent(demo):
    return agent("+22220000001")


@pytest.fixture
def staff(db):
    return User.objects.create_user("+22230000000", password="Equipe-Sanad-2026", role=User.Role.STAFF,
                                    is_staff=True, is_superuser=True, full_name="Équipe Sanad")


@pytest.fixture
def admin_client(staff):
    client = Client()
    client.force_login(staff)
    return client


def accepted(customer_client, agent_client, plate, insurer="mar", product_code="tiers-etendu") -> Policy:
    policy, pay = buy(customer_client, plate=plate, insurer=insurer, product_code=product_code)
    simulate_callback(APIClient(), pay["reference"], pay["amount"])
    assert agent_client.post(f"/api/insurer/policies/{policy['id']}/validate").status_code == 200
    return Policy.objects.get(pk=policy["id"])


def back_date(policy: Policy, day):
    SettlementLine.objects.filter(policy=policy).update(booked_on=day)


# --- Lignes : acceptation, refus, remboursement ---------------------------------------------------------


def test_acceptance_books_premium_and_commission(customer_client, mar_agent):
    policy = accepted(customer_client, mar_agent, "1111AA00")
    line = SettlementLine.objects.get(policy=policy)
    assert line.kind == "accepted" and line.insurer.slug == "mar" and line.booked_on == TODAY()
    assert line.premium == policy.premium
    assert line.commission == Commission.objects.get(policy=policy).amount
    assert line.net == policy.premium - line.commission and line.statement is None


def test_refused_contract_is_never_owed_to_the_insurer(customer_client, mar_agent):
    policy, pay = buy(customer_client, plate="2222AA00")
    simulate_callback(APIClient(), pay["reference"], pay["amount"])
    mar_agent.post(f"/api/insurer/policies/{policy['id']}/refuse", {"reason": "Hors catégorie"}, format="json")
    assert Payment.objects.get(policy_id=policy["id"]).status == Payment.Status.REFUNDED
    assert not SettlementLine.objects.exists()  # remboursé au client, jamais dû à la compagnie


def test_refund_of_accepted_contract_reduces_commission_in_proportion(customer_client, mar_agent):
    """Article 7 : commission réduite dans la même proportion ; article 6 : imputé sur le reversement suivant."""
    policy = accepted(customer_client, mar_agent, "3333AA00")
    acceptance = SettlementLine.objects.get(policy=policy)
    payment = Payment.objects.get(policy=policy)

    half = policy.premium // 2
    _refund(payment, note="Annulation", amount=half, policy=policy)
    line = SettlementLine.objects.get(policy=policy, kind="refund")
    assert line.premium == -half
    assert line.commission == -round(acceptance.commission * half / policy.premium)

    _refund(payment, note="Annulation, solde", policy=policy)  # le reste du paiement
    lines = SettlementLine.objects.filter(policy=policy)
    assert sum(x.premium for x in lines) == 0 and sum(x.commission for x in lines) == 0  # jamais en dessous


# --- Relevés -----------------------------------------------------------------------------------------------


def test_statements_group_unsettled_lines_by_insurer_until_cutoff(customer_client, mar_agent, nasr_agent, staff):
    mar_1 = accepted(customer_client, mar_agent, "4444AA00")
    mar_2 = accepted(customer_client, mar_agent, "4545AA00", product_code="rc")
    nasr = accepted(customer_client, nasr_agent, "4646AA00", insurer="nasr", product_code="rc")
    late = accepted(customer_client, mar_agent, "4747AA00", product_code="rc")
    for p in (mar_1, mar_2, nasr):
        back_date(p, LAST_WEEK())

    with pytest.raises(ValidationError):  # la journée en cours n'est pas finie
        services.issue_statements(TODAY(), actor=staff)
    issued, carried = services.issue_statements(TODAY() - timedelta(days=1), actor=staff)

    assert carried == [] and {s.insurer.slug for s in issued} == {"mar", "nasr"}
    mar = next(s for s in issued if s.insurer.slug == "mar")
    lines = list(mar.lines.all())
    assert {x.policy_id for x in lines} == {mar_1.pk, mar_2.pk}  # pas celui d'aujourd'hui
    assert mar.contracts == 2 and mar.premiums == mar_1.premium + mar_2.premium
    assert mar.net == sum(x.net for x in lines) and mar.status == "to_pay" and mar.remitted == 0
    assert mar.number == f"RV-{mar.period_end:%Y}-{mar.pk:06d}"
    assert mar.period_start == LAST_WEEK() and mar.due_on == mar.period_end + timedelta(days=7)
    assert SettlementLine.objects.get(policy=late).statement is None  # sur le prochain relevé
    assert AuditEvent.objects.filter(action="settlement.statement_issued").count() == 2
    assert services.issue_statements(TODAY() - timedelta(days=1)) == ([], [])  # rien deux fois


def test_refund_after_statement_goes_on_the_next_one_and_negative_balance_is_carried(customer_client, mar_agent):
    policy = accepted(customer_client, mar_agent, "5555AA00")
    back_date(policy, LAST_WEEK())
    services.issue_statements(LAST_WEEK())
    _refund(Payment.objects.get(policy=policy), note="Annulation", policy=policy)  # aujourd'hui
    SettlementLine.objects.filter(kind="refund").update(booked_on=TODAY() - timedelta(days=1))

    issued, carried = services.issue_statements(TODAY() - timedelta(days=1))
    assert issued == [] and [i.slug for i in carried] == ["mar"]  # la compagnie ne « doit » rien à Sanad ici
    assert SettlementLine.objects.get(kind="refund").statement is None

    other = accepted(customer_client, mar_agent, "5656AA00", product_code="tous-risques")  # prime plus élevée
    back_date(other, TODAY() - timedelta(days=1))
    issued, _ = services.issue_statements(TODAY() - timedelta(days=1))
    refund_line = SettlementLine.objects.get(kind="refund")
    assert issued[0].refunds == policy.premium and refund_line.statement == issued[0]
    assert issued[0].net == other.premium - issued[0].commission - (policy.premium - issued[0].refund_commission)


def test_remittances_follow_the_statement_until_fully_paid(customer_client, mar_agent, staff):
    policy = accepted(customer_client, mar_agent, "6666AA00")
    back_date(policy, LAST_WEEK())
    (statement,), _ = services.issue_statements(LAST_WEEK())

    for bad in ({"amount": 0}, {"amount": statement.net + 1}, {"reference": " "},
                {"paid_on": TODAY() + timedelta(days=1)}):
        kwargs = {"amount": 100, "paid_on": TODAY(), "reference": "VIR-001", **bad}
        with pytest.raises(ValidationError):
            services.record_remittance(statement, actor=staff, **kwargs)

    services.record_remittance(statement, amount=1000, paid_on=TODAY(), reference="VIR-001", actor=staff)
    statement.refresh_from_db()
    assert statement.status == "partial" and statement.remaining == statement.net - 1000
    assert services.overdue_statements(statement.due_on + timedelta(days=1)).get() == statement

    services.record_remittance(statement, amount=statement.remaining, paid_on=TODAY(), reference="VIR-002",
                               actor=staff)
    statement.refresh_from_db()
    assert statement.status == "paid" and statement.remaining == 0
    assert not services.overdue_statements(statement.due_on + timedelta(days=1)).exists()
    assert AuditEvent.objects.filter(action="settlement.remittance_recorded").count() == 2


# --- Portail assureur -----------------------------------------------------------------------------------


def test_insurer_sees_only_its_own_statements_with_contract_detail(customer_client, mar_agent, nasr_agent):
    policy = accepted(customer_client, mar_agent, "7777AA00")
    back_date(policy, LAST_WEEK())
    (statement,), _ = services.issue_statements(LAST_WEEK())
    services.record_remittance(statement, amount=500, paid_on=TODAY(), reference="VIR-7", actor=None)

    data = mar_agent.get("/api/insurer/settlements").data
    assert [s["number"] for s in data["statements"]] == [statement.number]
    assert data["statements"][0]["remittances"] == [{"amount": 500, "paid_on": TODAY(), "reference": "VIR-7"}]
    assert data["pending"]["contracts"] == 0
    detail = mar_agent.get(f"/api/insurer/statements/{statement.pk}").data
    assert detail["lines"][0]["policy_id"] == policy.pk and detail["lines"][0]["subscriber"] == "Sidi Mohamed"

    assert nasr_agent.get("/api/insurer/settlements").data["statements"] == []
    assert nasr_agent.get(f"/api/insurer/statements/{statement.pk}").status_code == 404
    assert nasr_agent.get(f"/api/insurer/statements/{statement.pk}/csv").status_code == 404
    assert customer_client.get("/api/insurer/settlements").status_code == 403


def test_statement_csv_lists_each_contract_and_neutralizes_formulas(customer_client, mar_agent):
    """Article 6 : numéro, souscripteur, produit, prime, commission. Un nom commençant par « = » ne doit pas
    devenir une formule dans Excel."""
    policy = accepted(customer_client, mar_agent, "8888AA00")
    User.objects.filter(pk=policy.customer_id).update(full_name="=HYPERLINK(\"x\")")
    back_date(policy, LAST_WEEK())
    (statement,), _ = services.issue_statements(LAST_WEEK())

    resp = mar_agent.get(f"/api/insurer/statements/{statement.pk}/csv")
    text = resp.content.decode("utf-8")
    assert resp["Content-Type"].startswith("text/csv") and text.startswith("﻿")
    header, row = text.lstrip("\ufeff").splitlines()[0:2]
    assert header.split(";")[:4] == ["Date", "Type", "N° de contrat Sanad", "N° de police de la compagnie"]
    assert f";{policy.pk};" in row and ";Contrat accepté;" in row and str(policy.premium) in row
    assert "'=HYPERLINK" in row
    assert AuditEvent.objects.filter(action="settlement.statement_downloaded").exists()


# --- Back-office -----------------------------------------------------------------------------------------


def test_backoffice_issues_statements_and_records_remittance(admin_client, customer_client, mar_agent):
    policy = accepted(customer_client, mar_agent, "9999AA00")
    back_date(policy, LAST_WEEK())
    assert admin_client.get("/admin/settlements/statement/").status_code == 200
    assert admin_client.get("/admin/settlements/statement/issue/").status_code == 200

    page = admin_client.post("/admin/settlements/statement/issue/", {"cutoff": TODAY().isoformat()})
    assert page.status_code == 200 and not Statement.objects.exists()  # date d'arrêt refusée, message affiché
    admin_client.post("/admin/settlements/statement/issue/", {"cutoff": LAST_WEEK().isoformat()})
    statement = Statement.objects.get()

    assert admin_client.get(f"/admin/settlements/statement/{statement.pk}/change/").status_code == 200
    resp = admin_client.post(f"/admin/settlements/statement/{statement.pk}/remittance/",
                             {"amount": statement.net, "paid_on": TODAY().isoformat(), "reference": "VIR-BO-1"})
    assert resp.status_code == 302
    statement.refresh_from_db()
    assert statement.status == "paid"
    csv = admin_client.get(f"/admin/settlements/statement/{statement.pk}/csv/")
    assert csv.status_code == 200 and str(policy.pk) in csv.content.decode()
    assert admin_client.get("/admin/settlements/statement/add/").status_code == 403  # jamais à la main


def test_dashboard_shows_statements_to_pay(admin_client, customer_client, mar_agent):
    policy = accepted(customer_client, mar_agent, "1212AA00")
    back_date(policy, TODAY() - timedelta(days=20))
    services.issue_statements(TODAY() - timedelta(days=20))
    page = admin_client.get("/admin/").content.decode()
    assert "Relevés à reverser aux compagnies" in page and "1 en retard" in page


def test_existing_commissions_are_taken_over_by_the_migration(customer_client, mar_agent):
    """Reprise : une commission sans ligne (contrat accepté avant les reversements) en reçoit une."""
    from importlib import import_module

    from django.apps import apps

    policy = accepted(customer_client, mar_agent, "1313AA00")
    SettlementLine.objects.all().delete()
    import_module("apps.settlements.migrations.0002_reprise_des_commissions").forwards(apps, None)
    line = SettlementLine.objects.get(policy=policy)
    assert line.premium == policy.premium and line.commission == Commission.objects.get(policy=policy).amount


def test_issue_statements_command(customer_client, mar_agent):
    policy = accepted(customer_client, mar_agent, "1414AA00")
    back_date(policy, TODAY() - timedelta(days=10))
    call_command("issue_statements", "--au", (TODAY() - timedelta(days=1)).isoformat())
    assert Statement.objects.get().lines.get().policy == policy
