from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.models import record

from . import pin, selfie, services, terms
from .models import IdentityCheck, User
from .services import LoginError, OtpError, OtpRateLimited, request_otp, verify_otp
from .tokens import PinRequired, issue_token, revoke_others



class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "phone", "email", "full_name", "full_name_ar", "nni", "language", "kyc_status", "role",
                  "terms_ok", "identity_pending", "selfie_status"]
        # Le nom d'un particulier vient de l'ANRPTS (eID) : seuls le NNI et la langue se modifient.
        read_only_fields = ["id", "phone", "email", "full_name", "full_name_ar", "kyc_status", "role"]
        # Unicité du NNI vérifiée par services.update_profile (message neutre, journal), pas par DRF.
        validators = []
        extra_kwargs = {"nni": {"validators": []}}

    # Conditions en vigueur acceptées ; vérification d'identité restée sans réponse (relancée par le profil).
    terms_ok = serializers.SerializerMethodField()
    identity_pending = serializers.SerializerMethodField()
    # Selfie de contrôle (accounts/selfie.py) : missing, pending, approved, retake ou rejected.
    selfie_status = serializers.SerializerMethodField()

    def get_terms_ok(self, user) -> bool:
        return not terms.needs_acceptance(user)

    def get_identity_pending(self, user) -> bool:
        return services.identity_pending(user)

    def get_selfie_status(self, user) -> str:
        return selfie.status(user)


class CustomerOnly:
    """Mixin : vues réservées aux comptes particuliers."""

    def check_permissions(self, request):
        super().check_permissions(request)
        if request.user.is_pro:
            self.permission_denied(request, message="Réservé aux comptes particuliers.")


def login_error(exc: LoginError) -> Response:
    """Refus de connexion : message, et son code quand l'app le traduit (ex. demo_phone_only)."""
    return Response({"detail": str(exc), **({"code": exc.code} if exc.code else {})}, status=400)


def error(exc: DjangoValidationError, status: int = 400) -> Response:
    return Response({"detail": exc.messages[0], "code": exc.error_list[0].code or "invalid"}, status=status)


class PhoneView(APIView):
    """POST {phone} → {account: « existing » (connexion) ou « new » (inscription), terms_version}. Aucun SMS."""

    permission_classes = [AllowAny]
    throttle_scope = "otp"
    pin_exempt = True

    def post(self, request):
        try:
            account = services.phone_status(request.data.get("phone", ""))
        except DjangoValidationError as exc:
            return error(exc)
        return Response({"account": account, "terms_version": terms.TERMS_VERSION})


class OtpRequestView(APIView):
    """POST {phone, terms_version?} : code SMS. Numéro inconnu : conditions acceptées obligatoires (terms_required)."""

    permission_classes = [AllowAny]
    throttle_scope = "otp"
    pin_exempt = True  # « Code oublié ? » : retour au code SMS

    def post(self, request):
        try:
            request_otp(request.data.get("phone", ""), request.data.get("terms_version"))
        except OtpRateLimited as exc:
            return Response({"detail": exc.messages[0], "code": "sms_rate_limited"}, status=429)
        except DjangoValidationError as exc:
            return error(exc)
        return Response({"detail": "Code envoyé par SMS."}, status=202)


class OtpVerifyView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "otp"
    pin_exempt = True

    def post(self, request):
        try:
            user, created = verify_otp(request.data.get("phone", ""), request.data.get("code", ""),
                                       request.data.get("terms_version"))
        except DjangoValidationError as exc:
            return error(exc)
        except OtpError as exc:
            return Response({"detail": str(exc)}, status=400)
        # Le jeton n'ouvre rien sans le code PIN : à choisir (« setup », compte sans code) ou à saisir
        # (« verify », compte qui en a déjà un ; « Code oublié ? » permet alors d'en choisir un nouveau).
        # « signup_step » : inscription en cours (« identity » puis « pin »), reprise là où elle s'était arrêtée.
        return Response({"token": issue_token(user, request), "created": created,
                         "pin": "verify" if user.pin else "setup", "signup_step": services.signup_step(user),
                         "user": UserSerializer(user).data})


class ProLoginView(APIView):
    """Comptes professionnels, étape 1 : email + mot de passe → code SMS."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "pro_login"

    def post(self, request):
        try:
            challenge, phone = services.pro_login(request.data.get("email", ""), request.data.get("password", ""))
        except LoginError as exc:
            return login_error(exc)
        return Response({"challenge": challenge, "phone": phone, "detail": "Code envoyé par SMS."})


class ProVerifyView(APIView):
    """Comptes professionnels, étape 2 : code SMS → jeton de session."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "pro_login"

    def post(self, request):
        try:
            user = services.pro_verify(request.data.get("challenge", ""), request.data.get("code", ""))
        except LoginError as exc:
            return login_error(exc)
        return Response({"token": issue_token(user, request), "user": UserSerializer(user).data})


