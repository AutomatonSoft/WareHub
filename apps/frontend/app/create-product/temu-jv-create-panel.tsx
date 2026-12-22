"use client";

import { useEffect, useState, type FormEvent } from "react";
import { loadTemuflowPendingMode, submitTemuV16PendingIntake } from "../client-api-temuflow";
import { useLanguage } from "../use-labels";
import { fetchInventoryRowsByKid } from "../../components/inventory/inventory-api";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Textarea } from "../../components/ui/textarea";

const labels = {
  en: {
    title: "Product name", description: "Description", photos: "Product photos (one HTTPS link per line)",
    category: "Temu category ID", gross: "Retail price including VAT (EUR)", stock: "WareHub recorded stock",
    prepare: "Dispatch in", minimum: "Minimum transit days", maximum: "Maximum transit days",
    handlingType: "Dispatch day type", transitType: "Transit day type", choose: "Choose", working: "Working days",
    calendar: "Calendar days", sourceEan: "Original JV EAN", temuEan: "Linked TEMU EAN (not verified)",
    inStock: "In-stock products only. The available quantity is verified separately before submission.",
    missingKid: "Open Create Product from a WareHub stock item first.", loading: "Checking WareHub…",
    jvOnly: "Only items whose WareHub account is JV can be sent through this tab.",
    disabled: "TEMU submission is disabled on this environment.",
    pendingIdentity: "Submission is paused until the verified separate TEMU EAN allocation and contract are available.",
    failed: "WareHub could not verify this product. No submission was made.",
    submit: "Send to TEMU", saved: "Saved in WareHub. Not accepted or published by TEMUFLOW yet.", notAllocated: "Not allocated", unknown: "Not verified",
  },
  ru: {
    title: "Название товара", description: "Описание", photos: "Фото товара (одна HTTPS-ссылка на строку)",
    category: "ID категории Temu", gross: "Розничная цена с НДС (EUR)", stock: "Остаток по учёту WareHub",
    prepare: "Дней до отправки", minimum: "Минимум дней в пути", maximum: "Максимум дней в пути",
    handlingType: "Тип дней обработки", transitType: "Тип дней перевозки", choose: "Выберите", working: "Рабочие дни",
    calendar: "Календарные дни", sourceEan: "Исходный EAN JV", temuEan: "Привязанный EAN TEMU (не проверен)",
    inStock: "Только товары в наличии. Доступное количество проверяется отдельно перед отправкой.",
    missingKid: "Откройте создание товара из складского списка WareHub.", loading: "Проверка WareHub…",
    jvOnly: "В этой вкладке можно отправлять только товары аккаунта JV в WareHub.",
    disabled: "Отправка в TEMU выключена на этом стенде.",
    pendingIdentity: "Отправка недоступна, пока не подтверждены отдельный EAN TEMU и контракт интеграции.",
    failed: "Не удалось проверить товар в WareHub. Ничего не отправлено.",
    submit: "Отправить в TEMU", saved: "Сохранено в WareHub. Приём и публикация TEMUFLOW ещё не подтверждены.", notAllocated: "Не выделен", unknown: "Не подтверждено",
  },
  de: {
    title: "Produktname", description: "Beschreibung", photos: "Produktfotos (ein HTTPS-Link pro Zeile)",
    category: "Temu-Kategorie-ID", gross: "Verkaufspreis inkl. MwSt. (EUR)", stock: "Erfasster WareHub-Bestand",
    prepare: "Tage bis zum Versand", minimum: "Mindestlaufzeit in Tagen", maximum: "Höchstlaufzeit in Tagen",
    handlingType: "Tagesart für Versandvorbereitung", transitType: "Tagesart für Transport", choose: "Auswählen", working: "Werktage",
    calendar: "Kalendertage", sourceEan: "Ursprüngliche JV-EAN", temuEan: "Verknüpfte TEMU-EAN (nicht bestätigt)",
    inStock: "Nur Lagerware. Die verfügbare Menge wird vor dem Senden separat geprüft.",
    missingKid: "Öffnen Sie die Produkterstellung aus der WareHub-Bestandsliste.", loading: "WareHub wird geprüft…",
    jvOnly: "Nur WareHub-Artikel des Kontos JV können über diesen Tab gesendet werden.",
    disabled: "Der TEMU-Versand ist in dieser Umgebung deaktiviert.",
    pendingIdentity: "Versand erst nach bestätigter separater TEMU-EAN und geprüftem Integrationsvertrag.",
    failed: "WareHub konnte den Artikel nicht prüfen. Es wurde nichts gesendet.",
    submit: "An TEMU senden", saved: "In WareHub gespeichert. Annahme und Veröffentlichung sind noch nicht bestätigt.", notAllocated: "Nicht zugeteilt", unknown: "Nicht bestätigt",
  },
} as const;

