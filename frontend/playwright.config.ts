/**
 * Test de bout en bout de l'app de contrôle (/verifier), hors ligne : `npm run test:e2e`.
 *
 * Lance un Django de test (base SQLite temporaire, catalogue de démonstration, clé de signature = clé des
 * vecteurs de test, publique dans le dépôt) et l'app compilée (`next build` : le service worker n'est
 * enregistré qu'en production). Navigateur : le Chrome installé sur le poste (rien à télécharger).
 * Captures d'écran (390 × 844, français et arabe) : ../audit-captures/verifier/, hors dépôt.
 */
import { defineConfig } from "@playwright/test";
import os from "node:os";
import path from "node:path";

const DJANGO = "http://127.0.0.1:8765";
const python = process.env.PYTHON ?? path.resolve(__dirname, "../backend/.venv/bin/python");
const database = path.join(os.tmpdir(), "sanad-e2e-verifier.sqlite3");

export default defineConfig({
  testDir: "tests/e2e",
  timeout: 90_000,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:3100",
    channel: "chrome",
    viewport: { width: 390, height: 844 },
    serviceWorkers: "allow",
  },
  webServer: [
    {
      command: `rm -f "${database}" && "${python}" manage.py migrate --noinput -v 0 && "${python}" manage.py seed_demo -v 0 `
        + `&& exec "${python}" manage.py runserver 127.0.0.1:8765 --noreload`,
      cwd: path.resolve(__dirname, "../backend"),
      url: `${DJANGO}/api/health`,
      timeout: 120_000,
      reuseExistingServer: false,
      env: {
        DJANGO_ENV_FILE: path.join(os.tmpdir(), "sanad-e2e-sans-env"), // jamais le .env local
        DJANGO_DEBUG: "1",
        DEMO_MODE: "0",
        DATABASE_URL: `sqlite:///${database}`,
        // Clé des vecteurs de test (bytes 0..31, apps/attestations/offline.py) : jamais celle de la production.
        ATTESTATION_SIGNING_KEY: "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=",
      },
    },
    {
      command: "npx next build && npx next start -p 3100 -H 127.0.0.1",
      url: "http://127.0.0.1:3100/verifier",
      timeout: 300_000,
      reuseExistingServer: false,
      env: { BACKEND_URL: DJANGO, NEXT_TELEMETRY_DISABLED: "1" },
    },
  ],
});
