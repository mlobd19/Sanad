/**
 * App de contrôle (/verifier) : données gardées sur le téléphone pour vérifier sans réseau.
 *
 * - clés publiques de Sanad (/api/verify/keys) ;
 * - listes signées des annulations (/api/verify/revoked, complète puis par différence) : gardées TELLES
 *   QUELLES, signature revérifiée à chaque ouverture ; une liste modifiée sur le téléphone est rejetée et la
 *   liste complète redemandée ; la date « à jour du » vient du contenu signé (generated_at) ;
 * - annuaire (/api/verify/directory) : noms des compagnies et des formules, numéros d'assistance.
 *
 * Rien de personnel, et AUCUN historique des contrôles : le résultat d'un contrôle ne vit qu'à l'écran.
 */
import { verifyDocument, type Keys } from "@/lib/verifyCore";

export type Directory = {
  insurers: Record<string, { name: string; assistance_phone: string; products: Record<string, string> }>;
};

export type OfflineData = {
  keys: Keys;
  revoked: Set<string>;
  revokedUpdatedAt: string | null; // generated_at de la dernière liste vérifiée
  directory: Directory | null;
};

const KEYS = "sanad.verify.keys";
const REVOKED = "sanad.verify.revoked"; // listes signées (complète puis différences)
const DIRECTORY = "sanad.verify.directory";
const MAX_DOCUMENTS = 30; // au-delà, on repart de la liste complète (une seule liste)
const TIMEOUT_MS = 8000;

export const EMPTY: OfflineData = { keys: {}, revoked: new Set(), revokedUpdatedAt: null, directory: null };

function read<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function write(key: string, value: unknown) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* stockage plein ou navigation privée : la vérification marche, sans garder les données */
  }
}

type Merged = { revoked: Set<string>; updatedAt: string | null; documents: string[] } | null;

/** Listes signées vérifiées et fusionnées, dans l'ordre ; null si l'une d'elles est invalide ou hors suite. */
async function merge(documents: string[], keys: Keys): Promise<Merged> {
  const revoked = new Set<string>();
  let updatedAt: string | null = null;
  for (const document of documents) {
    const content = await verifyDocument(document, keys);
    if (!content || content.kind !== "revoked" || !Array.isArray(content.revoked)) return null;
    const since = content.since as string | null;
    // Une différence doit partir de la liste précédente (sinon il manquerait des annulations).
    if (since !== null && (updatedAt === null || Date.parse(since) > Date.parse(updatedAt))) return null;
    if (since === null) revoked.clear();
    for (const item of content.revoked as { n?: unknown }[]) if (typeof item?.n === "string") revoked.add(item.n);
    updatedAt = content.generated_at as string;
  }
  return { revoked, updatedAt, documents };
}

/** Données gardées sur le téléphone (signatures revérifiées). */
export async function loadOffline(): Promise<OfflineData> {
  const keys = read<{ keys: Keys }>(KEYS, { keys: {} }).keys ?? {};
  const merged = await merge(read<string[]>(REVOKED, []), keys);
  if (merged === null) write(REVOKED, []); // liste modifiée ou clé retirée : à redemander en entier
  return {
    keys,
    revoked: merged?.revoked ?? new Set(),
    revokedUpdatedAt: merged?.updatedAt ?? null,
    directory: read<Directory | null>(DIRECTORY, null),
  };
}

async function getJson<T>(url: string, timeout = TIMEOUT_MS): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const resp = await fetch(url, { signal: controller.signal, cache: "no-cache" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    return (await resp.json()) as T;
  } finally {
    clearTimeout(timer);
  }
}

/** Mise à jour avec le réseau (à l'ouverture, en arrière-plan) : clés, annulations (par différence), annuaire.
 *  Chaque partie est indépendante : ce qui échoue garde la version du téléphone. */
export async function syncOffline(): Promise<OfflineData> {
  try {
    const { keys } = await getJson<{ keys: Keys }>("/api/verify/keys");
    if (keys && Object.keys(keys).length) write(KEYS, { keys });
  } catch { /* hors ligne : clés du téléphone */ }

  const keys = read<{ keys: Keys }>(KEYS, { keys: {} }).keys ?? {};
  try {
    let documents = read<string[]>(REVOKED, []);
    let current = await merge(documents, keys);
    if (current === null || documents.length >= MAX_DOCUMENTS) {
      documents = [];
      current = { revoked: new Set(), updatedAt: null, documents };
    }
    const query = current.updatedAt ? `?since=${encodeURIComponent(current.updatedAt)}` : "";
    const { document } = await getJson<{ document: string }>(`/api/verify/revoked${query}`);
    let next = await merge([...documents, document], keys);
    if (next === null) next = await merge([document], keys); // suite rompue : on garde la liste complète si c'en est une
    if (next !== null) write(REVOKED, next.documents);
  } catch { /* hors ligne : liste du téléphone */ }

  try {
    write(DIRECTORY, await getJson<Directory>("/api/verify/directory"));
  } catch { /* hors ligne : annuaire du téléphone */ }

  return loadOffline();
}

/** Statut donné par le serveur (/api/verify/<jeton>), s'il répond à temps ; null sinon. */
export async function confirmOnline(token: string, timeout = 4000): Promise<string | null> {
  try {
    const data = await getJson<{ status?: string }>(`/api/verify/${encodeURIComponent(token)}`, timeout);
    return typeof data.status === "string" ? data.status : null;
  } catch {
    return null;
  }
}
