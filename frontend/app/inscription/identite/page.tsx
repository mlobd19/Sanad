"use client";

import { useEffect, useState, type FormEvent } from "react";

import { Icon } from "@/components/Icon";
import { useNav } from "@/components/NavLink";
import { HouwiyetiMark } from "@/components/HouwiyetiMark";
import { SelfieCapture } from "@/components/SelfieCapture";
import { api, ApiError, selfieSent, type User } from "@/lib/api";
import { useI18n, type Key } from "@/lib/i18n";

type Signup = {
  step: string | null; nni: string; kyc_status: "none" | "verified"; full_name: string; full_name_ar: string;
  selfie_status: User["selfie_status"];
};
type Outcome = "verified" | "nni_not_found" | "no_eid" | "not_verified" | "unavailable";
type Answer = { outcome: Outcome; full_name: string; full_name_ar: string };

/** Résultats après lesquels le client continue (le paiement attendra une identité vérifiée, comme aujourd'hui). */
const CONTINUE: Record<Exclude<Outcome, "verified" | "nni_not_found">, Key> = {
  no_eid: "signupNoEid",
  not_verified: "idNotVerified",
  unavailable: "signupIdentityLater",
};

const ERRORS: Record<string, Key> = {
  nni_taken: "nniTaken",
  invalid_nni: "idInvalidNni",
  missing_nni: "idMissing",
  nni_locked: "idNniLocked",
};

/**
 * Inscription, étape 3 : numéro national (NNI, seul champ) → identité numérique (eID) auprès de l'ANRPTS.
 * Valide : « Bienvenue, <nom officiel> », puis selfie (comparé ensuite par l'équipe à la photo d'identité de
 * l'ANRPTS) ; pas d'eID, vérification impossible ou ANRPTS injoignable : le client continue ; NNI introuvable ou
 * déjà associé à un autre compte : à corriger.
 */
export default function SignupIdentityPage() {
  const { t, lang } = useI18n();
  const nav = useNav();
  const [nni, setNni] = useState("");
  const [name, setName] = useState("");
  const [canContinue, setCanContinue] = useState(false);
  const [message, setMessage] = useState<{ tone: "sand" | "red"; key: Key } | null>(null);
  const [busy, setBusy] = useState(false);
  const [selfieDone, setSelfieDone] = useState(false);
  const verified = Boolean(name);

  // Retour depuis l'étape 4, ou reprise : ce qui a déjà été fait reste affiché.
  useEffect(() => {
    api<Signup>("auth/signup").then((s) => {
      setNni(s.nni);
      if (s.kyc_status === "verified") setName((lang === "ar" && s.full_name_ar) || s.full_name);
      setSelfieDone(selfieSent(s));
      setCanContinue(Boolean(s.nni));
    }).catch(() => undefined); // le cadre (layout) s'occupe des redirections
  }, [lang]);

  async function check(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMessage(null);
    setCanContinue(false);
    try {
      const r = await api<Answer>("auth/signup/identity", { body: { nni } });
      if (r.outcome === "verified") setName((lang === "ar" && r.full_name_ar) || r.full_name);
      else if (r.outcome === "nni_not_found") setMessage({ tone: "sand", key: "idNniNotFound" });
      else setMessage({ tone: "sand", key: CONTINUE[r.outcome] });
      setCanContinue(r.outcome !== "nni_not_found");
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      const code = err instanceof ApiError ? err.code : "";
      setMessage({ tone: "red", key: status === 429 ? "idTooMany" : ERRORS[code] ?? "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack" style={{ gap: 16 }}>
      {verified ? (
        <>
          <p className="banner green" role="status" style={{ margin: 0 }}>
            <Icon name="check" size={20} strokeWidth={3} />
            <strong>{t("signupWelcome", { name })}</strong>
          </p>
          {selfieDone ? (
            <p className="banner green compact" role="status" style={{ margin: 0 }}>{t("selfieSent")}</p>
          ) : (
            <>
              <p className="small ink2" style={{ margin: 0 }}>{t("selfieWhy")}</p>
              <SelfieCapture onSent={() => setSelfieDone(true)} />
            </>
          )}
        </>
      ) : (
        <form className="stack" onSubmit={check} style={{ gap: 16 }}>
          <div className="field">
            <label htmlFor="signup-nni">{t("signupNniLabel")}</label>
            <input id="signup-nni" className="input" value={nni} dir="ltr" inputMode="numeric" autoComplete="off"
              maxLength={10} minLength={10} required aria-describedby="signup-nni-hint"
              onChange={(e) => { setNni(e.target.value.replace(/\D/g, "").slice(0, 10)); setCanContinue(false); setMessage(null); }} />
            <span id="signup-nni-hint" className="small muted">{t("idCheckHint")}</span>
          </div>
          <div aria-live="polite">
            {message && (
              <p className={`banner ${message.tone}`} role={message.tone === "red" ? "alert" : "status"} style={{ margin: 0 }}>
                {t(message.key)}
              </p>
            )}
          </div>
          {!canContinue && (
            <button className="btn primary block tall" disabled={busy || nni.length !== 10}>
              {busy ? <span className="spinner sm" aria-hidden="true" /> : <HouwiyetiMark />}
              {busy ? t("idChecking") : t("idCheck")}
            </button>
          )}
        </form>
      )}
      {canContinue && (!verified || selfieDone) && (
        <button type="button" className="btn primary block tall" onClick={() => nav.push("/inscription/code")}>
          {t("continue")}
        </button>
      )}
    </div>
  );
}
