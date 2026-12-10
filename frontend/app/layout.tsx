import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { FormValidation } from "@/components/FormValidation";
import { NavProgress } from "@/components/NavProgress";
import { I18nProvider, LANG_BOOT_SCRIPT } from "@/lib/i18n";
import { THEME_BOOT_SCRIPT } from "@/lib/theme";

import "./globals.css";

/**
 * Version du logo dans l'adresse des icônes : les navigateurs gardent longtemps l'icône d'onglet en cache.
 * À changer à chaque nouveau logo, en même temps que « ?v= » dans public/manifest.webmanifest (adresses des
 * icônes) et dans backend/apps/backoffice/templates/sanad/icons.html (back-office et vérification publique).
 */
const ICON_VERSION = "2";
const v = (path: string) => `${path}?v=${ICON_VERSION}`;

export const metadata: Metadata = {
  title: "Sanad",
  description: "Toutes vos assurances, un seul espace.",
  manifest: v("/manifest.webmanifest"),
  icons: {
    icon: [
      { url: v("/favicon.ico"), sizes: "32x32" }, // demandé d'office par certains navigateurs
      { url: v("/icon.svg"), type: "image/svg+xml" },
      { url: v("/favicon-32.png"), sizes: "32x32", type: "image/png" },
    ],
    apple: v("/apple-touch-icon.png"), // iOS ne lit pas le SVG : PNG 180 px
  },
  appleWebApp: { capable: true, title: "Sanad", statusBarStyle: "default" },
  // Démonstration (DEMO_MODE=1 au build) : jamais dans les résultats des moteurs de recherche.
  ...(process.env.DEMO_MODE === "1" ? { robots: { index: false, follow: false } } : {}),
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#0b6e4f" },
    { media: "(prefers-color-scheme: dark)", color: "#05241a" },
  ],
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    // data-theme est posé par le script ci-dessous avant l'hydratation : écart attendu entre serveur et client.
    <html lang="fr" dir="ltr" suppressHydrationWarning>
      <head>
        {/* Applique le choix d'apparence enregistré avant le premier affichage (pas d'éclair blanc). */}
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOT_SCRIPT }} />
        {/* Langue et sens de lecture enregistrés, avant le premier affichage (même principe). */}
        <script dangerouslySetInnerHTML={{ __html: LANG_BOOT_SCRIPT }} />
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="" />
        <link
          rel="stylesheet"
          href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&family=Noto+Kufi+Arabic:wght@400;600;700&display=swap"
        />
      </head>
      <body>
        <I18nProvider>
          {/* Messages d'erreur des champs dans la langue de l'app (pas la bulle du navigateur). */}
          <FormValidation />
          {/* Barre de progression d'un changement d'écran (en haut de l'écran quand il n'y a pas de barre du haut). */}
          <NavProgress />
          {children}
        </I18nProvider>
      </body>
    </html>
  );
}
