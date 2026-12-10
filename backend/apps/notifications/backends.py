import logging
import re

from django.conf import settings

logger = logging.getLogger("notifications")

# Codes SMS, numéros de téléphone et liens (invitation, mot de passe, attestation) : jamais dans les journaux
# hors DEBUG, ni dans les erreurs d'envoi enregistrées.
_SECRETS = re.compile(r"https?://\S+|\+?\d{4,}")  # liens, codes et numéros de téléphone complets


def redact(text: str) -> str:
    return _SECRETS.sub(lambda m: "[lien masqué]" if m.group(0).startswith("http") else "••••••", text)


class ConsoleBackend:
    """Développement : écrit le message dans les logs au lieu de l'envoyer.

    Le code SMS n'apparaît en clair qu'en DEBUG (pour se connecter en local) ; sinon il est masqué.
    """

    def send(self, channel, to, body):
        logger.info("[%s → %s] %s", channel, to, body if settings.DEBUG else redact(body))
        return True


class MemoryBackend:
    """Tests : garde les messages en mémoire pour les inspecter."""

    outbox: list = []

    def send(self, channel, to, body):
        MemoryBackend.outbox.append({"channel": channel, "to": to, "body": body})
        return True


class DemoBackend:
    """Démo en ligne (DEMO_MODE seulement, config/production.py) : aucun SMS ne part, rien n'est journalisé.

    Les numéros de démonstration (DEMO_PHONE_PREFIX) reçoivent un code fixe, DEMO_OTP_CODE, donné aux
    personnes invitées (accounts.services.send_code) : ni le code ni le lien n'apparaissent nulle part.
    """

    def send(self, channel, to, body):
        logger.info("[démo] %s non envoyé (aucun envoi en démonstration)", channel)
        return True


class DemoEmailBackend:
    """E-mails de la démo en ligne (DEMO_MODE seulement) : aucun ne part (invitations, mots de passe oubliés),
    ni lien ni contenu dans les journaux. Les comptes démo se connectent avec DEMO_PASSWORD."""

    def __init__(self, fail_silently=False, **kwargs):
        self.fail_silently = fail_silently

    def open(self):
        return False

    def close(self):
        return None

    def send_messages(self, email_messages):
        messages = list(email_messages or [])
        if messages:
            logger.info("[démo] %d e-mail(s) non envoyé(s) (aucun envoi en démonstration)", len(messages))
        return len(messages)
