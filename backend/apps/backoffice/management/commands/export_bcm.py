"""Reporting à la Banque Centrale : python manage.py export_bcm --du AAAA-MM-JJ --au AAAA-MM-JJ [--sortie fichier.zip]

Même contenu que « Reporting à la Banque Centrale » au back-office (apps.backoffice.reporting) ; sans dates,
le mois précédent."""
from datetime import date, timedelta
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.backoffice import reporting


class Command(BaseCommand):
    help = "Archive ZIP du reporting (contrats, primes, sinistres, réclamations) d'une période."

    def add_arguments(self, parser):
        parser.add_argument("--du", dest="start")
        parser.add_argument("--au", dest="end")
        parser.add_argument("--sortie", dest="output")

    def handle(self, *args, start=None, end=None, output=None, **options):
        last_month_end = timezone.localdate().replace(day=1) - timedelta(days=1)
        try:
            start = date.fromisoformat(start) if start else last_month_end.replace(day=1)
            end = date.fromisoformat(end) if end else last_month_end
        except ValueError:
            raise CommandError("Date invalide (AAAA-MM-JJ).") from None
        if start > end:
            raise CommandError("La date de début doit précéder la date de fin.")
        path = Path(output or reporting.filename(start, end))
        path.write_bytes(reporting.bcm_zip(start, end))
        AuditEvent.objects.create(action="reporting.bcm_exported", object_type="command", object_id="export_bcm",
                                  data={"start": start.isoformat(), "end": end.isoformat()})
        self.stdout.write(f"Reporting écrit : {path}")
