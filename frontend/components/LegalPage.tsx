"use client";

import { useRouter } from "next/navigation";

import { Icon } from "@/components/Icon";
import { LanguageButton } from "@/components/LanguageButton";
import { ThemeIconButton } from "@/components/ThemeChoice";
import { useI18n, type Key } from "@/lib/i18n";
import { TERMS_VERSION } from "@/lib/terms";

/** Page légale (conditions d'utilisation, politique de confidentialité), français et arabe, texte provisoire. */
export function LegalPage({ title, sections }: { title: Key; sections: { heading: Key; body: Key }[] }) {
  const { t } = useI18n();
  const router = useRouter();

  // Retour à l'écran d'avant (inscription, profil…) ; ouverte seule : l'accueil.
  function back() {
    if (window.history.length > 1) router.back();
    else router.replace("/");
  }

  return (
    <div className="app" style={{ background: "var(--green-deep)" }}>
      {/* En-tête vert profond, comme la connexion et l'inscription (boutons de langue et de thème blancs). */}
      <header className="signup-head legal-head">
        <button type="button" className="iconbtn" onClick={back} aria-label={t("back")}>
          <Icon name="back" size={24} strokeWidth={2.2} />
        </button>
        <h1>{t(title)}</h1>
        <div className="head-actions">
          <LanguageButton />
          <ThemeIconButton />
        </div>
      </header>
      <main className="sheet legal">
        <p className="banner sand" role="note" style={{ margin: 0 }}>
          <strong>{t("legalDraft")}</strong>
        </p>
        <p className="small muted" style={{ margin: 0 }}>{t("legalVersion", { version: `\u2066${TERMS_VERSION}\u2069` /* date isolée : « 2026-12 » aussi en arabe */ })}</p>
        {sections.map((section) => (
          <section key={section.heading}>
            <h2>{t(section.heading)}</h2>
            <p>{t(section.body)}</p>
          </section>
        ))}
      </main>
    </div>
  );
}
