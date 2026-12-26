"""Connexion et comptes.

- Particuliers : numéro de téléphone + code SMS. Numéro inconnu : inscription (conditions acceptées avant le
  SMS, compte créé au code SMS, puis NNI et code PIN dans l'app) ; numéro connu : code SMS puis code PIN.
- Comptes professionnels (agents assureurs, membres d'entreprise) : email + mot de
  passe, puis code SMS envoyé au téléphone du compte. Le même numéro peut porter un
  compte particulier : la connexion par SMS seul n'ouvre jamais que celui-ci.
"""
import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from apps.audit.models import record
from apps.notifications.service import notify

from . import identity, terms
from .models import IdentityCheck, OtpCode, User, normalize_phone

PRO_CHALLENGE_SALT = "sanad.pro-login"
BAD_CREDENTIALS = "Email ou mot de passe incorrect."
STAFF_USE_BACKOFFICE = "Compte de l'équipe Sanad : connectez-vous au back-office (/admin/)."


class OtpError(Exception):
    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.code = code  # traduit par l'app (otp_expired, otp_too_many, otp_wrong, staff_backoffice)


class LoginError(Exception):
    def __init__(self, message: str, code: str, params: dict | None = None):
        super().__init__(message)
        self.code = code  # traduit par l'app (ex. bad_credentials, demo_phone_only)
        self.params = params or {}


class OtpRateLimited(ValidationError):
    """Trop de codes SMS envoyés à ce numéro dans l'heure (protection contre l'envoi massif de SMS)."""

    def __init__(self):
        super().__init__("Trop de codes demandés pour ce numéro. Réessayez dans une heure.", code="sms_rate_limited")


DEMO_PHONE_ONLY = "Seuls les numéros de démonstration sont acceptés"


class DemoPhoneOnly(ValidationError):
    """Démo en ligne : codes SMS seulement pour les numéros de démonstration (DEMO_PHONE_PREFIX). Message
    neutre, traduit par l'app (code demo_phone_only) ; le préfixe n'est pas dévoilé."""

    def __init__(self):
        super().__init__(DEMO_PHONE_ONLY, code="demo_phone_only")


def is_demo_phone(phone: str) -> bool:
    """Numéro de démonstration : +222 puis DEMO_PHONE_PREFIX (2000 → 20 00 00 01…)."""
    return bool(settings.DEMO_PHONE_PREFIX) and phone.startswith("+222" + settings.DEMO_PHONE_PREFIX)


def require_demo_phone(phone: str) -> None:
    """Démo en ligne (DEMO_PHONES_ONLY) : DemoPhoneOnly pour tout numéro hors du préfixe de démonstration."""
    if settings.DEMO_PHONES_ONLY and not is_demo_phone(phone):
        raise DemoPhoneOnly()


def _new_code(phone: str) -> str:
    """Code SMS à 6 chiffres ; en DEMO_MODE, code fixe DEMO_OTP_CODE pour les numéros de démonstration
    (aucun SMS ne part : les personnes invitées le reçoivent du porteur). Jamais hors DEMO_MODE."""
    if settings.DEMO_MODE and settings.DEMO_OTP_CODE and is_demo_phone(phone):
        return settings.DEMO_OTP_CODE
    return f"{secrets.randbelow(10**6):06d}"


def _hash(phone: str, code: str) -> str:
    key = settings.SECRET_KEY.encode()
    return hmac.new(key, f"{phone}:{code}".encode(), hashlib.sha256).hexdigest()


