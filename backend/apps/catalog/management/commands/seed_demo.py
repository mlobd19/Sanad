"""Catalogue de démonstration : auto chez NASR, MAR, MEDINA Assurances, IMAN Assurance ;
voyage « Monde entier » chez NASR, MAR et IMAN (MEDINA : auto seulement).

Compagnies choisies par l'équipe Sanad parmi les sociétés agréées listées dans
le « Rapport sur le marché des assurances en Mauritanie » (ministère des
Finances, exercice 2022, publié en déc. 2023).

ATTENTION : les primes ci-dessous sont FICTIVES. Chaque produit est marqué
`is_indicative` et l'application affiche « tarif indicatif ». Elles seront
remplacées par les grilles officielles une fois les partenariats signés.
Seule la RC automobile a un tarif homologué par l'État : elle est donc
identique d'une compagnie à l'autre (montant de démonstration ici aussi).
"""
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone

from apps.accounts.models import User
from apps.catalog.models import Insurer, Product, TariffFactor

FORMULAS = {
    "rc": ("RC obligatoire", ["Responsabilité civile"]),
    "tiers-etendu": ("Tiers étendu", ["Responsabilité civile", "Vol et incendie", "Bris de glace"]),
    "tous-risques": ("Tous risques", ["Tiers étendu", "Dommages au véhicule", "Assistance"]),
}
TIERS, TOUS = "tiers-etendu", "tous-risques"

# Comptes démo : seulement avec DEMO_MODE ; mot de passe lu dans DEMO_PASSWORD (jamais dans le code).
DEMO_STAFF_PHONE = "+22230000000"  # back-office (DEMO_MODE)
# Numéros des comptes démo qui reçoivent un code SMS : préfixe de démonstration (DEMO_PHONE_PREFIX, 2000), seul
# accepté par la démo en ligne. Le compte équipe se connecte au back-office avec l'application d'authentification.
DEMO_COMPANY_NIF, DEMO_COMPANY_EMAIL, DEMO_COMPANY_PHONE = "DEMO00001", "entreprise@demo.test", "+22220000005"
RC_DEMO_PREMIUM = 10000  # identique partout : tarif RC homologué (montant fictif)

# slug, nom court, raison sociale, n° agent démo, primes fictives {formule: prime annuelle de base}
COMPANIES = [
    ("nasr", "NASR", "Nationale d'Assurance et de Réassurance", "+22220000001",
     {TIERS: 19000, TOUS: 34000}),
    ("mar", "MAR", "Mauritanienne d'Assurance et de Réassurance", "+22220000002",
     {TIERS: 18000, TOUS: 33000}),
    ("medina", "MEDINA Assurances", "MEDINA Assurances", "+22220000003",
     {TIERS: 17500}),
    ("iman", "IMAN Assurance", "IMAN Assurance", "+22220000004",
     {TIERS: 18500}),
]

FACTORS = [
    ("fiscal_power", None, Decimal("0"), Decimal("6"), Decimal("1.0000")),
    ("fiscal_power", None, Decimal("7"), Decimal("10"), Decimal("1.2500")),
    ("fiscal_power", None, Decimal("11"), None, Decimal("1.6000")),
    ("usage", "commercial", None, None, Decimal("1.4000")),  # deux usages : personnel (1) et commercial
]

# Voyage « Monde entier » (fictif) : prime d'un voyageur de 16 à 65 ans pour 1 à 8 jours, plafonds en euros
# (frais médicaux ≥ 30 000 € partout : visa Schengen ; null = frais réels) et assistance 24 h/24 fictive.
TRAVEL_CODE, TRAVEL_NAME = "monde-entier", "Monde entier"
TRAVEL_COVERAGES = ["Frais médicaux", "Rapatriement", "Bagages", "Retard de vol", "RC vie privée"]
TRAVEL_OFFERS = {
    "nasr": (2600, {"medical": 50000, "repatriation": None, "baggage": 800, "delay": 150, "liability": 50000}),
    "mar": (2900, {"medical": 100000, "repatriation": None, "baggage": 1200, "delay": 200, "liability": 75000}),
    "iman": (2400, {"medical": 30000, "repatriation": 15000, "baggage": 500, "delay": 100, "liability": 30000}),
}
ASSISTANCE_PHONES = {"nasr": "+222 45 25 00 01", "mar": "+222 45 25 00 02", "medina": "+222 45 25 00 03",
                     "iman": "+222 45 25 00 04"}  # numéros FICTIFS (démo)
