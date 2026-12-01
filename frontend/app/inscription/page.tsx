"use client";

import NextLink from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { useNav } from "@/components/NavLink";
import { PhoneInput } from "@/components/PhoneInput";
import { ErrorLine } from "@/components/Shell";
import { api, ApiError } from "@/lib/api";
import { localPhone } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { readDraft, saveDraft } from "@/lib/signup";
import { TERMS_VERSION } from "@/lib/terms";

/** Inscription, étape 1 : téléphone et acceptation des conditions (obligatoire avant tout code SMS). */
export default function SignupPhonePage() {
  const { t } = useI18n();
  const nav = useNav();
  const [phone, setPhone] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Numéro saisi sur /connexion (ou inscription reprise) : déjà rempli.
  useEffect(() => {
    const draft = readDraft();
    if (draft) {
      setPhone(localPhone(draft.phone));
      setAccepted(draft.terms === TERMS_VERSION);
    }
  }, []);

  // Gardé à chaque changement : la lecture des conditions (autre page) ne fait rien perdre.
  function remember(nextPhone: string, nextAccepted: boolean) {
    saveDraft({ phone: nextPhone, terms: nextAccepted ? TERMS_VERSION : "", step: "phone" });
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("auth/otp/request", { body: { phone, terms_version: TERMS_VERSION } });
      saveDraft({ phone, terms: TERMS_VERSION, step: "sms" });
      nav.push("/inscription/sms");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("error"));
      setBusy(false);
    }
  }

  return (
    <form className="stack" onSubmit={submit} style={{ gap: 16 }}>
      <p className="ink2" style={{ margin: 0 }}>{t("signupPhoneIntro")}</p>
      <div className="field">
        <label htmlFor="signup-phone">{t("phoneLabel")}</label>
        <PhoneInput id="signup-phone" value={phone} onChange={(v) => { setPhone(v); remember(v, accepted); }} />
      </div>
      <div className="field">
        <label className="terms-check">
          <input type="checkbox" className="check" required checked={accepted}
            onChange={(e) => { setAccepted(e.target.checked); remember(phone, e.target.checked); }} />
          <span>
            {t("termsAcceptBefore")} <NextLink href="/conditions">{t("termsLink")}</NextLink>
            {t("termsAcceptMiddle")}<NextLink href="/confidentialite">{t("privacyLink")}</NextLink>
          </span>
        </label>
      </div>
      <ErrorLine message={error} />
      <button className="btn primary block tall" disabled={busy || phone.length < 8}>
        {busy ? <span className="spinner sm" /> : t("sendCode")}
      </button>
    </form>
  );
}
