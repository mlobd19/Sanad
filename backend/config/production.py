"""Garde-fous de production : Sanad refuse de démarrer plutôt que de tourner mal configuré.

Appelé à la fin de settings.py dès que DEBUG est faux (la valeur par défaut). Chaque règle
protège contre une variable d'environnement oubliée. DEMO_MODE autorise seulement les
simulateurs (paiement, registre d'identité) et les envois « demo » (aucun SMS ni e-mail ne part,
code SMS fixe DEMO_OTP_CODE pour les seuls numéros DEMO_PHONE_PREFIX) : il ne lève aucune autre protection.
"""
import re

DEV_SECRET_KEY = "dev-only-insecure-key-change-me"
DEV_SIMULATED_SECRET = "dev-simulated-secret"

# Backends qui écrivent dans la console, la mémoire ou un fichier au lieu d'envoyer réellement.
DEV_NOTIFICATION_BACKENDS = ("ConsoleBackend", "MemoryBackend")
DEV_EMAIL_BACKENDS = ("console", "locmem", "dummy", "filebased")
# Démo en ligne : rien ne part (apps/notifications/backends.py) ; refusés hors DEMO_MODE.
DEMO_NOTIFICATION_BACKEND = "DemoBackend"
DEMO_EMAIL_BACKEND = "DemoEmailBackend"


def demo_otp_code_problem(code: str) -> str:
    """Raison de refuser DEMO_OTP_CODE (vide = acceptable) : 6 chiffres, et pas un code qu'on devine."""
    if not re.fullmatch(r"\d{6}", code or ""):
        return "DEMO_OTP_CODE doit faire exactement 6 chiffres."
    digits = [int(c) for c in code]
    steps = {b - a for a, b in zip(digits, digits[1:])}
    if len(set(code)) <= 2 or steps in ({1}, {-1}) or code[:3] == code[3:] or code[:2] * 3 == code:
        # 111111, 112211, 123456, 654321, 123123, 121212… : devinés en quelques essais
        return "DEMO_OTP_CODE trop simple (chiffres répétés ou qui se suivent) : en choisir un autre."
    return ""


def production_errors(conf: dict) -> list[str]:
    """Liste des raisons de refuser le démarrage (vide = configuration acceptable)."""
    errors = []
    demo = bool(conf.get("DEMO_MODE"))

    secret = conf.get("SECRET_KEY") or ""
    if not secret or secret == DEV_SECRET_KEY:
        errors.append("DJANGO_SECRET_KEY absente ou égale à la valeur de développement.")

    engine = conf["DATABASES"]["default"].get("ENGINE", "")
    if "sqlite" in engine:
        errors.append("Base SQLite interdite : renseigner DATABASE_URL (PostgreSQL).")
    elif "postgresql" not in engine:
        errors.append(f"Base non prise en charge ({engine}) : PostgreSQL attendu via DATABASE_URL.")

    notification = conf.get("NOTIFICATION_BACKEND") or ""
    if not notification or notification.rsplit(".", 1)[-1] in DEV_NOTIFICATION_BACKENDS:
        errors.append("NOTIFICATION_BACKEND est un backend de développement (console) : brancher le fournisseur SMS.")
    elif notification.rsplit(".", 1)[-1] == DEMO_NOTIFICATION_BACKEND and not demo:
        errors.append("NOTIFICATION_BACKEND « demo » (aucun SMS envoyé) est réservé à DEMO_MODE : "
                      "brancher le fournisseur SMS.")

    email = conf.get("EMAIL_BACKEND") or ""
    parts = email.split(".")
    if not email or (len(parts) >= 2 and parts[-2] in DEV_EMAIL_BACKENDS):
        errors.append("EMAIL_BACKEND est un backend de développement (console) : utiliser SMTP.")
    elif parts[-1] == DEMO_EMAIL_BACKEND and not demo:
        errors.append("EMAIL_BACKEND « demo » (aucun e-mail envoyé) est réservé à DEMO_MODE : utiliser SMTP.")

    errors += _demo_login_errors(conf, demo)

    errors += _payment_errors(conf.get("PAYMENT_PROVIDERS") or [], conf.get("PAYMENT_CALLBACK_SECRETS") or {}, demo)

    identity = conf.get("IDENTITY_PROVIDER") or ""
    if identity == "simulated" and not demo:
        errors.append("Le registre d'identité simulé est interdit en production (hors DEMO_MODE).")
    elif not identity:
        errors.append("IDENTITY_PROVIDER est obligatoire : sans vérification de l'identité numérique (eID) "
                      "auprès de l'ANRPTS, aucun client ne peut payer.")
    else:
        from apps.accounts.identity import REGISTRY as IDENTITY_REGISTRY  # bibliothèque standard et django.conf

        if identity not in IDENTITY_REGISTRY:
            errors.append(f"IDENTITY_PROVIDER « {identity} » : adaptateur inconnu (celui de l'ANRPTS reste à écrire).")
    if not conf.get("NUM_PROXIES_EXPLICIT"):
        errors.append("NUM_PROXIES doit être défini explicitement (nombre de relais devant Django ; "
                      "1 sur Render) : sinon les limites par adresse IP sont faussées ou contournables.")
    if conf.get("BACKOFFICE_2FA") != "totp":
        errors.append("BACKOFFICE_2FA doit valoir « totp » en production : application d'authentification "
                      "obligatoire pour l'équipe (le code SMS n'est permis qu'en DEBUG).")
    if not conf.get("ATTESTATION_SIGNING_KEY"):
        errors.append("ATTESTATION_SIGNING_KEY est obligatoire en production.")
    else:
        from apps.attestations.signing import decode_seed  # PyNaCl et django.conf seulement

        try:
            decode_seed(conf["ATTESTATION_SIGNING_KEY"])
        except ValueError as exc:
            errors.append(f"{exc} Générer : python -c \"import base64, os; print(base64.b64encode(os.urandom(32)).decode())\"")
    errors += verify_url_errors(conf.get("ATTESTATION_VERIFY_BASE_URL") or "", demo)
    for text in conf.get("ATTESTATION_PREVIOUS_PUBLIC_KEYS") or []:
        from apps.attestations.signing import decode_public_key  # PyNaCl et django.conf seulement

        try:
            decode_public_key(text)
        except ValueError as exc:
            errors.append(f"ATTESTATION_PREVIOUS_PUBLIC_KEYS : {exc}")
    if demo and len((conf.get("DEMO_PASSWORD") or "").strip()) < 12:  # espaces des bords ignorés (seed_demo)
        errors.append("DEMO_MODE en ligne : DEMO_PASSWORD doit faire au moins 12 caractères.")
    return errors


