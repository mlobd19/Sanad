from django import forms
from django.contrib import admin
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from apps.audit.models import record
from apps.backoffice.ui import mru

from .logos import LOGO_MAX_BYTES, clear_logo, logo_url, read_logo, set_logo
from .models import Insurer, Product, TariffFactor


class TariffFactorInline(admin.TabularInline):
    model = TariffFactor
    extra = 0


def logo_preview(insurer, height=40):
    url = logo_url(insurer)
    if not url:
        return "—"
    return format_html('<img src="{}" alt="" style="height:{}px;max-width:160px;object-fit:contain">', url, height)


class InsurerAdminForm(forms.ModelForm):
    """Logo déposé dans la base (catalog/logos.py) : il survit aux redémarrages d'un disque éphémère."""

    logo_upload = forms.FileField(
        required=False, label=_("nouveau logo"),
        help_text=_("Fichier officiel fourni par la compagnie : PNG, JPEG, WebP ou SVG, 512 Ko au plus. "
                    "Enregistré dans la base."))
    logo_remove = forms.BooleanField(required=False, label=_("retirer le logo"))

    class Meta:
        model = Insurer
        exclude = ["logo"]

    def clean_logo_upload(self):
        upload = self.cleaned_data.get("logo_upload")
        if upload:
            if upload.size > LOGO_MAX_BYTES:
                raise forms.ValidationError(_("Logo trop lourd : 512 Ko au plus."))
            self.logo_data = upload.read()
            read_logo(self.logo_data)  # type vérifié sur le contenu (ValidationError affichée sous le champ)
        return upload


@admin.register(Insurer)
class InsurerAdmin(admin.ModelAdmin):
    form = InsurerAdminForm
    list_display = ("name", "logo_thumb", "legal_name", "partnership_signed", "integration", "rate_display",
                    "auto_validate", "is_active")
    prepopulated_fields = {"slug": ("name",)}
    readonly_fields = ("logo_large",)
    fields = ("name", "legal_name", "slug", "logo_large", "logo_upload", "logo_remove", "contact_email",
              "assistance_phone", "partnership_signed", "integration", "commission_rate", "auto_validate", "is_active")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if "partnership_signed" in form.changed_data or (not change and obj.partnership_signed):
            record("insurer.partnership_changed", obj, actor=request.user, signed=obj.partnership_signed)
        if getattr(form, "logo_data", None):
            set_logo(obj, form.logo_data, actor=request.user)  # audit « insurer.logo_updated »
        elif form.cleaned_data.get("logo_remove") and obj.logo_type:
            clear_logo(obj, actor=request.user)

    @admin.display(description=_("taux de commission"), ordering="commission_rate")
    def rate_display(self, obj):
        return f"{obj.commission_rate * 100:.2f}".rstrip("0").rstrip(".") + " %"

    @admin.display(description=_("logo"))
    def logo_thumb(self, obj):
        return logo_preview(obj, 28)

    @admin.display(description=_("aperçu"))
    def logo_large(self, obj):
        return logo_preview(obj, 80)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "insurer", "branch", "premium_display", "tariff_version", "is_indicative", "is_active")
    list_filter = ("insurer", "branch", "is_indicative", "is_active")
    inlines = [TariffFactorInline]

    @admin.display(description=_("prime de base"), ordering="base_premium")
    def premium_display(self, obj):
        return mru(obj.base_premium)
