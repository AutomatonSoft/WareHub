import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import ts from "typescript";

const source = readFileSync(new URL("../app/create-product/temu-observed-schema.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText;
class ReceiptClock extends Date { static now() { return Date.parse("2026-12-23T06:07:14.871616+00:00"); } }
const context = {exports: {}, Date: ReceiptClock};
runInNewContext(code, context);
const { validObservedSchema: valid, observedRequiredFields: fields } = context.exports;
const fixture = JSON.parse(readFileSync(new URL("../../../services/orchestrator/tests/fixtures/temu_12145_observed_template.json", import.meta.url), "utf8"));
// Complete immutable observed projection. The local test clock is pinned to receipt time.
const actual = () => structuredClone(fixture);
const data = actual();
const powerLabel = vid => data.attributes.find(row => row.template_pid === "1764971").options.find(opt => opt.vid === vid).label;
const vids = (schema, values, key) => Array.from(fields(schema, values).find(row => row.attr.template_pid === key).options, o => o.vid);

test("actual required data is valid only for exact draft category and evidence version", () => {
  assert.equal(valid(data, "12145"), true);
  assert.equal(valid(data, "12146"), false);
  assert.equal(valid({...data, observed_version: "1".repeat(64)}, "12145"), false);
  assert.equal(valid({...data, observed_at: "2020-01-01T00:00:00Z"}, "12145"), false);
});
test("actual power choices, plug/USB dependencies and no invented non-electric children", () => {
  assert.equal(vids(data, {}, "1764971").length, 7);
  const values = { "1764971": powerLabel("36627") };
  assert.deepEqual(vids(data, values, "1764976"), []);
  assert.deepEqual(vids(data, values, "1764972"), []);
  values["1764971"] = powerLabel("36781");
  assert.deepEqual(vids(data, values, "1764976"), ["399927", "199640", "399928"]);
  assert.deepEqual(vids(data, values, "1764972"), ["36646", "36647", "36648", "36649", "36205"]);
  values["1764971"] = powerLabel("36791");
  assert.deepEqual(vids(data, values, "1764976"), []);
  assert.deepEqual(vids(data, values, "1764972"), ["28317"]);
});
test("restored or parent-changed incompatible values remain visible as stale, never silently changed", () => {
  const values = { "1764971": powerLabel("36627"), "1764976": "Type E Plug Socket" };
  const plug = fields(data, values).find(row => row.attr.template_pid === "1764976");
  assert.equal(plug.stale, true);
  assert.equal(plug.stored, "Type E Plug Socket");
  assert.equal(values["1764976"], "Type E Plug Socket");
  const before = fields(data, {}).find(row => row.attr.template_pid === "1764976");
  assert.equal(before.waitingForParent, true);
  assert.equal(before.stale, false);
});
test("unknown or duplicate dependency evidence is rejected", () => {
  const bad = actual();
  bad.attributes.find(row => row.template_pid === "1764976").options[0].parent_vids = ["1"];
  assert.equal(valid(bad, "12145"), false);
  const duplicate = actual();
  const options = duplicate.attributes.find(row => row.template_pid === "1764971").options;
  options[1].label = options[0].label;
  assert.equal(valid(duplicate, "12145"), false);
});

test("same-version internally consistent parent tamper and partial projection are rejected", () => {
  const bad = actual();
  const plug = bad.attributes.find(row => row.template_pid === "1764976");
  plug.options.forEach(o => o.parent_vids.push("36627"));
  plug.parent_conditions[0].parent_vids.push("36627");
  assert.equal(valid(bad, "12145"), false);
  const missing = actual();
  missing.attributes = missing.attributes.filter(row => row.required);
  assert.equal(valid(missing, "12145"), false);
  const label = actual();
  label.attributes.find(row => row.template_pid === "1764971").options[0].label = "Different choice";
  assert.equal(valid(label, "12145"), false);
  assert.equal(valid({...data, category_echo: true}, "12145"), false);
  assert.equal(valid({...data, observed_at:"2026-12-23T06:07:13.871616+00:00"}, "12145"), false);
});