LOCAL_HOSTS = ("localhost", "127.0.0.1")


def verify_url_errors(url: str, demo: bool) -> list[str]:
    """Adresse imprimée dans le QR code des attestations : le jeton y est collé tel quel. Sans « /v/ » final, le
    téléphone qui scanne prend tout le lien pour un nom de site (ERR_NAME_RESOLUTION_FAILED) ; sans https, le
    contrôle passe en clair. http n'est permis que pour la démo sur l'ordinateur (localhost)."""
    from urllib.parse import urlsplit

    name = "ATTESTATION_VERIFY_BASE_URL"
    example = "ex. https://sanad-web-xxxx.onrender.com/v/"
    parts = urlsplit(url)
    if not url or not parts.netloc or parts.scheme not in ("http", "https"):
        return [f"{name} doit être l'adresse complète de la vérification publique ({example})."]
    errors = []
    if parts.scheme != "https" and not (demo and parts.hostname in LOCAL_HOSTS):
        errors.append(f"{name} doit commencer par https:// ({example}).")
    if not parts.path.endswith("/v/") or parts.query or parts.fragment:
        errors.append(f"{name} doit se terminer par /v/ ({example}) : le jeton de l'attestation y est collé.")
    return errors


def _demo_login_errors(conf: dict, demo: bool) -> list[str]:
    """Code SMS fixe de la démo : seulement en DEMO_MODE, obligatoire et solide en ligne (sans lui, aucun
    numéro de démonstration ne pourrait se connecter : les autres numéros sont refusés)."""
    code = conf.get("DEMO_OTP_CODE") or ""
    if not demo:
        return ["DEMO_OTP_CODE (code SMS fixe) est interdit hors DEMO_MODE."] if code else []
    errors = []
    if not code:
        errors.append("DEMO_MODE en ligne : DEMO_OTP_CODE (code SMS fixe des numéros de démonstration) est obligatoire.")
    elif problem := demo_otp_code_problem(code):
        errors.append(problem)
    if not re.fullmatch(r"\d{2,7}", conf.get("DEMO_PHONE_PREFIX") or ""):
        errors.append("DEMO_PHONE_PREFIX doit faire 2 à 7 chiffres (début des numéros de démonstration, ex. 2000).")
    return errors


def _payment_errors(providers: list[str], secrets: dict, demo: bool) -> list[str]:
    from apps.payments.providers import REGISTRY  # n'importe que la bibliothèque standard et django.conf

    errors = []
    if not providers:
        errors.append("PAYMENT_PROVIDERS est vide : aucun moyen de paiement.")
    for name in providers:
        adapter = REGISTRY.get(name)
        if adapter is None or not adapter.implemented:
            errors.append(f"Fournisseur de paiement « {name} » sans adaptateur opérationnel.")
            continue
        if name == "simulated" and not demo:
            errors.append("Le fournisseur de paiement simulé est interdit en production (hors DEMO_MODE).")
        secret = secrets.get(name) or ""
        if not secret or secret == DEV_SIMULATED_SECRET:
            errors.append(f"Fournisseur de paiement « {name} » sans secret de callback (ou secret de développement).")
    return errors
