"use client";

/**
 * App de contrôle des agents (police, gendarmerie, sécurité routière) : vérifie une attestation Sanad en
 * scannant son QR code, même sans internet. Publique, sans compte (comme /v/).
 *
 * Hors ligne : signature Ed25519 vérifiée dans le navigateur (lib/verifyCore.ts) avec les clés gardées sur le
 * téléphone, puis liste signée des annulations et dates (lib/verifyStore.ts). Avec le réseau : données mises
 * à jour en arrière-plan à l'ouverture, et statut confirmé par /api/verify/<jeton> s'il répond à temps.
 * Aucun historique : le résultat ne vit qu'à l'écran. Service worker limité à /verifier (public/verifier-sw.js).
 */
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

import { Icon } from "@/components/Icon";
import { LanguageButton } from "@/components/LanguageButton";
import { SanadMark } from "@/components/Logo";
import { QrScanner } from "@/components/QrScanner";
import { ThemeIconButton } from "@/components/ThemeChoice";
import { countryName } from "@/lib/countries";
import { date, formatPlate } from "@/lib/format";
import { useI18n, type Key, type Lang } from "@/lib/i18n";
import { isStale, offlineCheck, parseInput, parseNumber, todayInMauritania, type OfflineResult, type Status } from "@/lib/verifyCore";
import { confirmOnline, EMPTY, loadOffline, syncOffline, type OfflineData } from "@/lib/verifyStore";

type Online = { status: string; product?: string; plate?: string; insurer?: string; cover?: string; valid_from?: string;
  valid_to?: string; passport?: string; destinations?: string[]; destinations_ar?: string[] };

type Check =
  | { kind: "token"; offline: OfflineResult; online: "pending" | "done" | "none"; server?: Online }
  | { kind: "number"; number: string; revoked: boolean };

type Mode = "home" | "scan" | "manual" | "result";

// Statuts du serveur qui remplacent le résultat hors ligne (« unknown » : signature valable mais attestation
// absente de la base, on garde le résultat hors ligne).
const SERVER_STATUS: Record<string, Status> = {
  valid: "valid", expired: "expired", not_yet_valid: "not_yet_valid", revoked: "revoked", invalid: "forged",
  unknown_key: "unknown_key",
};

const TONE: Record<Status | "number", "ok" | "warn" | "bad"> = {
  valid: "ok", expired: "warn", not_yet_valid: "warn", unknown_key: "warn", number: "warn", revoked: "bad", forged: "bad",
};
const ICON: Record<Status | "number", string> = {
  valid: "check", expired: "clock", not_yet_valid: "clock", unknown_key: "shield", number: "file", revoked: "close",
  forged: "close",
};

function dateTime(iso: string, lang: Lang): string {
  return new Intl.DateTimeFormat(lang === "ar" ? "ar-MR" : "fr-FR", {
    day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "Africa/Nouakchott",
  }).format(new Date(iso));
}

function useServiceWorker() {
  useEffect(() => {
    if (process.env.NODE_ENV !== "production" || !("serviceWorker" in navigator)) return;
    navigator.serviceWorker.register("/verifier-sw.js", { scope: "/verifier" }).then(() => navigator.serviceWorker.ready)
      .then((registration) => {
        // Fichiers chargés par cet écran (scripts, styles, icônes) : gardés pour l'ouverture hors ligne.
        const urls = performance.getEntriesByType("resource").map((entry) => entry.name)
          .filter((url) => url.startsWith(location.origin) && !url.includes("/api/"));
        registration.active?.postMessage({ type: "cache", urls: [location.pathname, ...urls] });
      })
      .catch(() => undefined);
  }, []);
}

