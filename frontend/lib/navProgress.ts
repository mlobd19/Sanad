import { useSyncExternalStore } from "react";

/**
 * Changements d'écran en cours (liens de components/NavLink.tsx via useLinkStatus, useNav().push) :
 * tant qu'il y en a un, la fine barre de progression s'affiche (components/NavProgress.tsx), après 150 ms.
 * Aussi : où la placer (sous la barre du haut quand il y en a une) et quel bouton marquer « appuyé ».
 */
let pending = 0;
let docks = 0;
const listeners = new Set<() => void>();

function emit() {
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Un changement d'écran commence ; la fonction renvoyée le termine (une seule fois). */
export function beginNavigation(): () => void {
  pending += 1;
  emit();
  let done = false;
  return () => {
    if (done) return;
    done = true;
    pending -= 1;
    emit();
  };
}

/** Une barre du haut accueille la barre de progression tant qu'elle est affichée. */
export function dockProgress(): () => void {
  docks += 1;
  emit();
  return () => {
    docks -= 1;
    emit();
  };
}

export function useNavigationPending() {
  return useSyncExternalStore(subscribe, () => pending > 0, () => false);
}

export function useProgressDocked() {
  return useSyncExternalStore(subscribe, () => docks > 0, () => false);
}

// --- Bouton à l'origine d'une navigation après une action (useNav().push) -------------------------------

let last: { element: Element; at: number } | null = null;

/** Retient le dernier lien ou bouton activé (clic, toucher, Entrée dans un formulaire). */
export function rememberActivation(element: Element | null) {
  if (element) last = { element, at: Date.now() };
}

/** Une navigation part après une action récente : le bouton touché reste « appuyé » jusqu'à l'arrivée
 *  (data-pressed, app/globals.css). La fonction renvoyée retire la marque. */
export function markPressed(): () => void {
  const target = last && Date.now() - last.at < 10_000 && last.element.isConnected ? last.element : null;
  if (!target) return () => undefined;
  target.setAttribute("data-pressed", "");
  return () => target.removeAttribute("data-pressed");
}
