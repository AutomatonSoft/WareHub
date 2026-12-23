import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import ts from "typescript";

const url = new URL("../app/create-product/temu-jv-create-panel.tsx", import.meta.url);
const source = readFileSync(url, "utf8");
const tree = ts.createSourceFile("temu-jv-create-panel.tsx", source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);

function expression(name) {
  let found;
  function visit(node) {
    if (ts.isVariableDeclaration(node) && node.name.getText(tree) === name) found = node.initializer.getText(tree);
    ts.forEachChild(node, visit);
  }
  visit(tree);
  assert.ok(found);
  return found;
}

function evaluate(name, context) {
  return runInNewContext(expression(name), context);
}

test("a same-KID reactivation or chooser transition cannot reuse prior JV or sender verification", () => {
  const first = { kidId: 4510, active: true, chooserOpen: false };
  const firstObservation = { epoch: first, snapshot: { account: "JV" }, mode: true };
  assert.equal(evaluate("currentObservation", { observation: firstObservation, observationEpoch: first }), firstObservation);

  for (const next of [
    { ...first }, { ...first, active: false, chooserOpen: true }, { ...first, kidId: 4506 },
  ]) {
    const current = evaluate("currentObservation", { observation: firstObservation, observationEpoch: next });
    assert.equal(current, undefined);
    assert.equal(evaluate("remoteUploadAllowed", { active: next.active, snapshot: current?.snapshot, failed: false }), false);
  }
  assert.equal(evaluate("remoteUploadAllowed", { active: true, snapshot: { account: "JV" }, failed: false }), true);
  assert.equal(evaluate("remoteUploadAllowed", { active: false, snapshot: { account: "JV" }, failed: false }), false);
});

test("editable gallery is kept across an exact stock refresh, never across KIDs", () => {
  const prior = { kidId: 4510, photos: ["https://example.test/verified.jpg"] };
  assert.deepEqual(evaluate("warehousePhotos", { stockGallery: prior, kidId: 4510 }), prior.photos);
  assert.equal(evaluate("warehousePhotos", { stockGallery: prior, kidId: 4506 }).length, 0);
  const edited = [{ id: "local", src: "blob:local", isLocal: true }];
  assert.equal(evaluate("list", { items: edited, warehousePhotos: prior.photos }), edited);
});

test("the common chooser reports only observed blockers and never makes a draft eligible", () => {
  const verifiedSchema = { observed_at: "fresh" };
  const base = {
    kidId: 4510, mode: true, modeFailed: false, failed: false,
    snapshot: { account: "JV", sourceEan: "4062292005305" }, verifiedSchema,
    isFreshTemuCatalogObservation: value => value === "fresh",
  };
  const reason = changes => evaluate("chooserStatus", { ...base, ...changes });
  assert.equal(reason({ mode: false }), "disabled");
  assert.equal(reason({ mode: false, modeFailed: true }), "unavailable");
  assert.equal(reason({ snapshot: undefined }), "checking");
  assert.equal(reason({ snapshot: { account: "JV" } }), "ean");
  assert.equal(reason({ verifiedSchema: null }), "category");
  assert.equal(reason({}), "unavailable"); // actual eligibility is independently verified
});

test("category access distinguishes missing account, non-JV, checking and actual eligible state", () => {
  const derive = (changes = {}) => evaluate("categoryAccess", { kidId: 4510, failed: false, snapshot: undefined, ...changes });
  assert.equal(derive({ kidId: null }), "missingKid");
  assert.equal(derive({ failed: true }), "failed");
  assert.equal(derive(), "checking");
  assert.equal(derive({ snapshot: { account: null } }), "missingAccount");
  assert.equal(derive({ snapshot: { account: "" } }), "missingAccount");
  assert.equal(derive({ snapshot: { account: "XL" } }), "jvOnly");
  assert.equal(derive({ snapshot: { account: "JV" } }), "eligible");

  const t = { missingKid: "missing kid", failed: "inventory failed", loading: "checking", categoryAccountMissing: "account missing", categoryJvOnly: "JV only" };
  assert.equal(evaluate("categoryNotice", { categoryAccess: "missingAccount", t }), t.categoryAccountMissing);
  assert.equal(evaluate("categoryNotice", { categoryAccess: "jvOnly", t }), t.categoryJvOnly);
  assert.equal(evaluate("categoryNotice", { categoryAccess: "eligible", t }), null);
  const catalog = { observedAt: "fresh", rows: [{ category_id: "1", draft_selectable: true, selectable: false }] };
  for (const access of ["missingKid", "failed", "checking", "missingAccount", "jvOnly"]) {
    assert.equal(evaluate("categories", { categoryAccess: access, catalog, isFreshTemuCatalogObservation: () => true }), null);
  }
  assert.equal(evaluate("categories", { categoryAccess: "eligible", catalog, isFreshTemuCatalogObservation: () => true }), catalog.rows);
  assert.equal(evaluate("categories", { categoryAccess: "eligible", catalog, isFreshTemuCatalogObservation: () => false }), null);
});