class PasswordForgotView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "password"

    def post(self, request):
        services.forgot_password(request.data.get("email", ""))
        return Response(
            {"detail": "Si un compte correspond à cet email, un lien vient de lui être envoyé."}, status=202
        )


class PasswordResetView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "password"

    def post(self, request):
        try:
            services.reset_password(
                request.data.get("uid", ""), request.data.get("token", ""), request.data.get("password", "")
            )
        except DjangoValidationError as exc:
            return Response({"detail": " ".join(exc.messages)}, status=400)
        return Response({"detail": "Mot de passe enregistré. Vous pouvez vous connecter."})


class MeView(APIView):
    # Changement de NNI limité par compte : la réponse « nni_taken » dit si un NNI est déjà vérifié sur Sanad.
    throttle_scope = "nni"

    def get_throttles(self):
        changes_nni = self.request.method == "PATCH" and "nni" in self.request.data
        return super().get_throttles() if changes_nni else []

    def get(self, request):
        return Response(UserSerializer(request.user).data)

    def patch(self, request):
        serializer = UserSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            user = services.update_profile(request.user, serializer.validated_data)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0], "code": exc.error_list[0].code or "invalid"}, status=400)
        return Response(UserSerializer(user).data)


class IdentityCheckView(CustomerOnly, APIView):
    """Vérification de l'identité numérique (eID Houwiyeti) auprès de l'ANRPTS, particuliers uniquement.

    POST : vérifie le NNI du profil. Réponse « outcome » : verified, nni_not_found, no_eid ou not_verified (message
    neutre : rien n'indique au client pourquoi). ANRPTS injoignable : 503, code « unavailable ».
    """

    throttle_scope = "identity"  # interrogations limitées par compte (évite de tester des NNI en série)

    # Ce que voit l'app : le désaccord de téléphone n'est jamais révélé tel quel.
    PUBLIC_OUTCOMES = {
        IdentityCheck.Outcome.VALID: "verified",
        IdentityCheck.Outcome.NOT_FOUND: "nni_not_found",
        IdentityCheck.Outcome.NO_EID: "no_eid",
        IdentityCheck.Outcome.PHONE_MISMATCH: "not_verified",
    }

    def post(self, request):
        try:
            outcome = services.verify_identity(request.user)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0], "code": exc.error_list[0].code or "invalid"}, status=400)
        if outcome == IdentityCheck.Outcome.UNAVAILABLE:
            return Response({"detail": "Service indisponible, réessayez dans quelques minutes.",
                             "code": "unavailable"}, status=503)
        return Response({"outcome": self.PUBLIC_OUTCOMES[outcome], "user": UserSerializer(request.user).data})


class SelfieView(CustomerOnly, APIView):
    """POST (multipart, champ « photo ») : selfie pris après la vérification de l'eID. Le client paie sans attendre ;
    l'équipe le compare ensuite à la photo d'identité de l'ANRPTS (back-office)."""

    parser_classes = [MultiPartParser]
    throttle_scope = "selfie"
    pin_exempt = True  # aussi pendant l'inscription, avant le choix du code PIN (vérifié ci-dessous)

    def post(self, request):
        current = pin.state(request.auth)
        during_signup = current == "setup" and services.signup_step(request.user) == "selfie"
        if current != "open" and not during_signup:
            raise PinRequired("pin_setup" if current == "setup" else "pin_required")
        try:
            selfie.submit(request.user, request.FILES.get("photo"))
        except DjangoValidationError as exc:
            return error(exc)
        return Response({"user": UserSerializer(request.user).data}, status=201)


class LogoutView(APIView):
    """Déconnexion : le jeton de cet appareil est supprimé côté serveur (il ne vaut plus rien, même copié)."""

    pin_exempt = True  # aussi depuis l'écran du code PIN (« Code oublié ? »)

    def post(self, request):
        if request.auth is not None:
            request.auth.delete()
        return Response(status=204)


class LogoutOthersView(APIView):
    """« Déconnecter mes autres appareils » : toutes les connexions du compte sauf celle-ci."""

    def post(self, request):
        closed = revoke_others(request.user, keep=request.auth)
        record("user.logout_others", request.user, actor=request.user, closed=closed)
        return Response({"closed": closed})


