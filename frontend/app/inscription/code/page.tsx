"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { SecurePinPad } from "@/components/SecurePinPad";
import { api, ApiError, setToken, type User } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { tooSimplePin } from "@/lib/pin";
import { clearDraft } from "@/lib/signup";

/** Inscription, étape 4 : « Choisissez votre code » puis « Confirmez votre code » ; l'inscription est terminée. */
export default function SignupPinPage() {
  const { t, lang } = useI18n();
  const router = useRouter();
  const [mode, setMode] = useState<"choose" | "confirm">("choose");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [round, setRound] = useState(0); // nouvelle `key` du pavé : saisie vidée
  const first = useRef(""); // code choisi, en attente de confirmation (mémoire seulement)

  function step(next: "choose" | "confirm", message = "") {
    if (next === "choose") first.current = "";
    setMode(next);
    setError(message);
    setRound((r) => r + 1);
  }

  async function confirm(pin: string) {
    if (pin !== first.current) return step("choose", t("pinMismatch"));
    setBusy(true);
    try {
      const { user } = await api<{ user: User }>("auth/pin/setup", { body: { pin } });
      if (user.language !== lang) await api("me", { method: "PATCH", body: { language: lang } }).catch(() => undefined);
      clearDraft();
      router.replace("/");
    } catch (err) {
      setBusy(false);
      const code = err instanceof ApiError ? err.code : "";
      if (code === "pin_setup_expired" || code === "pin_blocked") {
        setToken(null);
        router.replace(`/connexion?raison=${code}`);
      } else step("choose", code === "pin_weak" ? t("pinTooSimple") : err instanceof Error ? err.message : t("error"));
    }
  }

  function choose(pin: string) {
    if (tooSimplePin(pin)) return step("choose", t("pinTooSimple"));
    first.current = pin;
    step("confirm");
  }

  return (
    <SecurePinPad
      key={round}
      title={t(mode === "choose" ? "pinChooseTitle" : "pinConfirmTitle")}
      hint={t(mode === "choose" ? "pinChooseHint" : "pinConfirmHint")}
      error={error}
      busy={busy}
      onComplete={mode === "choose" ? choose : confirm}
    />
  );
}
