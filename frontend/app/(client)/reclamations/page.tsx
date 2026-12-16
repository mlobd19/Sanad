"use client";

import { Icon } from "@/components/Icon";
import { Link } from "@/components/NavLink";
import { ErrorBox } from "@/components/Shell";
import { ContractListSkeleton } from "@/components/Skeletons";
import { type Complaint } from "@/lib/api";
import { complaintCover } from "@/lib/complaints";
import { date } from "@/lib/format";
import { useI18n, type Key } from "@/lib/i18n";
import { useSpace } from "@/lib/spaces";
import { useLoad } from "@/lib/useLoad";

/** Mes réclamations : suivi (en cours, répondue) et réponse de Sanad ou de la compagnie. */
export default function ComplaintsPage() {
  const { t, lang } = useI18n();
  const { user } = useSpace("customer");
  const { data, error, reload } = useLoad<Complaint[]>("complaints", !!user);

  return (
    <main className="content">
      <p className="small ink2" style={{ margin: 0 }}>{t("complaintsHint")}</p>
      <Link className="btn primary block" href="/reclamations/nouvelle">
        <Icon name="plus" size={20} strokeWidth={2} />
        {t("complaintNew")}
      </Link>
      {error && !data && <ErrorBox message={error === "error" ? t("error") : error} onRetry={reload} />}
      {!data && !error && <ContractListSkeleton />}
      {data && data.length === 0 && <div className="card"><p className="ink2" style={{ margin: 0 }}>{t("complaintsEmpty")}</p></div>}
      {data && data.length > 0 && (
        <ul className="stack" style={{ gap: 10, listStyle: "none", padding: 0, margin: 0 }} aria-label={t("complaintsTitle")}>
          {data.map((c) => (
            <li key={c.id} className="card" style={{ gap: 8 }}>
              <div className="between" style={{ alignItems: "flex-start" }}>
                <div className="stack" style={{ gap: 2, minWidth: 0 }}>
                  <strong>{t(`complaintCat_${c.category}` as Key)}</strong>
                  <span className="small ink2">
                    <bdi dir="ltr">{c.reference}</bdi> · {date(c.received_on, lang)}
                    {c.policy_reference && <> · <bdi dir="ltr" style={{ whiteSpace: "nowrap" }}>{complaintCover(c, lang)}</bdi></>}
                  </span>
                </div>
                <span className={c.status === "answered" ? "pill" : "pill warn"}>{t(`complaintStatus_${c.status}` as Key)}</span>
              </div>
              <p className="small" dir="auto" style={{ margin: 0, whiteSpace: "pre-line" }}>{c.summary}</p>
              <span className="small muted">{t("complaintBy", { who: c.party === "insurer" && c.insurer ? c.insurer : "Sanad" })}</span>
              {c.status === "answered" && c.answered_on ? (
                <div className="banner green" style={{ flexDirection: "column", alignItems: "stretch", gap: 4, margin: 0 }}>
                  <strong className="small">{t("complaintAnswerOf", { date: date(c.answered_on, lang) })}</strong>
                  <span dir="auto" style={{ whiteSpace: "pre-line" }}>{c.answer}</span>
                </div>
              ) : (
                <span className="small ink2">{t("complaintDue", { date: date(c.due_on, lang) })}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
