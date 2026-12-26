"""Réglages Django de la plateforme Sanad.

Toute valeur sensible vient de variables d'environnement ; voir .env.example.
Production par défaut : DEBUG est faux sauf DJANGO_DEBUG=1 (développement local), et
config/production.py refuse de démarrer si une variable indispensable manque.
"""
import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

from .monitoring import init_sentry
from .production import DEV_SECRET_KEY, DEV_SIMULATED_SECRET, production_errors

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path):
    """Charge le .env de la racine du dépôt s'il existe (développement local).

    Les variables déjà définies dans l'environnement gardent la priorité.
    """
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


# DJANGO_ENV_FILE : autre fichier (ou aucun) ; sert aux tests de démarrage en production.
_load_dotenv(Path(os.environ.get("DJANGO_ENV_FILE") or BASE_DIR.parent / ".env"))


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    return env(name, str(default)).lower() in {"1", "true", "yes", "on"}


SECRET_KEY = env("DJANGO_SECRET_KEY", DEV_SECRET_KEY)
# Faux par défaut : une variable oubliée ne doit jamais ouvrir le mode développement en ligne.
DEBUG = env_bool("DJANGO_DEBUG", False)
# Démonstration : simulateurs (paiement, registre d'identité), comptes démo et reset_demo.
# Distinct de DEBUG ; ne lève aucune autre protection de production.
DEMO_MODE = env_bool("DEMO_MODE", False)
DEMO_PASSWORD = env("DEMO_PASSWORD", "")  # mot de passe des comptes démo : jamais dans le code
# Démo en ligne : codes SMS seulement pour les numéros qui commencent par ce préfixe (après +222 : 2000 =
# 20 00 00 01…), avec un code fixe donné aux personnes invitées (jamais affiché, jamais dans le dépôt).
DEMO_PHONE_PREFIX = env("DEMO_PHONE_PREFIX", "2000")
DEMO_OTP_CODE = env("DEMO_OTP_CODE", "")
# Restriction aux numéros de démonstration : démo en ligne (DEMO_MODE sans DEBUG). En local (DEBUG), tous les
# numéros restent possibles, codes dans la console.
DEMO_PHONES_ONLY = DEMO_MODE and not DEBUG
ALLOWED_HOSTS = [h for h in env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h]
# Render : adresse publique du service Django (posée par Render). Next.js relaie /api, /admin… vers elle
# (BACKEND_URL) et l'en-tête Host porte alors ce nom.
if env("RENDER_EXTERNAL_HOSTNAME"):
    ALLOWED_HOSTS.append(env("RENDER_EXTERNAL_HOSTNAME"))
# Le back-office est servi à travers l'app (http://localhost:3000/admin/) : son origine doit être acceptée
# par la protection CSRF du formulaire de connexion. En production : https://<domaine>.
CSRF_TRUSTED_ORIGINS = [o for o in env("CSRF_TRUSTED_ORIGINS", "http://localhost:3000").split(",") if o]

INSTALLED_APPS = [
    "apps.backoffice.apps.BackofficeConfig",  # avant l'admin : ses gabarits remplacent ceux de Django
    "apps.backoffice.apps.BackofficeAdminConfig",  # admin Django avec le site de Sanad
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "apps.audit",
    "apps.accounts",
    "apps.catalog",
    "apps.companies",
    "apps.policies",
    "apps.payments",
    "apps.attestations",
    "apps.notifications",
    "apps.settlements",
    "apps.complaints",
]

MIDDLEWARE = [
    # /api/health répondue avant tout : le contrôle de l'hébergeur n'envoie pas forcément un Host autorisé
    # ni HTTPS (sinon 400 ou redirection, et le service passerait pour arrêté).
    "config.middleware.HealthCheckMiddleware",
    "django.middleware.security.SecurityMiddleware",
    # Fichiers statiques du back-office servis par Django lui-même (gunicorn), sans serveur à part.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "config.middleware.NoIndexMiddleware",  # démo : jamais référencée par les moteurs de recherche
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": dj_database_url.parse(
        env("DATABASE_URL", f"sqlite:///{BASE_DIR / 'db.sqlite3'}"), conn_max_age=60
    )
}