def send_code(phone: str, purpose: str) -> OtpCode:
    require_demo_phone(phone)  # démo en ligne : numéros de démonstration seulement
    # Limite par numéro, tous parcours confondus (connexion, compte pro, inscription, back-office),
    # en plus de la limite par adresse IP des API : un numéro ne peut pas être inondé de SMS.
    since = timezone.now() - timedelta(hours=1)
    if OtpCode.objects.filter(phone=phone, created_at__gte=since).count() >= settings.OTP_MAX_SMS_PER_PHONE_PER_HOUR:
        raise OtpRateLimited()
    code = _new_code(phone)
    with transaction.atomic():
        OtpCode.objects.filter(phone=phone, purpose=purpose, used=False).update(used=True)
        otp = OtpCode.objects.create(
            phone=phone,
            purpose=purpose,
            code_hash=_hash(phone, code),
            expires_at=timezone.now() + timedelta(seconds=settings.OTP_TTL_SECONDS),
        )
    notify("sms", phone, "otp", {"code": code, "minutes": settings.OTP_TTL_SECONDS // 60})
    return otp


def check_code(phone: str, code: str, purpose: str) -> None:
    """Vérifie et consomme le code ; OtpError sinon."""
    # L'erreur est levée APRÈS la transaction : sinon le compteur de tentatives
    # serait annulé avec elle et les essais deviendraient illimités.
    error = code_name = None
    with transaction.atomic():
        otp = (
            OtpCode.objects.select_for_update()
            .filter(phone=phone, purpose=purpose, used=False, expires_at__gt=timezone.now())
            .first()
        )
        if otp is None:
            error, code_name = "Code expiré ou inexistant. Demandez un nouveau code.", "otp_expired"
        elif otp.attempts >= settings.OTP_MAX_ATTEMPTS:
            otp.used = True
            otp.save(update_fields=["used"])
            error, code_name = "Trop de tentatives. Demandez un nouveau code.", "otp_too_many"
        else:
            otp.attempts += 1
            if not hmac.compare_digest(otp.code_hash, _hash(phone, (code or "").strip())):
                otp.save(update_fields=["attempts"])
                error, code_name = "Code incorrect.", "otp_wrong"
            else:
                otp.used = True
                otp.save(update_fields=["attempts", "used"])
    if error:
        raise OtpError(error, code_name)


# --- Particuliers : téléphone + code SMS ----------------------------------------------


NNI_TAKEN = "Ce NNI est déjà associé à un compte. Contactez l'assistance Sanad."


def customer_account(phone: str) -> User | None:
    """Compte particulier (ou de l'équipe) de ce numéro ; jamais un compte pro, même s'il partage le numéro."""
    return User.objects.filter(phone=phone).exclude(role__in=User.PRO_ROLES).first()


def phone_status(raw_phone: str) -> str:
    """« existing » : numéro connu, connexion ; « new » : inscription (conditions à accepter avant le SMS)."""
    phone = normalize_phone(raw_phone)
    require_demo_phone(phone)  # démo en ligne : dit tout de suite qu'aucun code ne partira
    return "existing" if customer_account(phone) else "new"


def _require_terms(phone: str, terms_version: str | None) -> None:
    if customer_account(phone) is None and terms_version != terms.TERMS_VERSION:
        raise ValidationError("Acceptez les conditions d'utilisation et la politique de confidentialité.",
                              code="terms_required")


def request_otp(raw_phone: str, terms_version: str | None = None) -> OtpCode:
    """Envoie le code SMS ; numéro inconnu (inscription) : seulement si les conditions sont acceptées."""
    phone = normalize_phone(raw_phone)
    _require_terms(phone, terms_version)
    return send_code(phone, OtpCode.Purpose.CUSTOMER)


def verify_otp(raw_phone: str, code: str, terms_version: str | None = None) -> tuple[User, bool]:
    """Vérifie le code et renvoie (compte particulier de ce numéro, créé). Un compte créé ici commence
    l'inscription (NNI puis code PIN dans l'app) et porte l'acceptation des conditions (journal)."""
    phone = normalize_phone(raw_phone)
    _require_terms(phone, terms_version)  # avant le code : il n'est pas consommé pour rien
    check_code(phone, code, OtpCode.Purpose.CUSTOMER)
    user = customer_account(phone)
    # Ni un compte de l'équipe : le SMS seul ne suffit pas, le back-office exige mot de passe + code.
    if user is not None and (user.is_staff or user.role == User.Role.STAFF):
        record("user.login_failed", user, step="sms_only", backoffice=True)
        raise OtpError(STAFF_USE_BACKOFFICE, "staff_backoffice")
    created = user is None
    if created:
        user = User.objects.create_user(phone, signup_pending=True)
        terms.accept(user, terms_version)
    record("user.login", user, actor=user, created=created)
    return user, created


def signup_step(user: User) -> str | None:
    """Étape d'une inscription en cours : « identity » (NNI), « selfie » (identité vérifiée, selfie à prendre)
    puis « pin » (code) ; None une fois terminée."""
    from . import selfie

    if not user.signup_pending or user.pin:
        return None
    if not user.nni:
        return "identity"
    return "selfie" if selfie.needed(user) else "pin"


def nni_used_elsewhere(user: User, nni: str) -> bool:
    """NNI réservé par un autre compte : seulement une fois vérifié (un NNI saisi ne réserve rien)."""
    return User.objects.filter(role=User.Role.CUSTOMER, kyc_status=User.KycStatus.VERIFIED,
                               nni=nni).exclude(pk=user.pk).exists()


def _release_nni(user: User, nni: str) -> None:
    """Identité vérifiée : les autres comptes particuliers non vérifiés qui avaient saisi ce NNI le perdent."""
    others = list(User.objects.filter(role=User.Role.CUSTOMER, nni=nni).exclude(pk=user.pk)
                  .exclude(kyc_status=User.KycStatus.VERIFIED))
    for other in others:
        other.nni = ""
        other.save(update_fields=["nni"])
        record("kyc.nni_released", other, verified_by=user.pk)


def _refuse_taken_nni(user: User, nni: str) -> None:
    """NNI d'un autre compte particulier : message neutre (jamais le numéro de l'autre compte), détail au journal."""
    IdentityCheck.objects.create(user=user, provider="sanad", nni=nni, outcome=IdentityCheck.Outcome.NNI_TAKEN)
    record("kyc.nni_taken", user, actor=user)
    raise ValidationError(NNI_TAKEN, code="nni_taken")


def signup_identity(user: User, raw_nni: str) -> str:
    """Inscription, étape 3 : NNI → verify_eid. Renvoie le résultat enregistré (IdentityCheck.Outcome).

    - valid : identité vérifiée, nom officiel ; no_eid, phone_mismatch, unavailable : NNI gardé, le client
      continue (paiement bloqué tant que l'identité n'est pas vérifiée ; injoignable : nouvelle tentative à
      l'ouverture suivante du profil) ;
    - not_found : NNI non gardé, le client corrige les chiffres ; NNI d'un autre compte : refusé (nni_taken).
    """
    nni = str(raw_nni or "").strip()
    if user.kyc_status == User.KycStatus.VERIFIED:
        if nni == user.nni:
            return IdentityCheck.Outcome.VALID  # retour à l'étape 3 après la vérification
        raise ValidationError("Votre NNI est lié à votre identité vérifiée : il ne peut plus être modifié.",
                              code="nni_locked")
    if not nni:
        raise ValidationError("Saisissez votre NNI.", code="missing_nni")
    if not identity.NNI_PATTERN.match(nni):
        raise ValidationError("Le NNI compte 10 chiffres.", code="invalid_nni")
    if nni_used_elsewhere(user, nni):
        _refuse_taken_nni(user, nni)
    user.nni = nni  # saisi, pas encore réservé : il ne l'est qu'une fois vérifié (verify_identity)
    user.save(update_fields=["nni"])
    outcome = verify_identity(user)
    if outcome == IdentityCheck.Outcome.NOT_FOUND:
        user.nni = ""  # à corriger : l'inscription reste à l'étape du NNI
        user.save(update_fields=["nni"])
    return outcome


def _drop_taken_nni(user: User, nni: str) -> None:
    """NNI vérifié entre-temps par un autre compte : retiré de celui-ci (à corriger), puis refus nni_taken."""
    user.refresh_from_db()
    if user.kyc_status != User.KycStatus.VERIFIED:
        user.nni = ""
        user.save(update_fields=["nni"])
    _refuse_taken_nni(user, nni)


def identity_pending(user: User) -> bool:
    """Vérification restée sans réponse (ANRPTS injoignable) : l'app la relance à l'ouverture du profil."""
    if user.kyc_status == User.KycStatus.VERIFIED or not user.nni:
        return False
    last = user.identity_checks.filter(purpose=IdentityCheck.Purpose.PROFILE).first()
    return last is not None and last.outcome == IdentityCheck.Outcome.UNAVAILABLE


# --- Comptes professionnels : email + mot de passe + code SMS -----------------------------


def mask_phone(phone: str) -> str:
    """+22220000002 → +222 •• •• •• 02"""
    return f"{phone[:4]} •• •• •• {phone[-2:]}"


def locked_minutes(user: User) -> int:
    """Minutes restantes de verrouillage après trop de mots de passe faux ; 0 si le compte est libre."""
    now = timezone.now()
    if user.locked_until and user.locked_until > now:
        return max(1, int((user.locked_until - now).total_seconds() // 60) + 1)
    return 0


def check_password_with_lockout(user: User, password: str) -> bool:
    """Vérifie le mot de passe ; verrouille le compte après PRO_LOGIN_MAX_FAILURES échecs consécutifs."""
    if not user.check_password(password or ""):
        user.failed_logins += 1
        if user.failed_logins >= settings.PRO_LOGIN_MAX_FAILURES:
            user.failed_logins = 0
            user.locked_until = timezone.now() + timedelta(minutes=settings.PRO_LOGIN_LOCK_MINUTES)
            record("user.locked", user, minutes=settings.PRO_LOGIN_LOCK_MINUTES)
        user.save(update_fields=["failed_logins", "locked_until"])
        record("user.login_failed", user, step="password")
        return False
    if user.failed_logins or user.locked_until:
        user.failed_logins, user.locked_until = 0, None
        user.save(update_fields=["failed_logins", "locked_until"])
    return True


def pro_login(email: str, password: str) -> tuple[str, str]:
    """1re étape : vérifie email et mot de passe, envoie le code SMS.

    Renvoie (défi signé à présenter avec le code, téléphone masqué). LoginError sinon,
    avec le même message que l'email existe ou non.
    """
    email = (email or "").strip().lower()
    user = User.objects.filter(email=email, is_active=True, role__in=User.PRO_ROLES).first() if email else None
    if user is None:
        make_password(password)  # même durée de réponse qu'un compte existant
        raise LoginError(BAD_CREDENTIALS, "bad_credentials")

    minutes = locked_minutes(user)
    if minutes:
        raise LoginError(f"Trop de tentatives. Réessayez dans {minutes} minute(s).", "login_locked", {"minutes": minutes})
    if not check_password_with_lockout(user, password):
        raise LoginError(BAD_CREDENTIALS, "bad_credentials")
    try:
        send_code(user.phone, OtpCode.Purpose.PRO)
    except OtpRateLimited as exc:
        raise LoginError(exc.messages[0], "sms_rate_limited") from None
    except DemoPhoneOnly as exc:
        raise LoginError(exc.messages[0], "demo_phone_only") from None
    challenge = signing.dumps({"u": user.pk}, salt=PRO_CHALLENGE_SALT)
    return challenge, mask_phone(user.phone)


def pro_verify(challenge: str, code: str) -> User:
    """2e étape : code SMS reçu sur le téléphone du compte."""
    try:
        data = signing.loads(challenge or "", salt=PRO_CHALLENGE_SALT, max_age=settings.OTP_TTL_SECONDS)
    except signing.BadSignature:  # inclut SignatureExpired
        raise LoginError("Session de connexion expirée. Saisissez à nouveau email et mot de passe.",
                         "login_session_expired") from None
    user = User.objects.filter(pk=data.get("u"), is_active=True, role__in=User.PRO_ROLES).first()
    if user is None:
        raise LoginError(BAD_CREDENTIALS, "bad_credentials")
    try:
        check_code(user.phone, code, OtpCode.Purpose.PRO)
    except OtpError as exc:
        raise LoginError(str(exc), exc.code) from None
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])
    record("user.login", user, actor=user, method="email+password+sms")
    return user


# --- Équipe Sanad (back-office) : téléphone + mot de passe + code SMS ------------------------


def staff_send_code(user: User) -> str:
    """Après le mot de passe : code SMS sur le téléphone du compte équipe. Renvoie le numéro masqué."""
    send_code(user.phone, OtpCode.Purpose.STAFF)
    return mask_phone(user.phone)


def staff_verify_code(user_id: int, code: str) -> User:
    """2e étape de la connexion au back-office ; LoginError si le code est faux, expiré ou épuisé."""
    user = User.objects.filter(pk=user_id, is_active=True, is_staff=True).first()
    if user is None:
        raise LoginError("Session de connexion expirée. Saisissez à nouveau téléphone et mot de passe.",
                         "login_session_expired")
    try:
        check_code(user.phone, code, OtpCode.Purpose.STAFF)
    except OtpError as exc:
        record("user.login_failed", user, step="sms", backoffice=True)
        raise LoginError(str(exc), exc.code) from None
    record("user.login", user, actor=user, method="password+sms", backoffice=True)
    return user


# --- Mot de passe : invitation et réinitialisation par email ------------------------------


def portal_path(user: User) -> str:
    return {User.Role.INSURER_AGENT: "/assureur", User.Role.COMPANY_MEMBER: "/entreprise"}.get(user.role, "")


def password_link(user: User) -> str:
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return f"{settings.PORTAL_BASE_URL}{portal_path(user)}/mot-de-passe?uid={uid}&token={token}"


def send_password_email(user: User, kind: str, actor=None) -> None:
    """kind = "invite" (nouveau compte) ou "reset" (mot de passe oublié)."""
    if not user.email:
        raise ValidationError("Ce compte n'a pas d'email.", code="no_email")
    membership = getattr(user, "membership", None)
    organisation = user.insurer.name if user.insurer_id else (membership.company.legal_name if membership else "")
    context = {
        "name": user.full_name or user.email,
        "link": password_link(user),
        "phone": mask_phone(user.phone),
        "role": organisation or user.get_role_display(),
    }
    notify("email", user.email, f"password_{kind}", context, language=user.language)
    record(f"user.password_{kind}_sent", user, actor=actor)


def forgot_password(email: str) -> None:
    """Toujours silencieux : on ne révèle pas si l'email correspond à un compte."""
    email = (email or "").strip().lower()
    user = User.objects.filter(email=email, is_active=True, role__in=User.PRO_ROLES).first() if email else None
    if user:
        send_password_email(user, "reset")


def reset_password(uidb64: str, token: str, password: str) -> User:
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uidb64 or "")), is_active=True)
    except (User.DoesNotExist, ValueError, TypeError, OverflowError):
        user = None
    if user is None or not user.is_pro or not default_token_generator.check_token(user, token or ""):
        raise ValidationError("Ce lien n'est plus valable. Demandez-en un nouveau.", code="link_expired")
    validate_password(password or "", user)
    user.set_password(password)
    user.failed_logins, user.locked_until = 0, None
    user.save(update_fields=["password", "failed_logins", "locked_until"])  # ferme aussi toutes ses connexions
    record("user.password_set", user, actor=user)
    return user


