"use client";

import { LegalPage } from "@/components/LegalPage";

/** Politique de confidentialité : texte provisoire, « À valider par un juriste » (version : lib/terms.ts). */
export default function PrivacyPage() {
  return (
    <LegalPage title="privacyTitle" sections={[
      { heading: "privacyH1", body: "privacyP1" },
      { heading: "privacyH2", body: "privacyP2" },
      { heading: "privacyH3", body: "privacyP3" },
      { heading: "privacyH4", body: "privacyP4" },
      { heading: "privacyH5", body: "privacyP5" },
    ]} />
  );
}