AUTH_USER_MODEL = "accounts.User"

AUTHENTICATION_BACKENDS = ["apps.accounts.backends.PhonePasswordBackend"]
# Le téléphone (USERNAME_FIELD) n'est unique que pour les comptes particuliers : voir accounts/backends.py.
SILENCED_SYSTEM_CHECKS = ["auth.W004"]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

LANGUAGE_CODE = "fr"
LANGUAGES = [("fr", "Français"), ("ar", "العربية")]
# Traductions arabes du back-office (le français est la langue des sources).
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Africa/Nouakchott"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # En ligne : noms avec empreinte et fichiers compressés (collectstatic à la construction de l'image, qui
    # tourne en DJANGO_DEBUG=1 avec DJANGO_STATIC_MANIFEST=1 pour produire le manifeste lu en production).
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
                    if env_bool("DJANGO_STATIC_MANIFEST", not DEBUG)
                    else "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", BASE_DIR / "media"))
# Pièces d'identité : hors de MEDIA_ROOT, jamais servies publiquement (voir accounts/storage.py).
PRIVATE_MEDIA_ROOT = Path(env("PRIVATE_MEDIA_ROOT") or BASE_DIR / "private_media")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    # Tout refus porte un code, traduit par l'app en français et en arabe (config/api_errors.py).
    "EXCEPTION_HANDLER": "config.api_errors.exception_handler",
    # Un jeton par appareil, à durée de vie limitée (apps/accounts/tokens.py) ; 401 quand il expire.
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.accounts.tokens.ExpiringTokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.ScopedRateThrottle"],
    # Adresse IP des limites de débit : nombre de relais de confiance devant Django. 0 = l'en-tête
    # X-Forwarded-For est ignoré (impossible à falsifier). En ligne : le nombre exact de relais
    # (hébergeur, Next.js…) ; DRF lit alors l'adresse ajoutée par le dernier relais, jamais celle du client.
    "NUM_PROXIES": int(env("NUM_PROXIES", 0)),
    # Valeur explicite exigée en production (config/production.py) : jamais un 0 implicite.
    "DEFAULT_THROTTLE_RATES": {
        # Par adresse IP : large, car un opérateur mobile fait partager une même adresse à de nombreux
        # abonnés. La vraie protection est la limite par numéro (OTP_MAX_SMS_PER_PHONE_PER_HOUR).
        "otp": env("OTP_THROTTLE_RATE", "60/hour"),
        "verify": "120/minute",
        # App de contrôle (/verifier) : clés, annulations et annuaire, par adresse IP. Large : les téléphones des
        # agents sur réseau mobile partagent souvent une même adresse ; réponses en cache HTTP de toute façon.
        "verify_sync": env("VERIFY_SYNC_THROTTLE_RATE", "600/hour"),
        "pro_login": env("PRO_LOGIN_THROTTLE_RATE", "30/hour"),  # par adresse IP
        "password": env("PASSWORD_THROTTLE_RATE", "10/hour"),
        "scan": env("SCAN_THROTTLE_RATE", "20/hour"),
        "identity": env("IDENTITY_THROTTLE_RATE", "5/hour"),  # vérifications d'identité numérique (eID), par compte
        # Voyageurs d'un contrat voyage (eID de chaque voyageur), par compte et par jour : une famille ou une
        # mission en compte plusieurs (vérification puis ajout), mais le nom officiel d'un NNI ne doit pas
        # devenir un annuaire. Réservé aux comptes vérifiés ; alerte à l'équipe au-delà de
        # TRAVELER_CHECK_ALERT NNI différents en 24 h (backoffice/monitoring.py).
        "traveler_check": env("TRAVELER_CHECK_RATE", "150/day"),
        # Changements de NNI dans le profil, par compte (le refus « nni_taken » révèle un NNI vérifié).
        "nni": env("NNI_CHANGE_RATE", "20/hour"),
        # Selfies de contrôle de l'identité, par compte.
        "selfie": env("SELFIE_THROTTLE_RATE", "10/hour"),
        # Codes PIN des particuliers (déverrouillage, choix, changement), par compte. 3 codes faux de suite
        # ferment de toute façon la connexion de l'appareil (accounts/pin.py).
        "pin": env("PIN_THROTTLE_RATE", "30/hour"),
        # Réclamations déposées dans l'app, par compte.
        "complaint": env("COMPLAINT_THROTTLE_RATE", "10/day"),
        # Rappels des opérateurs de paiement (public, sans connexion), par adresse IP : large pour ne jamais
        # bloquer un opérateur (qui rejoue de toute façon un rappel refusé), mais borne qui remplit la base.
        "payment_callback": env("PAYMENT_CALLBACK_THROTTLE_RATE", "120/minute"),
    },
}