TRAVEL_FACTORS = [  # durée (jours) puis âge au départ ; plus de 65 ans : majoration
    ("trip_days", None, Decimal("1"), Decimal("8"), Decimal("1.0000")),
    ("trip_days", None, Decimal("9"), Decimal("15"), Decimal("1.6000")),
    ("trip_days", None, Decimal("16"), Decimal("31"), Decimal("2.4000")),
    ("trip_days", None, Decimal("32"), Decimal("62"), Decimal("3.8000")),
    ("trip_days", None, Decimal("63"), Decimal("92"), Decimal("5.2000")),
    ("age", None, None, Decimal("15"), Decimal("0.5000")),
    ("age", None, Decimal("16"), Decimal("65"), Decimal("1.0000")),
    ("age", None, Decimal("66"), None, Decimal("2.0000")),
]

# Compagnies des catalogues de démo précédents, à retirer
OLD_DEMO_SLUGS = ["assureur-a", "assureur-b", "assureur-c", "damane", "cna", "car"]


def demo_password() -> str:
    """Mot de passe des comptes démo : DEMO_PASSWORD, et seulement en DEMO_MODE."""
    return settings.DEMO_PASSWORD if settings.DEMO_MODE else ""


def _sync_demo_password(user) -> bool:
    """Compte démo : mot de passe remis à DEMO_PASSWORD et blocage levé, à chaque seed_demo (chaque démarrage).

    DEMO_PASSWORD (Render) est la seule référence : changé dans Render, il s'applique au redémarrage suivant, et
    un mot de passe changé sur un compte démo partagé ne verrouille plus la démo. Hors DEMO_MODE (ou sans
    DEMO_PASSWORD) : rien ne change. Le hachage n'est refait que si le mot de passe diffère, pour ne pas fermer
    les sessions du back-office à chaque démarrage. Renvoie True si le compte est à enregistrer."""
    password = demo_password()
    if not password:
        return False
    changed = False
    if not user.has_usable_password() or not user.check_password(password):
        user.set_password(password)
        changed = True
    if user.failed_logins or user.locked_until:
        user.failed_logins, user.locked_until = 0, None
        changed = True
    return changed


