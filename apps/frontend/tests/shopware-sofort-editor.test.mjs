import test from "node:test";
import assert from "node:assert/strict";
import {build} from "esbuild";
import {chromium} from "playwright";
import {fileURLToPath} from "node:url";
import {existsSync} from "node:fs";
const bin=process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || chromium.executablePath();
test("Product Editor previews, invalidates edited preview and submits only explicit field", {skip:!existsSync(bin)}, async()=>{
  const cwd=fileURLToPath(new URL("../",import.meta.url));
  const bundle=await build({absWorkingDir:cwd,bundle:true,write:false,jsx:"automatic",define:{"process.env.NODE_ENV":'"production"'},stdin:{resolveDir:cwd,loader:"tsx",contents:
    'import {createRoot} from "react-dom/client";import {ShopwareSofortEditor} from "./components/product-editor/shopware-sofort-editor"; createRoot(document.body.appendChild(document.createElement("main"))).render(<ShopwareSofortEditor ean="4062292005305"/>);'},
    plugins:[{name:"session",setup(b){b.onResolve({filter:/services-session$/},()=>({path:"stub",namespace:"test"}));b.onLoad({filter:/.*/,namespace:"test"},()=>({contents:"export async function syncDatabaseServiceSession(){return true}"}));}}]});
  const browser=await chromium.launch({executablePath:bin});try{
    const page=await browser.newPage(); const posts=[];
    await page.route("**/*",async route=>{
      const request=route.request(),url=new URL(request.url());
      if(url.pathname==="/")return route.fulfill({contentType:"text/html",body:"<html><body></body></html>"});
      assert.equal(url.hostname,"stagewarehub.automatonsoft.de"); assert.equal(url.pathname,"/api/v1/jv/shopware/sofort/4506/editor/");
      if(request.method()==="GET")return route.fulfill({json:{csrf_token:"test",submitEnabled:true}});
      const body=request.postDataJSON();posts.push(body);
      assert.equal(request.headers()["x-csrftoken"],"test");assert.equal(body.ean,"4062292005305");
      assert.deepEqual(Object.keys(body.edits),["price"]);
      if(body.action==="preview")return route.fulfill({json:{payload:{externalId:"WH-KID-4506",price:Number(body.edits.price)},productNumber:"S-1",fingerprint:"hash"+body.edits.price}});
      return route.fulfill({json:{result:"updated",productNumber:"S-1"}});
    });
    await page.goto("https://stagewarehub.automatonsoft.de/");await page.addScriptTag({content:bundle.outputFiles[0].text});
    await page.getByText("Shopware Stage · изменить связанный Sofort").click();
    await page.getByLabel("KID экземпляра").fill("4506");
    const price=page.getByLabel("Новая цена (€)"), preview=page.getByRole("button",{name:"Предпросмотр изменений"}), apply=page.getByRole("button",{name:"Применить к этому Sofort"});
    await price.fill("199");await preview.click();await apply.waitFor();
    await price.fill("299");assert.equal(await apply.count(),0);await preview.click();await apply.click();
    await page.getByText("Shopware подтвердил изменение: S-1").waitFor();
    assert.deepEqual(posts.map(p=>p.action),["preview","preview","apply"]);
    assert.equal(posts[2].fingerprint,"hash299");
  }finally{await browser.close();}
});
