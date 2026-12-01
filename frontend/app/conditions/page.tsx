"use client";

import { LegalPage } from "@/components/LegalPage";

/** Conditions d'utilisation : texte provisoire, « À valider par un juriste » (version : lib/terms.ts). */
export default function TermsPage() {
  return (
    <LegalPage title="termsTitle" sections={[
      { heading: "termsH1", body: "termsP1" },
      { heading: "termsH2", body: "termsP2" },
      { heading: "termsH3", body: "termsP3" },
      { heading: "termsH4", body: "termsP4" },
      { heading: "termsH5", body: "termsP5" },
    ]} />
  );
}
