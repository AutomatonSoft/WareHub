"use client";

import { useEffect, useRef, useState } from "react";
import { apiFetch } from "../../lib/api/client";
import { syncDatabaseServiceSession } from "../services-session";

export type SofortAttribute = { propertyGroupId: string; values: string[] };
export type ShopwareSofortIntakeProps = {
  kidId: number | string;
  categoryId: string;
  attributes?: SofortAttribute[];
  name: string;
  description?: string;
};
type Candidate = {productId: string; name: string; productNumber?: string; imageUrl?: string;
  attributes?: {name: string; value: string; matches?: boolean | null}[];
  optionGroups?: {id: string; name: string; values: {id: string; name: string}[]}[]};
type Err = {code?: string; detail?: string; source?: {pointer?: string}; meta?: {parameters?: {candidates?: Candidate[]; stock?: number; stockRevision?: number}}};
type Receipt = {cached?:boolean; externalId?: string; productNumber?: string; stock?: number; stockRevision?: number; active?: boolean};
type Preview = {fingerprint: string; payload: {externalId: string; ean: string; price: number; stock: number; images: string[]}};
type Reply = Partial<Preview> & Receipt & {code?: string; field?: string; result?: string; errors?: Err[]};
type Decision = {createNew: true} | {productId: string; optionSelections?: Record<string,string>};

export function ShopwareSofortIntakePanel(props: ShopwareSofortIntakeProps) {
  const [stage,setStage] = useState(false);
  useEffect(() => {setStage(window.location.hostname === "stagewarehub.automatonsoft.de");}, []);
  if (!stage) return null;
  return <Intake key={String(props.kidId)} {...props}/>;
}
export default ShopwareSofortIntakePanel;

