"use client";

import { useState } from "react";

import { syncDatabaseServiceSession } from "../../app/services-session";
import { apiFetch } from "../../lib/api/client";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Textarea } from "../ui/textarea";

type Original = {
  article: string; ean: string; manufacturer_number: string;
  name: string; description: string; stock: string; gross: string; net: string;
  metaTitle?: string; metaDescription?: string; keywords?: string;
};

type LegacyEvidence = { jfsku: string; plain_copy: string; short_copy: string;
  legacy_url_key: string; source_ean_field: string; is_sofort: boolean | null;
  price_basis: string; price_filter: string;
  legacy_unit_id: number | null; legacy_reference_unit_id: number | null; legacy_package_count: number | null };

type Gate = {
  csrf_token: string;
  mapped: Record<string, string>;
  unmapped: Record<string, string>;
  create?: {
    article: string; ean: string; product_uuid: string; locale: string; currency: string;
    phase: string; next_step: string | null; association_states: Record<string, string>;
    storefronts: Array<{ key: string; domain: string; currency: string; channel_id: string }>;
    selected_storefronts: string[]; categories: string[];
    ordered_media: Array<{ id: string; media_id: string }>; cover_id: string;
    tax_rate: string; delivery_min: number; delivery_max: number; delivery_unit: string;
    unit_code: string; purchase_unit: string; reference_unit: string; initial_stock: 1;
  };
  localized?: { article: string };
  toggle?: { kind: "single" | "sofort"; article: string; ean: string; mode: string; phase: string };
};

const sites = ["JV_DE", "JV_AT", "JV_CH", "JV_CO_UK"];
const empty: Original = { article: "", ean: "", manufacturer_number: "", name: "", description: "", stock: "", gross: "", net: "" };

export function optedInShopwareStageSite(siteKey: string): boolean {
  const keys = process.env.NEXT_PUBLIC_JV_SHOPWARE_STAGE_WORKBENCH_SITE_KEYS?.split(",").map(key => key.trim()) ?? [];
  return process.env.NEXT_PUBLIC_APP_ENV === "stage" && keys.includes(siteKey);
}

function pilotPath(site: string) {
  return `/api/v1/jv/products/create-and-push/?site_key=${encodeURIComponent(site)}`;
}

async function serverJson<T>(url: string, options?: Parameters<typeof apiFetch>[1]): Promise<T> {
  const response = await apiFetch(url, options);
  const result = await response.json() as T & { code?: string; fields?: string[] };
  if (!response.ok) {
    const reason = result.code || "Shopware Stage request was not confirmed";
    throw new Error(result.fields?.length ? `${reason}: ${result.fields.join(", ")}` : reason);
  }
  return result;
}

