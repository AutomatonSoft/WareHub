import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import ts from "typescript";
const text = name => readFileSync(new URL("../app/create-product/" + name, import.meta.url), "utf8");
const source = text("temu-authoring-draft.ts");
const result = ts.transpileModule(source, {compilerOptions:{target: ts.ScriptTarget.ES2022,module: ts.ModuleKind.CommonJS},reportDiagnostics:true});
assert.equal(result.diagnostics.length,0);
const exports = {};
runInNewContext(result.outputText,{exports,URL});
const {AUTHORING_FIELDS,validTemuAuthoringDraft} = exports;
test("incomplete typed draft retains selection but is not an intake payload", () => {
  const draft = {...Object.fromEntries(AUTHORING_FIELDS.map(field=>[field,""])),
    title:"",description:"Partially edited",category_id:"12345",photos:[],attribute_values:{}};
  assert.equal(validTemuAuthoringDraft(draft),true);
  assert.equal(validTemuAuthoringDraft({...draft,photos:["blob:local"]}),false);
  assert.equal(validTemuAuthoringDraft({...draft,photos:["https://a:b@example.test/photo.jpg"]}),false);
  assert.equal(validTemuAuthoringDraft({...draft,category_id:"unknown"}),false);
  assert.equal(validTemuAuthoringDraft({...draft,handling_type:"unknown"}),false);
  const panel=text("temu-jv-create-panel.tsx");
  const file=ts.createSourceFile("panel.tsx",panel,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
  let save, load;
  function visit(node) {
    if(ts.isFunctionDeclaration(node)&&node.name?.text==="saveAuthoringDraft")save=node.getText(file);
    if(ts.isFunctionDeclaration(node)&&node.name?.text==="loadAuthoringDraft")load=node.getText(file);
    ts.forEachChild(node,visit);
  }
  visit(file);
  assert.match(save,/saveTemuAuthoringDraft\(/);
  assert.doesNotMatch(save,/submitTemuV16PendingIntake|capturedDraft\(/);
  assert.match(load,/setSchema\(null\)/);
  assert.match(load,/setSchemaReload\(/);
  assert.doesNotMatch(load,/submitTemuV16PendingIntake|setAllocatedEan\(/);
  assert.match(panel,/name="category" value=\{selectedCategory\?\.category_id \?\? ""\}/);
});
