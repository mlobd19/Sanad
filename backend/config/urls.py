from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

from apps.accounts import api as accounts
from apps.attestations import api as attestations
from apps.catalog import views as catalog
from apps.companies import api as companies
from apps.complaints import api as complaints
from apps.payments import api as payments
from apps.policies import api as policies
from apps.settlements import api as settlements

from .health import health


api = [
    # Compte et identité numérique (eID)
    path("auth/phone", accounts.PhoneView.as_view()),
    path("auth/otp/request", accounts.OtpRequestView.as_view()),
    path("auth/otp/verify", accounts.OtpVerifyView.as_view()),
    path("auth/pro/login", accounts.ProLoginView.as_view()),
    path("auth/pro/verify", accounts.ProVerifyView.as_view()),
    path("auth/pro/password/forgot", accounts.PasswordForgotView.as_view()),
    path("auth/pro/password/reset", accounts.PasswordResetView.as_view()),
    path("auth/logout", accounts.LogoutView.as_view()),
    path("auth/logout-others", accounts.LogoutOthersView.as_view()),
    path("auth/pin", accounts.PinStatusView.as_view()),
    path("auth/pin/setup", accounts.PinSetupView.as_view()),
    path("auth/pin/unlock", accounts.PinUnlockView.as_view()),
    path("auth/pin/change", accounts.PinChangeView.as_view()),
    path("auth/signup", accounts.SignupView.as_view()),
    path("auth/signup/identity", accounts.SignupIdentityView.as_view()),
    path("auth/terms", accounts.TermsView.as_view()),
    path("me", accounts.MeView.as_view()),
    path("me/identity", accounts.IdentityCheckView.as_view()),
    path("me/selfie", accounts.SelfieView.as_view()),
    # Biens, devis, polices
    path("assets", policies.AssetListView.as_view()),
    path("assets/scan", policies.RegistrationScanView.as_view()),
    path("assets/<int:asset_id>/quotes", policies.QuoteView.as_view()),
    path("trips", policies.TripListView.as_view()),
    path("trips/<int:trip_id>", policies.TripDetailView.as_view()),
    path("trips/<int:trip_id>/travelers", policies.TravelerListView.as_view()),
    path("trips/<int:trip_id>/travelers/<int:traveler_id>", policies.TravelerDetailView.as_view()),
    path("trips/<int:trip_id>/quotes", policies.TripQuoteView.as_view()),
    path("travelers/check", policies.TravelerCheckView.as_view()),
    path("policies", policies.PolicyListView.as_view()),
    path("policies/<int:policy_id>", policies.PolicyDetailView.as_view()),
    path("policies/<int:policy_id>/claims", policies.ClaimView.as_view()),
    path("complaints", complaints.ComplaintListView.as_view()),
    # Paiements
    path("payments/providers", payments.ProviderListView.as_view()),
    path("policies/<int:policy_id>/pay", payments.PayPolicyView.as_view()),
    path("payments/callback/<str:provider>", payments.CallbackView.as_view()),
    path("payments/<uuid:payment_id>/simulate-confirm", payments.SimulateConfirmView.as_view()),
    # Attestations
    path("attestations/<int:attestation_id>/qr.png", attestations.QrCodeView.as_view()),
    path("attestations/<int:attestation_id>/qr", attestations.QrMatrixView.as_view()),
    path("attestations/<int:attestation_id>/pdf", attestations.AttestationPdfView.as_view()),
    path("verify/public-key", attestations.PublicKeyView.as_view()),
    # App de contrôle des agents (/verifier) : avant « verify/<token> », qui les prendrait pour des jetons.
    path("verify/keys", attestations.VerifyKeysView.as_view()),
    path("verify/revoked", attestations.VerifyRevokedView.as_view()),
    path("verify/directory", attestations.VerifyDirectoryView.as_view()),
    path("verify/<str:token>", attestations.VerifyView.as_view()),
    # Portail assureur
    # Espace entreprise
    path("company/signup", companies.SignupView.as_view()),
    path("company/signup/verify", companies.SignupVerifyView.as_view()),
    path("company/me", companies.CompanyMeView.as_view()),
    path("company/documents", companies.DocumentView.as_view()),
    path("company/members", companies.MemberView.as_view()),
    path("company/fleet", companies.FleetView.as_view()),
    path("company/fleet/import", companies.FleetImportView.as_view()),
    path("company/quotes", companies.QuoteSelectionView.as_view()),
    path("company/orders", companies.OrderView.as_view()),
    path("company/orders/<int:order_id>", companies.OrderDetailView.as_view()),
    path("company/orders/<int:order_id>/pay", companies.OrderPayView.as_view()),
    path("company/trips", companies.CompanyTripListView.as_view()),
    path("company/trips/<int:trip_id>", companies.CompanyTripDetailView.as_view()),
    path("company/trips/<int:trip_id>/travelers", companies.CompanyTravelerListView.as_view()),
    path("company/trips/<int:trip_id>/travelers/<int:traveler_id>", companies.CompanyTravelerDetailView.as_view()),
    path("company/trips/<int:trip_id>/quotes", companies.CompanyTripQuoteView.as_view()),
    path("company/travelers/check", companies.CompanyTravelerCheckView.as_view()),
    path("company/policies", companies.CompanyPolicyView.as_view()),
    path("company/attestations.zip", companies.AttestationZipView.as_view()),
    path("company/claims", companies.FleetClaimListView.as_view()),
    path("company/policies/<int:policy_id>/claims", companies.FleetClaimView.as_view()),
    # Logo public d'une compagnie (enregistré en base, mis en cache : catalog/logos.py)
    path("insurers/<slug:slug>/logo", catalog.insurer_logo, name="insurer-logo"),
    # Portail assureur
    path("insurer/me", policies.InsurerMeView.as_view()),
    path("insurer/policies", policies.InsurerPolicyListView.as_view()),
    path("insurer/settlements", settlements.InsurerSettlementsView.as_view()),
    path("insurer/statements/<int:pk>", settlements.InsurerStatementView.as_view()),
    path("insurer/statements/<int:pk>/csv", settlements.InsurerStatementCsvView.as_view()),
    path("insurer/policies/<int:policy_id>/<str:decision>", policies.InsurerDecisionView.as_view()),
    path("insurer/claims", policies.InsurerClaimListView.as_view()),
    path("insurer/claims/<int:claim_id>/photos/<int:photo_id>", policies.InsurerClaimPhotoView.as_view()),
    path("insurer/claims/<int:claim_id>/<str:action>", policies.InsurerClaimActionView.as_view()),
]

urlpatterns = [
    path("admin/i18n/", include("django.conf.urls.i18n")),  # choix de la langue (français / arabe)
    path("api/health", health, name="health"),  # hébergeur : base joignable ? (hors API DRF, sans jeton)
    path("admin/", admin.site.urls),
    path("v/<str:token>", attestations.verify_page, name="verify-page"),
    path("api/", include(api)),
]

# Développement et démonstration : Django sert les logos (seuls fichiers de MEDIA_ROOT ; photos, selfies et pièces
# sont dans PRIVATE_MEDIA_ROOT, jamais servis ainsi). En production : stockage objet ou serveur web.
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
elif settings.DEMO_MODE:
    urlpatterns += [re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT})]
