import assert from "node:assert/strict";
import test from "node:test";

import {
  applyReservedOttoIdentity,
  applyOttoAttributeSuggestions,
  applyOttoDefaultAttributes,
  buildOttoPayloadAttributes,
  extractOttoMediaUrls,
  isOttoProductLineValid,
  OTTO_PRODUCT_LINE_MAX_LENGTH,
  getOttoAttributeChoices,
  getOttoAttributeImportance,
  normalizeOttoFeatureRelevance,
  normalizeOttoAttributeValues,
} from "../app/create-product/otto-create-product-model.mjs";

test("OTTO gender and audience choices prefer category allowed values", () => {
  assert.deepEqual(getOttoAttributeChoices("Geschlecht"), ["männlich", "neutral", "weiblich"]);
  assert.deepEqual(getOttoAttributeChoices("Zielgruppe"), ["Babys", "Erwachsene", "Jugendliche", "Kinder"]);
  assert.deepEqual(getOttoAttributeChoices("Zielgruppe", ["Erwachsene"]), ["Erwachsene"]);
  assert.deepEqual(getOttoAttributeChoices("Farbe"), []);
});

test("OTTO audience splits combined values and gender preserves exact case without inventing replacements", () => {
  assert.deepEqual(normalizeOttoAttributeValues("Geschlecht", "Neutral"), ["neutral"]);
  assert.deepEqual(normalizeOttoAttributeValues("Zielgruppe", ["Erwachsene/Jugendliche", "Erwachsene"]), ["Erwachsene", "Jugendliche"]);
  assert.deepEqual(normalizeOttoAttributeValues("Zielgruppe", "Erwachsene, Jugendliche; Kinder"), ["Erwachsene", "Jugendliche", "Kinder"]);
  assert.deepEqual(normalizeOttoAttributeValues("Geschlecht", "Unisex"), ["Unisex"]);
  assert.deepEqual(normalizeOttoAttributeValues("Zielgruppe", "Jugendiche"), ["Jugendiche"]);
  assert.deepEqual(normalizeOttoAttributeValues("Material", "Holz/Metall, Glas"), ["Holz/Metall, Glas"]);
});

test("OTTO creation payload normalizes source, edited and added gender/audience attributes", () => {
  const productAttributes = [
    { attributeId: "gender", name: "Geschlecht", values: ["Neutral"] },
    { attributeId: "audience", name: "Zielgruppe", values: ["Erwachsene/Jugendliche"] },
  ];
  const expected = [{ name: "Geschlecht", values: ["neutral"] }, { name: "Zielgruppe", values: ["Erwachsene", "Jugendliche"] }];
  assert.deepEqual(buildOttoPayloadAttributes({ productAttributes }), expected);
  assert.deepEqual(buildOttoPayloadAttributes({ productAttributes, attributeOverrides: { gender: "Neutral", audience: "Erwachsene, Jugendliche" } }), expected);
  assert.deepEqual(buildOttoPayloadAttributes({ productAttributes: [], additionalAttributes: { gender: "Neutral", audience: "Erwachsene/Jugendliche" }, attributeNames: { gender: "Geschlecht", audience: "Zielgruppe" } }), expected);
  assert.deepEqual(buildOttoPayloadAttributes({ productAttributes, attributeOverrides: { audience: "" } }), [expected[0]]);
});

test("OTTO Grundfarbe uses only category allowedValues without a global fallback", () => {
  const schminktischColors = ["blau", "braun", "bunt", "gelb", "goldfarben", "grau", "grün", "lila", "natur", "orange", "rosa", "rot", "schwarz", "silberfarben", "transparent", "weiß"];
  assert.deepEqual(getOttoAttributeChoices("Grundfarbe", schminktischColors), schminktischColors);
  assert.equal(getOttoAttributeChoices("Grundfarbe", schminktischColors).includes("beige"), false);
  assert.deepEqual(getOttoAttributeChoices("Grundfarbe", ["beige", "natur"]), ["beige", "natur"]);
  assert.deepEqual(getOttoAttributeChoices("Grundfarbe"), []);
  assert.deepEqual(normalizeOttoAttributeValues("Grundfarbe", "Beige", ["Beige", "Natur"]), ["Beige"]);
  assert.deepEqual(normalizeOttoAttributeValues("Grundfarbe", "beige", schminktischColors), ["beige"]);
});