class Command(BaseCommand):
    help = "Crée le catalogue auto de démonstration (4 compagnies, tarifs fictifs) et un agent démo par compagnie."

    @transaction.atomic
    def handle(self, *args, **options):
        self._retire_old_demo()
        for slug, name, legal, agent_phone, offers in COMPANIES:
            insurer, _ = Insurer.objects.update_or_create(
                slug=slug,
                defaults={"name": name, "legal_name": legal, "commission_rate": Decimal("0.1500"),
                          "assistance_phone": ASSISTANCE_PHONES[slug],
                          "auto_validate": False, "integration": Insurer.Integration.PORTAL, "is_active": True},
            )
            self._travel_offer(insurer)
            for code, premium in [("rc", RC_DEMO_PREMIUM), *offers.items()]:
                label, coverages = FORMULAS[code]
                product, _ = Product.objects.update_or_create(
                    insurer=insurer, code=code,
                    defaults={"name": label, "coverages": coverages, "base_premium": premium, "branch": "auto",
                              "is_indicative": True, "tariff_version": "demo-2026", "is_active": True},
                )
                product.factors.all().delete()
                TariffFactor.objects.bulk_create(
                    TariffFactor(product=product, attribute=a, equals=eq or "", min_value=lo, max_value=hi, multiplier=m)
                    for a, eq, lo, hi, m in FACTORS
                )
            # Le numéro peut aussi porter un compte particulier : on cherche le compte agent.
            agent = (User.objects.filter(email=f"agent@{slug}.test").first()
                     or User.objects.filter(phone=agent_phone, role=User.Role.INSURER_AGENT).first())
            if agent is None:
                agent = User.objects.create_user(agent_phone, role=User.Role.INSURER_AGENT, insurer=insurer,
                                                 full_name=f"Agent {name} (démo)")
            elif agent.insurer_id != insurer.pk:
                agent.insurer, agent.role, agent.full_name = insurer, User.Role.INSURER_AGENT, f"Agent {name} (démo)"
            self._demo_login(agent, slug)
        self.stdout.write(self.style.SUCCESS(
            "Catalogue prêt : auto chez NASR, MAR, MEDINA, IMAN ; voyage chez NASR, MAR, IMAN (tarifs fictifs). "
            "Agents démo : agent@nasr.test, agent@mar.test, agent@medina.test, agent@iman.test "
            "(+22220000001 à +22220000004)."
        ))
        if settings.DEMO_MODE:
            self._demo_staff_and_company()
            self.stdout.write(
                f"Back-office (démo) : {DEMO_STAFF_PHONE}, mot de passe puis application d'authentification "
                f"(code SMS en local) · Entreprise démo vérifiée : {DEMO_COMPANY_EMAIL}"
            )
            if demo_password():
                self.stdout.write("Mot de passe des comptes démo : la valeur de DEMO_PASSWORD.")
            else:
                self.stdout.write(self.style.WARNING(
                    "DEMO_PASSWORD vide : comptes démo sans mot de passe (invitation depuis le back-office)."))
        else:
            self.stdout.write("Hors DEMO_MODE : pas de comptes démo ni de mot de passe. "
                              "Envoyez l'invitation depuis le back-office.")

    def _travel_offer(self, insurer):
        """Offre voyage « Monde entier » de la compagnie (aucune chez MEDINA)."""
        if insurer.slug not in TRAVEL_OFFERS:
            Product.objects.filter(insurer=insurer, code=TRAVEL_CODE).update(is_active=False)
            return
        premium, limits = TRAVEL_OFFERS[insurer.slug]
        product, _ = Product.objects.update_or_create(
            insurer=insurer, code=TRAVEL_CODE,
            defaults={"name": TRAVEL_NAME, "branch": Product.Branch.TRAVEL, "coverages": TRAVEL_COVERAGES,
                      "limits": limits, "base_premium": premium, "is_indicative": True,
                      "tariff_version": "demo-2026", "is_active": True},
        )
        product.full_clean()  # frais médicaux ≥ 30 000 €
        product.factors.all().delete()
        TariffFactor.objects.bulk_create(
            TariffFactor(product=product, attribute=a, equals=eq or "", min_value=lo, max_value=hi, multiplier=m)
            for a, eq, lo, hi, m in TRAVEL_FACTORS
        )

    def _demo_login(self, agent, slug):
        """Email agent@<code>.test ; mot de passe démo seulement en DEMO_MODE (voir _sync_demo_password)."""
        agent.email = agent.email or f"agent@{slug}.test"
        _sync_demo_password(agent)
        agent.save()

    def _demo_staff_and_company(self):
        """DEMO_MODE uniquement : un compte équipe (back-office) et une entreprise vérifiée, pour tout essayer.

        Le compte équipe n'est pas superutilisateur : il reçoit le groupe « Équipe Sanad » (droits métier).
        """
        from apps.backoffice.permissions import staff_group
        from apps.companies.models import Company, Membership

        staff = User.objects.filter(phone=DEMO_STAFF_PHONE).exclude(role__in=User.PRO_ROLES).first()
        if staff is None:
            staff = User.objects.create_user(DEMO_STAFF_PHONE, role=User.Role.STAFF, full_name="Équipe Sanad (démo)")
        staff.role, staff.is_staff, staff.is_superuser = User.Role.STAFF, True, False
        _sync_demo_password(staff)
        staff.save()
        staff.groups.add(staff_group())

        company, _ = Company.objects.get_or_create(
            nif=DEMO_COMPANY_NIF,
            defaults={"legal_name": "Entreprise démo SARL", "rc_number": "NKC-DEMO-0001",
                      "address": "Tevragh Zeina, Nouakchott"},
        )
        if company.status != Company.Status.VERIFIED:
            company.status, company.verified_by, company.verified_at = Company.Status.VERIFIED, staff, timezone.now()
            company.save()
        admin = User.objects.filter(email=DEMO_COMPANY_EMAIL).first()
        if admin is None:
            admin = User.objects.create_user(DEMO_COMPANY_PHONE, role=User.Role.COMPANY_MEMBER,
                                             email=DEMO_COMPANY_EMAIL, full_name="Admin Entreprise démo")
        if admin.phone != DEMO_COMPANY_PHONE:  # ancien numéro hors du préfixe de démonstration
            admin.phone = DEMO_COMPANY_PHONE
            admin.save(update_fields=["phone"])
        if _sync_demo_password(admin):
            admin.save()
        Membership.objects.get_or_create(user=admin, defaults={"company": company, "role": Membership.Role.ADMIN})

    def _retire_old_demo(self):
        """Retire les compagnies des anciens catalogues ; les désactive si elles ont déjà des contrats."""
        for insurer in Insurer.objects.filter(slug__in=OLD_DEMO_SLUGS):
            try:
                with transaction.atomic():
                    insurer.agents.all().delete()
                    insurer.products.all().delete()
                    insurer.delete()
            except ProtectedError:
                insurer.is_active = False
                insurer.save(update_fields=["is_active"])
                insurer.products.update(is_active=False)
                insurer.agents.update(is_active=False)  # plus d'accès au portail pour une compagnie retirée
