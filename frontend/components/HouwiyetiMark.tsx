"use client";

import { useState } from "react";

import { Icon } from "@/components/Icon";

/**
 * Logo de Houwiyeti (identité numérique, ANRPTS) dans les boutons « Vérifier avec Houwiyeti ». Fichier officiel
 * déposé dans public/partners/houwiyeti.png, hors du dépôt (voir public/partners/LISEZMOI.md) : jamais redessiné.
 * Sans fichier : un bouclier. Décoratif (le libellé du bouton dit déjà « Houwiyeti »).
 */
export function HouwiyetiMark({ size = 36 }: { size?: number }) {
  const [missing, setMissing] = useState(false);
  if (missing) return <Icon name="shield" size={20} strokeWidth={2} />;
  return (
    // eslint-disable-next-line @next/next/no-img-element -- petit logo local, sans optimisation d'image
    <img src="/partners/houwiyeti.png" alt="" width={size} height={size} className="houwiyeti-mark"
      onError={() => setMissing(true)} />
  );
}
