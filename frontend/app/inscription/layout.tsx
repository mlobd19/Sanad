"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, ViewTransition, type ReactNode } from "react";

import { Icon } from "@/components/Icon";
import { LanguageButton } from "@/components/LanguageButton";
import { Wordmark } from "@/components/Logo";
import { Link } from "@/components/NavLink";
import { ThemeIconButton } from "@/components/ThemeChoice";
import { api, ApiError, getToken } from "@/lib/api";
import { useI18n, type Key } from "@/lib/i18n";
import { readDraft, SIGNUP_STEPS, signupPath } from "@/lib/signup";
import { SCREEN_ANIMATION } from "@/lib/transitions";

/** Retour d'une étape : 2 → 1, 4 → 3 ; 1 → connexion. Pas de retour au code SMS une fois validé (étape 3). */
const BACK: Record<string, string | undefined> = {
  "/inscription": "/connexion",
  "/inscription/sms": "/inscription",
  "/inscription/code": "/inscription/identite",
};

/**
 * Inscription d'un particulier en 4 étapes (numéro inconnu sur /connexion) : téléphone et conditions, code SMS,
 * NNI, code PIN. Indicateur d'étapes vertical (en cours en --green, à venir grisées, faites cochées) ; l'écran
 * de l'étape en cours s'affiche sous son titre, avec les transitions habituelles (nav-forward / nav-back).
 * Reprise : avant le code SMS, d'après le brouillon de l'appareil (lib/signup.ts) ; après, d'après le serveur.
 */
export default function SignupLayout({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const router = useRouter();
  const pathname = usePathname();
  const current = SIGNUP_STEPS.findIndex((step) => step.path === pathname);

  // Garde-fou : chaque étape seulement quand son tour est venu.
  useEffect(() => {
    if (!getToken()) {
      // Avant le code SMS : le brouillon dit où reprendre ; les étapes 3 et 4 demandent le code SMS validé.
      const draft = readDraft();
      if (current >= 2) router.replace(draft?.step === "sms" ? "/inscription/sms" : "/inscription");
      else if (current === 1 && !draft?.terms) router.replace("/inscription");
      return;
    }
    api<{ step: string | null }>("auth/signup")
      .then(({ step }) => {
        const target = signupPath(step);
        if (!target) router.replace("/"); // inscription terminée : l'app
        else if (current < 2 || (target === "/inscription/identite" && current === 3)) router.replace(target);
      })
      .catch((err) => {
        // 401 : connexion d'après le SMS expirée (api() l'a oubliée) → reprise par le code SMS ;
        // 403 : compte déjà installé (code PIN) ou compte pro → l'app décide.
        if (err instanceof ApiError && err.status === 401) router.replace("/connexion");
        else router.replace("/");
      });
  }, [current, router]);

  const back = BACK[pathname];

  return (
    <div className="app" style={{ background: "var(--green-deep)" }}>
      <header className="signup-head">
        {back ? (
          <Link href={back} className="iconbtn" aria-label={t("back")}><Icon name="back" size={24} strokeWidth={2.2} /></Link>
        ) : <span className="iconbtn-space" aria-hidden="true" />}
        <Wordmark name={t("appName")} size={18} onDark />
        <div className="head-actions">
          <LanguageButton />
          <ThemeIconButton />
        </div>
      </header>

      <main className={`sheet signup-sheet${current === SIGNUP_STEPS.length - 1 ? " last" : ""}`}>
        <h1 className="title">{t("customerSignupTitle")}</h1>
        <ol className="signup-steps" aria-label={t("signupStepsLabel")}>
          {SIGNUP_STEPS.map((step, i) => {
            const state = i < current ? "done" : i === current ? "current" : "todo";
            return (
              <li key={step.path} className={state} aria-current={state === "current" ? "step" : undefined}>
                <span className="signup-dot" aria-hidden="true">
                  {state === "done" ? <Icon name="check" size={18} strokeWidth={3} /> : i + 1}
                </span>
                <span className="signup-label">
                  {t(step.key as Key)}
                  <span className="sr-only"> · {t(state === "done" ? "signupDone" : state === "current" ? "signupCurrent" : "signupTodo")}</span>
                </span>
                {state === "current" && (
                  <div className="signup-body">
                    <ViewTransition key={pathname} enter={SCREEN_ANIMATION} exit={SCREEN_ANIMATION} default="none">
                      <div className="signup-screen">{children}</div>
                    </ViewTransition>
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      </main>
    </div>
  );
}
