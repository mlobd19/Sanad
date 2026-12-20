"""Écrit les vecteurs de test de la vérification hors ligne, partagés avec l'app de contrôle :
python manage.py export_verify_vectors  (→ frontend/tests/verify-vectors.json)

Jetons signés par une clé de TEST (jamais celle de la production) et résultats attendus, calculés par la règle
de référence (apps/attestations/offline.py). L'app doit donner exactement les mêmes (npm run test:verify)."""
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.attestations.offline import test_vectors

VECTORS_FILE = Path(settings.BASE_DIR).parent / "frontend" / "tests" / "verify-vectors.json"


def vectors_json() -> str:
    return json.dumps(test_vectors(), ensure_ascii=False, indent=2) + "\n"


class Command(BaseCommand):
    help = "Écrit frontend/tests/verify-vectors.json (vecteurs de test de l'app de contrôle)."

    def handle(self, *args, **options):
        VECTORS_FILE.parent.mkdir(parents=True, exist_ok=True)
        VECTORS_FILE.write_text(vectors_json(), encoding="utf-8")
        self.stdout.write(f"Vecteurs écrits : {VECTORS_FILE}")
