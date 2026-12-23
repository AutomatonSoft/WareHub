import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import ts from "typescript";

const source = readFileSync(new URL("../app/create-product/temu-category-picker.tsx", import.meta.url), "utf8");
const tree = ts.createSourceFile("temu-category-picker.tsx", source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
const names = ["isSelectableTemuCategory", "isDraftSelectableTemuCategory"];
const functions = tree.statements.filter(node => ts.isFunctionDeclaration(node) && names.includes(node.name?.text))
  .map(node => node.getText(tree).replace(/^export /, "")).join("\n");
const code = ts.transpileModule(functions + "\n({ isSelectableTemuCategory, isDraftSelectableTemuCategory });",
  { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText;
const { isSelectableTemuCategory: verified, isDraftSelectableTemuCategory: editable } = runInNewContext(code);

test("unverified explicit leaf supports draft selection only", () => {
  const parent = { category_id: "1", parent_id: null, selectable: false, schema_version: null, draft_selectable: true };
  const leaf = { category_id: "2", parent_id: "1", selectable: false, schema_version: null, draft_selectable: true };
  const rows = [parent, leaf];
  assert.equal(editable(leaf, rows), true);
  assert.equal(verified(leaf, rows), false);
  assert.equal(editable(parent, rows), false);
  assert.equal(verified(parent, rows), false);
  assert.equal(editable({...leaf, draft_selectable: undefined}, rows), false);
  const old = {...leaf, draft_selectable: undefined, selectable: true, schema_version: "a".repeat(16)};
  assert.equal(verified(old, rows), true);
  assert.equal(editable(old, rows), true);
  const contradictory = {...old, draft_selectable: false};
  assert.equal(verified(contradictory, rows), false);
  assert.equal(editable(contradictory, rows), false);
});

test("observed schema does not authorize selection even with complete draft attributes", () => {
  const row = { category_id: "12145", parent_id: null, selectable: false, schema_version: null,
    draft_selectable: true, observed_schema: {status: "OBSERVED_CONTRACT_UNVERIFIED"} };
  assert.equal(editable(row, [row]), true);
  assert.equal(verified(row, [row]), false);
});
