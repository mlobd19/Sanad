// Inscription d'un particulier, avant la création du compte (étapes 1 et 2) : numéro et conditions acceptées,
// gardés sur l'appareil pour reprendre là où le client s'était arrêté si l'app est fermée. Après le code SMS,
// l'étape vient du serveur (GET /api/auth/signup) : rien d'autre n'est gardé ici, jamais le code SMS.

const KEY = "sanad.signup";
const TTL_MS = 24 * 3600 * 1000;

export type SignupDraft = { phone: string; terms: string; step: "phone" | "sms"; at: number };

/** Les 4 étapes, dans l'ordre (indicateur vertical, app/inscription/layout.tsx). */
export const SIGNUP_STEPS = [
  { path: "/inscription", key: "signupStepPhone" },
  { path: "/inscription/sms", key: "signupStepSms" },
  { path: "/inscription/identite", key: "signupStepIdentity" },
  { path: "/inscription/code", key: "signupStepPin" },
] as const;

/** Écran d'une étape donnée par le serveur (« identity » ou « selfie » : étape 3, NNI puis selfie ; « pin »). */
export function signupPath(step: string | null | undefined): string | null {
  if (step === "identity" || step === "selfie") return "/inscription/identite";
  return step === "pin" ? "/inscription/code" : null;
}

export function readDraft(): SignupDraft | null {
  try {
    const draft = JSON.parse(localStorage.getItem(KEY) ?? "null") as SignupDraft | null;
    return draft && Date.now() - draft.at < TTL_MS ? draft : null;
  } catch {
    return null;
  }
}

export function saveDraft(draft: Omit<SignupDraft, "at">) {
  try {
    localStorage.setItem(KEY, JSON.stringify({ ...draft, at: Date.now() }));
  } catch {
    /* navigation privée : pas de reprise après fermeture */
  }
}

export function clearDraft() {
  try {
    localStorage.removeItem(KEY);
  } catch {
    /* rien à effacer */
  }
}
