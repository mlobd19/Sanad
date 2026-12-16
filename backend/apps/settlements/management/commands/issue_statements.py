"""Établit les relevés de reversement : python manage.py issue_statements [--au AAAA-MM-JJ]

Sans date : arrêté au dernier dimanche passé (relevé de la semaine écoulée). Même règle que le bouton
« Établir les relevés » du back-office (apps.settlements.services.issue_statements)."""
from datetime import date

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.settlements.admin import last_sunday
from apps.settlements.services import issue_statements


class Command(BaseCommand):
    help = "Établit un relevé de reversement par compagnie jusqu'à la date d'arrêt."

    def add_arguments(self, parser):
        parser.add_argument("--au", dest="cutoff", help="Date d'arrêt incluse (AAAA-MM-JJ), au plus tard hier.")

    def handle(self, *args, cutoff=None, **options):
        try:
            day = date.fromisoformat(cutoff) if cutoff else last_sunday(timezone.localdate())
            issued, carried = issue_statements(day)
        except ValueError:
            raise CommandError("Date invalide (AAAA-MM-JJ).") from None
        except ValidationError as exc:
            raise CommandError(exc.messages[0]) from None
        for statement in issued:
            self.stdout.write(f"{statement.number} · {statement.insurer.name} · {statement.net} MRU à reverser "
                              f"avant le {statement.due_on:%d/%m/%Y}")
        for insurer in carried:
            self.stdout.write(f"{insurer.name} : solde négatif ou nul, reporté sur le prochain relevé.")
        if not issued and not carried:
            self.stdout.write("Aucun relevé à établir.")
