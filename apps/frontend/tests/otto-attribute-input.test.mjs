import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import test from "node:test";
import ts from "typescript";
import { getOttoAttributeChoices, getOttoAttributeImportance, normalizeOttoAttributeValues, normalizeOttoFeatureRelevance } from "../app/create-product/otto-create-product-model.mjs";

function extractFunctions(path, names) {
  const source = readFileSync(new URL(path, import.meta.url), "utf8");
  const tree = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  return tree.statements.filter((node) => ts.isFunctionDeclaration(node) && names.includes(node.name?.text)).map((node) => node.getText(tree)).join("\n");
}

const inputCode = ts.transpileModule(extractFunctions("../app/create-product/otto-create-product-panel.tsx", ["AttributeInput"]), {
  compilerOptions: { target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.React },
}).outputText;

function renderInput(props) {
  return runInNewContext(`${inputCode}\nAttributeInput(props);`, {
    props, getOttoAttributeChoices, normalizeOttoAttributeValues, Input: "input",
    React: { createElement: (type, props, ...children) => ({ type, props, children }) },
    useEffect: (effect) => effect(),
  });
}

test("Create Product enables empty required fields in the shared OTTO form", () => {
  const source = readFileSync(new URL("../app/create-product/page.tsx", import.meta.url), "utf8");
  const tree = ts.createSourceFile("page.tsx", source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const panels = [];
  function visit(node) {
    if (ts.isJsxSelfClosingElement(node) && node.tagName.getText(tree) === "OttoCreateProductPanel") panels.push(node);
    ts.forEachChild(node, visit);
  }
  visit(tree);
  assert.ok(panels.length > 0);
  for (const panel of panels) {
    const flags = panel.attributes.properties.filter(prop =>
      ts.isJsxAttribute(prop) && prop.name.getText(tree) === "showMissingRequiredAttributes",
    );
    assert.equal(flags.length, 1);
    assert.equal(flags[0].initializer, undefined);
  }
});

test("OTTO category loading distinguishes empty metadata from an unusable or failed response", async () => {
  const code = extractFunctions("../app/create-product/otto-categories-api.ts", ["errorMessage", "normalizeAttribute", "fetchOttoCategoryAttributes"]);
  const compiled = ts.transpileModule(code, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText;
  const fetchWith = (payload, status = 200) => {
    const exports = {};
    runInNewContext(compiled, {
      exports,
      normalizeOttoFeatureRelevance,
      apiFetch: async (_url, request) => {
        assert.deepEqual(JSON.parse(request.body), { categoryId: "116440", profile: "xl" });
        return { ok: status === 200, status, json: async () => payload };
      },
    });
    return exports.fetchOttoCategoryAttributes("116440", "xl");
  };
  assert.equal((await fetchWith({ attributes: [] })).length, 0);
  const [attribute] = await fetchWith({ attributes: [{ attributeId: "width", name: "Breite", relevance: "high", featureRelevance: "LEGAL" }] });
  assert.equal(attribute.relevance, "HIGH");
  assert.equal(getOttoAttributeImportance(attribute), "required");
  await assert.rejects(fetchWith({ attributes: [{ relevance: "HIGH" }] }), /without usable IDs or names/);
  await assert.rejects(fetchWith({ detail: "OTTO category cache is temporarily unavailable." }, 503), /cache is temporarily unavailable/);
});

test("actual OTTO gender input is a single select and normalizes Neutral", () => {
  const changes = [];
  const input = renderInput({ name: "Geschlecht", value: "Neutral", onChange: (value) => changes.push(value) });
  assert.equal(input.type, "select");
  assert.equal(input.props.multiple, false);
  assert.equal(input.props.value, "neutral");
  assert.deepEqual(changes, ["neutral"]);
});

test("actual OTTO audience input selects separate category values and allows clearing", () => {
  const changes = [];
  const input = renderInput({ name: "Zielgruppe", value: "Erwachsene/Jugendliche", allowedValues: ["Erwachsene", "Jugendliche"], onChange: (value) => changes.push(value) });
  assert.equal(input.props.multiple, true);
  assert.deepEqual(Array.from(input.props.value), ["Erwachsene", "Jugendliche"]);
  assert.equal(input.props["aria-invalid"], false);
  input.props.onChange({ target: { selectedOptions: [{ value: "Erwachsene" }, { value: "Jugendliche" }] } });
  input.props.onChange({ target: { selectedOptions: [] } });
  assert.deepEqual(changes, ["Erwachsene, Jugendliche", "Erwachsene, Jugendliche", ""]);
});

test("actual OTTO inputs preserve invalid source values visibly instead of guessing a replacement", () => {
  const changes = [];
  const input = renderInput({ name: "Geschlecht", value: "Unisex", allowedValues: ["neutral"], onChange: (value) => changes.push(value) });
  assert.equal(input.props["aria-invalid"], true);
  assert.equal(input.props.value, "Unisex");
  assert.deepEqual(changes, []);
});

test("Grundfarbe uses category choices and never replaces an unsupported source color", () => {
  const changes = [];
  const input = renderInput({ name: "Grundfarbe", value: "beige", allowedValues: ["natur", "weiß"], onChange: (value) => changes.push(value) });
  assert.equal(input.type, "select");
  assert.equal(input.props.multiple, false);
  assert.equal(input.props["aria-invalid"], true);
  const options = input.children.flat().filter((child) => child?.type === "option");
  assert.deepEqual(options.filter((option) => !option.props.disabled).map((option) => option.props.value), ["", "natur", "weiß"]);
  assert.deepEqual(changes, []);
  input.props.onChange({ target: { value: "natur" } });
  assert.deepEqual(changes, ["natur"]);
});

test("Grundfarbe stays a disabled select until category choices are available", () => {
  const input = renderInput({ name: "Grundfarbe", value: "beige", onChange: () => assert.fail("Must not guess a color") });
  assert.equal(input.type, "select");
  assert.equal(input.props.disabled, true);
});

test("Grundfarbe allows beige only when the selected category actually allows it", () => {
  const changes = [];
  const input = renderInput({ name: "Grundfarbe", value: "Beige", allowedValues: ["beige", "natur"], onChange: (value) => changes.push(value) });
  assert.equal(input.props["aria-invalid"], false);
  assert.equal(input.props.value, "beige");
  assert.deepEqual(changes, ["beige"]);
});

test("actual Product Editor mapper sends audience values separately and gender lowercase", () => {
  const code = extractFunctions("../components/product-editor/product-editor-otto-panel.tsx", ["textValue", "attributeId", "attributeValues", "toEditorAttributes"]);
  const attributes = runInNewContext(ts.transpileModule(`${code}\ntoEditorAttributes(source, draft);`, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText, {
    normalizeOttoAttributeValues,
    source: [{ attributeId: "gender", name: "Geschlecht", values: ["Neutral"] }],
    draft: { removedAttributeIds: [], attributeOverrides: { gender: "Neutral" }, additionalAttributes: { audience: "Erwachsene/Jugendliche" }, attributeNames: { audience: "Zielgruppe" } },
  });
  assert.deepEqual(JSON.parse(JSON.stringify(attributes)).map(({ name, values }) => ({ name, values })), [
    { name: "Geschlecht", values: ["neutral"] },
    { name: "Zielgruppe", values: ["Erwachsene", "Jugendliche"] },
  ]);
});


test("actual OTTO taxonomy normalizer preserves legal string and array without making HIGH required", () => {
  const code = extractFunctions("../app/create-product/otto-categories-api.ts", ["normalizeAttribute"]);
  const input = [
    { attributeId: "1", name: "Breite", relevance: "HIGH" },
    { attributeId: "2", name: "Warnhinweise", relevance: "LOW", featureRelevance: "LEGAL" },
    { attributeId: "3", name: "Sicherheit", relevance: "HIGH", featureRelevance: ["QUALITY", "LEGAL"] },
    { attributeId: "4", name: "Sonstige", relevance: "MEDIUM", featureRelevance: { value: "LEGAL" } },
  ];
  const normalized = runInNewContext(ts.transpileModule(`${code}\ninput.map(normalizeAttribute);`, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText, { input, normalizeOttoFeatureRelevance });
  assert.deepEqual(Array.from(normalized, getOttoAttributeImportance), ["recommended", "required", "required", "optional"]);
  assert.deepEqual(Array.from(normalized[2].featureRelevance), ["QUALITY", "LEGAL"]);
});
