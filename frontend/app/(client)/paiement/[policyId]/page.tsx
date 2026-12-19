"use client";

import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { useFlow } from "@/components/ClientChrome";
import { DURATION_LABEL } from "@/components/DurationPicker";
import { Icon } from "@/components/Icon";
import { Link, useNav } from "@/components/NavLink";
import { ErrorBox } from "@/components/Shell";
import { HouwiyetiMark } from "@/components/HouwiyetiMark";
import { PaymentSkeleton } from "@/components/Skeletons";
import { PhoneInput } from "@/components/PhoneInput";
import { TripSummary } from "@/components/Travel";
import { api, ApiError, selfieSent, type PaymentStart, type Policy, type Provider } from "@/lib/api";
import { cache } from "@/lib/cache";
import { date, formatPhone, formatPlate, localPhone, money } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useSpace } from "@/lib/spaces";
import { cachedPolicy } from "@/lib/useLoad";

export default function PaymentPage() {
  const { t, lang } = useI18n();
  const nav = useNav();
  const { policyId } = useParams<{ policyId: string }>();
  const { user } = useSpace("customer");
  const [kycNeeded, setKycNeeded] = useState(false);
  // Identité vérifiée mais selfie de contrôle pas encore pris : à faire avant de payer (profil).
  const [selfieNeeded, setSelfieNeeded] = useState(false);
  // Contrat et moyens de paiement déjà connus (lib/cache.ts) : affichés tout de suite, puis actualisés.
  const [policy, setPolicy] = useState<Policy | null>(() => cachedPolicy(policyId));
  const [providers, setProviders] = useState<Provider[]>(() => cache.get<Provider[]>("payments/providers") ?? []);
  const [provider, setProvider] = useState(() => providers[0]?.code ?? "");
  const [payer, setPayer] = useState("");
  const [payment, setPayment] = useState<PaymentStart | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  // Écran commun : les étapes affichées sont celles du voyage pour un contrat voyage.
  useFlow(policy?.branch === "travel" ? "travel" : null);

  useEffect(() => {
    if (!user) return;
    setPayer(localPhone(user.phone));
    setKycNeeded(user.kyc_status !== "verified");
    setSelfieNeeded(user.kyc_status === "verified" && !selfieSent(user));
    Promise.all([api<Policy>(`policies/${policyId}`), api<Provider[]>("payments/providers")])
      .then(([p, list]) => {
        cache.set(`policies/${policyId}`, p);
        cache.set("payments/providers", list);
        setPolicy(p);
        setProviders(list);
        setProvider((current) => (list.some((x) => x.code === current) ? current : list[0]?.code ?? ""));
      })
      .catch((e) => setError(e.message));
  }, [user, policyId]);

  const stopPolling = () => {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
  };

  const poll = useCallback(async () => {
    const p = await api<Policy>(`policies/${policyId}`);
    cache.set(`policies/${policyId}`, p);
    setPolicy(p);
    if (p.status === "active") nav.replace(`/contrats/${p.id}`);
    if (p.status !== "draft") stopPolling();
  }, [policyId, nav]);

  useEffect(() => stopPolling, []);

  async function pay() {
    setBusy(true);
    setError("");
    try {
      const started = await api<PaymentStart>(`policies/${policyId}/pay`, { body: { provider, payer_phone: payer ? `+222${payer}` : "" } });
      setPayment(started);
      stopPolling();
      poll().catch(() => undefined); // dates à jour : un brouillon dont la date d'effet est passée repart d'aujourd'hui
      timer.current = setInterval(() => poll().catch(() => undefined), 3000);
    } catch (err) {
      if (err instanceof ApiError && err.code === "kyc_required") setKycNeeded(true);
      else if (err instanceof ApiError && err.code === "selfie_required") setSelfieNeeded(true);
      else setError(err instanceof ApiError ? err.message : t("error"));
    } finally {
      setBusy(false);
    }
  }

  async function simulate() {
    if (!payment) return;
    setBusy(true);
    try {
      await api(`payments/${payment.payment_id}/simulate-confirm`, { method: "POST" });
      await poll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("error"));
    } finally {
      setBusy(false);
    }
  }

  function changeMethod() {
    stopPolling();
    setPayment(null);
  }

  if (!policy && !error) return <main className="content"><PaymentSkeleton /></main>;

  const providerLabel = providers.find((p) => p.code === provider)?.label ?? "";
  const waitingInsurer = policy?.status === "paid";

  return (
    <>
      <main className="content">
        {error && <ErrorBox message={error} />}
        {policy && policy.trip ? (
          <section className="amount-card" aria-label={t("summary")}>
            <span className="sub">{policy.insurer} · {policy.product}</span>
            <span className="big">{money(policy.premium, lang)}</span>
            <span className="sub"><TripSummary trip={policy.trip} travelers={policy.trip.travelers.length} /></span>
          </section>
        ) : policy && (
          <section className="amount-card" aria-label={t("summary")}>
            <span className="sub">{policy.insurer} · {policy.product} · <bdi dir="ltr">{formatPlate(policy.plate)}</bdi></span>
            <span className="big">{money(policy.premium, lang)}</span>
            <span className="sub">{date(policy.starts_on, lang)} → {date(policy.ends_on, lang)} · {t(DURATION_LABEL[policy.duration_months])}</span>
          </section>
        )}

        {waitingInsurer ? (
          <div className="banner green" role="status" style={{ flexDirection: "column", alignItems: "stretch", gap: 12 }}>
            <strong style={{ fontSize: 16 }}>{t("waitingInsurer")}</strong>
            <Link className="btn outline block" href={`/contrats/${policyId}`}>{t("seeDetails")}</Link>
          </div>
        ) : payment ? (
          <section className="wait-card" role="status">
            <div className="row" style={{ gap: 14 }}>
              <span className="avatar" style={{ width: 52, height: 52, borderRadius: 26, background: "var(--sand-tint)", color: "var(--sand-text)" }}>
                <Icon name="phone" size={26} strokeWidth={2} />
              </span>
              <div className="stack" style={{ gap: 2 }}>
                <strong style={{ fontSize: 17 }}>{t("confirmOnPhone")}</strong>
                <span className="ink2" style={{ fontSize: 14 }}>{providerLabel} · <bdi dir="ltr">{formatPhone(payer)}</bdi></span>
              </div>
            </div>
            <ol className="steps-num">
              <li><span>1</span>{t("payStep1", { provider: providerLabel })}</li>
              <li><span>2</span>{t("payStep2", { amount: money(payment.amount, lang) })}</li>
              <li><span>3</span>{t("payStep3")}</li>
            </ol>
            <div className="row" style={{ gap: 10, paddingTop: 12, borderTop: "1px solid var(--line)" }}>
              <span className="spinner sm" aria-hidden="true" />
              <span className="ink2" style={{ fontSize: 14 }}>
                {t("pendingRef")} <strong style={{ color: "var(--ink)" }}><bdi>{payment.reference}</bdi></strong>
              </span>
            </div>
            {payment.simulator === "demo" && <p className="small ink2" style={{ margin: 0 }}>{t("demoPayNote")}</p>}
            {payment.simulator && (
              <button type="button" className={`btn block ${payment.simulator === "demo" ? "primary" : "outline"}`}
                onClick={simulate} disabled={busy}>
                {t(payment.simulator === "demo" ? "demoConfirm" : "simulate")}
              </button>
            )}
          </section>
        ) : (
          policy?.status === "draft" && (
            <>
              {kycNeeded && (
                <div className="banner sand" role="alert"
                  style={{ flexDirection: "column", alignItems: "stretch", gap: 12 }}>
                  <span>{t("kycBeforePay")}</span>
                  <Link className="btn primary block" href={`/profil?retour=/paiement/${policyId}`}>
                    <HouwiyetiMark />
                    {t("idCheck")}
                  </Link>
                </div>
              )}
              {!kycNeeded && selfieNeeded && (
                <div className="banner sand" role="alert"
                  style={{ flexDirection: "column", alignItems: "stretch", gap: 12 }}>
                  <span>{t("selfieBeforePay")}</span>
                  <Link className="btn primary block" href={`/profil?retour=/paiement/${policyId}`}>
                    <Icon name="camera" size={20} strokeWidth={2} />
                    {t("selfieTake")}
                  </Link>
                </div>
              )}
              {/* Ordre : identité (Houwiyeti), puis selfie, puis moyen de paiement et Payer ; tant qu'une étape
                  manque, seul son bandeau s'affiche (le bouton Payer reste grisé). */}
              {!kycNeeded && !selfieNeeded && (<>
              <section className="stack">
                <h2 className="eyebrow">{t("method")}</h2>
                <div className="stack" role="radiogroup" aria-label={t("method")}>
                  {providers.map((p) => (
                    <button
                      key={p.code}
                      type="button"
                      role="radio"
                      aria-checked={provider === p.code}
                      className="radio"
                      onClick={() => setProvider(p.code)}
                    >
                      <span className="row" style={{ gap: 12 }}>
                        <span className="avatar" aria-hidden="true">{p.label.charAt(0)}</span>
                        {p.label}
                      </span>
                      <span className="dot" />
                    </button>
                  ))}
                </div>
              </section>
              <div className="field">
                <label htmlFor="payer">{t("payerPhone")}</label>
                <PhoneInput id="payer" value={payer} onChange={setPayer} describedBy="payer-hint" required={false} />
                <span id="payer-hint" className="small ink2">{t("payHint")}</span>
              </div>
              </>)}
            </>
          )
        )}
      </main>
      {policy?.status === "draft" && (
        <div className="footer-cta">
          {payment ? (
            <>
              <button type="button" className="btn outline block" onClick={() => poll().catch(() => undefined)} disabled={busy}>
                {t("iPaid")}
              </button>
              <button type="button" className="btn link" onClick={changeMethod}>{t("changeMethod")}</button>
            </>
          ) : (
            <button type="button" className="btn primary block tall" onClick={pay} disabled={busy || !provider || kycNeeded || selfieNeeded}>
              {t("pay", { amount: money(policy.premium, lang) })}
            </button>
          )}
        </div>
      )}
    </>
  );
}
