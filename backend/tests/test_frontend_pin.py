"""Code PIN dans l'app : pavé virtuel aux touches mélangées, écrans du code, textes FR + AR.

Le frontend n'a pas d'outil de test : ces vérifications lisent ses sources (comme test_logo.py).
"""
import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def source(*parts: str) -> str:
    return FRONTEND.joinpath(*parts).read_text(encoding="utf-8")


PAD = ("components", "SecurePinPad.tsx")
SCREENS = [("app", "connexion", "code", "page.tsx"), ("app", "(client)", "profil", "code", "page.tsx")]


def test_pad_never_uses_an_input_or_the_phone_keyboard():
    for parts in [PAD, *SCREENS, ("lib", "pin.ts")]:
        code = source(*parts)
        assert not re.search(r"<input[ >]", code) and "inputMode" not in code
        assert "localStorage" not in code and "sessionStorage" not in code  # jamais dans le navigateur
        assert "console." not in code  # jamais dans les journaux


def test_pad_has_a_fixed_phone_layout():
    pad = source(*PAD)
    # 1 2 3 / 4 5 6 / 7 8 9 / (vide) 0 Effacer, identique en français et en arabe (grille en dir="ltr").
    assert 'const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "empty", "0", "erase"] as const;' in pad
    assert 'className="pinpad" role="group"' in pad and 'dir="ltr"' in pad
    lib = source("lib", "pin.ts")
    for gone in ("getRandomValues", "shuffledDigits", "randomBelow", "Math.random"):
        assert gone not in lib and gone not in pad
    assert "Clavier sécurisé" not in source("lib", "i18n.tsx")
    for screen in SCREENS:
        assert "key={round}" in source(*screen)  # nouvelle étape ou erreur : saisie vidée


def test_pressed_keys_light_up():
    pad = source(*PAD)
    assert '<button key={key} type="button" onClick={() => press(key)} disabled={busy} aria-label={key}' in pad
    assert 'aria-label={t("pinEraseLabel")}' in pad and 'role="group"' in pad
    assert 'className="pin-dots" aria-hidden="true"' in pad and 'aria-live="polite"' in pad
    assert "if (entered.current.length === PIN_LENGTH) onComplete(entered.current)" in pad  # 4e chiffre
    assert "navigator.vibrate?.(10)" in pad  # bref retour tactile
    # Doigt, souris (pointerdown / relâchement) et clavier physique (0-9, Retour arrière, Entrée, Espace).
    for hook in ("onPointerDown: on", "onPointerUp: off", "onPointerLeave: off", "onPointerCancel: off"):
        assert hook in pad
    assert 'window.addEventListener("keydown", down)' in pad and 'window.addEventListener("keyup", up)' in pad
    assert 'if (/^[0-9]$/.test(e.key)) return e.key as PadKey;' in pad and 'e.key === "Backspace" ? "erase"' in pad
    css = source("app", "globals.css")
    rule = css.split(".pinpad button {", 1)[1].split("}", 1)[0]
    assert "-webkit-tap-highlight-color: transparent" in rule
    assert "transform 150ms ease-out" in rule and "background-color 150ms ease-out" in rule  # fondu au relâchement
    assert int(re.search(r"min-height: (\d+)px", rule).group(1)) >= 56
    assert (".pinpad button.is-lit { background: var(--green); border-color: var(--green); color: var(--on-green); "
            "transform: scale(0.96); transition: none; }") in css
    assert ".pinpad .pin-erase.is-lit { background: var(--line);" in css
    assert ".pinpad button:focus-visible { outline: 3px solid var(--green);" in css
    reduced = css.split("/* « Réduire les animations » : la couleur change", 1)[1].split("\n}", 1)[0]
    assert ".pinpad button, .pinpad button.is-lit { transition: none; transform: none; }" in reduced
    small = css.split("@media (max-height: 760px) {\n  .pin-head", 1)[1].split("\n}", 1)[0]
    assert int(re.search(r"\.pinpad button \{ min-height: (\d+)px", small).group(1)) >= 56
    section = css.split("/* --- Code PIN", 1)[1].replace("color: #fff", "")
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b", section)  # couleurs par les variables seulement


