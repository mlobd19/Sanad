"""App client : réclamations du particulier (dépôt, suivi, réponse)."""
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.policies.api import IsCustomer

from . import services
from .models import Complaint


class ComplaintSerializer(serializers.ModelSerializer):
    insurer = serializers.CharField(source="insurer.name", default=None, read_only=True)
    policy_id = serializers.IntegerField(source="policy.id", default=None, read_only=True)
    policy_reference = serializers.CharField(source="policy.asset.reference", default=None, read_only=True)
    policy_branch = serializers.CharField(source="policy.product.branch", default=None, read_only=True)
    due_on = serializers.DateField(read_only=True)

    class Meta:
        model = Complaint
        fields = ["id", "reference", "received_on", "category", "party", "insurer", "policy_id", "policy_reference",
                  "policy_branch", "summary", "status", "answer", "answered_on", "due_on"]


class ComplaintListView(APIView):
    """GET : réclamations du client ; POST : nouvelle réclamation (objet, contrat facultatif, texte)."""

    permission_classes = [IsCustomer]
    throttle_scope = "complaint"

    def get_throttles(self):
        return super().get_throttles() if self.request.method == "POST" else []  # seul le dépôt est limité

    def get(self, request):
        complaints = (Complaint.objects.filter(customer=request.user)
                      .select_related("insurer", "policy__asset", "policy__product"))
        return Response(ComplaintSerializer(complaints, many=True).data)

    def post(self, request):
        try:
            complaint = services.file_by_customer(
                request.user, category=request.data.get("category", ""), summary=request.data.get("summary", ""),
                policy_id=request.data.get("policy"))
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0], "code": exc.error_list[0].code or "invalid"}, status=400)
        return Response(ComplaintSerializer(complaint).data, status=status.HTTP_201_CREATED)
