"use client";

import NextLink, { useLinkStatus } from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, useTransition, type ComponentProps, type MouseEvent } from "react";

import { beginNavigation, markPressed } from "@/lib/navProgress";
import { navTypes } from "@/lib/transitions";

type Press = "idle" | "clicked" | "pending";

/** Clic que le navigateur garde pour lui (nouvel onglet, téléchargement…) : pas de changement d'écran ici. */
function opensElsewhere(e: MouseEvent<HTMLAnchorElement>) {
  const target = e.currentTarget.getAttribute("target");
  return e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0 || (!!target && target !== "_self")
    || e.currentTarget.hasAttribute("download");
}

/** Dans le lien : état « en cours » de sa navigation (useLinkStatus de Next.js), remonté au lien et à la
 *  barre de progression. Ne rend rien. */
function LinkPending({ onChange }: { onChange: (pending: boolean) => void }) {
  const { pending } = useLinkStatus();
  useEffect(() => {
    if (!pending) return;
    onChange(true);
    const end = beginNavigation();
    return () => {
      end();
      onChange(false);
    };
  }, [pending, onChange]);
  return null;
}

/**
 * Lien de l'app : celui de Next.js (préchargement), avec le sens de la transition de vue
 * (avancer, revenir, changer d'onglet) calculé d'après les écrans de départ et d'arrivée.
 * Retour immédiat : le lien touché reste « appuyé » (data-pressed) jusqu'à l'arrivée du nouvel écran,
 * la barre de progression paraît après 150 ms (components/NavProgress.tsx) et un second toucher pendant
 * le chargement ne relance rien.
 * À utiliser pour toute navigation ; router.push seulement après une action (useNav).
 */
export function Link({ href, transitionTypes, onClick, children, ...props }: ComponentProps<typeof NextLink>) {
  const path = usePathname();
  const target = typeof href === "string" ? href : href.pathname ?? "";
  const [press, setPress] = useState<Press>("idle");

  const onPending = useCallback(
    (pending: boolean) => setPress((current) => (pending ? "pending" : current === "pending" ? "idle" : current)),
    [],
  );

  // Écran déjà prêt (préchargé) : Next.js ne passe pas par « en cours » ; l'état appuyé s'efface vite.
  useEffect(() => {
    if (press !== "clicked") return;
    const id = window.setTimeout(() => setPress((current) => (current === "clicked" ? "idle" : current)), 150);
    return () => window.clearTimeout(id);
  }, [press]);

  function handleClick(e: MouseEvent<HTMLAnchorElement>) {
    onClick?.(e);
    if (e.defaultPrevented || opensElsewhere(e)) return;
    if (press !== "idle") {
      e.preventDefault(); // second toucher pendant le chargement : rien ne repart
      return;
    }
    setPress("clicked");
  }

  return (
    <NextLink
      href={href}
      transitionTypes={transitionTypes ?? navTypes(path, target)}
      onClick={handleClick}
      data-nav=""
      data-pressed={press !== "idle" ? "" : undefined}
      aria-busy={press === "pending" || undefined}
      {...props}
    >
      {children}
      <LinkPending onChange={onPending} />
    </NextLink>
  );
}

/**
 * Navigation après une action (paiement, envoi d'un formulaire), avec le même sens de transition. Même
 * retour que les liens : bouton touché « appuyé » et barre de progression jusqu'à l'arrivée de l'écran ;
 * la même adresse demandée de nouveau pendant le chargement ne relance rien.
 */
export function useNav() {
  const router = useRouter();
  const path = usePathname();
  const [pending, startTransition] = useTransition();
  const going = useRef<string | null>(null); // adresse en cours de chargement
  const release = useRef<() => void>(() => undefined); // retire l'état appuyé du bouton touché
  const seen = useRef(false); // la navigation est passée par « en cours »

  const settle = useCallback(() => {
    release.current();
    release.current = () => undefined;
    going.current = null;
  }, []);

  useEffect(() => {
    if (!pending) return;
    seen.current = true;
    const end = beginNavigation();
    return () => {
      end();
      settle();
    };
  }, [pending, settle]);

  return useMemo(() => {
    const go = (method: "push" | "replace") => (href: string) => {
      if (going.current === href) return;
      settle();
      going.current = href;
      release.current = markPressed();
      seen.current = false;
      startTransition(() => router[method](href, { transitionTypes: navTypes(path, href) }));
      // Écran déjà prêt : la navigation ne passe pas par « en cours » ; l'état appuyé s'efface vite.
      window.setTimeout(() => {
        if (!seen.current && going.current === href) settle();
      }, 150);
    };
    return { push: go("push"), replace: go("replace") };
  }, [router, path, settle]);
}