export function ShopwareStageWorkbench({ initialSite, original, legacyEvidence }: {
  initialSite?: string; original: Partial<Original>; legacyEvidence: LegacyEvidence;
}) {
  const allowed = sites.filter(optedInShopwareStageSite);
  const [site, setSite] = useState(initialSite && allowed.includes(initialSite) ? initialSite : allowed[0] ?? "");
  const [input, setInput] = useState<Original>({
    ...empty, ...original,
    ...(legacyEvidence.price_basis === "netto" ? { net: original.gross || "", gross: "" } : {}),
  });
  const [gate, setGate] = useState<Gate>();
  const [selected, setSelected] = useState<string[]>([]);
  const [kid, setKid] = useState("");
  const [uvpGross, setUvpGross] = useState("");
  const [uvpNet, setUvpNet] = useState("");
  const [uvpLink, setUvpLink] = useState<"" | "linked" | "independent">("");
  const [priceLink, setPriceLink] = useState<"" | "linked" | "independent">("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [snapshot, setSnapshot] = useState<{ article: string; id: string; state: string }>();
  if (!allowed.length) return null;

  async function refresh(reset = false) {
    if (reset) setGate(undefined);
    if (!await syncDatabaseServiceSession("")) throw new Error("Sign in again to open the Stage workbench");
    const next = await serverJson<Gate>(`${pilotPath(site)}&shopware_preview=1`);
    setGate(next);
    if (next.create?.selected_storefronts.length) setSelected(next.create.selected_storefronts);
    if (next.create) setInput(previous => ({ ...previous, article: next.create!.article, ean: next.create!.ean,
      manufacturer_number: `JVM${next.create!.ean}`, stock: String(next.create!.initial_stock) }));
    return next;
  }

  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setMessage("");
    try {
      await action();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Outcome not confirmed. Check Stage before trying again.");
    } finally {
      setBusy(false);
    }
  }

  async function mutate(url: string, payload: object, method: "POST" | "PATCH" = "POST") {
    if (!gate?.csrf_token) throw new Error("Refresh the Stage gate first");
    const result = await serverJson<{ phase?: string; state?: string; confirmed_step?: string; confirmed?: boolean;
      localized_readback?: string }>(url, {
      method, headers: { "Content-Type": "application/json", "X-CSRFToken": gate.csrf_token },
      body: JSON.stringify(payload),
    });
    const label = result.confirmed_step || result.state || result.localized_readback || (result.confirmed ? "confirmed" : "");
    setMessage(label ? `Stage readback: ${label}. Buyer visibility is not proven.` : "Result not confirmed.");
    return refresh();
  }

  async function continueApprovedAssociations(initial: Gate) {
    let current = initial;
    const attempted = new Set<string>();
    for (let count = 0; count < 20; count += 1) {
      const step = current.create?.next_step;
      if (!step) return;
      if (attempted.has(step)) throw new Error("Association progress did not advance; do not retry automatically");
      attempted.add(step);
      current = await mutate(pilotPath(site), { shopware_complete_step: step });
    }
    setMessage("Stage stopped at the bounded step limit. Check confirmed progress before continuing.");
  }

  function submitOriginal(reconcile: boolean) {
    void run(async () => {
      if (!gate?.create || !selected.length || !input.gross || !input.net || !priceLink || !uvpGross || !uvpNet || !uvpLink) {
        throw new Error("Enter the original price and legacy UVP in the base currency, and select storefronts");
      }
      const scalar = {
        article: input.article, ean: input.ean, manufacturer_number: input.manufacturer_number,
        name: input.name, description: input.description, stock: gate.create.initial_stock,
        legacy_uvp: { gross: uvpGross, net: uvpNet, linked: uvpLink === "linked" },
        legacy_source_evidence: legacyEvidence,
        gross: input.gross, net: input.net, linked: priceLink === "linked", storefronts: selected.slice().sort(),
        ...(input.metaTitle ? { metaTitle: input.metaTitle } : {}),
        ...(input.metaDescription ? { metaDescription: input.metaDescription } : {}),
        ...(input.keywords ? { keywords: input.keywords } : {}),
      };
      const confirmed = await mutate(pilotPath(site), { [reconcile ? "shopware_reconcile_scalar" : "shopware_inactive_create"]: scalar });
      if (!reconcile) await continueApprovedAssociations(confirmed);
    });
  }

  function showNativeProduct() {
    void run(async () => {
      const article = input.article || gate?.localized?.article || gate?.toggle?.article;
      if (!article) throw new Error("Enter the original article number");
      const data = await serverJson<{
        shopware_product: { id: string; productNumber: string }; channel_state: string;
      }>(`/api/v1/jv/products/by-artikelnr/${encodeURIComponent(article)}/?site_key=${encodeURIComponent(site)}&provider=shopware`);
      setSnapshot({ id: data.shopware_product.id, article: data.shopware_product.productNumber, state: data.channel_state });
    });
  }

  function submitToggle(active: boolean) {
    void run(async () => {
      if (!gate?.toggle) throw new Error("No exact Stage toggle is configured");
      if (!window.confirm(`${active ? "Activate" : "Deactivate"} ${gate.toggle.article} for this approved Stage channel only?`)) return;
      const sofort = gate.toggle.kind === "sofort";
      if (sofort && !/^[1-9]\d*$/.test(kid)) throw new Error("Enter the exact WareHub KID for the Sofort item");
      await mutate(sofort ? "/api/v1/marketplace/jv/deactivate-sofort-by-kid/" : "/api/v1/marketplace/deactivate-by-kid/", {
        shopware_stage_toggle: { site_key: site, ean: gate.toggle.ean, active, ...(sofort ? { kid_id: Number(kid) } : {}) },
      });
    });
  }

  function field(key: keyof Original, label: string) {
    return <label key={key} className="grid gap-1">{label}
      <Input value={input[key] ?? ""} disabled={busy} onChange={event => setInput(prev => ({ ...prev, [key]: event.target.value }))} />
    </label>;
  }

  return <section className="mt-3 grid gap-3 rounded-xl border p-4">
    <h3 className="font-semibold">SITE JV · Shopware Stage</h3>
    <p>One original product and price. Shopware handles storefront translations and currency conversion.</p>
    {([legacyEvidence.jfsku, legacyEvidence.plain_copy, legacyEvidence.short_copy,
      legacyEvidence.legacy_url_key].some(value => value.trim()) || legacyEvidence.is_sofort === true
      || legacyEvidence.price_filter !== "default") ?
      <p role="note">This source has legacy fields that need an approved preservation mapping before CREATE.</p> : null}
    <label>Base workbench site{" "}
      <select value={site} disabled={busy} onChange={event => {
        setSite(event.target.value); setGate(undefined); setSelected([]); setSnapshot(undefined);
      }}>
        {allowed.map(key => <option key={key} value={key}>{key}</option>)}
      </select>
    </label>
    <div className="flex flex-wrap gap-2">
      <Button type="button" disabled={busy} onClick={() => void run(async () => { await refresh(true); })}>Check Stage permissions and progress</Button>
      <Button type="button" disabled={busy || !gate} onClick={showNativeProduct}>Read native Shopware product</Button>
    </div>
    {snapshot ? <p>{snapshot.article} · Shopware UUID {snapshot.id} · {snapshot.state}. Buyer visibility not proven.</p> : null}
    {gate?.create ? <>
      <p>Original locale: {gate.create.locale} · Base currency: {gate.create.currency} · Phase: {gate.create.phase}</p>
      <fieldset className="grid gap-2 sm:grid-cols-2" disabled={busy || gate.create.phase === "completed"}>
        <legend>Original card</legend>
        {field("article", "Article number")}{field("ean", "EAN")}
        <p>Manufacturer article number: JVM{gate.create.ean}</p>
        <p>Initial stock: 1 (legacy create behavior, not ongoing physical inventory)</p>
        {field("gross", "Original gross price")}{field("net", "Original net price")}
        <label>Original price relation
          <select value={priceLink} onChange={event => setPriceLink(event.target.value as typeof priceLink)}>
            <option value="">Choose original price setup</option>
            <option value="linked">Gross and net linked by tax</option>
            <option value="independent">Gross and net independently specified</option>
          </select>
        </label>
        <label>Legacy UVP gross (base currency)
          <Input value={uvpGross} onChange={event => setUvpGross(event.target.value)} />
        </label>
        <label>Legacy UVP net (base currency)
          <Input value={uvpNet} onChange={event => setUvpNet(event.target.value)} />
        </label>
        <label>Legacy UVP relation
          <select value={uvpLink} onChange={event => setUvpLink(event.target.value as typeof uvpLink)}>
            <option value="">Choose approved UVP setup</option>
            <option value="linked">Gross/net linked by tax</option>
            <option value="independent">Gross/net independently specified</option>
          </select>
        </label>
        {field("name", "Original title")}{field("metaTitle", "SEO title")}{field("metaDescription", "SEO description")}
        {field("keywords", "Keywords")}
        <label className="grid gap-1 sm:col-span-2">Original description (safe formatting is preserved)
          <Textarea value={input.description} onChange={event => setInput(prev => ({ ...prev, description: event.target.value }))} />
        </label>
      </fieldset>
      <fieldset disabled={busy || gate.create.phase !== "not_started"}>
        <legend>Selected storefronts (aliases of one channel are assigned once)</legend>
        {gate.create.storefronts.map(item => <label key={item.key} className="block">
          <input type="checkbox" checked={selected.includes(item.key)} onChange={event => setSelected(prev =>
            event.target.checked ? [...prev, item.key] : prev.filter(key => key !== item.key)
          )} /> {item.key} · {item.domain} · Display currency {item.currency}
        </label>)}
      </fieldset>
      <p>{gate.create.categories.length} approved categories · {gate.create.ordered_media.length} staged image links ·
        tax {gate.create.tax_rate}% · delivery {gate.create.delivery_min}–{gate.create.delivery_max} {gate.create.delivery_unit} ·
        unit {gate.create.unit_code} · amount {gate.create.purchase_unit}, reference {gate.create.reference_unit}</p>
      <ul>{Object.entries(gate.create.association_states).map(([step, state]) => <li key={step}>{step}: {state}</li>)}</ul>
      {gate.create.phase === "not_started" ? (
        <Button type="button" disabled={busy || !selected.length}
          onClick={() => {
            if (window.confirm("Create one inactive, owner-approved original product in Shopware Stage?")) submitOriginal(false);
          }}>Create inactive original product</Button>
      ) : null}
      {["processing", "unknown"].includes(gate.create.phase) ? (
        <Button type="button" disabled={busy} onClick={() => submitOriginal(true)}>Reconcile scalar result (read only)</Button>
      ) : null}
      {gate.create.next_step ? (
        <Button type="button" disabled={busy} onClick={() => void run(() => continueApprovedAssociations(gate))}>Continue approved Stage associations</Button>
      ) : null}
    </> : null}
    {gate?.localized ? <div className="grid gap-2">
      <p>Update the original language only. Existing Shopware translations remain untouched.</p>
      {field("name", "Original title")}{field("metaTitle", "SEO title")}
      {field("metaDescription", "SEO description")}{field("keywords", "Keywords")}
      <Textarea aria-label="Original description (safe formatting is preserved)" value={input.description} disabled={busy}
        onChange={event => setInput(prev => ({ ...prev, description: event.target.value }))} />
      <Button type="button" disabled={busy || !input.name.trim() || !input.description.trim()}
        onClick={() => void run(async () => {
          if (!gate.localized || !window.confirm("Update the original text on this approved Shopware Stage card?")) return;
          await mutate(`/api/v1/jv/products/update-by-artikelnr/${encodeURIComponent(gate.localized.article)}/?site_key=${encodeURIComponent(site)}`,
            { shopware_localized: {
              name: input.name, description: input.description,
              ...(input.metaTitle ? { metaTitle: input.metaTitle } : {}),
              ...(input.metaDescription ? { metaDescription: input.metaDescription } : {}),
              ...(input.keywords ? { keywords: input.keywords } : {}),
            } }, "PATCH");
        })}>Update original Shopware text</Button>
    </div> : null}
    {gate?.toggle ? <div className="grid gap-2">
      <p>Exact status action: {gate.toggle.article} · {gate.toggle.mode} · {gate.toggle.phase}</p>
      {gate.toggle.kind === "sofort" ? <label>Exact WareHub KID
        <Input value={kid} onChange={event => setKid(event.target.value)} />
      </label> : null}
      <div className="flex gap-2">
        <Button type="button" disabled={busy || gate.toggle.phase !== "not_started"} onClick={() => submitToggle(true)}>Activate approved channel</Button>
        <Button type="button" disabled={busy || gate.toggle.phase !== "not_started"} onClick={() => submitToggle(false)}>Deactivate approved channel</Button>
      </div>
    </div> : null}
    {gate ? <details><summary>Legacy fields: verified mappings and blockers</summary>
      <ul>{Object.entries(gate.mapped).map(([fieldName, detail]) => <li key={fieldName}>{fieldName}: {detail}</li>)}</ul>
      <ul>{Object.entries(gate.unmapped).map(([fieldName, detail]) => <li key={fieldName}>{fieldName}: {detail}</li>)}</ul>
    </details> : null}
    {message ? <p role="status">{message}</p> : null}
  </section>;
}