# --- Identité : NNI et identité numérique (eID Houwiyeti) ------------------------------

IDENTITY_FIELDS = ("nni", "language")  # le nom vient de l'ANRPTS, jamais de la saisie du client


def update_profile(user: User, data: dict) -> User:
    """Mise à jour du profil. Le NNI d'une identité vérifiée ne change plus (code « nni_locked »)."""
    fields = [key for key in IDENTITY_FIELDS if key in data]
    if not fields:
        return user
    nni_changed = "nni" in data and str(data["nni"]).strip() != user.nni
    if nni_changed and user.kyc_status == User.KycStatus.VERIFIED:
        # Le NNI porte le nom officiel repris de l'ANRPTS et les attestations en cours : il est figé.
        raise ValidationError("Votre NNI est lié à votre identité vérifiée : il ne peut plus être modifié.",
                              code="nni_locked")
    if nni_changed and str(data["nni"]).strip() and nni_used_elsewhere(user, str(data["nni"]).strip()):
        _refuse_taken_nni(user, str(data["nni"]).strip())
    for key in fields:
        setattr(user, key, str(data[key]).strip())
    user.save(update_fields=fields)  # NNI saisi, non vérifié : il ne réserve rien (verify_identity)
    return user


def _same_phone(eid_phone: str, account_phone: str) -> bool:
    try:
        return normalize_phone(eid_phone) == account_phone
    except ValidationError:
        return False


