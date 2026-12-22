"use client";

import { useState } from "react";
import { xljvShopwareStageLocalizedUpdate } from "../xljv/xljv-api";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Textarea } from "../ui/textarea";

export function ProductEditorShopwareLocalized({ article, siteKey }: { article: string; siteKey: string }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [attempted, setAttempted] = useState(false);
  const [message, setMessage] = useState("");
  if (process.env.NEXT_PUBLIC_APP_ENV !== "stage"
      || process.env.NEXT_PUBLIC_JV_SHOPWARE_LOCALIZED_STAGE_ENABLED !== "1"
      || !article || !["JV_DE", "JV_AT", "JV_CH", "JV_CO_UK"].includes(siteKey)) {
    return null;
  }

  async function save() {
    if (attempted || !name.trim() || !description.trim()) return;
    setAttempted(true);
    setMessage("Waiting for Shopware Stage readback…");
    try {
      const result = await xljvShopwareStageLocalizedUpdate({ article, siteKey, name, description });
      setMessage(result.confirmed ? "Localized text verified on Shopware Stage."
        : `Not confirmed. Do not retry before checking Shopware Stage${result.code ? ` (${result.code})` : ""}.`);
    } catch {
      setMessage("Outcome not confirmed. Do not retry before checking Shopware Stage.");
    }
  }

  return <section className="grid gap-2 rounded-xl border p-4">
    <h3 className="font-semibold">Shopware Stage: localized text only</h3>
    <p>{siteKey} · {article}. No image, price, delivery, stock or visibility changes.</p>
    <Input aria-label="Shopware product title" value={name} maxLength={255}
      onChange={event => setName(event.target.value)} disabled={attempted} />
    <Textarea aria-label="Shopware product description" value={description} maxLength={20000}
      onChange={event => setDescription(event.target.value)} disabled={attempted} />
    <Button type="button" disabled={attempted || !name.trim() || !description.trim() || /[<>]/.test(name + description)}
      onClick={() => void save()}>Save localized text to Shopware Stage</Button>
    {message ? <p role="status">{message}</p> : null}
  </section>;
}
