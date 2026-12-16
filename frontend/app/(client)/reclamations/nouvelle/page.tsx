"use client";

import { useEffect, useState, type FormEvent } from "react";

import { Link } from "@/components/NavLink";
import { FormSkeleton } from "@/components/Skeletons";
import { api, ApiError, type Complaint, type ComplaintCategory, type Policy } from "@/lib/api";
import { policyOption } from "@/lib/complaints";
import { useI18n, type Key } from "@/lib/i18n";
import { useSpace } from "@/lib/spaces";
import { useLoad } from "@/lib/useLoad";

const CATEGORIES: ComplaintCategory[] = ["subscription", "payment", "coverage", "claim", "other"];
// Convention, article 9 : la compagnie répond sur les garanties et les sinistres ; Sanad sur le reste.
const INSURER_CATEGORIES: ComplaintCategory[] = ["coverage", "claim"];
const SUMMARY_MIN = 10;
const SUMMARY_MAX = 2000;

/** Nouvelle réclamation : objet, contrat concerné (prérempli depuis un contrat : ?contrat=<id>), texte. */
export default function NewComplaintPage() {
  const { t, lang } = useI18n();
  const { user } = useSpace("customer");
  const policies = useLoad<Policy[]>("policies", !!user);
  const [category, setCategory] = useState<ComplaintCategory | "">("");
  const [policyId, setPolicyId] = useState("");
  const [summary, setSummary] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Key | "">("");
  const [sent, setSent] = useState<Complaint | null>(null);

  useEffect(() => {
    const from = new URLSearchParams(window.location.search).get("contrat") ?? "";
    if (/^\d+$/.test(from)) setPolicyId(from);
  }, []);

  if (!policies.data && !policies.error) return <main className="content"><FormSkeleton fields={3} /></main>;
  // Contrats sur lesquels porter une réclamation : tous, sauf les brouillons jamais payés.
  const choices = (policies.data ?? []).filter((p) => p.status !== "draft");
  const policy = choices.find((p) => String(p.id) === policyId);
  const needsPolicy = category !== "" && INSURER_CATEGORIES.includes(category);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!category) return setError("complaintErr_invalid_category");
    if (needsPolicy && !policy) return setError("complaintErr_policy_required");
    if (summary.trim().length < SUMMARY_MIN) return setError("complaintErr_summary_required");
    setBusy(true);
    setError("");
    try {
      setSent(await api<Complaint>("complaints", { body: { category, summary, policy: policy ? policy.id : null } }));
    } catch (err) {
      const code = err instanceof ApiError ? (err.status === 429 ? "throttled" : err.code) : "";
      setError(code ? (`complaintErr_${code}` as Key) : "error");
      setBusy(false);
    }
  }

  if (sent) {
    return (
      <main className="content">
        <div className="banner green" role="status" style={{ flexDirection: "column", alignItems: "stretch", gap: 12 }}>
          <strong>{t("complaintSent", { reference: sent.reference })}</strong>
          <span className="small">
            {sent.party === "insurer" && sent.insurer ? t("complaintWhoInsurer", { insurer: sent.insurer }) : t("complaintWhoSanad")}
          </span>
          <Link className="btn primary block" href="/reclamations">{t("complaintSeeAll")}</Link>
        </div>
      </main>
    );
  }

  return (
    <main className="content">
      <form className="stack" style={{ gap: 18 }} onSubmit={submit} noValidate>
        <fieldset className="field" style={{ border: "none", padding: 0, margin: 0 }}>
          <legend style={{ fontWeight: 600, fontSize: 14, marginBottom: 6 }}>{t("complaintCategory")}</legend>
          <div className="chips" role="radiogroup" aria-label={t("complaintCategory")} style={{ flexWrap: "wrap" }}>
            {CATEGORIES.map((c) => (
              <button key={c} type="button" role="radio" aria-checked={category === c} onClick={() => setCategory(c)}>
                {t(`complaintCat_${c}` as Key)}
              </button>
            ))}
          </div>
        </fieldset>

        <div className="field">
          <label htmlFor="complaint-policy">{t("complaintPolicy")}</label>
          <select id="complaint-policy" className="input" value={policy ? policyId : ""}
            onChange={(e) => setPolicyId(e.target.value)} aria-describedby="complaint-policy-hint">
            <option value="">{t("complaintNoPolicy")}</option>
            {choices.map((p) => <option key={p.id} value={p.id}>{policyOption(p, lang)}</option>)}
          </select>
          <span id="complaint-policy-hint" className="small muted">{t("complaintPolicyHint")}</span>
        </div>

        <div className="field">
          <label htmlFor="complaint-summary">{t("complaintSummary")}</label>
          <textarea id="complaint-summary" className="input" value={summary} rows={6} minLength={SUMMARY_MIN}
            maxLength={SUMMARY_MAX} onChange={(e) => setSummary(e.target.value)} autoComplete="off"
            aria-describedby="complaint-summary-hint" required />
          <span id="complaint-summary-hint" className="small muted">{t("complaintSummaryHint")}</span>
        </div>

        {category && (
          <p className="small ink2" style={{ margin: 0 }}>
            {!needsPolicy ? t("complaintWhoSanad")
              : policy ? t("complaintWhoInsurer", { insurer: policy.insurer }) : t("complaintWhoContract")}
          </p>
        )}

        <div aria-live="polite">{error && <p className="banner red" role="alert" style={{ margin: 0 }}>{t(error)}</p>}</div>

        <button className="btn primary block tall" disabled={busy}>
          {busy ? <span className="spinner sm" aria-hidden="true" /> : null}
          {busy ? t("complaintSending") : t("complaintSubmit")}
        </button>
      </form>
    </main>
  );
}
