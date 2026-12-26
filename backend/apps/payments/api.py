import json

from django.conf import settings
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.policies.api import IsCustomer, django_errors
from apps.policies.models import Policy

from .models import Payment
from .providers import InvalidCallback, SimulatedProvider, available_providers, simulator_mode
from .services import CALLBACK_MAX_BYTES, CallbackTooLarge, handle_callback, initiate_payment


class ProviderListView(APIView):
    def get(self, request):
        return Response(available_providers())


class PayPolicyView(APIView):
    permission_classes = [IsCustomer]

    @django_errors
    def post(self, request, policy_id):
        policy = get_object_or_404(Policy, pk=policy_id, customer=request.user)
        payment, instructions = initiate_payment(
            request.user, policy, request.data.get("provider", ""), request.data.get("payer_phone", "")
        )
        return Response(
            {"payment_id": str(payment.id), "reference": payment.external_ref, "amount": payment.amount,
             "instructions": instructions, "simulator": simulator_mode(payment)},
            status=201,
        )


class CallbackView(APIView):
    """Appelé par l'opérateur. Authentifié par signature HMAC, pas par session. Public : limité par adresse IP
    (PAYMENT_CALLBACK_THROTTLE_RATE), contenu plafonné (CALLBACK_MAX_BYTES)."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "payment_callback"

    def post(self, request, provider):
        try:
            announced = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            announced = 0
        if announced > CALLBACK_MAX_BYTES:  # refusé avant de lire le contenu, sans trace
            return Response({"detail": "Callback refusé.", "code": "callback_refused"}, status=413)
        try:
            outcome = handle_callback(provider, request.body, request.headers)
        except CallbackTooLarge:
            return Response({"detail": "Callback refusé.", "code": "callback_refused"}, status=413)
        except (KeyError, InvalidCallback):
            return Response({"detail": "Callback refusé.", "code": "callback_refused"}, status=400)
        return Response({"outcome": outcome})


class SimulateConfirmView(APIView):
    """Développement et démonstration : joue le rôle de l'opérateur et confirme un paiement simulé (simulateur,
    ou Bankily / Masrvi / Sedad en DEMO_MODE). Jamais un vrai paiement."""

    def post(self, request, payment_id):
        if not settings.ENABLE_PAYMENT_SIMULATOR:
            raise Http404
        mine = Q(policy__customer=request.user) | Q(order__company__memberships__user=request.user)
        payment = get_object_or_404(Payment.objects.filter(mine).distinct(), pk=payment_id)
        if not simulator_mode(payment):
            raise Http404
        body = json.dumps({"reference": payment.external_ref, "status": "success", "amount": payment.amount}).encode()
        outcome = handle_callback(payment.provider, body, {"X-Signature": SimulatedProvider.sign(body)})
        return Response({"outcome": outcome})
