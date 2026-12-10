"use client";

import { useEffect } from "react";

import { useI18n } from "@/lib/i18n";
import { dockProgress, rememberActivation, useNavigationPending, useProgressDocked } from "@/lib/navProgress";

/**
 * Fine barre de progression indéterminée (couleur --green) pendant un changement d'écran : visible
 * seulement si le nouvel écran n'est pas prêt après 150 ms (délai en CSS), retirée dès son arrivée.
 * `docked` : sous la barre du haut (TopBar). Sinon (layout racine) : en haut de l'écran, quand aucune
 * barre du haut ne l'accueille. Aucune barre avec « réduire les animations » (app/globals.css).
 */
export function NavProgress({ docked = false }: { docked?: boolean }) {
  const { t } = useI18n();
  const pending = useNavigationPending();
  const hasDock = useProgressDocked();

  useEffect(() => (docked ? dockProgress() : undefined), [docked]);

  // Barre de la racine (une seule) : retient le lien ou le bouton touché, pour useNav().push.
  useEffect(() => {
    if (docked) return;
    const onClick = (e: Event) => rememberActivation((e.target as Element | null)?.closest?.("a, button") ?? null);
    const onSubmit = (e: Event) => rememberActivation((e as SubmitEvent).submitter);
    document.addEventListener("click", onClick, true);
    document.addEventListener("submit", onSubmit, true);
    return () => {
      document.removeEventListener("click", onClick, true);
      document.removeEventListener("submit", onSubmit, true);
    };
  }, [docked]);

  if (!pending || (!docked && hasDock)) return null;
  return <div className={docked ? "nav-progress docked" : "nav-progress"} role="progressbar" aria-label={t("loading")} />;
}
