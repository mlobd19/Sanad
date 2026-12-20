/**
 * App de contrôle : ouverte une fois en ligne, puis réseau coupé, rechargement et vérification d'attestations
 * (vecteurs de test partagés avec le backend) : tout doit marcher sans réseau.
 */
import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import http from "node:http";
import type { Socket } from "node:net";
import path from "node:path";

type Case = { name: string; input: string; expected: { status: string; valid_to?: string } };
const vectors: { cases: Case[] } = JSON.parse(readFileSync(path.join(__dirname, "../verify-vectors.json"), "utf-8"));
const byName = (name: string) => vectors.cases.find((c) => c.name === name)!;

const CAPTURES = process.env.CAPTURES ?? path.resolve(__dirname, "../../../audit-captures/verifier");
mkdirSync(CAPTURES, { recursive: true });

/** Les vecteurs sont datés : une attestation « valable » devient « expirée » après sa date de fin. */
const today = new Date().toISOString().slice(0, 10);
const expectedNow = (c: Case) => (c.expected.status === "valid" && today > c.expected.valid_to! ? "expired" : c.expected.status);

/**
 * Relais local devant l'app : le fermer coupe VRAIMENT le réseau (connexion refusée), y compris pour le
 * service worker, ce que context.setOffline ne garantit pas pour une page contrôlée par un service worker.
 */
const RELAY = 3200;
async function startRelay() {
  const sockets = new Set<Socket>();
  const server = http.createServer((req, res) => {
    const upstream = http.request(
      { host: "127.0.0.1", port: 3100, path: req.url, method: req.method, headers: req.headers },
      (up) => { res.writeHead(up.statusCode ?? 502, up.headers); up.pipe(res); },
    );
    upstream.on("error", () => res.destroy());
    req.pipe(upstream);
  });
  server.on("connection", (socket) => { sockets.add(socket); socket.on("close", () => sockets.delete(socket)); });
  await new Promise<void>((resolve) => server.listen(RELAY, "127.0.0.1", resolve));
  return () => { server.close(); for (const socket of sockets) socket.destroy(); };
}

async function check(page: Page, input: string) {
  const again = page.locator(".ver-result ~ button");
  if (await again.count()) await again.click();
  await page.locator("main button.btn.outline").click(); // « Saisir le numéro ou le lien »
  await page.locator("#ver-input").fill(input);
  await page.locator(".ver-manual button[type=submit]").click();
  await expect(page.locator(".ver-result")).toBeVisible();
}

async function shot(page: Page, name: string) {
  await page.screenshot({ path: path.join(CAPTURES, `${name}.png`) });
}