export default function VerifierPage() {
  const { t, lang } = useI18n();
  const [data, setData] = useState<OfflineData>(EMPTY);
  const [ready, setReady] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [mode, setMode] = useState<Mode>("home");
  const [check, setCheck] = useState<Check | null>(null);
  const [cameraError, setCameraError] = useState(false);
  const [input, setInput] = useState("");
  const [inputError, setInputError] = useState(false);
  const dataRef = useRef(data);
  dataRef.current = data;
  const loading = useRef<Promise<unknown> | null>(null); // données du téléphone (quelques millisecondes)
  const run = useRef(0); // contrôle en cours (une confirmation en ligne tardive ne s'applique pas au suivant)

  useServiceWorker();

  useEffect(() => {
    let alive = true;
    const load = loadOffline();
    loading.current = load.then((loaded) => { dataRef.current = loaded; });
    load.then((loaded) => {
      if (!alive) return;
      setData(loaded);
      setReady(true);
      if (navigator.onLine === false) return;
      setSyncing(true);
      syncOffline().then((next) => alive && setData(next)).finally(() => alive && setSyncing(false));
    });
    return () => {
      alive = false;
    };
  }, []);

  const verify = useCallback(async (text: string) => {
    const id = ++run.current;
    await loading.current;
    const { keys, revoked } = dataRef.current;
    const offline = await offlineCheck(text, keys, revoked, todayInMauritania());
    const online = navigator.onLine === false ? "none" : "pending";
    setCheck({ kind: "token", offline, online });
    setMode("result");
    if (online === "none") return;
    const server = (await confirmOnline(parseInput(text))) as Online | null;
    if (run.current !== id) return;
    const confirmed = server && SERVER_STATUS[server.status] ? server : undefined;
    setCheck({ kind: "token", offline, online: confirmed ? "done" : "none", server: confirmed });
  }, []);

  const onScan = useCallback((text: string) => {
    verify(text);
  }, [verify]);

  const onCameraError = useCallback(() => {
    setCameraError(true);
    setMode("manual");
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const number = parseNumber(input);
    if (number) {
      run.current++;
      await loading.current;
      setCheck({ kind: "number", number, revoked: dataRef.current.revoked.has(number) });
      setMode("result");
    } else if (parseInput(input).includes(".")) {
      verify(input);
    } else {
      setInputError(true);
      return;
    }
    setInput("");
    setInputError(false);
  }

  function reset() {
    run.current++;
    setCheck(null);
    setCameraError(false);
    setMode("home");
  }

  const stale = isStale(data.revokedUpdatedAt);
  const noData = ready && (!Object.keys(data.keys).length || !data.revokedUpdatedAt);
  const listLine = noData ? t("verListMissing")
    : data.revokedUpdatedAt ? t("verListDate", { date: dateTime(data.revokedUpdatedAt, lang) }) : "";

  return (
    <div className="app ver-app">
      <header className="ver-head">
        <div className="ver-brand">
          <SanadMark size={34} color="currentColor" />
          <span>{t("verAppName")}</span>
        </div>
        <div className="ver-head-actions">
          <ThemeIconButton />
          <LanguageButton />
        </div>
      </header>

      <main className="ver-main">
        {mode === "result" && check ? (
          <ResultView check={check} data={data} onAgain={reset} />
        ) : mode === "scan" ? (
          <>
            <QrScanner onResult={onScan} onError={onCameraError} label={t("verScanHint")} />
            <p className="ver-hint">{t("verScanHint")}</p>
            <button type="button" className="btn outline block ver-btn" onClick={reset}>{t("verCancel")}</button>
          </>
        ) : (
          <>
            <p className="ver-intro">{t("verIntro")}</p>
            <button type="button" className="btn primary block ver-btn ver-scan"
              onClick={() => { setCameraError(false); setMode("scan"); }}>
              <Icon name="qr" size={30} strokeWidth={2} />
              {t("verScan")}
            </button>
            {mode === "manual" ? (
              <form className="ver-manual" onSubmit={submit} noValidate>
                {cameraError && <p className="ver-alert" role="alert">{t("verCameraError")}</p>}
                <label className="ver-label" htmlFor="ver-input">{t("verManualLabel")}</label>
                <input id="ver-input" className="input ver-input" dir="ltr" value={input} autoComplete="off"
                  autoCapitalize="characters" spellCheck={false} placeholder="SN-2026-000000"
                  onChange={(e) => { setInput(e.target.value); setInputError(false); }}
                  aria-invalid={inputError} aria-describedby={inputError ? "ver-input-error" : undefined} />
                {inputError && <p id="ver-input-error" className="ver-alert" role="alert">{t("verInputInvalid")}</p>}
                <button type="submit" className="btn dark block ver-btn" disabled={!input.trim()}>{t("verCheck")}</button>
              </form>
            ) : (
              <button type="button" className="btn outline block ver-btn" onClick={() => setMode("manual")}>
                <Icon name="file" size={24} strokeWidth={2} />
                {t("verManual")}
              </button>
            )}
            <p className={`ver-list${noData || stale ? " is-stale" : ""}`} role="status">
              {syncing ? `${t("verSyncing")} ` : ""}{listLine}
              {!noData && stale && <><br />{t("verListStale")}</>}
            </p>
            <p className="ver-privacy">{t("verPrivacy")}</p>
          </>
        )}
      </main>
    </div>
  );
}

function ResultView({ check, data, onAgain }: { check: Check; data: OfflineData; onAgain: () => void }) {
  const { t, lang } = useI18n();
  const status: Status | "number" = check.kind === "number"
    ? (check.revoked ? "revoked" : "number")
    : check.server ? SERVER_STATUS[check.server.status] : check.offline.status;
  const tone = TONE[status];

  const rows: { label: Key; value: string; ltr?: boolean; big?: boolean }[] = [];
  let assistance = "";
  if (check.kind === "token") {
    const o = check.offline;
    const s = check.server;
    const insurer = o.insurer ? data.directory?.insurers[o.insurer] : undefined;
    if (o.number) {
      // Données signées, lues hors ligne ; noms tirés de l'annuaire gardé sur le téléphone.
      if (o.branch === "travel") {
        rows.push({ label: "verPassport", value: `•••${o.passport_end ?? ""}`, ltr: true, big: true });
        rows.push({ label: "verDestinations", value: (o.destinations ?? []).map((c) => countryName(c, lang)).join(lang === "ar" ? "، " : ", ") });
      } else {
        rows.push({ label: "verPlate", value: formatPlate(o.plate ?? ""), ltr: true, big: true });
      }
      rows.push({ label: "verInsurer", value: insurer?.name ?? o.insurer ?? "" });
      rows.push({ label: "verCover", value: insurer?.products[o.product ?? ""] ?? o.product ?? "" });
      rows.push({ label: "verPeriod", value: t("verFromTo", { from: date(o.valid_from!, lang), to: date(o.valid_to!, lang) }) });
      rows.push({ label: "verNumber", value: o.number, ltr: true });
      if (o.branch === "travel") assistance = insurer?.assistance_phone ?? "";
    } else if (s && s.valid_from && s.valid_to) {
      // Clé pas encore sur le téléphone : détails donnés par le serveur.
      if (s.product === "travel") {
        rows.push({ label: "verPassport", value: s.passport ?? "", ltr: true, big: true });
        rows.push({ label: "verDestinations", value: ((lang === "ar" ? s.destinations_ar : s.destinations) ?? []).join(lang === "ar" ? "، " : ", ") });
      } else {
        rows.push({ label: "verPlate", value: s.plate ?? "", ltr: true, big: true });
      }
      rows.push({ label: "verInsurer", value: s.insurer ?? "" });
      rows.push({ label: "verCover", value: s.cover ?? "" });
      rows.push({ label: "verPeriod", value: t("verFromTo", { from: date(s.valid_from, lang), to: date(s.valid_to, lang) }) });
    }
  } else {
    rows.push({ label: "verNumber", value: check.number, ltr: true });
  }

  let note = "";
  let noteStale = false;
  if (check.kind === "token" && check.online === "pending") note = t("verConfirming");
  else if (check.kind === "token" && check.online === "done") note = t("verOnlineNote");
  else if (data.revokedUpdatedAt) {
    note = t("verOfflineNote", { date: dateTime(data.revokedUpdatedAt, lang) });
    noteStale = isStale(data.revokedUpdatedAt);
  } else {
    note = t("verListMissing");
    noteStale = true;
  }

  return (
    <>
      <section className={`ver-result tone-${tone}`} role="alert" aria-live="assertive" data-status={status}>
        <Icon name={ICON[status]} size={44} strokeWidth={2.6} />
        <h1>{t(`verStatus_${status}` as Key)}</h1>
        <p>{t(`verWhy_${status}` as Key)}</p>
      </section>

      <p className={`ver-note${noteStale ? " is-stale" : ""}${check.kind === "token" && check.online === "done" ? " is-online" : ""}`} role="status">
        {note}
        {noteStale && data.revokedUpdatedAt && <><br />{t("verListStale")}</>}
      </p>

      {rows.length > 0 && (
        <dl className="ver-details">
          {rows.map((row) => (
            <div key={row.label} className={row.big ? "is-big" : undefined}>
              <dt>{t(row.label)}</dt>
              <dd dir={row.ltr ? "ltr" : undefined}>{row.value}</dd>
            </div>
          ))}
          {assistance && (
            <div>
              <dt>{t("verAssistance")}</dt>
              <dd dir="ltr"><a href={`tel:${assistance.replace(/\s/g, "")}`}>{assistance}</a></dd>
            </div>
          )}
        </dl>
      )}

      <button type="button" className="btn primary block ver-btn" onClick={onAgain}>
        <Icon name="qr" size={26} strokeWidth={2} />
        {t("verAgain")}
      </button>
    </>
  );
}
