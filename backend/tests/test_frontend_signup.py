"""Inscription des particuliers dans l'app : étapes visibles, conditions d'utilisation, pages légales, reprise.

Le frontend n'a pas d'outil de test : ces vérifications lisent ses sources (comme test_logo.py).
"""
import re
from pathlib import Path

from apps.accounts.terms import TERMS_VERSION

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def source(*parts: str) -> str:
    return FRONTEND.joinpath(*parts).read_text(encoding="utf-8")


def test_terms_version_is_the_same_in_the_app_and_the_backend():
    assert f'export const TERMS_VERSION = "{TERMS_VERSION}";' in source("lib", "terms.ts")


def test_unknown_number_opens_the_signup_known_number_the_login():
    otp = source("components", "OtpLogin.tsx")
    assert 'api<{ account: "new" | "existing" }>("auth/phone"' in otp
    assert 'if (account === "new") return onNewNumber(phone);' in otp
    login = source("app", "connexion", "page.tsx")
    assert 'nav.push("/inscription")' in login and "router.replace(signupPath(signup_step) ??" in login
    # Inscription interrompue avant le code SMS : reprise d'après le brouillon de l'appareil.
    assert 'router.replace(draft.step === "sms" ? "/inscription/sms" : "/inscription")' in login


def test_four_steps_with_a_vertical_indicator_and_the_usual_transitions():
    steps = re.findall(r'\{ path: "(/inscription[^"]*)", key: "(\w+)" \}', source("lib", "signup.ts"))
    assert [p for p, _ in steps] == ["/inscription", "/inscription/sms", "/inscription/identite", "/inscription/code"]
    layout = source("app", "inscription", "layout.tsx")
    assert '<ol className="signup-steps" aria-label={t("signupStepsLabel")}>' in layout
    assert 'aria-current={state === "current" ? "step" : undefined}' in layout
    assert '<ViewTransition key={pathname} enter={SCREEN_ANIMATION} exit={SCREEN_ANIMATION} default="none">' in layout
    css = source("app", "globals.css")
    assert ".signup-steps > li.current .signup-dot { background: var(--green);" in css  # en cours : vert
    assert ".signup-steps > li.done .signup-dot" in css and 'name="check"' in layout  # faites : cochées
    assert "color: var(--muted)" in css.split(".signup-dot {", 1)[1].split("}", 1)[0]  # à venir : grisées
    screens = source("lib", "screens.ts")
    signup = [line for line in screens.splitlines() if "inscription" in line and "depth:" in line]
    depths = [int(re.search(r"depth: (\d)", line).group(1)) for line in signup]
    assert depths == [1, 2, 3, 4]  # avancer → nav-forward, revenir → nav-back


def test_terms_are_required_and_linked():
    for page in (("app", "inscription", "page.tsx"), ("app", "connexion", "conditions", "page.tsx")):
        code = source(*page)
        assert 'type="checkbox" className="check" required' in code
        assert 'href="/conditions"' in code and 'href="/confidentialite"' in code
    assert "terms_version: TERMS_VERSION" in source("app", "inscription", "page.tsx")
    for page in ("conditions", "confidentialite"):
        assert "<LegalPage" in source("app", page, "page.tsx")
    i18n = source("lib", "i18n.tsx")
    assert 'legalDraft: "Texte provisoire — À valider par un juriste."' in i18n


def test_identity_step_messages_and_nni_already_used():
    i18n = source("lib", "i18n.tsx")
    assert 'nniTaken: "Ce NNI est déjà associé à un compte. Contactez l\'assistance Sanad."' in i18n
    for key in ("nniTaken", "signupWelcome", "signupNoEid", "signupIdentityLater", "customerSignupTitle",
                "termsTitle", "privacyTitle", "termsUpdateIntro", "legalDraft"):
        assert i18n.count(f"  {key}: ") == 2, key  # français et arabe
    page = source("app", "inscription", "identite", "page.tsx")
    assert 'api<Answer>("auth/signup/identity", { body: { nni } })' in page
    assert 'setCanContinue(r.outcome !== "nni_not_found")' in page  # introuvable : correction obligatoire
    assert 'nni_taken: "nniTaken"' in page and 'nni_taken: "nniTaken"' in source("app", "(client)", "profil", "page.tsx")


def test_unreachable_identity_is_retried_when_the_profile_opens():
    profile = source("app", "(client)", "profil", "page.tsx")
    assert "if (!user?.identity_pending || retried.current) return;" in profile
    assert 'api<{ outcome: IdOutcome; user: User }>("me/identity", { method: "POST" })' in profile


def test_old_accounts_accept_the_terms_at_next_login():
    api = source("lib", "api.ts")
    assert 'code === "terms_required"' in api and "/connexion/conditions" in api
    assert 'api("auth/terms", { body: { version: TERMS_VERSION } })' in source("app", "connexion", "conditions", "page.tsx")


def test_identity_buttons_say_verify_with_houwiyeti_with_the_official_logo():
    i18n = source("lib", "i18n.tsx")
    assert 'idCheck: "Vérifier avec Houwiyeti",' in i18n and 'idCheck: "التحقق عبر «هويتي»",' in i18n
    for page in (("app", "(client)", "profil", "page.tsx"), ("app", "inscription", "identite", "page.tsx"),
                 ("app", "(client)", "paiement", "[policyId]", "page.tsx")):
        assert "<HouwiyetiMark />" in source(*page), page
    mark = source("components", "HouwiyetiMark.tsx")
    assert 'src="/partners/houwiyeti.png"' in mark and "onError={() => setMissing(true)}" in mark  # sinon bouclier
    gitignore = (FRONTEND.parent / ".gitignore").read_text()
    assert "frontend/public/partners/*" in gitignore  # fichier officiel hors du dépôt, comme backend/logos
