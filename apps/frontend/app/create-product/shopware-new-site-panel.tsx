"use client";

import { useRef, useState } from "react";
import { apiFetch } from "../../lib/api/client";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Textarea } from "../../components/ui/textarea";
import { syncDatabaseServiceSession } from "../services-session";

const siteKeys = ["JV_DE", "JV_AT", "JV_CH", "JV_CO_UK"];
const money = /^[0-9]{1,10}(\.[0-9]{1,2})?$/;

export function newShopwareSiteIntent(requestedKid: string | null) {
  const site = process.env.NEXT_PUBLIC_JV_SHOPWARE_STAGE_NEW_SITE_KEY ?? "";
  const pin = process.env.NEXT_PUBLIC_JV_SHOPWARE_STAGE_NEW_SITE_KID ?? "";
  const kidId = Number(pin);
  return process.env.NEXT_PUBLIC_APP_ENV === "stage" && requestedKid === pin
      && Number.isSafeInteger(kidId) && kidId > 0 && String(kidId) === pin
      && siteKeys.includes(site) ? { kidId, site } : null;
}

type Gate = { kid_id: number; article: string; ean: string; stock: number; currency: string;
  phase: "ready" | "review" | "verified" | "closed"; storefronts: string[];
  category_count: number; photo_count: number; csrf_token: string };

async function requestJson<T>(path: string, init?: Parameters<typeof apiFetch>[1]): Promise<T> {
  const response = await apiFetch(path, init);
  const result = await response.json() as T & { code?: string };
  if (!response.ok) throw new Error(result.code || "Shopware Stage request could not be confirmed.");
  return result;
}

export function NewShopwareSitePanel({ kidId, site }: { kidId: number; site: string }) {
  const [gate, setGate] = useState<Gate>();
  // Start as a genuinely new card; the shared legacy draft is never a source.
  const [input, setInput] = useState({ name: "", description: "", gross: "", uvp: "" });
  const [storefronts, setStorefronts] = useState([site]);
  const [busy, setBusy] = useState(false);
  const [needsReadback, setNeedsReadback] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [message, setMessage] = useState("");
  const inFlight = useRef(false);
  const sent = useRef(false);
  const path = `/api/v1/jv/products/create-and-push/?site_key=${encodeURIComponent(site)}`;
  async function load() {
    if (!await syncDatabaseServiceSession("")) throw new Error("Sign in to Shopware Stage workbench again.");
    const result = await requestJson<Gate>(`${path}&shopware_new_site_preview=1&kid_id=${kidId}`);
    if (result.kid_id !== kidId || !result.storefronts.includes(site)) throw new Error("The approved JV card does not match this page.");
    setGate(result);
    return result;
  }

  async function run(action: () => Promise<void>) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setMessage("");
    try { await action(); }
    catch (error) { setMessage(error instanceof Error ? error.message : "Outcome not confirmed."); }
    finally { setBusy(false); inFlight.current = false; }
  }

  function submit(recover: boolean) {
    void run(async () => {
      if (!input.name.trim() || !input.description.trim() || !money.test(input.gross)
          || (input.uvp && !money.test(input.uvp))) {
        throw new Error("Enter the original title, description and gross price. UVP is optional.");
      }
      const fresh = await load();
      if (!recover && (fresh.phase !== "ready" || sent.current)) throw new Error("Creation is not available. Check the existing claim instead.");
      if (recover && !["review", "verified"].includes(fresh.phase)) throw new Error("There is no verified claim to check.");
      const payload = { origin: "NEW_SITE", kid_id: kidId, article: fresh.article, ean: fresh.ean,
        active: false, stock: fresh.stock, name: input.name, description: input.description, gross: input.gross,
        storefronts: storefronts.slice().sort(), ...(input.uvp ? { uvp_gross: input.uvp } : {}) };
      if (!recover) { sent.current = true; setNeedsReadback(true); }
      try {
        const result = await requestJson<{state: string}>(path, {
          method: "POST", headers: { "Content-Type": "application/json", "X-CSRFToken": fresh.csrf_token },
          body: JSON.stringify({ [recover ? "shopware_new_site_reconcile" : "shopware_new_site_create"]: payload }),
        });
        if (result.state !== "inactive_scalar_confirmed") throw new Error("Readback did not confirm the inactive card.");
        setConfirmed(true);
        setMessage("Inactive card verified. No storefront visibility or activation was applied.");
      } catch (error) {
        if (!recover) throw new Error("Creation not confirmed here. Check the existing claim; do not repeat create.");
        throw error;
      }
    });
  }

  return <section className="mb-4 grid gap-3 rounded-xl border p-4" aria-label="Shopware Stage new JV card">
    <h3 className="font-semibold">Shopware Stage · New JV card</h3>
    <p className="text-sm text-muted-foreground">One original card, one base price and selected storefronts. This step creates an inactive card only.</p>
    <Button type="button" variant="outline" disabled={busy} onClick={() => void run(async () => { await load(); })}>Check approved card</Button>
    {gate && <>
      <p className="text-sm">KID {gate.kid_id} · Article {gate.article} · EAN {gate.ean} · Stock {gate.stock}</p>
      <p className="text-sm">Prepared: {gate.category_count} category selections, {gate.photo_count} media assets. These are not applied in this step.</p>
      <label className="grid gap-1">Original title<Input value={input.name} disabled={busy || confirmed} onChange={e => setInput(v => ({ ...v, name: e.target.value }))}/></label>
      <label className="grid gap-1">Original description<Textarea value={input.description} disabled={busy || confirmed} onChange={e => setInput(v => ({ ...v, description: e.target.value }))}/></label>
      <label className="grid gap-1">Gross price ({gate.currency})<Input inputMode="decimal" value={input.gross} disabled={busy || confirmed} onChange={e => setInput(v => ({ ...v, gross: e.target.value }))}/></label>
      <label className="grid gap-1">Optional UVP ({gate.currency})<Input inputMode="decimal" value={input.uvp} disabled={busy || confirmed} onChange={e => setInput(v => ({ ...v, uvp: e.target.value }))}/></label>
      <fieldset className="flex flex-wrap gap-3"><legend>Storefronts</legend>{gate.storefronts.map(key =>
        <label key={key} className="flex items-center gap-1"><input type="checkbox" checked={storefronts.includes(key)}
          disabled={busy || confirmed || key === site}
          onChange={e => setStorefronts(current => e.target.checked ? [...current, key] : current.filter(value => value !== key))}/>{key}</label>)}</fieldset>
      {!confirmed && !needsReadback && gate.phase === "ready" && <Button type="button" disabled={busy}
        onClick={() => { if (window.confirm("Create this one inactive card in Shopware Stage? It will not appear on any storefront.")) submit(false); }}>Create inactive card</Button>}
      {!confirmed && (needsReadback || gate.phase === "review" || gate.phase === "verified") && <Button type="button" variant="outline" disabled={busy}
        onClick={() => submit(true)}>Read back existing claim (no resend)</Button>}
      {gate.phase === "closed" && <p className="text-sm">The approved creation window is closed.</p>}
    </>}
    <p aria-live="polite" className="text-sm">{message}</p>
  </section>;
}
