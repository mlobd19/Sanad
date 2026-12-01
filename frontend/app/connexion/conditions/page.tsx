"use client";

import NextLink from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";

import { LanguageButton } from "@/components/LanguageButton";
import { StackedLogo } from "@/components/Logo";
import { ErrorLine } from "@/components/Shell";
import { ThemeIconButton } from "@/components/ThemeChoice";
import { api, ApiError, getToken } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { safeReturn } from "@/lib/spaces";
import { TERMS_VERSION } from "@/lib/terms";

/** Compte créé avant les conditions (ou textes modifiés) : une case, un bouton, puis retour à l'écran demandé. */
export default function TermsUpdatePage() {
  return (
    <Suspense fallback={<div className="app" style={{ background: "var(--green-deep)" }} />}>
      <TermsUpdate />
    </Suspense>
  );
}

function TermsUpdate() {
  const { t } = useI18n();
  const router = useRouter();
  const params = useSearchParams();
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!getToken()) router.replace("/connexion");
  }, [router]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("auth/terms", { body: { version: TERMS_VERSION } });
      router.replace(safeReturn(params.get("retour")));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("error"));
      setBusy(false);
    }
  }

  return (
    <div className="app" style={{ background: "var(--green-deep)" }}>
      <div className="pin-head">
        <div className="head-actions" style={{ justifyContent: "flex-end" }}>
          <LanguageButton />
          <ThemeIconButton />
        </div>
        <StackedLogo size={56} onDark />
      </div>
      <main className="sheet">
        <form className="stack" onSubmit={submit} style={{ gap: 20, flex: 1 }}>
          <div className="stack" style={{ gap: 6 }}>
            <h1 className="title">{t("termsUpdateTitle")}</h1>
            <p className="ink2" style={{ margin: 0 }}>{t("termsUpdateIntro")}</p>
          </div>
          <div className="field">
            <label className="terms-check">
              <input type="checkbox" className="check" required checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
              <span>
                {t("termsAcceptBefore")} <NextLink href="/conditions">{t("termsLink")}</NextLink>
                {t("termsAcceptMiddle")}<NextLink href="/confidentialite">{t("privacyLink")}</NextLink>
              </span>
            </label>
          </div>
          <ErrorLine message={error} />
          <div className="grow" />
          <button className="btn primary block tall" disabled={busy}>
            {busy ? <span className="spinner sm" /> : t("continue")}
          </button>
        </form>
      </main>
    </div>
  );
}