def verify_identity(user: User) -> str:
    """Vérifie l'identité numérique (eID) du NNI du profil auprès de l'ANRPTS.

    Renvoie le résultat enregistré au journal (IdentityCheck.Outcome) :
    - valid : identité vérifiée, nom (latin et, s'il est fourni, arabe) repris de l'ANRPTS ; le NNI est
      alors réservé à ce compte (les comptes non vérifiés qui l'avaient saisi le perdent) ;
    - not_found : NNI introuvable dans la base de l'ANRPTS (le client vérifie les chiffres) ;
    - no_eid : pas d'eID valide, le client la crée dans l'application Houwiyeti ;
    - phone_mismatch : l'eID est liée à un autre téléphone que celui du compte, rien n'est vérifié
      (l'app affiche un message neutre) ;
    - unavailable : ANRPTS injoignable.
    Aucun échec ne refuse le client : il peut réessayer (dans la limite d'interrogations par compte).
    NNI déjà vérifié par un autre compte : ValidationError « nni_taken » (NNI retiré de ce compte).
    """
    if user.kyc_status == User.KycStatus.VERIFIED:
        raise ValidationError("Votre identité est déjà vérifiée.", code="already_verified")
    nni = user.nni.strip()
    if not nni:
        raise ValidationError("Saisissez votre NNI.", code="missing_nni")
    if not identity.NNI_PATTERN.match(nni):
        raise ValidationError("Le NNI compte 10 chiffres.", code="invalid_nni")

    if nni_used_elsewhere(user, nni):
        _drop_taken_nni(user, nni)
    result = identity.verify_eid(nni)
    outcome = result.status
    if outcome == identity.EidStatus.VALID and result.phone and not _same_phone(result.phone, user.phone):
        outcome = IdentityCheck.Outcome.PHONE_MISMATCH
    IdentityCheck.objects.create(user=user, provider=result.provider, nni=nni, outcome=outcome,
                                 reference=result.reference)

    if outcome == IdentityCheck.Outcome.VALID:
        user.full_name, user.full_name_ar = result.full_name[:120], result.full_name_ar[:120]
        user.kyc_status = User.KycStatus.VERIFIED
        try:
            with transaction.atomic():
                user.save(update_fields=["full_name", "full_name_ar", "kyc_status"])
                _release_nni(user, nni)
        except IntegrityError:  # même NNI vérifié au même instant par un autre compte
            _drop_taken_nni(user, nni)
        record("kyc.verified", user, actor=user, method=result.provider, reference=result.reference)
    elif outcome != IdentityCheck.Outcome.UNAVAILABLE:
        record("kyc.eid_not_verified", user, actor=user, method=result.provider, outcome=outcome,
               reference=result.reference)
    return outcome