test("vérification hors ligne après une première ouverture", async ({ page, context }) => {
  const cutNetwork = await startRelay();
  // 1. En ligne : clés, annulations et annuaire chargés, écran gardé par le service worker.
  await page.goto(`http://127.0.0.1:${RELAY}/verifier`);
  await expect(page.locator(".ver-list")).toContainText("Annulations à jour du");
  await page.waitForFunction(() => navigator.serviceWorker?.controller !== null, undefined, { timeout: 30_000 });
  await page.waitForFunction(async () => {
    if (!(await caches.match("/verifier"))) return false;
    const scripts = [...document.querySelectorAll<HTMLScriptElement>("script[src]")].map((s) => new URL(s.src).pathname);
    for (const src of scripts) if (!(await caches.match(src))) return false;
    return true;
  }, undefined, { timeout: 30_000 });

  // 2. Réseau coupé, rechargement : l'écran s'ouvre quand même.
  cutNetwork();
  await context.setOffline(true); // navigator.onLine faux, comme sur un téléphone sans réseau
  await page.reload();
  await expect(page.locator(".ver-scan")).toBeVisible();
  // Réseau vraiment coupé (sans le cache HTTP du navigateur) : seul le service worker a servi l'écran.
  for (const url of ["/api/verify/keys", "/verifier"]) {
    expect(await page.evaluate((u) => fetch(u, { cache: "no-store" }).then(() => "en ligne", () => "hors ligne"), url))
      .toBe("hors ligne");
  }
  await expect(page.locator(".ver-list")).toContainText("Annulations à jour du");
  await shot(page, "fr-accueil-hors-ligne");

  // 3. Vérifications sans réseau.
  const valid = byName("valable");
  await check(page, valid.input);
  await expect(page.locator(".ver-result")).toHaveAttribute("data-status", expectedNow(valid));
  await expect(page.locator(".ver-note")).toContainText("Vérifié sans réseau · annulations à jour du");
  await expect(page.locator(".ver-details")).toContainText("66 02 BA 00");
  await expect(page.locator(".ver-details")).toContainText("NASR"); // nom tiré de l'annuaire gardé
  await expect(page.locator(".ver-details")).toContainText("Tiers étendu");
  await shot(page, "fr-valable");

  await check(page, byName("adresse complète du QR code").input);
  await expect(page.locator(".ver-result")).toHaveAttribute("data-status", expectedNow(valid));

  const travel = byName("voyage valable");
  await check(page, travel.input);
  await expect(page.locator(".ver-result")).toHaveAttribute("data-status", expectedNow(travel));
  await expect(page.locator(".ver-details")).toContainText("•••567");
  await expect(page.locator(".ver-details")).toContainText("Espagne, France");
  await expect(page.locator(".ver-details")).toContainText("MAR");
  await shot(page, "fr-voyage");

  await check(page, byName("falsifiée : plaque modifiée").input);
  await expect(page.locator(".ver-result")).toHaveAttribute("data-status", "forged");
  await expect(page.locator(".ver-result h1")).toHaveText("Falsifiée");
  await shot(page, "fr-falsifiee");

  await check(page, byName("clé inconnue").input);
  await expect(page.locator(".ver-result")).toHaveAttribute("data-status", "unknown_key");

  await check(page, "SN-2026-000999"); // numéro seul : non annulé, authenticité non vérifiée
  await expect(page.locator(".ver-result")).toHaveAttribute("data-status", "number");

  // Aucun historique : rien du contrôle dans le stockage du téléphone.
  const stored = await page.evaluate(() => JSON.stringify({ ...localStorage }));
  expect(stored).not.toContain("SN-2026-000999");
  expect(stored).not.toContain(valid.input);

  // 4. Arabe (de droite à gauche), toujours sans réseau.
  await page.evaluate(() => localStorage.setItem("sanad.lang", "ar"));
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.locator(".ver-scan")).toContainText("مسح رمز QR");
  await shot(page, "ar-accueil-hors-ligne");
  await check(page, valid.input);
  await expect(page.locator(".ver-result h1")).toHaveText(expectedNow(valid) === "valid" ? "سارية" : "منتهية الصلاحية");
  await expect(page.locator(".ver-note")).toContainText("تم التحقق بدون شبكة");
  await shot(page, "ar-valable");
  await check(page, byName("falsifiée : un caractère de la signature").input);
  await expect(page.locator(".ver-result h1")).toHaveText("مزوّرة");
  await shot(page, "ar-falsifiee");

  // 5. Mode sombre.
  await page.evaluate(() => { localStorage.setItem("sanad.lang", "fr"); localStorage.setItem("sanad.theme", "dark"); });
  await page.reload();
  await check(page, valid.input);
  await shot(page, "fr-valable-sombre");

  // 6. Huit jours plus tard, toujours sans réseau : liste des annulations en orange, invitation à se connecter.
  await page.evaluate(() => localStorage.removeItem("sanad.theme"));
  await page.clock.install({ time: new Date(Date.now() + 8 * 24 * 3600 * 1000) });
  await page.reload();
  await expect(page.locator(".ver-list.is-stale")).toContainText("Liste de plus de 7 jours");
  await shot(page, "fr-liste-ancienne");
  await check(page, valid.input);
  await expect(page.locator(".ver-note.is-stale")).toContainText("connectez-vous à internet");
});
