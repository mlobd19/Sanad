"""Ce qui peut être vendu, et ce que porte l'attestation (convention de partenariat, audit § 9.2).

- Une compagnie n'est partenaire qu'une fois la convention signée (`Insurer.partnership_signed`, coché au
  back-office, audit « insurer.partnership_changed »).
- Vente réelle (ni DEMO_MODE ni DEBUG, `settings.REAL_SALES`) : seules les formules d'une compagnie partenaire, au tarif officiel (pas
  `is_indicative`), sont proposées et payables. Sinon un client paierait une prime fictive, ou une couverture
  qu'aucune compagnie n'a acceptée de porter.
- Démonstration et développement : tout le catalogue se vend (primes marquées « Indicatif »).
- Mention « SPÉCIMEN » : décidée par attestation, à l'émission (`Attestation.specimen`) : toujours en
  démonstration ; sinon tant que la compagnie n'est pas partenaire. Figée ensuite : la fin d'un partenariat ne
  transforme pas en spécimen une attestation émise pendant celui-ci.
"""
from django.conf import settings
from django.core.exceptions import ValidationError

from .models import Insurer, Product

NOT_SELLABLE = "product_not_sellable"


def real_sales() -> bool:
    """Vraie vente : ni démonstration ni développement (settings.REAL_SALES, fixé au démarrage)."""
    return bool(settings.REAL_SALES) and not settings.DEMO_MODE


def sellable(products):
    """Formules proposées au devis (queryset de Product)."""
    if real_sales():
        return products.filter(is_indicative=False, insurer__partnership_signed=True)
    return products


def check_sellable(product: Product):
    """Au paiement : refuse une formule qui ne peut pas être vendue (devis obtenu avant un changement)."""
    if not real_sales():
        return
    if product.is_indicative:
        raise ValidationError("Cette offre n'a qu'un tarif indicatif : elle ne peut pas être vendue.",
                              code=NOT_SELLABLE)
    if not product.insurer.partnership_signed:
        raise ValidationError("Cette compagnie n'est pas encore partenaire de Sanad : choisissez une autre offre.",
                              code=NOT_SELLABLE)


def is_specimen(insurer: Insurer) -> bool:
    """Mention « SPÉCIMEN » d'une attestation émise maintenant pour cette compagnie."""
    return bool(settings.DEMO_MODE) or not insurer.partnership_signed
