"""Mode démo (droits du compte équipe) et journaux sans code SMS ni lien hors DEBUG."""
import logging

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.accounts.services import send_code
from apps.backoffice.permissions import staff_group

pytestmark = pytest.mark.django_db


# --- Journaux ---------------------------------------------------------------------------------

@pytest.fixture
def console(settings):
    settings.NOTIFICATION_BACKEND = "apps.notifications.backends.ConsoleBackend"


def test_sms_code_never_logged_outside_debug(console, settings, caplog):
    settings.DEBUG = False
    with caplog.at_level(logging.INFO, logger="notifications"):
        send_code("+22236000001", "customer")
    logged = caplog.text
    assert "+22236000001" in logged and "••••••" in logged
    assert not any(ch.isdigit() for ch in logged.split("code Sanad", 1)[-1].split(".", 1)[0])


def test_sms_code_visible_in_debug_for_local_login(console, settings, caplog):
    settings.DEBUG = True
    with caplog.at_level(logging.INFO, logger="notifications"):
        send_code("+22236000001", "customer")
    assert "••••••" not in caplog.text


def test_password_link_never_logged_outside_debug(console, settings, caplog, demo):
    settings.DEBUG = False
    agent = User.objects.get(email="agent@mar.test")
    with caplog.at_level(logging.INFO):
        from apps.notifications.service import notify

        notify("whatsapp", agent.phone, "password_reset", {"link": "https://app.test/mot-de-passe?uid=MQ&token=abc",
                                                            "phone": "", "role": "MAR", "name": "Agent"})
    assert "token=abc" not in caplog.text and "[lien masqué]" in caplog.text


# --- Compte équipe non superutilisateur ----------------------------------------------------------------

@pytest.fixture
def team_member(db):
    user = User.objects.create_user("+22230000009", password="Equipe-Sanad-2026", role=User.Role.STAFF,
                                    is_staff=True, full_name="Membre équipe")
    user.groups.add(staff_group())
    return user


def test_team_member_uses_backoffice_without_being_superuser(team_member):
    client = Client()
    client.force_login(team_member)
    assert client.get("/admin/").status_code == 200
    assert client.get("/admin/companies/company/").status_code == 200
    assert client.get("/admin/auth/group/").status_code == 403  # groupes et permissions : superutilisateur
    assert client.get("/admin/accounts/identityselfie/?status__exact=pending").status_code == 200


def test_staff_group_gets_new_tables_rights_at_each_migrate(team_member):
    """Bug : le groupe n'était mis à jour que par seed_demo ; la page des selfies (table ajoutée ensuite)
    répondait 403 à l'équipe. Chaque migrate remet les droits métier au groupe."""
    from django.contrib.auth.models import Group
    from django.core.management.sql import emit_post_migrate_signal

    group = Group.objects.get(name="Équipe Sanad")
    group.permissions.clear()  # état d'une base dont le groupe date d'avant la table des selfies
    emit_post_migrate_signal(verbosity=0, interactive=False, db="default")

    assert team_member.has_perm("accounts.view_identityselfie")
    assert Group.objects.get(name="Équipe Sanad").permissions.filter(codename="change_identityselfie").exists()
    assert not group.permissions.filter(content_type__app_label="audit", codename__startswith="change_").exists()


def test_team_member_cannot_grant_himself_more_rights(team_member):
    from django.contrib.admin.sites import site
    from django.test import RequestFactory

    request = RequestFactory().get("/")
    request.user = team_member
    user_admin = site._registry[User]
    readonly = user_admin.get_readonly_fields(request, team_member)
    assert {"is_superuser", "is_staff", "groups", "user_permissions"} <= set(readonly)

    boss = User.objects.create_superuser("+22230000001", password="Patron-Sanad-2026")
    assert not user_admin.has_change_permission(request, boss)
    assert not user_admin.has_delete_permission(request, boss)