function Intake({kidId,categoryId,name,description,attributes}: ShopwareSofortIntakeProps) {
  const [shipping,setShipping] = useState("");
  const [days,setDays] = useState({min:"",max:"",unit:"day"});
  const [sendEnabled,setSendEnabled] = useState(false);
  const [preview,setPreview] = useState<Preview>();
  const [candidates,setCandidates] = useState<Candidate[]>();
  const [choice,setChoice] = useState("");
  const [options,setOptions] = useState<Record<string,string>>({});
  const [receipt,setReceipt] = useState<Receipt>();
  const [uncertain,setUncertain] = useState(false);
  const [message,setMessage] = useState("");
  const [busy,setBusy] = useState(false);
  const lock = useRef(false);
  const sourceKey = JSON.stringify([categoryId, name, description, attributes ?? []]);
  const currentSource = useRef(sourceKey);
  currentSource.current = sourceKey;
  useEffect(() => {
    setPreview(undefined);
    setCandidates(undefined);
    setChoice("");
    setOptions({});
  }, [sourceKey]);
  const selected = candidates?.find(candidate => candidate.productId === choice);
  const choiceReady = candidates === undefined || choice === "new" || !!selected && (selected.optionGroups || []).every(g => g.values.some(v => v.id === options[g.id]));
  const ready = !!name.trim() && !!categoryId && /^\d+$/.test(String(kidId)) && choiceReady &&
    (!shipping || /^\d+(\.\d{1,2})?$/.test(shipping)) &&
    ((!days.min && !days.max) || /^\d+$/.test(days.min) && /^\d+$/.test(days.max) && +days.min <= +days.max);
  function draft() {
    const decision: Decision | undefined = choice === "new" ? {createNew:true} : selected ? {productId:selected.productId,...(Object.keys(options).length ? {optionSelections:options} : {})} : undefined;
    return {name,categoryId,...(description ? {description} : {}),...(attributes?.length ? {attributes} : {}),
      ...(shipping ? {shippingPrice:shipping} : {}),...(days.min && days.max ? {deliveryTime:{min:+days.min,max:+days.max,unit:days.unit}} : {}),...(decision ? {decision} : {})};
  }
  async function run(action: "preview" | "submit" | "lookup") {
    if (lock.current || action !== "lookup" && (!ready || receipt || uncertain) || action === "submit" && !preview) return;
    lock.current = true; setBusy(true); setMessage("");
    const requestedSource = sourceKey;
    let sent = false;
    try {
      if (!await syncDatabaseServiceSession("")) throw new Error("Войдите в WareHub Stage под администратором.");
      const url = "/api/v1/jv/shopware/sofort/"+encodeURIComponent(String(kidId))+"/";
      const gate = await apiFetch(url);
      const gateData = gate.ok ? await gate.json() : null;
      const csrf = gateData?.csrf_token;
      const enabled = gateData?.submitEnabled === true;
      setSendEnabled(enabled);
      if (!csrf) throw new Error("Нет токена защиты сессии. Обновите вход в WareHub Stage.");
      if (action === "submit" && !enabled) throw new Error("Отправка выключена на Stage. Предпросмотр доступен.");
      const body = action === "lookup" ? {action} : {action,draft:draft(),...(action === "submit" ? {fingerprint:preview!.fingerprint} : {})};
      sent = action === "submit";
      const response = await apiFetch(url,{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf},body:JSON.stringify(body)});
      const data: Reply = await response.json();
      if (!response.ok) {
        if (action === "submit") setPreview(undefined);
        const errors = Array.isArray(data.errors) ? data.errors : [];
        const conflict = errors.find(e => e.code === "JV_STOCK_ITEM__CHOICE_REQUIRED" || e.code === "JV_STOCK_ITEM__INVALID_DECISION");
        if (action === "submit" && response.status === 409 && conflict && Array.isArray(conflict.meta?.parameters?.candidates)) {
          setCandidates(conflict.meta.parameters.candidates); setChoice(""); setOptions({});
          setMessage("Shopware просит уточнить товар. Выберите вариант и заново проверьте данные."); return;
        }
        const stockError = errors.find(e => e.code === "JV_STOCK_ITEM__STOCK_CHANGED");
        if (response.status === 409 && stockError) {
          const p = stockError.meta?.parameters;
          setUncertain(true); setMessage("Остаток изменён в Shopware: "+(p?.stock ?? "неизвестен")+"; актуальная ревизия: "+(p?.stockRevision ?? "неизвестна")+". Запись не повторялась."); return;
        }
        if (action === "submit" && response.status >= 500 && data.code !== "intake_submission_disabled") setUncertain(true);
        const reasons = errors.map(e => {
          const p = e.meta?.parameters;
          return [e.source?.pointer,e.detail || e.code,p?.stockRevision != null ? "Остаток: "+p.stock+"; ревизия: "+p.stockRevision : ""].filter(Boolean).join(" · ");
        });
        setMessage([data.code, data.field, ...reasons].filter(Boolean).join(" · ") || "Ошибка HTTP "+response.status); return;
      }
      if (action === "preview") {
        if (requestedSource !== currentSource.current) return;
        if (!data.fingerprint || !data.payload || !Array.isArray(data.payload.images)) throw new Error("Сервер не вернул полный предпросмотр.");
        setPreview({fingerprint:data.fingerprint,payload:data.payload});
      } else {
        if (!data.externalId || !data.productNumber || typeof data.active !== "boolean" || action === "submit" && !["created_new","created_on_existing","updated"].includes(data.result || "")) throw new Error("Сервер не подтвердил результат.");
        setReceipt(data); setMessage(action === "lookup" ? "Состояние по идентификатору подтверждено." : data.cached ? "Новой отправки не было: показана сохранённая квитанция." : "Shopware подтвердил отправку."); setUncertain(false);
      }
    } catch (e) {
      if (sent) {setUncertain(true);setPreview(undefined);}
      setMessage(e instanceof Error ? e.message : "Не удалось получить ответ.");
    } finally { lock.current = false; setBusy(false); }
  }
  return <section className="space-y-3 rounded-lg border p-4" aria-label="Sofort Stage">
    <h3 className="font-semibold">Sofort · Shopware Stage</h3>
    <p>WareHub передаёт товар один раз. Shopware подбирает существующий оригинал или создаёт новый. Отправка публикует Sofort на Stage.</p>
    <fieldset disabled={busy || candidates !== undefined || uncertain || !!receipt} className="flex flex-wrap gap-3">
      <label>Доставка, € <input className="border p-1" inputMode="decimal" placeholder="Не задана" value={shipping} onChange={e=>{setShipping(e.target.value.replace(",","."));setPreview(undefined);}}/></label>
      <label>Срок от <input className="w-20 border p-1" type="number" min="0" placeholder="2" value={days.min} onChange={e=>{setDays({...days,min:e.target.value});setPreview(undefined);}}/></label>
      <label>до <input className="w-20 border p-1" type="number" min="0" placeholder="5" value={days.max} onChange={e=>{setDays({...days,max:e.target.value});setPreview(undefined);}}/></label>
      <label>Единица <select className="border p-1" value={days.unit} onChange={e=>{setDays({...days,unit:e.target.value});setPreview(undefined);}}><option value="day">Дни</option><option value="week">Недели</option><option value="month">Месяцы</option></select></label>
    </fieldset>
    {candidates && !receipt && <fieldset disabled={busy || uncertain} className="space-y-2"><legend>К какому оригиналу привязать Sofort?</legend>
      {candidates.map(c=><div key={c.productId}>{c.imageUrl?.startsWith("https://") && <img src={c.imageUrl} alt={c.name} width={64} height={64} loading="lazy" referrerPolicy="no-referrer" className="inline-block h-16 w-16 rounded object-contain"/>} <label><input type="radio" name={"sofort-"+kidId} checked={choice===c.productId} onChange={()=>{setChoice(c.productId);setOptions({});setPreview(undefined);}}/> {c.name} · {c.productNumber || c.productId}</label>
        {!!c.attributes?.length && <p className="text-sm">{c.attributes.map(a=>a.name+": "+a.value+(a.matches===false?" (отличается)":"")).join("; ")}</p>}
        {c.productId===choice && c.optionGroups?.map(g=><label className="mr-2" key={g.id}>{g.name} <select className="border" value={options[g.id] || ""} onChange={e=>{setOptions({...options,[g.id]:e.target.value});setPreview(undefined);}}><option value="">Выберите</option>{g.values.map(v=><option key={v.id} value={v.id}>{v.name}</option>)}</select></label>)}</div>)}
      <label><input type="radio" name={"sofort-"+kidId} checked={choice==="new"} onChange={()=>{setChoice("new");setOptions({});setPreview(undefined);}}/> Создать отдельный оригинал</label>
    </fieldset>}
    {preview && !receipt && <p>Предпросмотр: {name} · {preview.payload.externalId} · EAN {preview.payload.ean} · {preview.payload.price} € · остаток {preview.payload.stock} · фото {preview.payload.images.length}</p>}
    {!receipt && !uncertain && <div className="flex gap-2"><button className="rounded border px-3 py-1" type="button" disabled={busy || !ready} onClick={()=>run("preview")}>Проверить без отправки</button>
      <button className="rounded border px-3 py-1" type="button" disabled={busy || !ready || !preview || !sendEnabled} onClick={()=>run("submit")}>Отправить Sofort на Stage</button></div>}
    {preview && !sendEnabled && <p>На Stage доступен только предпросмотр. Отправка выключена.</p>}
    {uncertain && <div>Перед следующим действием сверьте состояние в Shopware. Повторная отправка заблокирована. <button type="button" disabled={busy} className="underline" onClick={()=>run("lookup")}>Проверить состояние без отправки</button></div>}
    {receipt?.cached && <button type="button" className="underline" disabled={busy} onClick={()=>run("lookup")}>Сверить актуальный остаток в Shopware</button>}
    {receipt && <p>Артикул: {receipt.productNumber} · {receipt.externalId} · остаток {receipt.stock} · ревизия {receipt.stockRevision} · {receipt.active ? "активен" : "неактивен"}</p>}
    <p role="status">{busy ? "Запрос выполняется…" : message || (!name.trim() || !categoryId ? "Для предпросмотра укажите немецкое название и выберите категорию." : "")}</p>
  </section>;
}
