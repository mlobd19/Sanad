from django.apps import AppConfig
from django.contrib.admin.apps import AdminConfig


class BackofficeAdminConfig(AdminConfig):
    """Remplace le site d'administration par défaut par celui de Sanad (accueil « À traiter », menu par métier)."""

    default_site = "apps.backoffice.site.SanadAdminSite"


class BackofficeConfig(AppConfig):
    """Gabarits, styles, traductions et commandes du back-office (déclarée avant l'admin pour en remplacer les gabarits)."""

    name = "apps.backoffice"
    label = "backoffice"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from django.db.models.signals import post_migrate

        post_migrate.connect(_refresh_staff_group, dispatch_uid="sanad_staff_group")


def _refresh_staff_group(sender, using="default", **kwargs):
    """Après chaque migrate : le groupe « Équipe Sanad » reçoit les droits des tables ajoutées depuis
    (sinon une nouvelle page du back-office, comme les selfies, répond 403 à l'équipe). Appelé pour chaque
    application, après la création de ses permissions : le dernier appel voit toutes les tables."""
    from .permissions import staff_group

    staff_group(using=using)
