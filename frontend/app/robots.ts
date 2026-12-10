import type { MetadataRoute } from "next";

/** robots.txt : démonstration (DEMO_MODE=1 au build) jamais explorée ; sinon, ni back-office ni API. */
export default function robots(): MetadataRoute.Robots {
  if (process.env.DEMO_MODE === "1") return { rules: { userAgent: "*", disallow: "/" } };
  return { rules: { userAgent: "*", allow: "/", disallow: ["/admin/", "/api/", "/v/"] } };
}
