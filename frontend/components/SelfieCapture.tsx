"use client";

import { useRef, useState } from "react";

import { Icon } from "@/components/Icon";
import { ErrorLine } from "@/components/Shell";
import { apiUpload, ApiError, type User } from "@/lib/api";
import { useI18n, type Key } from "@/lib/i18n";

/** Plus grand côté de la photo envoyée : assez pour reconnaître un visage, léger sur un réseau mobile. */
const MAX_SIDE = 1280;

const ERRORS: Record<string, Key> = {
  selfie_invalid: "selfieInvalid",
  selfie_too_large: "selfieInvalid",
  selfie_done: "selfieSent",
  kyc_required: "kycBeforeSelfie",
};

/**
 * Selfie de contrôle de l'identité (après la vérification de l'eID) : appareil photo frontal du téléphone,
 * photo réduite et convertie en JPEG, puis envoyée. L'équipe Sanad la compare ensuite à la photo d'identité de
 * l'ANRPTS ; le client n'attend pas ce contrôle pour payer.
 */
export function SelfieCapture({ onSent }: { onSent: (user: User) => void }) {
  const { t } = useI18n();
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function send(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const form = new FormData();
      form.append("photo", await toJpeg(file), "selfie.jpg");
      onSent((await apiUpload<{ user: User }>("me/selfie", form)).user);
    } catch (err) {
      const code = err instanceof ApiError ? err.code : "";
      const status = err instanceof ApiError ? err.status : 0;
      setError(t(status === 429 ? "idTooMany" : ERRORS[code] ?? "error"));
    } finally {
      setBusy(false);
      if (input.current) input.current.value = ""; // même photo reprise : l'envoi repart
    }
  }

  return (
    <div className="stack" style={{ gap: 8 }}>
      <input ref={input} type="file" accept="image/*" capture="user" hidden tabIndex={-1} aria-hidden="true"
        onChange={(e) => send(e.target.files?.[0])} />
      <button type="button" className="btn primary block tall" disabled={busy} onClick={() => input.current?.click()}>
        {busy ? <span className="spinner sm" aria-hidden="true" /> : <Icon name="camera" size={20} strokeWidth={2} />}
        {busy ? t("selfieSending") : t("selfieTake")}
      </button>
      <ErrorLine message={error} />
    </div>
  );
}

/** Photo réduite et convertie en JPEG (aussi une photo HEIC d'iPhone) ; en cas d'échec, le fichier d'origine. */
async function toJpeg(file: File): Promise<Blob> {
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d")?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.85));
    return blob ?? file;
  } catch {
    return file;
  }
}