NUM_PROXIES_EXPLICIT = "NUM_PROXIES" in os.environ  # défini dans l'environnement ou le .env

# --- Métier -----------------------------------------------------------------

PLATFORM_NAME = env("PLATFORM_NAME", "Sanad")
CURRENCY = "MRU"

OTP_TTL_SECONDS = int(env("OTP_TTL_SECONDS", 300))
OTP_MAX_ATTEMPTS = int(env("OTP_MAX_ATTEMPTS", 5))
# Codes SMS envoyés à un même numéro par heure, tous parcours confondus (en plus de la limite par IP).
OTP_MAX_SMS_PER_PHONE_PER_HOUR = int(env("OTP_MAX_SMS_PER_PHONE_PER_HOUR", 5))

# Comptes professionnels (agents assureurs) : email + mot de passe + code SMS.
PRO_LOGIN_MAX_FAILURES = int(env("PRO_LOGIN_MAX_FAILURES", 5))
PRO_LOGIN_LOCK_MINUTES = int(env("PRO_LOGIN_LOCK_MINUTES", 15))
# Connexions à l'app : durée de vie du jeton d'un appareil.
AUTH_TOKEN_TTL_CUSTOMER_DAYS = int(env("AUTH_TOKEN_TTL_CUSTOMER_DAYS", 30))
AUTH_TOKEN_TTL_PRO_HOURS = int(env("AUTH_TOKEN_TTL_PRO_HOURS", 8))
# Particuliers : session ouverte par le code PIN, fermée après ce nombre de minutes d'inactivité.
PIN_SESSION_IDLE = int(env("PIN_SESSION_IDLE", 15))

# Back-office : second facteur après le mot de passe. « totp » (application d'authentification),
# obligatoire en production ; « sms » (code dans la console) ou « off » : développement (DEBUG) seulement.
BACKOFFICE_2FA = env("BACKOFFICE_2FA", "totp")
# Session du back-office : 8 h au plus, et fermée à la fermeture du navigateur.
SESSION_COOKIE_AGE = 8 * 3600
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
PASSWORD_RESET_TIMEOUT = 72 * 3600  # lien d'invitation ou de réinitialisation : 72 h
PORTAL_BASE_URL = env("PORTAL_BASE_URL", "http://localhost:3000")  # liens envoyés par email

# E-mail : affiché dans la console en développement, SMTP en production.
EMAIL_BACKEND = env("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", "localhost")
EMAIL_PORT = int(env("EMAIL_PORT", 587))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "Sanad <no-reply@localhost>")

# Clé Ed25519 (graine de 32 octets en base64) qui signe les attestations.
# En production, elle vient d'un coffre de clés ; jamais du dépôt.
ATTESTATION_SIGNING_KEY = env("ATTESTATION_SIGNING_KEY", "")
# Changement de clé : clés publiques (base64) des anciennes clés, séparées par des virgules. Les attestations
# qu'elles ont signées restent vérifiables (en ligne et dans l'app de contrôle, GET /api/verify/keys).
ATTESTATION_PREVIOUS_PUBLIC_KEYS = [k.strip() for k in env("ATTESTATION_PREVIOUS_PUBLIC_KEYS", "").split(",") if k.strip()]
ATTESTATION_VERIFY_BASE_URL = env("ATTESTATION_VERIFY_BASE_URL", "http://localhost:8000/v/")
ATTESTATION_NUMBER_PREFIX = env("ATTESTATION_NUMBER_PREFIX", "SN")
# Mention « SPÉCIMEN » du PDF : par compagnie (Insurer.partnership_signed, catalog/services.py), plus de réglage.
# Vraie vente (ni DEBUG ni DEMO_MODE, fixé au démarrage) : seules les formules d'une compagnie partenaire, au tarif
# officiel, sont proposées et payables. Développement et démonstration : tout le catalogue (primes « Indicatif »).
REAL_SALES = not DEBUG and not DEMO_MODE

