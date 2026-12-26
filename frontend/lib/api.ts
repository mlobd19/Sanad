// Client de l'API Django. Le jeton est gardé dans le navigateur de l'utilisateur.

import { cache } from "./cache";
import { formatPlate } from "./format";
import { currentLang, hasText, textFor, type Key } from "./i18n";

const TOKEN_KEY = "sanad.token";

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null) {
  cache.clear(); // nouvelle connexion ou déconnexion : rien du compte précédent ne reste affiché
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* navigation privée : la session ne survit pas au rechargement */
  }
}

export class ApiError extends Error {
  status: number;
  /** Code d'erreur machine renvoyé par certaines API (ex. lecture de carte grise), traduit par l'app. */
  code: string;
  /** Réponse complète de l'API (ex. « attempts_left » d'un code PIN faux). */
  data: Record<string, unknown>;
  constructor(status: number, message: string, code = "", data: unknown = null) {
    super(message);
    this.status = status;
    this.code = code;
    this.data = data && typeof data === "object" ? (data as Record<string, unknown>) : {};
  }
}

function errorCode(data: unknown): string {
  const code = data && typeof data === "object" ? (data as Record<string, unknown>).code : undefined;
  return typeof code === "string" ? code : "";
}

/**
 * Refus de l'API, toujours traduits par l'app (français et arabe ; audit § 7.1). Chaque refus porte un code
 * (backend/config/api_errors.py) : texte `err_<code>` de lib/i18n.tsx (ou d'une famille d'écran : travelErr_,
 * claimErr_, complaintErr_), avec ses variables (`params` : plaque, plafond, minutes…). Ci-dessous, les codes dont
 * le texte existe déjà sous un autre nom. Test : backend/tests/test_api_error_codes.py.
 */
const TRANSLATED_CODES: Partial<Record<string, Key>> = {
  demo_phone_only: "demoPhoneOnly",
  travel_departed: "travelDeparted", // paiement d'un voyage dont le départ est passé (particulier ou entreprise)
  product_not_sellable: "productNotSellable", // compagnie non partenaire ou tarif indicatif, hors démonstration
  already_verified: "idVerified",
  missing_nni: "idMissing",
  nni_locked: "idNniLocked",
  nni_taken: "nniTaken",
  not_card: "scanNotCard",
  unreadable: "scanUnreadable",
  failed: "scanUnreadable",
  selfie_invalid: "selfieInvalid",
  selfie_too_large: "selfieInvalid",
  selfie_done: "selfieSent",
};

type Params = Record<string, unknown>;

/** Variables du texte traduit : nombres avec les chiffres de la langue, plaque en groupes, isolées de gauche à
 *  droite dans un texte arabe. */
function formatParams(params: Params | undefined): Record<string, string> {
  const lang = currentLang();
  const out: Record<string, string> = {};
  for (const [name, value] of Object.entries(params ?? {})) {
    let text = typeof value === "number" ? new Intl.NumberFormat(lang === "ar" ? "ar-MR" : "fr-FR").format(value) : String(value ?? "");
    if (name === "plate") text = formatPlate(text);
    out[name] = lang === "ar" && name === "plate" ? `\u2066${text}\u2069` : text;
  }
  return out;
}

/** Texte d'un refus : traduction du code ; sinon le texte du serveur en français, et en arabe un message
 *  générique (jamais de français pour un arabophone). */
export function errorText(code: string, params?: Params, serverText = ""): string {
  const key = TRANSLATED_CODES[code]
    ?? (code ? [`err_${code}`, `travelErr_${code}`, `claimErr_${code}`, `complaintErr_${code}`].find(hasText) : undefined);
  if (key) return textFor(key as Key, formatParams(params));
  return currentLang() === "ar" || !serverText ? textFor("err_generic") : serverText;
}

function firstMessage(data: unknown): string {
  if (!data || typeof data !== "object") return errorText("");
  const record = data as Record<string, unknown>;
  let serverText = typeof record.detail === "string" ? record.detail : "";
  for (const value of Object.values(record)) {
    if (serverText) break;
    if (Array.isArray(value) && typeof value[0] === "string") serverText = value[0];
    else if (typeof value === "string") serverText = value;
  }
  const params = record.params && typeof record.params === "object" ? (record.params as Params) : undefined;
  return errorText(errorCode(data), params, serverText);
}

