"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react";

import { useI18n } from "@/lib/i18n";
import { PIN_LENGTH } from "@/lib/pin";
import { ErrorLine } from "./Shell";

type Props = {
  /** Titre de l'étape (« Choisissez votre code »…), relié au pavé pour les lecteurs d'écran. */
  title: string;
  hint?: ReactNode;
  error?: string;
  busy?: boolean;
  /** Appelée au 4e chiffre (validation automatique). Pour une nouvelle étape, l'appelant change la `key`
   *  du pavé : saisie vidée. */
  onComplete: (pin: string) => void;
  footer?: ReactNode;
};

/** Disposition fixe d'un clavier de téléphone, identique en français et en arabe. */
const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "empty", "0", "erase"] as const;
type PadKey = (typeof KEYS)[number];

/**
 * Pavé numérique du code PIN : grille 3 × 4 à disposition fixe (1 2 3 / 4 5 6 / 7 8 9 / vide 0 Effacer).
 * Jamais de champ de saisie ni de clavier du téléphone : aucune suggestion, aucune mémorisation. Quatre
 * points pour la saisie, aucun chiffre affiché. La touche appuyée s'illumine (doigt, souris ou clavier
 * physique : 0-9, Retour arrière), avec un bref retour tactile quand le téléphone le permet.
 */
export function SecurePinPad({ title, hint, error, busy = false, onComplete, footer }: Props) {
  const { t } = useI18n();
  const [count, setCount] = useState(0);
  const [lit, setLit] = useState<PadKey | null>(null); // touche illuminée (appuyée)
  const entered = useRef(""); // le code en cours, en mémoire seulement
  const titleId = useId();

  function press(digit: string) {
    if (busy || entered.current.length >= PIN_LENGTH) return;
    navigator.vibrate?.(10);
    entered.current += digit;
    setCount(entered.current.length);
    if (entered.current.length === PIN_LENGTH) onComplete(entered.current);
  }

  function erase() {
    if (busy || !entered.current) return;
    navigator.vibrate?.(10);
    entered.current = entered.current.slice(0, -1);
    setCount(entered.current.length);
  }

  // Les fonctions changent à chaque rendu : le clavier physique les lit par une référence à jour.
  const actions = useRef({ press, erase });
  useEffect(() => {
    actions.current = { press, erase };
  });

  // Clavier physique : chiffres et Retour arrière, avec la même touche illuminée qu'au doigt.
  useEffect(() => {
    function keyOf(e: KeyboardEvent): PadKey | null {
      if (e.ctrlKey || e.metaKey || e.altKey) return null;
      if (/^[0-9]$/.test(e.key)) return e.key as PadKey;
      return e.key === "Backspace" ? "erase" : null;
    }
    function down(e: KeyboardEvent) {
      const key = keyOf(e);
      if (!key) return;
      e.preventDefault();
      setLit(key);
      if (e.repeat) return;
      if (key === "erase") actions.current.erase();
      else actions.current.press(key);
    }
    function up(e: KeyboardEvent) {
      if (keyOf(e)) setLit(null);
    }
    const typed = entered;
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      typed.current = "";
    };
  }, []);

  /** Illumination au doigt et à la souris : allumée à l'appui, éteinte au relâchement (fondu en CSS). */
  function lightProps(key: PadKey) {
    const off = () => setLit((current) => (current === key ? null : current));
    // Touche inactive (envoi en cours, rien à effacer) : rien ne s'allume.
    const on = () => { if (!busy && !(key === "erase" && count === 0)) setLit(key); };
    const activation = (e: ReactKeyboardEvent) => e.key === "Enter" || e.key === " ";
    return {
      className: [key === "erase" ? "pin-erase" : "", lit === key ? "is-lit" : ""].filter(Boolean).join(" ") || undefined,
      onPointerDown: on,
      onPointerUp: off,
      onPointerLeave: off,
      onPointerCancel: off,
      // Entrée ou Espace sur la touche qui a le focus : même effet.
      onKeyDown: (e: ReactKeyboardEvent) => { if (activation(e)) on(); },
      onKeyUp: (e: ReactKeyboardEvent) => { if (activation(e)) off(); },
    };
  }

  return (
    <div className="pin-step">
      <div className="pin-intro">
        <h2 className="title" id={titleId}>{title}</h2>
        {hint && <p className="ink2">{hint}</p>}
      </div>
      {/* Points et message au milieu de l'espace libre, entre le titre et le pavé. */}
      <div className="pin-entry">
        <div className="pin-dots" aria-hidden="true">
          {Array.from({ length: PIN_LENGTH }, (_, i) => <span key={i} className={i < count ? "on" : ""} />)}
        </div>
        <p className="sr-only" aria-live="polite">{t("pinProgress", { n: count })}</p>
        <ErrorLine message={error} style={{ textAlign: "center" }} />
      </div>
      <div className="pinpad" role="group" aria-labelledby={titleId} dir="ltr" aria-busy={busy}>
        {KEYS.map((key) =>
          key === "empty" ? (
            <span key="empty" aria-hidden="true" />
          ) : key === "erase" ? (
            <button key="erase" type="button" onClick={erase} disabled={busy || count === 0}
              aria-label={t("pinEraseLabel")} {...lightProps("erase")}>
              {t("pinErase")}
            </button>
          ) : (
            <button key={key} type="button" onClick={() => press(key)} disabled={busy} aria-label={key}
              {...lightProps(key)}>
              {key}
            </button>
          ),
        )}
      </div>
      {footer}
    </div>
  );
}
