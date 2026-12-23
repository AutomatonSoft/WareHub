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

test("authoring proxy streams at most 256 KiB before forwarding", async () => {
  const route = readFileSync(new URL("../app/api/v1/orchestrator/[...path]/route.ts", import.meta.url), "utf8");
  const file=ts.createSourceFile("route.ts",route,ts.ScriptTarget.Latest,true,ts.ScriptKind.TS);
  const helper=file.statements.find(node=>ts.isFunctionDeclaration(node)&&node.name?.text==="readBoundedAuthoringBody");
  assert.ok(helper);
  const compiled=ts.transpileModule(helper.getText(file)+"\nreadBoundedAuthoringBody;",{compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText;
  const read=runInNewContext(compiled,{Buffer, RangeError});
  assert.equal((await read(new Request("http://localhost/",{method:"PUT",body:new Uint8Array(256*1024)}))).length,256*1024);
  await assert.rejects(read(new Request("http://localhost/",{method:"PUT",body:new Uint8Array(1),headers:{"content-length":"262145"}})),/Draft too large/);
  let cancelled=false;
  const stream=new ReadableStream({
    pull(controller){controller.enqueue(new Uint8Array(128*1024));},
    cancel(){cancelled=true;},
  });
  await assert.rejects(read(new Request("http://localhost/",{method:"PUT",body:stream,duplex:"half"})),/Draft too large/);
  assert.equal(cancelled,true);
  const proxy=route.substring(route.indexOf("async function proxyToOrchestrator"));
  assert.ok(proxy.indexOf("if (authoringPath)") < proxy.indexOf("await request.arrayBuffer()"));
  assert.ok(proxy.indexOf("if (!authorizationHeader)") < proxy.indexOf("await readBoundedAuthoringBody(request)"));
  assert.match(proxy,/contentType\.split\(";"\)\[0\].trim\(\).toLowerCase\(\) !== "application\/json"/);
});

test("description editor remounts on load and authoring flag stays independent of pending", () => {
  const panel=text("temu-jv-create-panel.tsx");
  assert.match(panel,/active && !busy && !draftBusy\s*\? <TemuVisualDescription/);
  assert.match(panel,/const canAuthorDraft = active && authoringMode === true && !failed/);
  const route=readFileSync(new URL("../app/api/v1/orchestrator/[...path]/route.ts",import.meta.url),"utf8");
  assert.match(route,/authoringEnabled = process.env.APP_ENV === "stage" && process.env.TEMUFLOW_AUTHORING_DRAFT_ENABLED === "1"/);
  assert.match(route,/enabled: realTemuflowUi, authoring_enabled: authoringEnabled/);
});
