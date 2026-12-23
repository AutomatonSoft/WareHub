import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import ts from "typescript";

function compile(path) {
  return ts.transpileModule(readFileSync(new URL("../app/" + path, import.meta.url), "utf8"), {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
  }).outputText;
}
function storage() {
  const values = new Map();
  return { getItem: k => values.get(k) ?? null, setItem: (k, v) => values.set(k, v), removeItem: k => values.delete(k) };
}
const actor = {id: "actor-1", login: "actor", username: "actor", status: "approved", role: "user"};
const other = {...actor, id: "actor-2"};
const json = (body, status = 200) => new Response(JSON.stringify(body), {status, headers: {"content-type":"application/json"}});
function runtime(handler) {
  const window = {sessionStorage: storage(), localStorage: storage(), dispatchEvent: () => true};
  const context = {window, Event, AbortController, Headers, Response, URL,
    fetch: handler};
  const modules = {};
  function load(path, requires = {}) {
    const exports = {};
    runInNewContext(compile(path), {...context, exports, require: name => {
      if (!(name in requires)) throw Error("Unexpected import " + name);
      return requires[name];
    }});
    return exports;
  }
  modules.routes = load("api-v1-routes.ts");
  modules.shared = load("client-api-shared.ts", {"./api-v1-routes": modules.routes,
    "./error-code-map": {mapApiErrorCodeToMessage: () => null}});
  modules.auth = load("client-api-auth.ts", {"./api-v1-routes": modules.routes,
    "./client-api-shared": modules.shared, "./i18n": {readStoredLabel: (_key, fallback) => fallback}});
  modules.temu = load("client-api-temuflow.ts", {"./client-api-shared": modules.shared,
    "./client-api-auth": modules.auth, "./create-product/temu-observed-schema": {validObservedSchema: () => false}});
  return modules;
}

test("trusted refresh stores rotated token; concurrent refresh is singleflight; profile cannot overwrite or resurrect", async () => {
  let calls = 0;
  let resolve;
  const {shared} = runtime((_url, init) => {
    calls++;
    assert.equal(init.credentials, "include");
    return new Promise(r => {resolve = r;});
  });
  shared.saveAuthenticatedSession("old", actor);
  const generation = shared.getAuthSessionVersion();
  const a = shared.refreshAuthSession();
  const b = shared.refreshAuthSession();
  await Promise.resolve();
  assert.equal(calls, 1);
  resolve(json({token:"new", user:actor}));
  assert.equal((await a).token,"new");
  assert.equal((await b).token,"new");
  assert.equal(shared.getAccessToken(),"new");
  assert.equal(shared.getAuthSessionVersion(),generation);
  shared.saveAuth("old", {...actor, first_name:"updated"});
  assert.equal(shared.readAuth().token,"new");
  shared.saveAuth("old",other);
  assert.equal(shared.readAuth().user.id,actor.id);
  shared.clearAuth();
  shared.saveAuth("old",actor);
  assert.equal(shared.readAuth(),null);
});

test("late refresh cannot restore logged-out session or overwrite a newer explicit login", async () => {
  const pending = [];
  const {shared} = runtime((_url, init) => new Promise(resolve => pending.push({resolve, signal:init.signal})));
  shared.saveAuthenticatedSession("first",actor);
  const old = shared.refreshAuthSession();
  await Promise.resolve();
  shared.clearAuth();
  assert.equal(pending[0].signal.aborted,true);
  shared.saveAuthenticatedSession("second",other);
  const current = shared.refreshAuthSession();
  await Promise.resolve();
  pending[0].resolve(json({token:"late-old",user:actor}));
  assert.equal(await old,null);
  assert.equal(shared.getAccessToken(),"second");
  // Old finally must not clear the newer refresh promise.
  const concurrent = shared.refreshAuthSession();
  assert.equal(pending.length,2);
  pending[1].resolve(json({token:"second-rotated",user:other}));
  assert.equal((await current).token,"second-rotated");
  assert.equal((await concurrent).token,"second-rotated");
  assert.equal(shared.readAuth().user.id,other.id);
});

test("refresh response for another stored actor fails closed", async () => {
  const {shared} = runtime(async () => json({token:"foreign",user:other}));
  shared.saveAuthenticatedSession("old",actor);
  assert.equal(await shared.refreshAuthSession(),null);
  assert.equal(shared.readAuth(),null);
});

