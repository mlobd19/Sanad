"use client";

/**
 * Lecture d'un QR code avec la caméra arrière (app de contrôle /verifier).
 * BarcodeDetector quand le navigateur l'offre (Chrome Android), sinon jsQR, embarqué dans l'app (jamais
 * chargé depuis un site externe) : marche aussi hors ligne et sur iPhone. Aucune image n'est gardée.
 */
import jsQR from "jsqr";
import { useEffect, useRef } from "react";

type Detector = { detect: (source: CanvasImageSource) => Promise<{ rawValue: string }[]> };
type DetectorClass = {
  new (options: { formats: string[] }): Detector;
  getSupportedFormats?: () => Promise<string[]>;
};

async function nativeDetector(): Promise<Detector | null> {
  const Native = (window as unknown as { BarcodeDetector?: DetectorClass }).BarcodeDetector;
  if (!Native) return null;
  try {
    const formats = (await Native.getSupportedFormats?.()) ?? ["qr_code"];
    return formats.includes("qr_code") ? new Native({ formats: ["qr_code"] }) : null;
  } catch {
    return null;
  }
}

const MAX_SIDE = 720; // image réduite pour jsQR : assez pour un QR tenu à 20-40 cm

export function QrScanner({ onResult, onError, label }: { onResult: (text: string) => void; onError: () => void; label: string }) {
  const video = useRef<HTMLVideoElement>(null);
  const callbacks = useRef({ onResult, onError });
  callbacks.current = { onResult, onError };

  useEffect(() => {
    let stopped = false;
    let stream: MediaStream | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const canvas = document.createElement("canvas");
    const context = canvas.getContext("2d", { willReadFrequently: true });

    async function read(el: HTMLVideoElement, detector: Detector | null): Promise<string | null> {
      if (detector) {
        const codes = await detector.detect(el).catch(() => []);
        return codes[0]?.rawValue ?? null;
      }
      if (!context) return null;
      const scale = Math.min(1, MAX_SIDE / Math.max(el.videoWidth, el.videoHeight));
      canvas.width = Math.round(el.videoWidth * scale);
      canvas.height = Math.round(el.videoHeight * scale);
      context.drawImage(el, 0, 0, canvas.width, canvas.height);
      const image = context.getImageData(0, 0, canvas.width, canvas.height);
      return jsQR(image.data, image.width, image.height, { inversionAttempts: "dontInvert" })?.data ?? null;
    }

    async function start() {
      if (!navigator.mediaDevices?.getUserMedia) {
        callbacks.current.onError();
        return;
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false });
      } catch {
        if (!stopped) callbacks.current.onError();
        return;
      }
      const el = video.current;
      if (stopped || !el) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      el.srcObject = stream;
      await el.play().catch(() => undefined);
      const detector = await nativeDetector();
      const tick = async () => {
        if (stopped) return;
        if (el.readyState >= 2 && el.videoWidth) {
          const text = await read(el, detector);
          if (text && !stopped) {
            stopped = true;
            stream?.getTracks().forEach((track) => track.stop());
            callbacks.current.onResult(text);
            return;
          }
        }
        timer = setTimeout(tick, 120);
      };
      tick();
    }

    start();
    return () => {
      stopped = true;
      clearTimeout(timer);
      stream?.getTracks().forEach((track) => track.stop());
    };
  }, []);

  return (
    <div className="ver-scanner">
      <video ref={video} playsInline muted aria-label={label} />
      <div className="ver-frame" aria-hidden="true" />
    </div>
  );
}