def test_pin_texts_exist_in_french_and_arabic():
    i18n = source("lib", "i18n.tsx")
    for key in ["pinChooseTitle", "pinConfirmTitle", "pinEnterTitle", "pinForgot", "pinTooSimple", "pinWrong",
                "pinBlocked", "pinChangeTitle", "pinOldTitle", "pinNewTitle", "pinErase", "pinEraseLabel"]:
        assert i18n.count(f"  {key}: ") == 2, key
    assert 'pinTooSimple: "Code trop simple, choisissez-en un autre"' in i18n
    assert ('pinWrong: "one: Code incorrect, il vous reste {n} essai | other: Code incorrect, il vous reste {n} essais"'
            in i18n)
    assert not re.search(r"\w\(s\)", i18n)  # jamais « essai(s) »


def test_customers_reach_the_pin_screen_after_sms_and_when_locked():
    login = source("app", "connexion", "page.tsx")
    assert '"pinBlocked"' in login
    api = source("lib", "api.ts")
    assert 'code === "pin_required" || code === "pin_setup"' in api
    assert "window.location.href = gateUrl(code, path + window.location.search)" in api
    pin_screen = source(*SCREENS[0])
    # « Code oublié ? » : juste après le SMS (nouvel appareil), nouveau code ici ; sinon retour au code SMS.
    assert 'onClick={forgot}' in pin_screen and 'await logout(router, "customer", "?oubli=1")' in pin_screen
    assert 'if (status?.state === "verify")' in pin_screen and 'params.get("oubli") === "1"' in pin_screen
    assert 'router.replace(signupPath(signup_step) ?? (forgot ? "/connexion/code?oubli=1" : pinUrl()))' in login
    assert '{ id: "pinChange", depth: 1, title: "pinChangeTitle"' in source("lib", "screens.ts")
    assert 'href="/profil/code"' in source("app", "(client)", "profil", "page.tsx")


def test_profile_explains_the_pin_and_devices():
    i18n = source("lib", "i18n.tsx")
    assert "30 jours sur chaque téléphone" not in i18n and "30 يوما على كل هاتف" not in i18n
    hint = re.search(r'  devicesHint: "([^"]+)"', i18n).group(1)
    assert "à chaque ouverture" in hint and "« Code oublié ? »" in hint and "déconnectés" in hint
    assert i18n.count("  pinResetHint: ") == 2 and i18n.count("  pinRemember: ") == 2


def test_dots_sit_in_the_middle_of_the_free_space():
    pad = source(*PAD)
    assert '<div className="pin-intro">' in pad and '<div className="pin-entry">' in pad
    css = source("app", "globals.css")
    assert ".pin-entry { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;" in css
    assert '.pin-entry::before { content: ""; height: 22px; }' in css  # contrepoids du message d'erreur
    assert 'className="content pin-change"' in source(*SCREENS[1])  # pas de barre du bas : pas de marge pour elle


def test_contracts_tab_has_no_subscribe_buttons():
    contracts = source("app", "(client)", "contrats", "page.tsx")
    assert 'href="/vehicule"' not in contracts and 'href="/voyage"' not in contracts
    assert "newTrip" not in source("lib", "i18n.tsx")


def test_pin_title_is_centred_without_greeting():
    assert "helloName" not in source(*SCREENS[0])  # pas de « Bonjour, … » sur l'écran du code
    css = source("app", "globals.css")
    assert ".pin-intro { display: flex; flex-direction: column; gap: 8px; padding-top: 19px; text-align: center; }" in css
    assert "  .pin-intro { padding-top: 9px; }" in css  # petit écran
