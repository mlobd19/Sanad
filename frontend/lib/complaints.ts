import type { Complaint, Policy } from "./api";
import { destinationsLabel } from "./countries";
import { formatPlate } from "./format";
import type { Lang } from "./i18n";

/** Contrat d'une réclamation : plaque du véhicule ou destinations du voyage. */
export function complaintCover(c: Pick<Complaint, "policy_reference" | "policy_branch">, lang: Lang): string {
  if (!c.policy_reference) return "";
  return c.policy_branch === "travel" ? destinationsLabel(c.policy_reference.split("-"), lang, 2) : formatPlate(c.policy_reference);
}

/** Libellé d'un contrat dans la liste du formulaire : « 66 02 BA 00 · NASR · Tiers étendu ». */
export function policyOption(p: Pick<Policy, "plate" | "trip" | "insurer" | "product">, lang: Lang): string {
  const cover = p.trip ? destinationsLabel(p.trip.destinations, lang, 2) : formatPlate(p.plate);
  return `${cover} · ${p.insurer} · ${p.product}`;
}