# Fournisseurs de paiement actifs. "simulated" n'existe que hors production.
PAYMENT_PROVIDERS = [p for p in env("PAYMENT_PROVIDERS", "simulated").split(",") if p]
PAYMENT_CALLBACK_SECRETS = {
    "simulated": env("SIMULATED_CALLBACK_SECRET", DEV_SIMULATED_SECRET),
    "bankily": env("BANKILY_CALLBACK_SECRET", ""),
    "masrvi": env("MASRVI_CALLBACK_SECRET", ""),
    "sedad": env("SEDAD_CALLBACK_SECRET", ""),
}

# Plafond d'une transaction mobile money (MRU) ; 0 = pas de plafond. À renseigner avec les opérateurs.
PAYMENT_MAX_AMOUNT = int(env("PAYMENT_MAX_AMOUNT", 0))
# Convention de distribution, annexe 2 : reversement des primes aux compagnies sous 7 jours après l'arrêté du
# relevé (apps.settlements) ; réponse à une réclamation sous 15 jours (apps.complaints).
REMITTANCE_DAYS = int(env("REMITTANCE_DAYS", 7))
COMPLAINT_ANSWER_DAYS = int(env("COMPLAINT_ANSWER_DAYS", 15))
# Bouton « simuler la confirmation » : développement ou démonstration uniquement.
ENABLE_PAYMENT_SIMULATOR = (DEBUG or DEMO_MODE) and "simulated" in PAYMENT_PROVIDERS

# Vérification de l'identité numérique (eID Houwiyeti) auprès de l'ANRPTS, avec le seul NNI :
# "simulated" (DEBUG ou DEMO_MODE), "anrpts" quand l'adaptateur existera. Obligatoire en production.
IDENTITY_PROVIDER = env("IDENTITY_PROVIDER", "simulated" if DEBUG or DEMO_MODE else "")

# Lecture de la carte grise par Claude (vision). Sans clé, le bouton répond
# « lecture indisponible » et le client saisit les champs à la main.
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY", "")
REGISTRATION_SCAN_MODEL = env("REGISTRATION_SCAN_MODEL", "claude-opus-5-5")

NOTIFICATION_BACKEND = env("NOTIFICATION_BACKEND", "apps.notifications.backends.ConsoleBackend")

RENEWAL_REMINDER_DAYS = [30, 7, 1]

# Alerte à l'équipe : un compte qui consulte plus de NNI de voyageurs différents que cela en 24 h.
TRAVELER_CHECK_ALERT = int(env("TRAVELER_CHECK_ALERT", 30))

CELERY_BROKER_URL = env("REDIS_URL", "redis://localhost:6379/0")
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", True)
CELERY_TIMEZONE = TIME_ZONE

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = 31536000
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    _errors = production_errors(globals())
    if _errors:
        raise ImproperlyConfigured(
            "Configuration de production refusée (DJANGO_DEBUG=1 pour le développement local) :\n- "
            + "\n- ".join(_errors)
        )

# Surveillance des erreurs (Sentry) : seulement si SENTRY_DSN est défini ; aucune donnée personnelle.
SENTRY_DSN = env("SENTRY_DSN", "")
SENTRY_ENVIRONMENT = env("SENTRY_ENVIRONMENT", "development" if DEBUG else ("demo" if DEMO_MODE else "production"))
SENTRY_ENABLED = init_sentry(SENTRY_DSN, SENTRY_ENVIRONMENT)

# L'hébergeur interroge /api/health en interne (HTTP) : pas de redirection vers HTTPS pour elle.
SECURE_REDIRECT_EXEMPT = [r"^api/health$"]

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    # fontTools (sous-ensemble des polices du PDF) est très bavard au niveau INFO.
    "loggers": {"fontTools": {"level": "WARNING"}},
}
