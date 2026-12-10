"""Importe les logos officiels des compagnies depuis un dossier.

Nommer chaque fichier d'après le code de la compagnie : nasr.png, mar.jpg,
medina.webp, iman.svg… puis :

    python manage.py import_logos logos/

Chaque logo est enregistré dans la base (catalog/logos.py : survit à un disque éphémère, servi par
/api/insurers/<code>/logo) et, pour PNG, JPEG et WebP, copié aussi dans MEDIA_ROOT comme avant.
"""
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError

from apps.catalog.logos import set_logo
from apps.catalog.models import LOGO_EXTENSIONS, Insurer


class Command(BaseCommand):
    help = "Associe chaque fichier <code>.png|jpg|webp|svg du dossier au logo de la compagnie de même code."

    def add_arguments(self, parser):
        parser.add_argument("folder", nargs="?", default="logos")

    def handle(self, folder, **options):
        root = Path(folder)
        if not root.is_dir():
            raise CommandError(f"Dossier introuvable : {root}")
        done, skipped = [], []
        for path in sorted(root.iterdir()):
            ext = path.suffix.lower().lstrip(".")
            if ext not in [*LOGO_EXTENSIONS, "svg"]:
                continue
            insurer = Insurer.objects.filter(slug=path.stem.lower()).first()
            if insurer is None:
                skipped.append(f"{path.name} (aucune compagnie « {path.stem} »)")
                continue
            try:
                set_logo(insurer, path.read_bytes(), source="import_logos")  # type vérifié sur le contenu
            except ValidationError as exc:
                skipped.append(f"{path.name} ({exc.messages[0]})")
                continue
            if ext in LOGO_EXTENSIONS:  # copie fichier (MEDIA_ROOT), comme avant : le SVG reste en base seulement
                if insurer.logo:
                    insurer.logo.delete(save=False)
                with path.open("rb") as fh:
                    insurer.logo.save(f"{insurer.slug}.{ext}", File(fh), save=True)
            done.append(insurer.name)
        for line in skipped:
            self.stdout.write(self.style.WARNING(f"Ignoré : {line}"))
        if done:
            self.stdout.write(self.style.SUCCESS(f"Logos importés : {', '.join(done)}"))
        else:
            self.stdout.write("Aucun logo importé. Codes attendus : " +
                              ", ".join(Insurer.objects.order_by("slug").values_list("slug", flat=True)))
