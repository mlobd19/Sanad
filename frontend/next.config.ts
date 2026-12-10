import type { NextConfig } from "next";

// Adresse de Django. Lue AU BUILD : les rewrites ci-dessous sont figés dans .next (routes-manifest), donc
// BACKEND_URL doit exister pendant `next build`, pas seulement au démarrage. Render (offre gratuite, sans
// réseau privé) : adresse publique https du service Django, ex. https://sanad-api.onrender.com.
const backend = process.env.BACKEND_URL ?? "http://localhost:8000";
if (process.env.RENDER && !process.env.BACKEND_URL) {
  throw new Error("BACKEND_URL manquante : adresse https du service Django (render.yaml, DEPLOIEMENT.md).");
}

// Démonstration (DEMO_MODE=1, aussi au build) : aucune page référencée par les moteurs de recherche.
const DEMO = process.env.DEMO_MODE === "1";

const config: NextConfig = {
  // Tout passe par la même adresse (app, API, back-office) : pas de CORS à gérer.
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${backend}/api/:path*` },
      { source: "/v/:token", destination: `${backend}/v/:token` },
      { source: "/media/:path*", destination: `${backend}/media/:path*` },
      // Back-office de l'équipe (Django admin) et ses fichiers statiques : une seule adresse pour tout.
      { source: "/admin", destination: `${backend}/admin/` },
      // Les URL de l'admin finissent par « / » : on la conserve, sinon Django redirige en boucle.
      { source: "/admin/:path*/", destination: `${backend}/admin/:path*/` },
      { source: "/admin/:path*", destination: `${backend}/admin/:path*` },
      { source: "/static/:path*", destination: `${backend}/static/:path*` },
    ];
  },
  async headers() {
    return DEMO ? [{ source: "/:path*", headers: [{ key: "X-Robots-Tag", value: "noindex, nofollow" }] }] : [];
  },
  skipTrailingSlashRedirect: true,
  experimental: {
    // Render gratuit : Django s'endort après 15 min sans visite et met jusqu'à une minute à repartir
    // (migrate et seed_demo à chaque démarrage). Sans délai plus long, la première requête échouerait (30 s).
    proxyTimeout: 120_000,
  },
};

export default config;
