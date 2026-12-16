"""Site d'administration de Sanad : connexion en deux étapes (mot de passe puis code de
l'application d'authentification ; code SMS en DEBUG seulement), accueil « À traiter » et menu par métier."""
import time
from datetime import timedelta

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import REDIRECT_FIELD_NAME
from django.contrib.auth import login as auth_login
from django.contrib.auth.views import LoginView
from django.db.models import Count, Q, Sum
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import NoReverseMatch, path, reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache

from .ui import mru

# Menu : sections métier → modèles (app_label.ModelName), dans l'ordre d'affichage.
SECTIONS = [
    ("clients", _("Clients"), ["accounts.User", "accounts.IdentitySelfie"]),
    ("companies", _("Entreprises"), ["companies.Company"]),
    ("contracts", _("Contrats"), ["policies.Policy", "policies.Order", "attestations.Attestation", "policies.Claim",
                                  "complaints.Complaint", "policies.InsuredAsset"]),
    ("money", _("Paiements"), ["payments.Payment", "payments.Refund", "settlements.Statement", "policies.Commission",
                               "settlements.SettlementLine"]),
    ("catalog", _("Catalogue"), ["catalog.Insurer", "catalog.Product"]),
    ("technical", _("Technique"), ["audit.AuditEvent", "notifications.NotificationFailure", "payments.CallbackLog",
                                   "policies.Quote", "auth.Group", "accounts.AuthToken"]),
]


# Connexion en attente du second facteur : {"user": pk, "at": début, "next": page demandée, "method": …}.
PENDING_LOGIN = "sn_backoffice_login"
RESEND_DELAY = 60  # secondes entre deux envois de code SMS (DEBUG)
TOTP_PENDING_SECONDS = 15 * 60  # temps laissé pour scanner le QR code ou saisir le code
TOTP_MAX_TRIES = 5  # codes faux avant de devoir ressaisir le mot de passe


class PasswordThenSecondFactorLoginView(LoginView):
    """1re étape : téléphone et mot de passe corrects → second facteur, pas encore de session ouverte."""

    def form_valid(self, form):
        from apps.accounts.totp import second_factor

        method = second_factor()
        if method == "off":  # DEBUG seulement (refusé en production)
            return super().form_valid(form)
        user = form.get_user()
        pending = {"user": user.pk, "at": int(time.time()), "next": self.get_success_url(), "method": method}
        if method == "sms":  # DEBUG seulement : code affiché dans la console du backend
            from apps.accounts.services import OtpRateLimited, staff_send_code

            try:
                staff_send_code(user)
            except OtpRateLimited:
                form.add_error(None, gettext("Trop de codes demandés pour ce numéro. Réessayez dans une heure."))
                return self.form_invalid(form)
            self.request.session[PENDING_LOGIN] = pending
            return HttpResponseRedirect(reverse("admin:login_code"))
        self.request.session[PENDING_LOGIN] = {**pending, "tries": 0}
        return HttpResponseRedirect(reverse("admin:login_totp"))