test("OTTO defaults use category IDs, replace source templates and preserve manual edits, blanks and removals", () => {
  const draft = { additionalAttributes: { care: "Custom care", blank: "" }, attributeOverrides: {}, attributeNames: {}, removedAttributeIds: ["removed"] };
  const source = [{ attributeId: "source-brand", name: "Marke laut BattVO", values: ["XLMOEBEL"] }];
  const defaults = [
    { id: "category-brand", name: "Marke laut BattVO", defaultValue: "JVMOEBEL" },
    { id: "care", name: "Pflegehinweise", defaultValue: "Default care" },
    { id: "blank", name: "Farbhinweise", defaultValue: "Default color" },
    { id: "removed", name: "Geschlecht", defaultValue: "Unisex" },
    { id: "weee", name: "WEEE-Reg. Nr.", defaultValue: "46974041" },
    { id: "other", name: "Other attribute" },
  ];
  const next = applyOttoDefaultAttributes(draft, source, defaults);
  assert.equal(next.attributeOverrides["source-brand"], "JVMOEBEL");
  assert.deepEqual(next.additionalAttributes, { care: "Custom care", blank: "", weee: "46974041" });
  assert.deepEqual(draft.attributeOverrides, {});
  assert.equal(applyOttoDefaultAttributes(next, source, defaults), next);
  const payload = buildOttoPayloadAttributes({ ...next, productAttributes: source });
  assert.deepEqual(payload.find(attribute => attribute.name === "Marke laut BattVO").values, ["JVMOEBEL"]);
  assert.equal(payload.filter(attribute => attribute.name === "Marke laut BattVO").length, 1);
});

test("category selection adds HIGH fields without inventing values or replacing source and manual values", () => {
  const draft = { additionalAttributes: { color: "beige" }, attributeOverrides: {}, attributeNames: { color: "Farbe" }, removedAttributeIds: ["removed"] };
  const source = [{ attributeId: "source-width", name: "Breite", values: ["90"] }];
  const attributes = [
    { id: "width", name: "Breite", relevance: "HIGH" },
    { id: "color", name: "Farbe", relevance: "HIGH" },
    { id: "depth", name: "Tiefe", relevance: "HIGH" },
    { id: "removed", name: "Serie", relevance: "HIGH" },
    { id: "optional", name: "Pflege", relevance: "LOW" },
  ];
  const next = applyOttoDefaultAttributes(draft, source, attributes);
  assert.deepEqual(next.additionalAttributes, { color: "beige", depth: "" });
  assert.equal(next.attributeNames.depth, "Tiefe");
  assert.equal(applyOttoDefaultAttributes(next, source, attributes), next);
  assert.deepEqual(buildOttoPayloadAttributes({ ...next, productAttributes: source }), [
    { name: "Breite", values: ["90"] }, { name: "Farbe", values: ["beige"] },
  ]);
  const changedCategory = applyOttoDefaultAttributes(next, source, [{ id: "height", name: "Höhe", relevance: "HIGH" }]);
  assert.deepEqual(changedCategory.additionalAttributes, { color: "beige", depth: "", height: "" });
});

test("OTTO AI fills only missing attributes and preserves edits and removals", () => {
  const draft = { additionalAttributes: { color: "Weiß" }, attributeOverrides: { width: "100" }, attributeNames: { color: "Farbe", width: "Breite" }, removedAttributeIds: ["material"] };
  const source = [{ attributeId: "width", name: "Breite", values: ["90"] }];
  const result = applyOttoAttributeSuggestions(draft, source, [
    { id: "color", name: "Farbe", value: "Gold" },
    { id: "width", name: "Breite", value: "95" },
    { id: "material", name: "Material", value: "Holz" },
    { id: "height", name: "Höhe", value: "65" },
  ]);
  assert.equal(result.applied, 1);
  assert.deepEqual(result.draft.additionalAttributes, { color: "Weiß", height: "65" });
  assert.deepEqual(result.draft.attributeOverrides, { width: "100" });
  assert.deepEqual(draft.additionalAttributes, { color: "Weiß" });
  assert.equal(applyOttoAttributeSuggestions(result.draft, source, [{ id: "height", name: "Höhe", value: "65" }]).applied, 0);
});

