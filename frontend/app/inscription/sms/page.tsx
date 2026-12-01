"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { useNav } from "@/components/NavLink";
import { OtpCodeForm, type OtpResult } from "@/components/OtpLogin";
import { api, pinUrl, setToken } from "@/lib/api";
import { formatPhone } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { clearDraft, readDraft, signupPath, type SignupDraft } from "@/lib/signup";

/** Inscription, étape 2 : code SMS. Il crée le compte (conditions acceptées) ; la suite est sur le serveur. */
export default function SignupSmsPage() {
  const { t } = useI18n();
  const router = useRouter();
  const nav = useNav();
  const [draft, setDraft] = useState<SignupDraft | null>(null);

  useEffect(() => {
    setDraft(readDraft());
  }, []);

  if (!draft?.terms) return null; // le cadre renvoie à l'étape 1

  const body = { phone: draft.phone, terms_version: draft.terms };

  async function verify(code: string) {
    const result = await api<OtpResult>("auth/otp/verify", { body: { ...body, code } }); // erreur → sous le code
    setToken(result.token);
    clearDraft(); // désormais, l'étape vient du serveur
    const next = signupPath(result.signup_step);
    // Numéro qui avait déjà un compte terminé : connexion habituelle (code PIN du compte).
    if (next) nav.push(next);
    else router.replace(pinUrl());
  }

  return (
    <OtpCodeForm
      sentTo={formatPhone(draft.phone)}
      onSubmit={verify}
      onResend={() => api("auth/otp/request", { body }).then(() => undefined)}
      onBack={() => nav.push("/inscription")}
      backLabel={t("changeNumber")}
    />
  );
}