const packagingLabels = {
  en: ["VAT (%)", "Country of origin (ISO 2)", "Package length (mm)", "Package width (mm)", "Package height (mm)", "Package weight (g)", "Variant attribute", "Variant value"],
  ru: ["НДС (%)", "Страна происхождения (ISO 2)", "Длина упаковки (мм)", "Ширина упаковки (мм)", "Высота упаковки (мм)", "Вес упаковки (г)", "Характеристика варианта", "Значение характеристики"],
  de: ["MwSt. (%)", "Ursprungsland (ISO 2)", "Paketlänge (mm)", "Paketbreite (mm)", "Pakethöhe (mm)", "Paketgewicht (g)", "Variantenmerkmal", "Merkmalswert"],
} as const;

type Snapshot = { account: string | null; quantity: number | null; sourceEan: string | null; linkedTemuEan: string | null };
type WireInventory = { main_ean_jv?: unknown; temu_ean?: unknown };
type Source = { title: string; description: string; images: string[] };
const ean = (value: unknown) => typeof value === "string" && /^\d{13}$/.test(value) ? value : null;

export function TemuJvCreatePanel({ kidId, active, source }: { kidId: number | null; active: boolean; source: Source }) {
  const lang = useLanguage();
  const t = labels[lang];
  const [vat, country, length, width, height, weight, variantName, variantValue] = packagingLabels[lang];
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [mode, setMode] = useState<boolean>();
  const [failed, setFailed] = useState(false);
  const [name, setName] = useState<string>();
  const [description, setDescription] = useState<string>();
  const [photos, setPhotos] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<string>();
  const [allocatedEan, setAllocatedEan] = useState<string>();

  useEffect(() => {
    if (!active || kidId === null) return;
    const stop = new AbortController();
    Promise.all([fetchInventoryRowsByKid(kidId, 1), loadTemuflowPendingMode(stop.signal)]).then(([response, result]) => {
      if (stop.signal.aborted) return;
      const rows = Array.isArray(response) ? response : response.results ?? [];
      const row = rows.length === 1 && rows[0].entity === "kid" && rows[0].kid_id === kidId
        ? rows[0] as typeof rows[number] & WireInventory : null;
      if (!row || typeof result.enabled !== "boolean") {
        setFailed(true);
        return;
      }
      setSnapshot({
        account: row.kid_account ?? null,
        quantity: typeof row.quantity === "number" && Number.isSafeInteger(row.quantity) && row.quantity >= 0 ? row.quantity : null,
        sourceEan: ean(row.main_ean_jv),
        linkedTemuEan: ean(row.temu_ean),
      });
      setMode(result.enabled);
      setFailed(false);
    }).catch(() => { if (!stop.signal.aborted) setFailed(true); });
    return () => stop.abort();
  }, [active, kidId]);

  if (kidId === null) return <p className="mt-4" role="status">{t.missingKid}</p>;
  const ready = !failed && mode === true && snapshot?.account === "JV" && Boolean(snapshot?.sourceEan)
    && (snapshot?.quantity ?? 0) > 0;
  const status = failed ? t.failed : !snapshot ? t.loading : snapshot.account !== "JV" ? t.jvOnly
    : mode ? (ready ? t.inStock : t.pendingIdentity) : t.disabled;
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!ready || busy || kidId === null || !snapshot?.sourceEan) return;
    const fields = new FormData(event.currentTarget);
    const field = (key: string) => String(fields.get(key) ?? "").trim();
    const cents = (key: string) => {
      const parts = field(key).match(/^(\d{1,9})(?:\.(\d{1,2}))?$/);
      return parts ? Number(parts[1]) * 100 + Number((parts[2] ?? "").padEnd(2, "0")) : NaN;
    };
    const images = field("photos").split(/\r?\n/).map(x => x.trim()).filter(Boolean);
    const min = Number(field("min"));
    const max = Number(field("max"));
    if (min > max || !Number.isSafeInteger(cents("gross")) || !Number.isSafeInteger(cents("vat"))
        || images.length < 1 || images.length > 50 || images.some(x => !x.startsWith("https://"))) {
      setResult(t.failed);
      return;
    }
    const dimensions_mm = { length: Number(field("length")), width: Number(field("width")), height: Number(field("height")) };
    const weight_g = Number(field("weight"));
    setBusy(true);
    setResult(undefined);
    try {
      const reply = await submitTemuV16PendingIntake(kidId, snapshot.sourceEan, {
        operation: "create", title: field("title"), description: field("description"), images,
        category_id: field("category"), country_of_origin: field("country").toUpperCase(),
        source_price: { amount_minor: cents("gross"), currency: "EUR", tax_basis: "gross", type: "retail", vat_rate_bps: cents("vat") },
        packages: [{ dimensions_mm, weight_g }],
        variations: [{ name: field("variation_name"), value: field("variation_value") }],
        fulfillment: { market: "DE", availability_type: "in_stock", handling_days: Number(field("handling")),
          transit_min_days: min, transit_max_days: max, handling_day_type: field("handling_type"), transit_day_type: field("transit_type") },
      });
      if (!Number.isSafeInteger(reply.local_source_revision) || reply.local_source_revision < 1 || !ean(reply.temu_ean)) {
        setResult(t.failed);
        return;
      }
      setAllocatedEan(reply.temu_ean);
      setResult(t.saved);
    } catch (error) {
      setResult(error instanceof Error ? error.message : t.failed);
    } finally {
      setBusy(false);
    }
  }
  return <section className="mt-4 space-y-4 rounded-[var(--radius-control)] border border-border/70 bg-background p-4" aria-labelledby="temu-jv-title">
    <h2 id="temu-jv-title" className="font-semibold">TEMU</h2>
    <p role="status">{status}</p>
    <form className="space-y-4" onSubmit={submit}>
      <fieldset disabled={!snapshot || failed || snapshot.account !== "JV" || busy} className="grid min-w-0 gap-4 md:grid-cols-2">
        <label className="space-y-1">{t.sourceEan}<Input readOnly value={snapshot?.sourceEan ?? t.unknown} /></label>
        <label className="space-y-1">{t.temuEan}<Input readOnly value={allocatedEan ?? snapshot?.linkedTemuEan ?? t.notAllocated} /></label>
        <label className="space-y-1 md:col-span-2">{t.title}
          <Input name="title" required maxLength={500} value={name ?? source.title} onChange={e => setName(e.target.value)} />
        </label>
        <label className="space-y-1 md:col-span-2">{t.description}
          <Textarea name="description" required rows={6} maxLength={20000} value={description ?? source.description} onChange={e => setDescription(e.target.value)} />
        </label>
        <label className="space-y-1 md:col-span-2">{t.photos}
          <Textarea name="photos" rows={4} required value={photos ?? source.images.join("\n")} onChange={e => setPhotos(e.target.value)} />
        </label>
        <label className="space-y-1">{t.category}<Input name="category" required pattern="[0-9]{1,18}" inputMode="numeric" /></label>
        <label className="space-y-1">{t.gross}<Input name="gross" required type="number" min="0.01" step="0.01" /></label>
        <label className="space-y-1">{t.stock}<Input readOnly value={snapshot?.quantity ?? t.unknown} /></label>
        <p className="self-end text-sm text-muted-foreground">{t.inStock}</p>
        <label className="space-y-1">{vat}<Input name="vat" required type="number" min={0} max={100} step="0.01" /></label>
        <label className="space-y-1">{country}<Input name="country" required pattern="[A-Za-z]{2}" /></label>
        {[["length", length], ["width", width], ["height", height], ["weight", weight]].map(([key, text]) =>
          <label key={key} className="space-y-1">{text}<Input name={key} required type="number" min={1} step={1} /></label>)}
        <label className="space-y-1">{variantName}<Input name="variation_name" required maxLength={100} /></label>
        <label className="space-y-1">{variantValue}<Input name="variation_value" required maxLength={100} /></label>
        {[["handling", t.prepare], ["min", t.minimum], ["max", t.maximum]].map(([key, text]) => <label key={key} className="space-y-1">{text}
          <Input name={key} required type="number" min={0} max={365} step={1} />
        </label>)}
        {[["handling_type", t.handlingType], ["transit_type", t.transitType]].map(([key, text]) => <label key={key} className="space-y-1">{text}
          <select name={key} required defaultValue="" className="h-10 w-full rounded-[var(--radius-control)] border border-border bg-background px-3">
            <option value="">{t.choose}</option>
            <option value="business">{t.working}</option>
            <option value="calendar">{t.calendar}</option>
          </select>
        </label>)}
      </fieldset>
      <Button type="submit" disabled={!ready || busy}>{t.submit}</Button>
      {result && <p role="status">{result}</p>}
    </form>
  </section>;
}
