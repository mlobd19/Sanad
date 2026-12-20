/**
 * Vecteurs de test partagés avec le backend : la logique du téléphone (lib/verifyCore.ts) doit donner
 * EXACTEMENT les résultats attendus par la règle de référence (backend/apps/attestations/offline.py).
 * Lancer : `npm run test:verify` (Node 22.18 ou plus : TypeScript exécuté sans compilation).
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  isStale, offlineCheck, parseInput, parseNumber, todayInMauritania, verifyDocument, type Keys, type OfflineResult,
} from "../lib/verifyCore.ts";

type Vectors = {
  today: string;
  keys: Keys;
  revoked_document: string;
  documents: { name: string; document: string; authentic: boolean }[];
  cases: { name: string; input: string; expected: OfflineResult }[];
};

const vectors: Vectors = JSON.parse(readFileSync(new URL("./verify-vectors.json", import.meta.url), "utf-8"));

/** Comme sur le téléphone : la liste des annulations n'est crue qu'après vérification de sa signature. */
async function revokedSet(): Promise<Set<string>> {
  const content = await verifyDocument(vectors.revoked_document, vectors.keys);
  assert.ok(content, "liste des annulations non vérifiée");
  return new Set((content.revoked as { n: string }[]).map((item) => item.n));
}

for (const vector of vectors.cases) {
  test(`attestation ${vector.name} → ${vector.expected.status}`, async () => {
    const result = await offlineCheck(vector.input, vectors.keys, await revokedSet(), vectors.today);
    assert.deepEqual(result, vector.expected);
  });
}

for (const doc of vectors.documents) {
  test(`document ${doc.name} → ${doc.authentic ? "authentique" : "rejeté"}`, async () => {
    assert.equal((await verifyDocument(doc.document, vectors.keys)) !== null, doc.authentic);
  });
}

test("tous les résultats hors ligne sont couverts", () => {
  const statuses = new Set(vectors.cases.map((c) => c.expected.status));
  assert.deepEqual([...statuses].sort(), ["expired", "forged", "not_yet_valid", "revoked", "unknown_key", "valid"]);
});

test("sans la clé, tout est « clé inconnue » ; sans la liste, rien n'est annulé", async () => {
  const valid = vectors.cases.find((c) => c.name === "valable")!;
  assert.equal((await offlineCheck(valid.input, {}, new Set(), vectors.today)).status, "unknown_key");
  const revoked = vectors.cases.find((c) => c.name === "annulée")!;
  assert.equal((await offlineCheck(revoked.input, vectors.keys, new Set(), vectors.today)).status, "valid");
});

test("adresse du QR code ou jeton seul", () => {
  assert.equal(parseInput(" https://sanad.mr/v/abc.def/?x=1#y "), "abc.def");
  assert.equal(parseInput("abc.def"), "abc.def");
});

test("numéro saisi à la main", () => {
  assert.equal(parseNumber("sn-2026-000101"), "SN-2026-000101");
  assert.equal(parseNumber("SN 2026 000101"), "SN-2026-000101");
  assert.equal(parseNumber("2026000101"), "SN-2026-000101");
  assert.equal(parseNumber("SN-2026-00010"), null);
  assert.equal(parseNumber("abc.def"), null);
});

test("liste des annulations : orange après 7 jours", () => {
  const now = new Date("2026-12-19T08:00:00Z");
  assert.equal(isStale("2026-12-12T09:00:00+00:00", now), false);
  assert.equal(isStale("2026-12-12T07:00:00+00:00", now), true);
  assert.equal(isStale(null, now), true);
  assert.equal(todayInMauritania(new Date("2026-12-19T23:59:00Z")), "2026-12-19");
});