class SanadAdminSite(admin.AdminSite):
    site_header = _("Sanad · back-office")
    site_title = _("Sanad · back-office")
    index_title = _("Tableau de bord")
    index_template = "admin/sanad_index.html"
    login_template = "admin/sanad_login.html"  # connexion Django + lien « Retour à Sanad »
    enable_nav_sidebar = False  # l'accueil et le fil d'Ariane suffisent : toute la largeur pour les tableaux

    # --- Connexion : mot de passe, puis application d'authentification ---------------------

    def get_urls(self):
        return [
            path("login/totp/", self.login_totp, name="login_totp"),
            path("login/code/", self.login_code, name="login_code"),
            path("reporting/bcm/", self.admin_view(self.bcm_report), name="reporting_bcm"),
            *super().get_urls(),
        ]

    @method_decorator(never_cache)
    def login(self, request, extra_context=None):
        """Comme AdminSite.login, avec une 2e étape (PasswordThenSecondFactorLoginView)."""
        if request.method == "GET" and self.has_permission(request):
            return HttpResponseRedirect(reverse("admin:index", current_app=self.name))
        from django.contrib.admin.forms import AdminAuthenticationForm

        context = {**self.each_context(request), "title": gettext("Connexion"), "subtitle": None,
                   "app_path": request.get_full_path(), "username": request.user.get_username()}
        if REDIRECT_FIELD_NAME not in request.GET and REDIRECT_FIELD_NAME not in request.POST:
            context[REDIRECT_FIELD_NAME] = reverse("admin:index", current_app=self.name)
        context.update(extra_context or {})
        request.current_app = self.name
        return PasswordThenSecondFactorLoginView.as_view(
            extra_context=context, authentication_form=self.login_form or AdminAuthenticationForm,
            template_name=self.login_template or "admin/login.html",
        )(request)

    @method_decorator(never_cache)
    def logout(self, request, extra_context=None):
        """Déconnexion : retour à l'accueil de Sanad (lien « Espace admin »), pas la page générique de Django."""
        from django.contrib.auth.views import LogoutView

        request.current_app = self.name
        return LogoutView.as_view(next_page="/")(request)

    def _pending_user(self, request, method: str, max_age: int):
        """Équipier en cours de connexion (mot de passe déjà vérifié), ou None s'il faut recommencer."""
        from apps.accounts.models import User

        pending = request.session.get(PENDING_LOGIN)
        if not pending or pending.get("method") != method or time.time() - pending["at"] > max_age:
            return pending, None
        return pending, User.objects.filter(pk=pending["user"], is_active=True, is_staff=True).first()

    def _finish_login(self, request, user, pending):
        request.session.pop(PENDING_LOGIN, None)
        auth_login(request, user, backend="apps.accounts.backends.PhonePasswordBackend")
        return HttpResponseRedirect(pending.get("next") or reverse("admin:index", current_app=self.name))

    @method_decorator(never_cache)
    def login_totp(self, request):
        """2e étape : code de l'application d'authentification ; au premier accès, QR code à scanner."""
        from apps.accounts import totp
        from apps.audit.models import record

        pending, user = self._pending_user(request, "totp", TOTP_PENDING_SECONDS)
        if user is None:
            request.session.pop(PENDING_LOGIN, None)
            return HttpResponseRedirect(reverse("admin:login", current_app=self.name))

        enrolled = totp.is_enrolled(user)
        error = ""
        if request.method == "POST":
            if totp.verify(user, request.POST.get("code", "")):
                record("user.login", user, actor=user, method="password+totp", backoffice=True)
                return self._finish_login(request, user, pending)
            tries = pending.get("tries", 0) + 1
            record("user.login_failed", user, step="totp", backoffice=True)
            if tries >= TOTP_MAX_TRIES:
                request.session.pop(PENDING_LOGIN, None)
                return HttpResponseRedirect(reverse("admin:login", current_app=self.name))
            request.session[PENDING_LOGIN] = {**pending, "tries": tries}
            error = gettext("Code incorrect. Vérifiez l'heure de votre téléphone et saisissez le code affiché.")

        context = {**self.each_context(request), "title": gettext("Application d'authentification"),
                   "subtitle": None, "enrolled": enrolled, "error": error}
        if not enrolled:
            device = totp.start_enrollment(user)
            context.update(qr=totp.qr_data_uri(totp.provisioning_uri(device)), secret=device.secret)
        request.current_app = self.name
        return TemplateResponse(request, "admin/sanad_login_totp.html", context)

    @method_decorator(never_cache)
    def login_code(self, request):
        """2e étape en DEBUG seulement : code reçu par SMS (console). Renvoi possible après une minute."""
        from apps.accounts.services import LoginError, OtpRateLimited, mask_phone, staff_send_code, staff_verify_code

        pending, user = self._pending_user(request, "sms", settings.OTP_TTL_SECONDS * 3)
        if user is None:
            request.session.pop(PENDING_LOGIN, None)
            return HttpResponseRedirect(reverse("admin:login", current_app=self.name))

        error = notice = ""
        if request.method == "POST" and "resend" in request.POST:
            wait = RESEND_DELAY - int(time.time() - pending["at"])
            if wait > 0:
                error = gettext("Patientez %(n)s secondes avant de demander un nouveau code.") % {"n": wait}
            else:
                try:
                    staff_send_code(user)
                except OtpRateLimited:
                    error = gettext("Trop de codes demandés pour ce numéro. Réessayez dans une heure.")
                else:
                    request.session[PENDING_LOGIN] = {**pending, "at": int(time.time())}
                    notice = gettext("Nouveau code envoyé.")
        elif request.method == "POST":
            try:
                user = staff_verify_code(user.pk, request.POST.get("code", ""))
            except LoginError:
                error = gettext("Code incorrect ou expiré. Vérifiez le SMS ou demandez un nouveau code.")
            else:
                return self._finish_login(request, user, pending)

        request.current_app = self.name
        return TemplateResponse(request, "admin/sanad_login_code.html", {
            **self.each_context(request), "title": gettext("Code de connexion"), "subtitle": None,
            "phone": mask_phone(user.phone), "error": error, "notice": notice,
        })

    def bcm_report(self, request):
        """Reporting à la Banque Centrale : archive ZIP (contrats, primes, sinistres, réclamations) d'une période."""
        from datetime import date

        from django.core.exceptions import PermissionDenied
        from django.http import HttpResponse

        from apps.audit.models import record

        from . import reporting

        if not (request.user.is_superuser or request.user.has_perm("policies.view_policy")):
            raise PermissionDenied
        today = timezone.localdate()
        first = today.replace(day=1)
        last_month_end = first - timedelta(days=1)
        values = {"start": request.POST.get("start") or last_month_end.replace(day=1).isoformat(),
                  "end": request.POST.get("end") or last_month_end.isoformat()}
        error = ""
        if request.method == "POST":
            try:
                start, end = date.fromisoformat(values["start"]), date.fromisoformat(values["end"])
            except ValueError:
                error = gettext("Date invalide.")
            else:
                if start > end:
                    error = gettext("La date de début doit précéder la date de fin.")
                elif end >= today:
                    error = gettext("La période doit être terminée (au plus tard hier).")
                else:
                    record("reporting.bcm_exported", request.user, actor=request.user, start=start.isoformat(),
                           end=end.isoformat())
                    response = HttpResponse(reporting.bcm_zip(start, end), content_type="application/zip")
                    response["Content-Disposition"] = f'attachment; filename="{reporting.filename(start, end)}"'
                    return response
        request.current_app = self.name
        return TemplateResponse(request, "admin/sanad_reporting_bcm.html", {
            **self.each_context(request), "title": gettext("Reporting à la Banque Centrale"), "subtitle": None,
            "values": values, "max": (today - timedelta(days=1)).isoformat(), "error": error,
        })

    def get_app_list(self, request, app_label=None):
        apps = super().get_app_list(request, app_label)
        if app_label:  # page d'une app Django : on garde le comportement standard
            return apps
        models = {f"{a['app_label']}.{m['object_name']}": m for a in apps for m in a["models"]}
        sections, placed = [], set()
        for key, name, wanted in SECTIONS:
            items = [models[w] for w in wanted if w in models]
            placed.update(w for w in wanted if w in models)
            if items:
                sections.append({"name": name, "app_label": f"sn-{key}", "app_url": items[0]["admin_url"],
                                 "has_module_perms": True, "models": items, "section": key})
        rest = [m for k, m in models.items() if k not in placed]
        if rest:  # tout modèle oublié reste accessible
            sections.append({"name": _("Autres"), "app_label": "sn-other", "app_url": rest[0]["admin_url"],
                             "has_module_perms": True, "models": rest, "section": "other"})
        return sections

    def index(self, request, extra_context=None):
        extra_context = {**(extra_context or {}), "todo": self._todo(), "today": self._today()}
        return super().index(request, extra_context)

    # --- Accueil -----------------------------------------------------------------------

    @staticmethod
    def _url(name: str, query: str = "") -> str:
        try:
            return reverse(f"admin:{name}") + (f"?{query}" if query else "")
        except NoReverseMatch:
            return ""

    def _todo(self) -> list[dict]:
        from apps.accounts.models import IdentitySelfie
        from apps.companies.models import Company
        from apps.complaints.models import Complaint
        from apps.payments.models import Refund
        from apps.policies.models import Claim, Policy
        from apps.settlements.models import Statement
        from apps.settlements.services import overdue_statements

        selfies = IdentitySelfie.objects.filter(status=IdentitySelfie.Status.PENDING)
        pending = Company.objects.filter(status=Company.Status.PENDING).annotate(
            kinds=Count("documents__kind", distinct=True))
        ready = pending.filter(kinds__gte=2).count()
        waiting_docs = pending.filter(kinds__lt=2).count()
        open_complaints = Complaint.objects.filter(status=Complaint.Status.OPEN)
        late_complaints = sum(1 for c in open_complaints.only("received_on") if c.due_on < timezone.localdate())
        paid = Policy.objects.filter(status=Policy.Status.PAID)
        late = paid.filter(updated_at__lt=timezone.now() - timedelta(hours=24)).count()
        return [
            {"count": selfies.count(), "label": _("Selfies à contrôler"),
             "hint": _("Comparer au visage de la photo d'identité de l'ANRPTS"),
             "url": self._url("accounts_identityselfie_changelist", "status__exact=pending"), "tone": "warn"},
            {"count": ready, "label": _("Entreprises à vérifier"),
             "hint": _("NIF et Registre du Commerce déposés"),
             "extra": _("%(n)s en attente de pièces") % {"n": waiting_docs} if waiting_docs else "",
             "url": self._url("companies_company_changelist", "status__exact=pending"), "tone": "warn"},
            {"count": paid.count(), "label": _("Polices payées, en attente de l'assureur"),
             "hint": _("Les compagnies les valident depuis leur portail"),
             "extra": _("%(n)s depuis plus de 24 h") % {"n": late} if late else "",
             "url": self._url("policies_policy_changelist", "status__exact=paid"), "tone": "bad" if late else "warn"},
            {"count": Refund.objects.filter(status=Refund.Status.FAILED).count(), "label": _("Remboursements en échec"),
             "hint": _("À reprendre à la main avec l'opérateur"),
             "url": self._url("payments_refund_changelist", "status__exact=failed"), "tone": "bad"},
            {"count": Claim.objects.filter(status=Claim.Status.SUBMITTED).count(), "label": _("Sinistres déclarés"),
             "hint": _("À transmettre à l'assureur"),
             "url": self._url("policies_claim_changelist", "status__exact=submitted"), "tone": "warn"},
            {"count": Statement.objects.exclude(status=Statement.Status.PAID).count(),
             "label": _("Relevés à reverser aux compagnies"),
             "hint": _("Prime moins commission, sous 7 jours (convention, article 6)"),
             "extra": _("%(n)s en retard") % {"n": overdue} if (overdue := overdue_statements().count()) else "",
             "url": self._url("settlements_statement_changelist"), "tone": "bad" if overdue else "warn"},
            {"count": open_complaints.count(), "label": _("Réclamations sans réponse"),
             "hint": _("Réponse sous 15 jours (convention, annexe 2)"),
             "extra": _("%(n)s en retard") % {"n": late_complaints} if late_complaints else "",
             "url": self._url("complaints_complaint_changelist", "status__exact=open"),
             "tone": "bad" if late_complaints else "warn"},
        ]

    def _today(self) -> list[dict]:
        from apps.companies.models import Company
        from apps.payments.models import Payment
        from apps.policies.models import Policy

        today = timezone.localdate()
        cashed = Payment.objects.filter(
            Q(status=Payment.Status.SUCCEEDED) | Q(status=Payment.Status.REFUNDED), confirmed_at__date=today
        ).aggregate(total=Sum("amount"))["total"] or 0
        return [
            {"value": Policy.objects.filter(status=Policy.Status.ACTIVE, decided_at__date=today).count(),
             "label": _("Polices activées aujourd'hui")},
            {"value": mru(cashed), "label": _("Encaissé aujourd'hui")},
            {"value": Company.objects.filter(created_at__date=today).count(),
             "label": _("Entreprises inscrites aujourd'hui")},
        ]