# --- Code PIN des particuliers (accounts/pin.py) -----------------------------------------------------

def pin_error(exc: pin.PinError) -> Response:
    body = {"detail": str(exc), "code": exc.code}
    if exc.attempts_left is not None:
        body["attempts_left"] = exc.attempts_left
    # Connexion de l'appareil fermée (3 codes faux) : 401, l'app revient au code SMS.
    return Response(body, status=401 if exc.code == "pin_blocked" else 400)


class PinStatusView(CustomerOnly, APIView):
    """GET : état du code PIN de cet appareil (« setup », « verify », « locked » ou « open ») et nom du client."""

    pin_exempt = True

    def get(self, request):
        user, token = request.user, request.auth
        return Response({
            "state": pin.state(token),
            "attempts_left": pin.MAX_FAILURES - token.pin_failures,
            "full_name": user.full_name,
            "full_name_ar": user.full_name_ar,
            "phone_end": user.phone[-2:],
            "signup_step": services.signup_step(user),
        })


class PinSetupView(CustomerOnly, APIView):
    """POST {pin} : choix du code juste après le code SMS (premier code, ou « Code oublié ? » : SMS au client) ;
    ferme les autres appareils du compte."""

    pin_exempt = True
    throttle_scope = "pin"

    def post(self, request):
        try:
            pin.set_after_sms(request.auth, request.data.get("pin", ""))
        except pin.PinError as exc:
            return pin_error(exc)
        return Response({"user": UserSerializer(request.user).data})


class PinUnlockView(CustomerOnly, APIView):
    """POST {pin} : ouvre une session courte sur cet appareil (aussi un nouvel appareil, après le SMS, sans
    fermer les autres) ; 3 codes faux de suite ferment la connexion de l'appareil."""

    pin_exempt = True
    throttle_scope = "pin"

    def post(self, request):
        try:
            pin.unlock(request.auth, request.data.get("pin", ""))
        except pin.PinError as exc:
            return pin_error(exc)
        return Response({"user": UserSerializer(request.user).data})


class PinChangeView(CustomerOnly, APIView):
    """POST {old, new} : « Changer mon code » (session ouverte) ; ferme les autres appareils du compte."""

    throttle_scope = "pin"

    def post(self, request):
        try:
            closed = pin.change(request.auth, request.data.get("old", ""), request.data.get("new", ""))
        except pin.PinError as exc:
            return pin_error(exc)
        return Response({"closed": closed})


# --- Inscription des particuliers (étapes 3 et 4 dans l'app) et conditions d'utilisation -------------------

class SignupView(CustomerOnly, APIView):
    """GET : état de l'inscription (étape, NNI, identité). Juste après le code SMS, avant le code PIN."""

    pin_exempt = True

    def get(self, request):
        user = request.user
        return Response({"step": services.signup_step(user), "nni": user.nni, "kyc_status": user.kyc_status,
                         "full_name": user.full_name, "full_name_ar": user.full_name_ar,
                         "selfie_status": selfie.status(user)})


class SignupIdentityView(CustomerOnly, APIView):
    """POST {nni} : étape 3, vérification de l'identité numérique (eID). Réponse « outcome » : verified,
    nni_not_found, no_eid, not_verified ou unavailable (le client continue) ; 400 nni_taken, invalid_nni…"""

    pin_exempt = True
    throttle_scope = "identity"
    OUTCOMES = {**IdentityCheckView.PUBLIC_OUTCOMES, IdentityCheck.Outcome.UNAVAILABLE: "unavailable"}

    def post(self, request):
        user = request.user
        if services.signup_step(user) is None or pin.state(request.auth) != "setup":
            return Response({"detail": "Aucune inscription en cours.", "code": "signup_closed"}, status=400)
        try:
            outcome = services.signup_identity(user, request.data.get("nni", ""))
        except DjangoValidationError as exc:
            return error(exc)
        user.refresh_from_db()
        return Response({"outcome": self.OUTCOMES[outcome], "step": services.signup_step(user),
                         "full_name": user.full_name, "full_name_ar": user.full_name_ar, "nni": user.nni})


class TermsView(CustomerOnly, APIView):
    """POST {version} : acceptation des conditions en vigueur (compte créé avant elles, ou textes modifiés)."""

    terms_exempt = True

    def post(self, request):
        try:
            terms.accept(request.user, request.data.get("version", ""))
        except DjangoValidationError as exc:
            return error(exc)
        return Response({"user": UserSerializer(request.user).data})
