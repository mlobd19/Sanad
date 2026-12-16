"""Back-office : relevés de reversement aux compagnies et virements faits (convention, article 6)."""
from datetime import date, timedelta

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from apps.audit.models import record
from apps.backoffice.ui import mru, pill

from . import services
from .models import Remittance, SettlementLine, Statement

STATUS_TONES = {"to_pay": "warn", "partial": "warn", "paid": "ok"}


def last_sunday(today: date) -> date:
    """Date d'arrêt proposée : le dernier dimanche passé (relevé de la semaine écoulée)."""
    return today - timedelta(days=(today.weekday() + 1) or 7)


class RemittanceInline(admin.TabularInline):
    model = Remittance
    extra = 0
    can_delete = False
    fields = ("paid_on", "amount", "reference", "note", "recorded_by", "created_at")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class LineInline(admin.TabularInline):
    model = SettlementLine
    extra = 0
    can_delete = False
    fields = ("booked_on", "kind", "policy", "premium", "commission")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Statement)
class StatementAdmin(admin.ModelAdmin):
    list_display = ("number", "insurer", "period_display", "contracts", "net_display", "remitted_display",
                    "due_display", "status_display")
    list_filter = ("status", "insurer")
    search_fields = ("number",)
    readonly_fields = ("number", "insurer", "period_start", "period_end", "contracts", "premiums", "commission",
                       "refunds", "refund_commission", "net", "remitted", "status", "due_on", "issued_at",
                       "issued_by")
    inlines = [LineInline, RemittanceInline]
    change_list_template = "admin/settlements/statement/change_list.html"
    change_form_template = "admin/settlements/statement/change_form.html"

    def has_add_permission(self, request):
        return False  # un relevé s'établit avec « Établir les relevés », jamais à la main

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description=_("période"), ordering="period_end")
    def period_display(self, s):
        return f"{s.period_start:%d/%m/%Y} → {s.period_end:%d/%m/%Y}"

    @admin.display(description=_("à reverser"), ordering="net")
    def net_display(self, s):
        return format_html('<span class="sn-mono">{}</span>', mru(s.net))

    @admin.display(description=_("reversé"), ordering="remitted")
    def remitted_display(self, s):
        return format_html('<span class="sn-mono">{}</span>', mru(s.remitted))

    @admin.display(description=_("échéance"), ordering="due_on")
    def due_display(self, s):
        late = s.status != Statement.Status.PAID and s.due_on < timezone.localdate()
        text = f"{s.due_on:%d/%m/%Y}"
        return pill("bad", gettext("%(date)s · en retard") % {"date": text}, "bad") if late else text

    @admin.display(description=_("statut"), ordering="status")
    def status_display(self, s):
        return pill(s.status, s.get_status_display(), STATUS_TONES[s.status])

    def get_urls(self):
        return [
            path("issue/", self.admin_site.admin_view(self.issue_view), name="settlements_statement_issue"),
            path("<int:pk>/remittance/", self.admin_site.admin_view(self.remittance_view),
                 name="settlements_statement_remittance"),
            path("<int:pk>/csv/", self.admin_site.admin_view(self.csv_view), name="settlements_statement_csv"),
            *super().get_urls(),
        ]

    def changelist_view(self, request, extra_context=None):
        pending = services.totals(services.unsettled())
        return super().changelist_view(request, {**(extra_context or {}), "pending": pending,
                                                 "pending_net": mru(pending["net"])})

    def issue_view(self, request):
        """Établir les relevés : une date d'arrêt, un relevé par compagnie qui a un solde positif."""
        if not self.has_change_permission(request):
            raise PermissionDenied
        today = timezone.localdate()
        error, value = "", request.POST.get("cutoff") or last_sunday(today).isoformat()
        if request.method == "POST":
            try:
                cutoff = date.fromisoformat(value)
                issued, carried = services.issue_statements(cutoff, actor=request.user)
            except ValueError:
                error = gettext("Date invalide.")
            except ValidationError as exc:
                error = exc.messages[0]
            else:
                if issued:
                    self.message_user(request, gettext("%(n)s relevé(s) établi(s).") % {"n": len(issued)},
                                      messages.SUCCESS)
                else:
                    self.message_user(request, gettext("Aucun relevé à établir à cette date."), messages.INFO)
                for insurer in carried:
                    self.message_user(request, gettext(
                        "%(insurer)s : solde négatif ou nul (remboursements), reporté sur le prochain relevé.")
                        % {"insurer": insurer.name}, messages.WARNING)
                return HttpResponseRedirect(reverse("admin:settlements_statement_changelist"))
        pending = services.totals(services.unsettled())
        return TemplateResponse(request, "admin/settlements/statement/issue.html", {
            **self.admin_site.each_context(request), "opts": self.model._meta,
            "title": gettext("Établir les relevés de reversement"), "cutoff": value, "max": (today - timedelta(days=1)).isoformat(),
            "error": error, "pending": pending, "pending_net": mru(pending["net"]),
        })

    def remittance_view(self, request, pk):
        """Enregistrer un virement fait à la compagnie pour ce relevé."""
        statement = get_object_or_404(Statement, pk=pk)
        if not self.has_change_permission(request, statement):
            raise PermissionDenied
        today = timezone.localdate()
        form = {"amount": request.POST.get("amount") or str(statement.remaining),
                "paid_on": request.POST.get("paid_on") or today.isoformat(),
                "reference": request.POST.get("reference", ""), "note": request.POST.get("note", "")}
        error = ""
        if request.method == "POST":
            try:
                services.record_remittance(statement, amount=int(form["amount"]),
                                           paid_on=date.fromisoformat(form["paid_on"]),
                                           reference=form["reference"], note=form["note"], actor=request.user)
            except ValueError:
                error = gettext("Montant ou date invalide.")
            except ValidationError as exc:
                error = exc.messages[0]
            else:
                self.message_user(request, gettext("Virement enregistré."), messages.SUCCESS)
                return HttpResponseRedirect(reverse("admin:settlements_statement_change", args=[pk]))
        return TemplateResponse(request, "admin/settlements/statement/remittance.html", {
            **self.admin_site.each_context(request), "opts": self.model._meta, "original": statement,
            "title": gettext("Virement pour le relevé %(number)s") % {"number": statement.number},
            "statement": statement, "remaining": mru(statement.remaining), "form": form, "error": error,
            "max": today.isoformat(),
        })

    def csv_view(self, request, pk):
        statement = get_object_or_404(Statement, pk=pk)
        if not self.has_view_permission(request, statement):
            raise PermissionDenied
        record("settlement.statement_downloaded", statement, actor=request.user, backoffice=True)
        response = HttpResponse(services.statement_csv(statement), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="releve-{statement.number}.csv"'
        return response


@admin.register(SettlementLine)
class SettlementLineAdmin(admin.ModelAdmin):
    """Lignes inscrites par les parcours (acceptation, remboursement) : consultables, jamais saisies."""

    list_display = ("booked_on", "insurer", "kind", "policy", "premium_display", "commission_display", "statement")
    list_filter = ("kind", "insurer", ("statement", admin.EmptyFieldListFilter))
    readonly_fields = ("insurer", "policy", "kind", "booked_on", "premium", "commission", "refund", "statement",
                       "created_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description=_("prime"), ordering="premium")
    def premium_display(self, line):
        return format_html('<span class="sn-mono">{}</span>', mru(line.premium))

    @admin.display(description=_("commission"), ordering="commission")
    def commission_display(self, line):
        return format_html('<span class="sn-mono">{}</span>', mru(line.commission))