export async function api<T = unknown>(path: string, options: { method?: string; body?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = getToken();
  if (token) headers.Authorization = `Token ${token}`;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(`/api/${path}`, {
    method: options.method ?? (options.body !== undefined ? "POST" : "GET"),
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  const code = errorCode(data);
  if (typeof window !== "undefined" && (response.status === 401 || isPinGate(response.status, code))) {
    const path = window.location.pathname;
    if (response.status === 401) {
      setToken(null);
      // Session expirée : retour à la page de connexion unique, sur l'onglet de l'espace (cf. lib/spaces.ts) ;
      // après 3 codes PIN faux, avec le message qui l'explique.
      const pro = path.startsWith("/assureur") || path.startsWith("/entreprise");
      const target = pro ? "/connexion?espace=pro" : code === "pin_blocked" ? "/connexion?raison=pin_blocked" : "/connexion";
      if (!path.startsWith("/connexion")) window.location.href = target;
    } else if (!path.startsWith("/connexion")) {
      // Particulier : jeton valable mais session du code PIN fermée (ou code à choisir), ou conditions
      // d'utilisation à accepter → écran correspondant, puis retour à l'écran demandé.
      window.location.href = gateUrl(code, path + window.location.search);
    }
  }
  if (!response.ok) throw new ApiError(response.status, firstMessage(data) || `Erreur ${response.status}`, code, data);
  return data as T;
}

/** Écran du code PIN (particuliers), avec l'écran où revenir ensuite. */
export function pinUrl(back = ""): string {
  return back && back !== "/" ? `/connexion/code?retour=${encodeURIComponent(back)}` : "/connexion/code";
}

/** Écran d'un 403 « à faire d'abord » : code PIN (à saisir ou à choisir) ou conditions d'utilisation. */
export function gateUrl(code: string, back = ""): string {
  if (code !== "terms_required") return pinUrl(back);
  return back && back !== "/" ? `/connexion/conditions?retour=${encodeURIComponent(back)}` : "/connexion/conditions";
}

/** Réponse « code PIN à saisir » (pin_required), « à choisir » (pin_setup) ou « conditions à accepter »
 *  (terms_required) : le jeton reste valable. */
export function isPinGate(status: number, code: string): boolean {
  return status === 403 && (code === "pin_required" || code === "pin_setup" || code === "terms_required");
}

export async function apiBlobUrl(path: string): Promise<string> {
  const token = getToken();
  const response = await fetch(`/api/${path}`, { headers: token ? { Authorization: `Token ${token}` } : {} });
  if (!response.ok) throw new ApiError(response.status, errorText(""));
  return URL.createObjectURL(await response.blob());
}

/** Envoi multipart (pièces justificatives, import CSV). */
export async function apiUpload<T = unknown>(path: string, form: FormData): Promise<T> {
  const token = getToken();
  const response = await fetch(`/api/${path}`, {
    method: "POST",
    headers: token ? { Authorization: `Token ${token}` } : {},
    body: form,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, firstMessage(data) || `Erreur ${response.status}`, errorCode(data));
  return data as T;
}

/** Télécharge un fichier protégé (PDF…) avec le jeton de session, sous le nom donné. */
export async function downloadFile(path: string, filename: string): Promise<void> {
  const token = getToken();
  const response = await fetch(`/api/${path}`, { headers: token ? { Authorization: `Token ${token}` } : {} });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new ApiError(response.status, firstMessage(data) || `Erreur ${response.status}`, errorCode(data));
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// --- Types renvoyés par l'API -------------------------------------------------

export type User = {
  id: number;
  phone: string;
  email: string | null;
  /** Particulier : nom renvoyé par l'ANRPTS avec l'identité numérique (eID), en latin et, s'il est fourni, en arabe. */
  full_name: string;
  full_name_ar: string;
  nni: string;
  language: "fr" | "ar";
  kyc_status: "none" | "verified";
  role: string;
  /** Conditions d'utilisation en vigueur acceptées (sinon écran /connexion/conditions). */
  terms_ok: boolean;
  /** Vérification d'identité restée sans réponse (ANRPTS injoignable) : le profil la relance. */
  identity_pending: boolean;
  /** Selfie de contrôle (après l'eID) : à prendre (« missing », « retake ») avant de payer ; « pending » ou
   * « approved » : envoyé, le client paie sans attendre le contrôle de l'équipe. */
  selfie_status: "missing" | "pending" | "approved" | "retake" | "rejected";
};

/** Selfie envoyé et pas refusé : le paiement est possible. */
export const selfieSent = (user: Pick<User, "selfie_status">) =>
  user.selfie_status === "pending" || user.selfie_status === "approved";

/** Durées de couverture proposées (mois). */
export const DURATIONS = [3, 6, 12] as const;
export type Months = (typeof DURATIONS)[number];

/** Carrosserie déduite de « marque et modèle » (backend : policies/body_types.py), pour l'illustration. */
export type BodyType = "sedan" | "city" | "suv" | "pickup" | "van" | "minibus" | "generic";

export type Asset = {
  id: number; kind: string; reference: string; attributes: Record<string, string | number>; body_type: BodyType;
};

export type Quote = {
  id: number;
  insurer: string;
  insurer_legal_name: string;
  insurer_slug: string;
  insurer_logo: string | null;
  product: string;
  product_code: string;
  coverages: string[];
  indicative: boolean;
  premium: number;
  duration_months: Months;
  expires_at: string;
  branch: Branch;
  /** Voyage : plafonds en euros (null = frais réels), durée en jours et nombre de voyageurs du devis. */
  limits: TravelLimits;
  days: number | null;
  travelers: number | null;
};

export type Branch = "auto" | "travel";

export type TravelLimits = Partial<Record<"medical" | "repatriation" | "baggage" | "delay" | "liability", number | null>>;

export type Traveler = {
  id: number;
  nni: string;
  full_name: string;
  full_name_ar: string;
  passport_number: string;
  birth_date: string;
  /** « verified » : nom officiel de l'ANRPTS ; « declared » : sans eID, nom saisi tel que sur le passeport. */
  verification: "verified" | "declared";
  attestation: Attestation | null;
};

export type Trip = {
  id: number;
  asset_id: number;
  destinations: string[];
  departure_on: string;
  return_on: string;
  days: number;
  travelers: Traveler[];
  /** Voyage payé : ses voyageurs ne changent plus. */
  locked: boolean;
};

export type TravelerCheck = { status: Traveler["verification"]; full_name: string; full_name_ar: string };

export type Attestation = { id: number; number: string; status: string; issued_at: string; verify_url: string };

export type PolicyStatus = "draft" | "paid" | "active" | "refused" | "cancelled" | "expired";

export type Policy = {
  id: number;
  insurer: string;
  insurer_logo: string | null;
  product: string;
  plate: string;
  body_type: BodyType;
  premium: number;
  status: PolicyStatus;
  status_label: string;
  starts_on: string;
  ends_on: string;
  duration_months: Months;
  refusal_reason: string;
  attestation: Attestation | null;
  asset_id: number;
  renewed: boolean;
  created_at: string;
  branch: Branch;
  /** Voyage : destinations, dates et voyageurs (chacun avec son attestation) ; auto : null. */
  trip: Omit<Trip, "asset_id" | "locked"> | null;
  limits: TravelLimits;
  assistance_phone: string;
};

export type ComplaintCategory = "subscription" | "payment" | "coverage" | "claim" | "other";

/** Réclamation du client (convention, article 9) : Sanad répond sur la souscription et le paiement, la
 *  compagnie sur les garanties et les sinistres, sous 15 jours. */
export type Complaint = {
  id: number;
  reference: string;
  received_on: string;
  category: ComplaintCategory;
  party: "sanad" | "insurer";
  insurer: string | null;
  policy_id: number | null;
  policy_reference: string | null;
  policy_branch: Branch | null;
  summary: string;
  status: "open" | "answered";
  answer: string;
  answered_on: string | null;
  due_on: string;
};

export type Provider = { code: string; label: string };

/** `simulator` : confirmation par l'app, « demo » (opérateur de démonstration, DEMO_MODE) ou « dev » (simulateur
 *  en développement) ; "" pour un vrai paiement, confirmé seulement par l'opérateur. */
export type PaymentStart = {
  payment_id: string; reference: string; amount: number; instructions: string; simulator?: "demo" | "dev" | "";
};

// --- Portail assureur ---------------------------------------------------------

export type InsurerMe = {
  agent: { full_name: string; phone: string };
  insurer: { name: string; legal_name: string; slug: string; logo: string | null };
};

export type InsurerPolicy = Policy & {
  customer: { full_name: string; phone: string; nni: string };
  company: { legal_name: string; nif: string; rc_number: string; status: string } | null;
  vehicle: { make: string; fiscal_power: number | null; usage: string };
  payment_provider: string | null;
  kyc_status: User["kyc_status"];
  indicative: boolean;
  insurer_reference: string;
  decided_at: string | null;
};

export type SettlementTotals = {
  contracts: number; premiums: number; commission: number; refunds: number; refund_commission: number;
  refund_count: number; net: number;
};

export type StatementStatus = "to_pay" | "partial" | "paid";

export type Statement = {
  id: number; number: string; period_start: string; period_end: string; contracts: number; premiums: number;
  commission: number; refunds: number; refund_commission: number; net: number; remitted: number; remaining: number;
  status: StatementStatus; due_on: string; remittances: { amount: number; paid_on: string; reference: string }[];
};

export type SettlementMonth = {
  period: string; contracts: number; premiums: number; commission: number; refunds: number; net: number;
  remitted: number; claims: number; complaints: number;
};

/** Reversements de la compagnie (convention, articles 6 et 13) : prochain relevé, relevés, suivi mensuel. */
export type InsurerSettlements = {
  indicative: boolean; remittance_days: number; pending: SettlementTotals; statements: Statement[];
  months: SettlementMonth[];
};

// --- Espace entreprise ------------------------------------------------------------------

export type CompanyStatus = "pending" | "verified" | "rejected";

export type CompanyMe = {
  company: {
    legal_name: string; nif: string; rc_number: string; address: string; status: CompanyStatus;
    rejection_reason: string; missing_documents: ("nif" | "rc")[];
    documents: { id: number; kind: "nif" | "rc"; kind_label: string; uploaded_at: string }[];
  };
  member: { full_name: string; email: string; phone: string; role: "admin" | "manager" };
};

export type CompanyMember = {
  id: number; full_name: string; email: string; phone: string; role: "admin" | "manager"; active: boolean;
  created_at: string;
};

export type Vehicle = {
  id: number;
  reference: string;
  attributes: { fiscal_power?: number; usage?: string; make?: string };
  body_type: BodyType;
  policy: { id: number; status: PolicyStatus; insurer: string; product: string; ends_on: string } | null;
};

export type GroupOffer = {
  insurer: string; insurer_legal_name: string; insurer_logo: string | null; product: string; product_code: string;
  coverages: string[]; indicative: boolean; total: number; duration_months: Months;
  lines: { asset_id: number; plate: string; quote_id: number; premium: number }[];
};

export type CompanyOrder = { id: number; total: number; created_at: string; policies: Policy[] };

export type ClaimKind = "accident" | "theft" | "fire" | "glass" | "medical" | "repatriation" | "baggage" | "delay" | "other";
export type ClaimStatus = "submitted" | "in_review" | "closed";

/** Sinistre ; « photos » = nombre de fichiers (privés, jamais d'URL côté client). */
export type Claim = {
  id: number; number: string; kind: ClaimKind; occurred_on: string; place: string; description: string;
  third_party_plate: string; injuries: boolean; status: ClaimStatus; closing_note: string; photos: number;
  /** Voyage : nom du voyageur concerné. */
  traveler: string | null;
  created_at: string; updated_at: string;
};

export type InsurerClaim = Claim & {
  policy: { id: number; plate: string; product: string; branch: Branch; make: string; starts_on: string; ends_on: string; insurer_reference: string };
  /** Le déclarant ; `company` : entreprise titulaire pour un véhicule de flotte. */
  customer: { full_name: string; phone: string; company: string | null };
  photo_ids: number[];
  handled_by: string | null;
};

/** Sinistre d'un véhicule de la flotte (espace entreprise). */
export type FleetClaim = Claim & { policy_id: number; plate: string; insurer: string; declared_by: string };

/** Champs lus sur une carte grise ; vides (ou null) quand illisibles. */
export type RegistrationScan = { reference: string; make: string; fiscal_power: number | null };

export type FleetImport = {
  created: string[];
  // Ligne refusée : code et variables traduits par errorText, message français du serveur en secours.
  errors: { line: number; plate?: string; message: string; code?: string; params?: Record<string, unknown> }[];
};
