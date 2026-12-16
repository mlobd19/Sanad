"""Back-office : registre des réclamations (saisie par l'équipe, réponse avec texte obligatoire)."""
from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from apps.backoffice.actions import reason_page
from apps.backoffice.ui import pill

from . import services
from .models import Complaint


class ComplaintForm(forms.ModelForm):
    class Meta:
        model = Complaint
        fields = ("received_on", "channel", "category", "policy", "insurer", "customer", "company", "summary")

    def clean(self):
        cleaned = super().clean()
        if not self.errors:
            for name, value in cleaned.items():  # l'instance n'est remplie qu'après clean()
                setattr(self.instance, name, value)
            try:
                services.prepare(self.instance)  # partie responsable, compagnie reprise de la police
            except ValidationError as exc:
                raise forms.ValidationError(exc.messages[0]) from None
        return cleaned


@admin.register(Complaint)
class ComplaintAdmin(admin.ModelAdmin):
    form = ComplaintForm
    list_display = ("reference", "received_on", "category", "party", "insurer", "channel", "due_display",
                    "status_display")
    list_filter = ("status", "party", "category", "channel", "insurer")
    search_fields = ("reference", "summary", "customer__phone", "company__legal_name")
    raw_id_fields = ("policy", "customer", "company")
    actions = ["answer"]

    def has_delete_permission(self, request, obj=None):
        return False  # le registre se garde en entier (reporting à la BCM)

    def get_readonly_fields(self, request, obj=None):
        info = ("reference", "party", "status", "answer", "answered_on", "created_by", "created_at")
        if obj is None:
            return ()
        return info + ComplaintForm.Meta.fields  # une réclamation enregistrée ne se réécrit pas

    def get_fields(self, request, obj=None):
        if obj is None:
            return ComplaintForm.Meta.fields
        return ("reference", "status", *ComplaintForm.Meta.fields[:3], "party", *ComplaintForm.Meta.fields[3:],
                "answer", "answered_on", "created_by", "created_at")

    def save_model(self, request, obj, form, change):
        if change:
            return
        services.register(obj, request.user)

    @admin.display(description=_("répondre avant le"))
    def due_display(self, c):
        text = f"{c.due_on:%d/%m/%Y}"
        if c.status == Complaint.Status.OPEN and c.due_on < timezone.localdate():
            return pill("bad", gettext("%(date)s · en retard") % {"date": text}, "bad")
        return text

    @admin.display(description=_("statut"), ordering="status")
    def status_display(self, c):
        return pill(c.status, c.get_status_display(), "warn" if c.status == Complaint.Status.OPEN else "ok")

    @admin.action(description=_("Répondre…"))
    def answer(self, request, queryset):
        return reason_page(
            request, self, objects=list(queryset.filter(status=Complaint.Status.OPEN)), action="answer",
            title=gettext("Répondre à la réclamation"),
            intro=gettext("Réponse apportée au réclamant, par Sanad ou par la compagnie (article 9 de la "
                          "convention). Elle est gardée au registre et comptée dans le reporting."),
            label=gettext("Réponse (obligatoire)"), submit=gettext("Enregistrer la réponse"), danger=False,
            apply=lambda complaint, text: services.answer(complaint, request.user, text),
            done_message=gettext("%(n)s réclamation(s) répondue(s)."),
        )
