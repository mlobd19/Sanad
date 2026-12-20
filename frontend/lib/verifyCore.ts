/**
 * App de contrôle (/verifier) : règle de vérification d'une attestation SANS RÉSEAU.
 *
 * Copie exacte de la règle de référence du backend (backend/apps/attestations/offline.py, `offline_check`) :
 * les vecteurs de test partagés (tests/verify-vectors.json, générés par `manage.py export_verify_vectors`)
 * doivent donner ici exactement les mêmes résultats (`npm run test:verify`).
 *
 * Jeton : base64url(contenu JSON).base64url(signature Ed25519 du contenu) ; « k » désigne la clé de Sanad
 * qui l'a signé. Aucun import de l'app (ni « @/ » ni JSON) : Node exécute ce fichier tel quel dans les tests.
 */
import { verifyAsync } from "@noble/ed25519";

export type Status = "valid" | "expired" | "not_yet_valid" | "revoked" | "forged" | "unknown_key";

/** Clés publiques de Sanad par identifiant (« k »), en base64 : ce que renvoie /api/verify/keys. */
export type Keys = Record<string, string>;

export type OfflineResult = {
  status: Status;
  number?: string;
  insurer?: string; // identifiant de la compagnie (annuaire : nom affiché)
  product?: string; // code de la formule (annuaire : nom affiché)
  valid_from?: string; // AAAA-MM-JJ
  valid_to?: string;
  branch?: "auto" | "travel";
  plate?: string; // auto : immatriculation enregistrée (« 6602BA00 »)
  passport_end?: string; // voyage : 3 derniers caractères du passeport
  destinations?: string[]; // voyage : codes ISO des pays
};

/** Numéro d'attestation saisi à la main (secours, sans signature à vérifier). */
export const NUMBER_PATTERN = /^SN-\d{4}-\d{6}$/;

/** Au-delà, la liste des annulations gardée sur le téléphone est trop ancienne (affichée en orange). */
export const STALE_AFTER_DAYS = 7;

/** Contenu scanné ou saisi : adresse …/v/<jeton> ou jeton seul → jeton. */
export function parseInput(text: string): string {
  let value = (text ?? "").trim();
  const at = value.lastIndexOf("/v/");
  if (at >= 0) value = value.slice(at + 3);
  value = value.split("?", 1)[0].split("#", 1)[0];
  return value.replace(/^[/ ]+|[/ ]+$/g, "");
}

/** Numéro saisi à la main, mis en forme (« sn 2026 000101 » → « SN-2026-000101 ») ; null sinon. */
export function parseNumber(text: string): string | null {
  const digits = (text ?? "").toUpperCase().replace(/[^0-9]/g, "");
  const candidate = /^\s*(SN)?[\s-]*\d{4}[\s-]*\d{6}\s*$/i.test(text ?? "") ? `SN-${digits.slice(0, 4)}-${digits.slice(4)}` : "";
  return NUMBER_PATTERN.test(candidate) ? candidate : null;
}

/** Date du jour en Mauritanie (Africa/Nouakchott : UTC toute l'année, sans heure d'été), « AAAA-MM-JJ ». */
export function todayInMauritania(now: Date = new Date()): string {
  return now.toISOString().slice(0, 10);
}

/** Liste des annulations plus vieille que STALE_AFTER_DAYS (ou absente). */
export function isStale(updatedAt: string | null | undefined, now: Date = new Date()): boolean {
  if (!updatedAt) return true;
  const time = Date.parse(updatedAt);
  return Number.isNaN(time) || now.getTime() - time > STALE_AFTER_DAYS * 24 * 3600 * 1000;
}

/** Règle sans réseau : signature (clé désignée par « k »), annulation, puis dates. */
export async function offlineCheck(text: string, keys: Keys, revoked: Set<string>, today: string): Promise<OfflineResult> {
  const token = parseInput(text);
  const kid = keyId(token);
  if (kid === null) return { status: "forged" }; // illisible, ou sans « k »
  if (!Object.prototype.hasOwnProperty.call(keys, kid)) return { status: "unknown_key" };
  const payload = await verifyToken(token, keys[kid]);
  if (payload === null) return { status: "forged" };
  if (!["n", "f", "t", "i", "g", "k"].every((key) => key in payload)
      || !["n", "f", "t"].every((key) => typeof payload[key] === "string")) {
    return { status: "forged" };
  }
  const number = payload.n as string;
  const from = payload.f as string;
  const to = payload.t as string;
  let status: Status;
  if (revoked.has(number)) status = "revoked";
  else if (today < from) status = "not_yet_valid";
  else if (today > to) status = "expired";
  else status = "valid";
  const result: OfflineResult = {
    status, number, insurer: payload.i as string, product: payload.g as string, valid_from: from, valid_to: to,
  };
  if (payload.b === "travel") {
    result.branch = "travel";
    result.passport_end = (payload.pp as string | undefined) ?? "";
    result.destinations = (payload.d as string[] | undefined) ?? [];
  } else {
    result.branch = "auto";
    result.plate = (payload.p as string | undefined) ?? "";
  }
  return result;
}

/** Liste signée (annulations) : contenu si la signature est bonne avec une clé connue, null sinon. */
export async function verifyDocument(document: string, keys: Keys): Promise<Record<string, unknown> | null> {
  const kid = keyId(document);
  if (kid === null || !Object.prototype.hasOwnProperty.call(keys, kid)) return null;
  return verifyToken(document, keys[kid]);
}

// --- Détails -------------------------------------------------------------------------------------------------

type Payload = Record<string, unknown>;

/** Signature vérifiée avec la clé donnée : contenu, ou null (illisible, falsifié, clé invalide). */
async function verifyToken(token: string, publicKey: string): Promise<Payload | null> {
  const dot = token.indexOf(".");
  if (dot < 0) return null;
  try {
    const body = decodeBase64(token.slice(0, dot));
    const signature = decodeBase64(token.slice(dot + 1));
    const key = decodeBase64(publicKey);
    const payload = parseObject(body);
    if (payload === null || signature.length !== 64 || key.length !== 32) return null;
    // Règles strictes (RFC 8032), comme libsodium côté serveur : pas de variante ZIP-215.
    return (await verifyAsync(signature, body, key, { zip215: false })) ? payload : null;
  } catch {
    return null;
  }
}

/** « k » d'un jeton, lu sans vérifier (pour choisir la clé) ; null s'il est illisible. */
function keyId(token: string): string | null {
  try {
    const payload = parseObject(decodeBase64(token.split(".", 1)[0]));
    const k = payload?.k;
    return typeof k === "string" && k ? k : null;
  } catch {
    return null;
  }
}

function parseObject(raw: Uint8Array): Payload | null {
  const value: unknown = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(raw));
  return value !== null && typeof value === "object" && !Array.isArray(value) ? (value as Payload) : null;
}

/** base64url ou base64 standard, avec ou sans « = ». Lève une erreur sur tout autre caractère. */
function decodeBase64(text: string): Uint8Array {
  const standard = text.replace(/-/g, "+").replace(/_/g, "/");
  if (!/^[A-Za-z0-9+/]*={0,2}$/.test(standard)) throw new Error("base64");
  const binary = atob(standard.replace(/=+$/, "") + "=".repeat((4 - (standard.replace(/=+$/, "").length % 4)) % 4));
  return Uint8Array.from(binary, (c) => c.charCodeAt(0));
}
