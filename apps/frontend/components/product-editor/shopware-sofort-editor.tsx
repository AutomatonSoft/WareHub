"use client";

import { useEffect, useRef, useState } from "react";
import { apiFetch } from "../../lib/api/client";
import { syncDatabaseServiceSession } from "../../app/services-session";
import { Button } from "../ui/button";
import { Input } from "../ui/input";

type Preview = { fingerprint: string; productNumber: string; payload: Record<string,unknown> };

export function ShopwareSofortEditor({ean}: {ean: string}) {
  const [stage, setStage] = useState(false);
  useEffect(() => { setStage(window.location.hostname === "stagewarehub.automatonsoft.de"); }, []);
  const [kid,setKid] = useState("");
  const [price,setPrice] = useState("");
  const [shipping,setShipping] = useState("");
  const [min,setMin] = useState("");
  const [max,setMax] = useState("");
  const [unit,setUnit] = useState("day");
  const [images,setImages] = useState(false);
  const [busy,setBusy] = useState(false);
  const lock = useRef(false);
  const [preview,setPreview] = useState<Preview>();
  const [message,setMessage] = useState("");
  const ready = /^[1-9]\d*$/.test(kid) && /^\d{8,14}$/.test(ean) && !!(price || shipping || min || images) &&
    ((!min && !max) || (/^\d+$/.test(min) && /^\d+$/.test(max) && +max >= +min && +max <= 365));
  if (!stage) return null;
  async function run(apply:boolean) {
    if (lock.current || !ready || (apply && !preview)) return;
    lock.current=true; setBusy(true); setMessage("");
    try {
      if (!await syncDatabaseServiceSession("")) throw new Error("Войдите в WareHub Stage как администратор.");
      const url = "/api/v1/jv/shopware/sofort/"+kid+"/editor/";
      const gate = await apiFetch(url);
      if (!gate.ok) throw new Error("Нет доступа к редактору Stage.");
      const {csrf_token:csrf,submitEnabled} = await gate.json();
      if (!csrf || (apply && !submitEnabled)) throw new Error("Изменение этого KID не разрешено на Stage.");
      const edits = {...(price ? {price} : {}), ...(shipping ? {shippingPrice:shipping} : {}),
        ...(min ? {deliveryTime:{min:+min,max:+max,unit}} : {}), ...(images ? {useKidImages:true} : {})};
      const response = await apiFetch(url,{method:"POST", headers:{"Content-Type":"application/json","X-CSRFToken":csrf},
        body:JSON.stringify({action:apply?"apply":"preview",ean,edits,...(apply?{fingerprint:preview!.fingerprint}:{})})});
      const result = await response.json();
      if (!response.ok) throw new Error([result.code || result.errors?.[0]?.code || response.status,result.field || result.errors?.[0]?.detail].filter(Boolean).join(": "));
      if (apply) {
        if(result.result !== "updated") throw new Error("Обновление не подтверждено");
        setPreview(undefined); setMessage("Shopware подтвердил изменение: "+result.productNumber);
      } else setPreview(result);
    } catch(err) {setPreview(undefined);setMessage(err instanceof Error ? err.message : "Результат не подтверждён");}
    finally {lock.current=false;setBusy(false);}
  }
  return <details className="rounded-xl border p-4">
    <summary>Shopware Stage · изменить связанный Sofort</summary>
    <fieldset disabled={busy} className="mt-3 grid gap-3" onChange={()=>{setPreview(undefined);setMessage("");}}>
      <p>EAN {ean}. Заполните только поля, которые нужно изменить. Цены указаны в евро с НДС. При общей комплектации изменения видны у всего Sofort.</p>
      <label>KID экземпляра<Input value={kid} onChange={e=>setKid(e.target.value.trim())}/></label>
      <label>Новая цена (€)<Input type="number" min="0.01" step="0.01" value={price} onChange={e=>setPrice(e.target.value)}/></label>
      <label>Стоимость доставки (€)<Input type="number" min="0" step="0.01" value={shipping} onChange={e=>setShipping(e.target.value)}/></label>
      <label>Срок от<Input type="number" min="0" max="365" value={min} onChange={e=>setMin(e.target.value)}/></label>
      <label>Срок до<Input type="number" min="0" max="365" value={max} onChange={e=>setMax(e.target.value)}/></label>
      <label>Единица срока <select value={unit} onChange={e=>setUnit(e.target.value)}><option value="day">дни</option><option value="week">недели</option><option value="month">месяцы</option></select></label>
      <label><input type="checkbox" checked={images} onChange={e=>setImages(e.target.checked)}/> Заменить галерею фотографиями этого KID из WareHub</label>
      <Button type="button" disabled={!ready} onClick={()=>void run(false)}>Предпросмотр изменений</Button>
      {preview && <><p>Целевой Sofort: {preview.productNumber}</p><pre className="overflow-auto">{JSON.stringify(preview.payload,null,2)}</pre><Button type="button" onClick={()=>void run(true)}>Применить к этому Sofort</Button></>}
      <p role="status">{message}</p>
    </fieldset>
  </details>;
}
