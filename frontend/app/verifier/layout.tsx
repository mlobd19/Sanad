import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

/**
 * App de contrôle des agents : installable à part (« Sanad Contrôle »), hors des espaces client, entreprise et
 * assureur. Manifeste propre, limité à /verifier ; même version d'icônes que l'app (?v=, app/layout.tsx).
 */
export const metadata: Metadata = {
  title: "Sanad Contrôle",
  description: "Vérification des attestations d'assurance Sanad, même sans internet.",
  manifest: "/verifier/manifest.webmanifest?v=2",
  appleWebApp: { capable: true, title: "Sanad Contrôle", statusBarStyle: "black" },
};

export const viewport: Viewport = { themeColor: "#062f22", width: "device-width", initialScale: 1 };

export default function VerifierLayout({ children }: { children: ReactNode }) {
  return children;
}
