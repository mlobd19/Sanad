// Code PIN à 4 chiffres des particuliers. Le serveur vérifie et décide (backend : accounts/pin.py) ;
// ce fichier ne garde jamais le code : ni stockage du navigateur, ni journal.

export const PIN_LENGTH = 4;

/**
 * Codes trop simples, refusés avant même la confirmation (mêmes règles que le serveur, qui refuse aussi
 * les 4 derniers chiffres du numéro) : 4 chiffres identiques, suites (1234, 4321, 0123…), paires
 * répétées (1212, 2020), années de 1940 à l'année en cours.
 */
export function tooSimplePin(pin: string): boolean {
  const d = pin.split("").map(Number);
  const steps = new Set(d.slice(1).map((x, i) => x - d[i]));
  if (new Set(d).size === 1) return true;
  if (steps.size === 1 && (steps.has(1) || steps.has(-1))) return true;
  if (pin.slice(0, 2) === pin.slice(2)) return true;
  const year = Number(pin);
  return year >= 1940 && year <= new Date().getFullYear();
}

/** Réponse de GET /api/auth/pin : état de cet appareil et nom du client. */
export type PinStatus = {
  /** setup : code à choisir (compte sans code) ; verify : nouvel appareil, après le SMS, code du compte à
   *  saisir (ou nouveau code si oublié) ; locked : code à saisir ; open : session ouverte. */
  state: "setup" | "verify" | "locked" | "open";
  attempts_left: number;
  full_name: string;
  full_name_ar: string;
  phone_end: string;
  /** Inscription en cours (« identity » ou « pin ») : l'écran du code renvoie vers ses étapes. */
  signup_step: "identity" | "selfie" | "pin" | null;
};
