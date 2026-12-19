"use client";

import { useEffect, useState } from "react";

import { api, apiBlobUrl, type Policy } from "@/lib/api";
import { cache } from "@/lib/cache";
import { daysUntil } from "@/lib/format";
import { cachedPolicy } from "@/lib/useLoad";

/** Charge une police et l'image QR de son attestation (si elle existe). La dernière version connue
 *  (contrat ou liste des contrats, lib/cache.ts) s'affiche tout de suite, pendant l'actualisation. */
export function usePolicyQr(policyId: string, enabled: boolean, kind: "image" | "grid" = "image") {
  const [policy, setPolicy] = useState<Policy | null>(() => cachedPolicy(policyId));
  const [qr, setQr] = useState<string | null>(() => {
    const known = cachedPolicy(policyId)?.attestation;
    return known && kind === "image" ? cache.get<string>(`qr/${known.id}`) ?? null : null;
  });
  // Écran de contrôle : la grille du code, dessinée par components/QrCode.tsx (couleur --qr-ink).
  const [grid, setGrid] = useState<string[] | null>(() => {
    const known = cachedPolicy(policyId)?.attestation;
    return known && kind === "grid" ? cache.get<string[]>(`qrgrid/${known.id}`) ?? null : null;
  });
  const [error, setError] = useState("");

  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    api<Policy>(`policies/${policyId}`)
      .then(async (p) => {
        cache.set(`policies/${policyId}`, p);
        if (!alive) return;
        setPolicy(p);
        if (p.attestation && kind === "grid") {
          const key = `qrgrid/${p.attestation.id}`;
          let rows = cache.get<string[]>(key);
          if (!rows) {
            rows = (await api<{ rows: string[] }>(`attestations/${p.attestation.id}/qr`)).rows;
            cache.set(key, rows);
          }
          if (alive) setGrid(rows);
        } else if (p.attestation) {
          const key = `qr/${p.attestation.id}`;
          // Image gardée avec le reste du cache (libérée à la déconnexion) : pas de nouveau téléchargement.
          let url = cache.get<string>(key);
          if (!url) {
            url = await apiBlobUrl(`attestations/${p.attestation.id}/qr.png`);
            cache.set(key, url);
          }
          if (alive) setQr(url);
        }
      })
      .catch((e) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, [policyId, enabled, kind]);

  const valid =
    !!policy?.attestation &&
    policy.status === "active" &&
    policy.attestation.status === "valid" &&
    daysUntil(policy.starts_on) <= 0 &&
    daysUntil(policy.ends_on) >= 0;

  return { policy, qr, grid, error, valid };
}
