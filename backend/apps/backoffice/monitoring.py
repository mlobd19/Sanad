"""Alertes à l'équipe (toutes les 15 min, Celery) : paiements bloqués, montants encaissés incohérents, messages
en échec et comptes qui consultent beaucoup de NNI de voyageurs.

Chaque passage ne signale que ce qui est apparu depuis le précédent : un paiement l'est une fois,
quand il dépasse 1 h d'attente ; un échec d'envoi l'est une fois, dans les 15 min qui suivent ; un compte
l'est quand il dépasse TRAVELER_CHECK_ALERT NNI de voyageurs différents sur 24 h glissantes.
Destinataires : les membres actifs du groupe « Équipe Sanad » qui ont un e-mail.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Count
from django.utils import timezone

from .permissions import STAFF_GROUP

logger = logging.getLogger("monitoring")

CHECK_EVERY = timedelta(minutes=15)
PAYMENT_STUCK_AFTER = timedelta(hours=1)
TRAVELER_CHECK_WINDOW = timedelta(hours=24)


def team_emails() -> list[str]:
    from apps.accounts.models import User

    return sorted(set(
        User.objects.filter(groups__name=STAFF_GROUP, is_active=True, is_staff=True)
        .exclude(email__isnull=True).exclude(email="").values_list("email", flat=True)
    ))


def collect_alerts(now=None) -> list[str]:
    """Lignes d'alerte pour la fenêtre des 15 dernières minutes (vide = rien à signaler)."""
    from apps.notifications.models import NotificationFailure
    from apps.payments.models import Payment

    now = now or timezone.now()
    lines = []
    stuck = Payment.objects.filter(status=Payment.Status.PENDING, created_at__lte=now - PAYMENT_STUCK_AFTER,
                                   created_at__gt=now - PAYMENT_STUCK_AFTER - CHECK_EVERY)
    for payment in stuck.order_by("created_at"):
        lines.append(f"Paiement en attente depuis plus d'1 h : {payment.provider} · {payment.amount} MRU · "
                     f"réf. {payment.external_ref or payment.pk}")
    lines += _amount_mismatch_alerts(now)
    failures = NotificationFailure.objects.filter(created_at__gt=now - CHECK_EVERY)
    if failures.exists():
        by_channel = {}
        for failure in failures:
            by_channel[failure.channel] = by_channel.get(failure.channel, 0) + 1
        detail = ", ".join(f"{n} {channel}" for channel, n in sorted(by_channel.items()))
        lines.append(f"Envois en échec dans les 15 dernières minutes : {detail} "
                     "(back-office › Technique › Envois en échec).")
    lines += _traveler_check_alerts(now)
    return lines


def _amount_mismatch_alerts(now) -> list[str]:
    """Montant encaissé ≠ montant demandé (payments/services.py) : rendu automatiquement, mais l'équipe vérifie
    avec l'opérateur, surtout si le remboursement a échoué. Chaque cas est signalé une fois."""
    from apps.audit.models import AuditEvent
    from apps.payments.models import Payment

    events = AuditEvent.objects.filter(action="payment.amount_mismatch", created_at__lte=now,
                                       created_at__gt=now - CHECK_EVERY).order_by("created_at")
    lines = []
    for event in events:
        payment = Payment.objects.filter(pk=event.object_id).first()
        refund = {"done": "remboursé", "failed": "REMBOURSEMENT EN ÉCHEC, à reprendre à la main"}.get(
            event.data.get("refund_status"), "rien à rembourser")
        lines.append(f"Montant incohérent : {event.data.get('received')} MRU reçus au lieu de "
                     f"{event.data.get('expected')} MRU · {payment.provider if payment else '?'} · "
                     f"réf. {(payment.external_ref or payment.pk) if payment else event.object_id} · {refund}.")
    return lines


def _heavy_traveler_checkers(until) -> set[int]:
    """Comptes qui ont consulté plus de TRAVELER_CHECK_ALERT NNI de voyageurs différents dans les 24 h avant `until`."""
    from apps.accounts.models import IdentityCheck

    return set(
        IdentityCheck.objects.filter(purpose=IdentityCheck.Purpose.TRAVELER, created_at__lte=until,
                                     created_at__gt=until - TRAVELER_CHECK_WINDOW)
        .order_by().values("user").annotate(nnis=Count("nni", distinct=True))
        .filter(nnis__gt=settings.TRAVELER_CHECK_ALERT).values_list("user", flat=True)
    )


def _traveler_check_alerts(now) -> list[str]:
    """Un compte est signalé une fois, au passage où il franchit le seuil (pas à chaque passage suivant)."""
    from apps.accounts.models import User
    from apps.accounts.services import mask_phone

    if settings.TRAVELER_CHECK_ALERT <= 0:
        return []
    crossed = _heavy_traveler_checkers(now) - _heavy_traveler_checkers(now - CHECK_EVERY)
    return [f"Compte #{user.pk} ({mask_phone(user.phone)}) : plus de {settings.TRAVELER_CHECK_ALERT} NNI de "
            "voyageurs différents consultés en 24 h (back-office › Clients, vérifications d'identité)."
            for user in User.objects.filter(pk__in=crossed).order_by("pk")]


def alert_team(now=None) -> int:
    """Envoie l'alerte par e-mail ; renvoie le nombre de lignes signalées."""
    lines = collect_alerts(now)
    if not lines:
        return 0
    recipients = team_emails()
    if not recipients:
        logger.error("Alerte sans destinataire (aucun membre de « %s » avec un e-mail) : %s", STAFF_GROUP, lines)
        return len(lines)
    body = "Bonjour,\n\nÀ vérifier dans le back-office de Sanad :\n\n" + "\n".join(f"- {line}" for line in lines)
    send_mail(f"[{settings.PLATFORM_NAME}] {len(lines)} alerte(s) à vérifier", body,
              settings.DEFAULT_FROM_EMAIL, recipients)
    return len(lines)