test("expired authoring save refreshes via read-only auth/me, then sends exactly one unchanged CAS PUT", async () => {
  const requests = [];
  const {shared,temu} = runtime(async (url,init) => {
    const token = init.headers?.get?.("authorization") ?? null;
    requests.push({url,method:init.method ?? "GET",token,body:init.body});
    if(url.endsWith("/auth/refresh")) return json({token:"fresh",user:actor});
    if(url.endsWith("/auth/me")) return token==="Bearer old" ? json({},401) : json(actor);
    return json({source_ean:"4062292005305", revision:4});
  });
  shared.saveAuthenticatedSession("old",actor);
  const draft = {weight:"30000",photos:[]};
  const result = await temu.saveTemuAuthoringDraft(4510,"4062292005305",3,draft,actor.id);
  assert.equal(result.revision,4);
  assert.equal(shared.getAccessToken(),"fresh");
  assert.deepEqual(requests.map(r=>[r.method,r.url]), [
    ["GET","/api/v1/auth/me"],["POST","/api/v1/auth/refresh"],
    ["GET","/api/v1/auth/me"],["PUT","/api/v1/orchestrator/temuflow/4510/authoring-draft"]]);
  assert.equal(requests[3].token,"Bearer fresh");
  assert.deepEqual(JSON.parse(requests[3].body),{source_ean:"4062292005305",expected_revision:3,draft});
});

test("authoring PUT 401, conflict and network failure never replay a write", async () => {
  for (const status of [401,409,503,"network"]) {
    let puts = 0, refreshes = 0;
    const {shared,temu} = runtime(async (url,init) => {
      if(url.endsWith("/auth/me")) return json(actor);
      if(url.endsWith("/auth/refresh")) {refreshes++;return json({token:"unexpected",user:actor});}
      assert.equal(init.method,"PUT");puts++;
      if(status==="network") throw Error("network");
      return json({},status);
    });
    shared.saveAuthenticatedSession("valid",actor);
    const call=temu.saveTemuAuthoringDraft(4510,"4062292005305",3,{weight:"30000"},actor.id);
    if(status===409) assert.equal((await call).conflict,true);
    else await assert.rejects(call);
    assert.equal(puts,1);assert.equal(refreshes,0);
  }
});

test("authoring preflight same actor and session are mandatory; no draft request after logout or re-login", async () => {
  for(const mode of ["foreign","logout","login"]) {
    let resolve, draftRequests=0;
    const {shared,temu}=runtime((url)=>{
      if(url.endsWith("/auth/me")) return new Promise(r=>{resolve=r;});
      draftRequests++;return Promise.resolve(json({}));
    });
    shared.saveAuthenticatedSession("old",actor);
    const saving=temu.saveTemuAuthoringDraft(4510,"4062292005305",3,{weight:"30000"},actor.id);
    if(mode==="logout") shared.clearAuth();
    if(mode==="login") shared.saveAuthenticatedSession("new-login",actor);
    resolve(json(mode==="foreign"?other:actor));
    await assert.rejects(saving);
    assert.equal(draftRequests,0);
  }
});

test("authoring load also preflights current actor and no publisher endpoint is involved", async () => {
  const requests=[];
  const {shared,temu}=runtime(async(url,init)=>{
    requests.push({url,method:init.method ?? "GET"});
    if(url.endsWith("/auth/me")) return json(actor);
    return json({source_ean:"4062292005305", revision:3, draft:{}});
  });
  shared.saveAuthenticatedSession("valid",actor);
  const result=await temu.loadTemuAuthoringDraft(4510,new AbortController().signal,actor.id);
  assert.equal(result.revision,3);
  assert.deepEqual(requests,[{url:"/api/v1/auth/me",method:"GET"},
                           {url:"/api/v1/orchestrator/temuflow/4510/authoring-draft",method:"GET"}]);
});

test("synchronous refresh failure does not leave a permanently settled singleflight", async () => {
  let calls = 0;
  const {shared} = runtime(() => {
    if (++calls === 1) throw Error("local transport failed");
    return Promise.resolve(json({token:"fresh",user:actor}));
  });
  shared.saveAuthenticatedSession("old",actor);
  assert.equal(await shared.refreshAuthSession(),null);
  assert.equal(shared.readAuth(),null);
  assert.equal((await shared.refreshAuthSession()).token,"fresh");
  assert.equal(calls,2);
});

test("ordinary request's delayed 401 never retries under a new session", async () => {
  let resolve, calls=0;
  const {shared} = runtime(() => {calls++;return new Promise(r=>{resolve=r;});});
  shared.saveAuthenticatedSession("old",actor);
  const response=shared.authorizedFetch("/api/v1/orchestrator/jobs",{method:"POST",body:"{}"});
  shared.saveAuthenticatedSession("new",other);
  resolve(json({},401));
  assert.equal((await response).status,401);
  assert.equal(calls,1);
  assert.equal(shared.readAuth().user.id,other.id);
});
