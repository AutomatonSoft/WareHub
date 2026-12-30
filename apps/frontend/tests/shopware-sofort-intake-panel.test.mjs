// Real browser against locally fulfilled routes. No DNS, Stage credentials or provider mutations.
import test from "node:test";
import assert from "node:assert/strict";
import { build } from "esbuild";
import { chromium } from "playwright";
import { fileURLToPath } from "node:url";
import { existsSync } from "node:fs";
const browserPath=process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || chromium.executablePath();

test("Stage Sofort: preview, deliberate candidate decision, stale preview reset, uncertain submit → readback", {skip: !existsSync(browserPath) && "Install Chromium or set PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH for the isolated browser test"}, async () => {
 const cwd=fileURLToPath(new URL("../",import.meta.url));
 const built=await build({absWorkingDir:cwd,bundle:true,write:false,jsx:"automatic",define:{"process.env.NODE_ENV":'"production"'},stdin:{resolveDir:cwd,loader:"tsx",contents:
   'import {createRoot} from "react-dom/client"; import Panel from "./app/create-product/shopware-sofort-intake-panel"; createRoot(document.body.appendChild(document.createElement("main"))).render(<Panel kidId={42} name="Sessel" categoryId="category"/>)'},
   plugins:[{name:"mock-session",setup(b){b.onResolve({filter:/services-session$/},()=>({path:"stub",namespace:"test"}));b.onLoad({filter:/.*/,namespace:"test"},()=>({contents:"export async function syncDatabaseServiceSession(){return true}"}));}}]});
 const browser=await chromium.launch({executablePath:browserPath}); try {
  const page=await browser.newPage(); const posts=[]; let submitEnabled=false; const host="https://stagewarehub.automatonsoft.de";
  await page.route("**/*",async route=>{
   const req=route.request(), url=new URL(req.url());
   if(url.pathname==="/") return route.fulfill({contentType:"text/html",body:"<html><body></body></html>"});
   assert.equal(url.hostname,"stagewarehub.automatonsoft.de");assert.equal(url.pathname,"/api/v1/jv/shopware/sofort/42/");
   if(req.method()==="GET") return route.fulfill({json:{csrf_token:"test",submitEnabled}});
   assert.equal(req.headers()["x-csrftoken"],"test");const body=req.postDataJSON();posts.push(body);
   if(body.action==="preview") return route.fulfill({json:{payload:{externalId:"WH-KID-42",ean:"12345678",price:25,stock:2,images:["one"]},fingerprint:"f"+posts.length}});
   if(body.action==="lookup") return route.fulfill({json:{externalId:"WH-KID-42",productNumber:"S-42",stock:2,stockRevision:1,active:true}});
   if(body.draft.decision) return route.abort("failed");
   return route.fulfill({status:409,json:{errors:[{code:"JV_STOCK_ITEM__CHOICE_REQUIRED",meta:{parameters:{candidates:[{productId:"P",name:"Sessel",optionGroups:[{id:"G",name:"Farbe",values:[{id:"V",name:"Rot"}]}]}]}}}]}});
  });
  await page.goto(host);await page.addScriptTag({content:built.outputFiles[0].text});
  const button=s=>page.getByRole("button",{name:s,exact:true}), preview=button("Проверить без отправки"), submit=button("Отправить Sofort на Stage");
  await preview.waitFor();assert.equal(await submit.isDisabled(),true);
  await preview.click();await page.getByText(/Предпросмотр:/).waitFor();assert.equal(await submit.isDisabled(),true);submitEnabled=true;await page.getByLabel("Доставка, €").fill("1,50");assert.equal(await submit.isDisabled(),true);
  await preview.click();await submit.click();await page.getByRole("radio",{name:/Sessel/}).check();assert.equal(await preview.isDisabled(),true);
  await page.getByLabel("Farbe").selectOption("V");await preview.click();await submit.click();
  await button("Проверить состояние без отправки").click();await page.getByText(/Артикул: S-42/).waitFor();
  assert.deepEqual(posts.map(p=>p.action),["preview","preview","submit","preview","submit","lookup"]);
  assert.deepEqual(posts[4].draft.decision,{productId:"P",optionSelections:{G:"V"}});assert.equal(posts[4].fingerprint,"f4");assert.equal(posts[4].draft.shippingPrice,"1.50");
  await page.goto("https://example.invalid/");await page.addScriptTag({content:built.outputFiles[0].text});assert.equal(await page.getByRole("button").count(),0);
 } finally {await browser.close();}
});
