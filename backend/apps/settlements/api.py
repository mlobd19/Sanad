"""Portail assureur : reversements de la compagnie de l'agent (relevés, détail par contrat, suivi mensuel)."""
from django.http import Http404, HttpResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.models import record
from apps.policies.api import IsInsurerAgent, django_errors

from . import services
from .models import Statement


def statement_data(statement: Statement, lines: bool = False) -> dict:
    data = {
        "id": statement.pk, "number": statement.number, "period_start": statement.period_start,
        "period_end": statement.period_end, "contracts": statement.contracts, "premiums": statement.premiums,
        "commission": statement.commission, "refunds": statement.refunds,
        "refund_commission": statement.refund_commission, "net": statement.net, "remitted": statement.remitted,
        "remaining": statement.remaining, "status": statement.status, "due_on": statement.due_on,
        "remittances": [{"amount": r.amount, "paid_on": r.paid_on, "reference": r.reference}
                        for r in statement.remittances.all()],
    }
    if lines:
        data["lines"] = services.line_rows(statement.lines.all())
    return data


class InsurerSettlementsView(APIView):
    permission_classes = [IsInsurerAgent]

    @django_errors
    def get(self, request):
        data = services.insurer_settlements(request.user)
        return Response({
            "indicative": data["indicative"], "remittance_days": data["remittance_days"], "pending": data["pending"],
            "statements": [statement_data(s) for s in data["statements"]], "months": data["months"],
        })


class InsurerStatementView(APIView):
    permission_classes = [IsInsurerAgent]

    @django_errors
    def get(self, request, pk):
        try:
            statement = services.insurer_statement(request.user, pk)
        except Statement.DoesNotExist:
            raise Http404 from None
        return Response(statement_data(statement, lines=True))


class InsurerStatementCsvView(APIView):
    """Détail du relevé (article 6 : numéro, souscripteur, produit, prime, commission), à ouvrir dans Excel."""

    permission_classes = [IsInsurerAgent]

    @django_errors
    def get(self, request, pk):
        try:
            statement = services.insurer_statement(request.user, pk)
        except Statement.DoesNotExist:
            raise Http404 from None
        record("settlement.statement_downloaded", statement, actor=request.user)
        response = HttpResponse(services.statement_csv(statement), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="releve-{statement.number}.csv"'
        return response
