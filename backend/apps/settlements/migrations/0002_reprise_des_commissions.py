"""Contrats acceptés avant les reversements : une ligne « contrat accepté » par commission existante, à la date
de la commission, pas encore sur un relevé (ils seront sur le premier)."""
from django.db import migrations
from django.utils import timezone


def forwards(apps, schema_editor):
    Commission = apps.get_model("policies", "Commission")
    SettlementLine = apps.get_model("settlements", "SettlementLine")
    done = set(SettlementLine.objects.filter(kind="accepted").values_list("policy_id", flat=True))
    SettlementLine.objects.bulk_create([
        SettlementLine(insurer_id=c.insurer_id, policy_id=c.policy_id, kind="accepted",
                       booked_on=timezone.localtime(c.created_at).date(), premium=c.policy.premium,
                       commission=c.amount)
        for c in Commission.objects.select_related("policy").exclude(policy_id__in=done)
    ])


class Migration(migrations.Migration):
    dependencies = [
        ("settlements", "0001_initial"),
        ("policies", "0009_remove_commission_is_paid"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