test("reserved OTTO EAN replaces SKU and EAN without changing product reference", () => {
  assert.deepEqual(
    applyReservedOttoIdentity(
      { productReference: "old-reference", sku: "old-sku", ean: "old-ean", productLine: "Chair" },
      "4260123456789",
    ),
    { productReference: "old-reference", sku: "4260123456789", ean: "4260123456789", productLine: "Chair" },
  );
});

test("OTTO product line is limited to 70 characters", () => {
  assert.equal(OTTO_PRODUCT_LINE_MAX_LENGTH, 70);
  assert.equal(isOttoProductLineValid("x".repeat(70)), true);
  assert.equal(isOttoProductLineValid("x".repeat(71)), false);
});

test("OTTO payload retains untouched attributes while applying changes and removals", () => {
  const attributes = buildOttoPayloadAttributes({
    productAttributes: [
      { attributeId: "width", name: "Breite", values: ["90"] },
      { attributeId: "colour", name: "Farbe", values: ["Weiß", "Schwarz"] },
      { attributeId: "removed", name: "Material", values: ["Holz"] },
    ],
    attributeOverrides: { width: "100" },
    additionalAttributes: { height: "60" },
    attributeNames: { width: "Breite", height: "Höhe" },
    removedAttributeIds: ["removed"],
  });

  assert.deepEqual(attributes, [
    { name: "Breite", values: ["100"] },
    { name: "Farbe", values: ["Weiß", "Schwarz"] },
    { name: "Höhe", values: ["60"] },
  ]);
});

test("OTTO media URLs include external assets and the resolved primary image", () => {
  assert.deepEqual(
    extractOttoMediaUrls({
      imageUrl: "https://i.otto.de/i/otto/primary.jpg",
      mediaAssets: [
        { filename: "not-a-url.jpg" },
        { location: "https://cdn.example.test/gallery.jpg" },
        { url: "https://cdn.example.test/gallery.jpg" },
      ],
    }),
    ["https://i.otto.de/i/otto/primary.jpg", "https://cdn.example.test/gallery.jpg"],
  );
});


test("OTTO HIGH is optional recommendation; only explicit LEGAL is required", () => {
  assert.equal(getOttoAttributeImportance({ relevance: "HIGH" }), "recommended");
  assert.equal(getOttoAttributeImportance({ relevance: "MEDIUM", featureRelevance: "LEGAL" }), "required");
  assert.equal(getOttoAttributeImportance({ relevance: "LOW", featureRelevance: ["QUALITY", "LEGAL"] }), "required");
  assert.equal(getOttoAttributeImportance({ relevance: "HIGH", featureRelevance: ["LEGAL"] }), "required");
  for (const featureRelevance of [undefined, null, {}, [true, { value: "LEGAL" }], "NOT_LEGAL", "LEGAL,OTHER"] ) {
    assert.equal(getOttoAttributeImportance({ relevance: "LOW", featureRelevance }), "optional");
  }
  assert.deepEqual(normalizeOttoFeatureRelevance([" LEGAL ", "LEGAL", "QUALITY", 3]), ["LEGAL", "QUALITY"]);
});

test("OTTO preserves legal placeholders and omits blank recommended and optional attributes", () => {
  const draft = { additionalAttributes: {}, attributeOverrides: {}, attributeNames: {}, removedAttributeIds: [] };
  const category = [
    { id: "recommended", name: "Breite", relevance: "HIGH" },
    { id: "legal", name: "Warnhinweise", relevance: "LOW", featureRelevance: ["LEGAL"] },
    { id: "optional", name: "Tiefe", relevance: "MEDIUM" },
  ];
  const next = applyOttoDefaultAttributes(draft, [], category);
  assert.deepEqual(next.additionalAttributes, { recommended: "", legal: "" });
  assert.deepEqual(buildOttoPayloadAttributes({ ...next, productAttributes: [] }), []);
  next.additionalAttributes.legal = "Actual legal notice";
  assert.deepEqual(buildOttoPayloadAttributes({ ...next, productAttributes: [] }), [{ name: "Warnhinweise", values: ["Actual legal notice"] }]);
});
