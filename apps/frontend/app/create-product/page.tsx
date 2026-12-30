"use client";

import { NewShopwareSitePanel, newShopwareSiteIntent } from "./shopware-new-site-panel";
import { optedInShopwareStageSite, ShopwareStageWorkbench } from "../../components/product-editor/shopware-stage-workbench";

import type { ReactNode } from "react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { buttonVariants } from "../../components/ui/button";
import { TemuJvCreatePanel, type TemuV16Candidate, type TemuV16DraftHandle } from "./temu-jv-create-panel";
import { loadTemuV16PendingEligibility, submitTemuV16PendingIntake } from "../client-api-temuflow";
import { getSofortListReturnHref } from "../../components/inventory/sofort-list/sofort-list-navigation";

import { AppShell } from "../../components/layout/app-shell";
import { allMarketplaceSites, type SiteFamily } from "../../lib/marketplace-sites";
import {
  xljvEnqueueCreateJob,
  xljvGetDeliveryOptions,
  xljvGetRubricsTree,
  xljvUploadImages,
  type JvBatchJobStatus,
} from "../../components/xljv/xljv-api";
import { Input } from "../../components/ui/input";
import { Slider } from "../../components/ui/slider";
import { apiFetch } from "../../lib/api/client";
import { useToast } from "../../components/shared/toast-provider";
import { toXljvImageUrl } from "../../components/xljv/xljv-image-utils";
import { makeHoodDescriptionPreviewEditableDocument } from "../../components/product-editor/product-editor-hood-description-preview";
import { decodeHtmlEntities } from "../../components/hood/hood-search-utils";
import { useLabels } from "../use-labels";
import { CreateProductEanPoolPanel } from "./create-product-ean-pool-panel";
import type { CreateProductGalleryItem } from "./create-product-image-gallery";
import { CREATE_PRODUCT_XL_DEFAULT_SITE_KEY, fetchCreateProductEbayListingDetails } from "./create-product-source-api";
import { useCreateProductController, type CreateProductSourceDiscovery } from "./use-create-product-controller";
import { PublishSitesDialog, type PublishSiteOption, type TemuTileStatus } from "./publish-sites-dialog";
import type { JvCreateProductFields } from "./jv-create-product-panel";
import { JvPublishingOptionsPanel, type JvPublishingSelections } from "./jv-publishing-options-panel";
import type { XlCreateProductDraft } from "./xl-create-product-panel";
import type { HoodCreateProductDraft } from "./hood-create-product-panel";
import type { KauflandCreateProductDraft } from "./kaufland-create-product-panel";
import { EMPTY_OTTO_CREATE_PRODUCT_DRAFT, type OttoCreateProductDraft } from "./otto-create-product-panel";
import { EBAY_IMAGES_MAX_COUNT, normalizeKauflandDimension, type EbayCreateFields, type MainKauflandCreateFields } from "./create-product-model";
import { DeferredInput, DeferredTextarea } from "./deferred-form-fields";
import { KauflandProductFields } from "../../components/product-forms/kaufland-product-fields";
import { fetchOttoProductBySku, type OttoProfile } from "../../components/channels/otto-api";
import { OttoCategoriesPanel } from "./otto-categories-panel";
import { deduplicateOttoAttributes } from "./orchestrator-payload-model";
import { applyOttoDefaultAttributes, applyReservedOttoIdentity, buildOttoPayloadAttributes, extractOttoMediaUrls, isOttoProductLineValid, parseOttoPrice } from "./otto-create-product-model.mjs";
import { fetchOttoCategoryAttributes } from "./otto-categories-api";
import { claimEanForKid } from "../../components/editor/ean-pool-api";
import { EbaySellerSetupPanel } from "./ebay-seller-setup-panel";

const CreateProductImageGallery = dynamic(
  () => import("../../components/product-forms").then((module) => module.CreateProductImageGallery),
  {
    ssr: false,
    loading: () => <div className="min-h-[20rem] rounded-[var(--radius-control)] border border-border/70 bg-muted/20" />,
  },
);
const HoodCreateProductPanel = dynamic(
  () => import("../../components/product-forms").then((module) => module.HoodCreateProductPanel),
  { ssr: false, loading: () => <div className="min-h-[32rem] rounded-[var(--radius-control)] border border-border/70 bg-muted/20" /> },
);
const HoodProductPropertiesPanel = dynamic(
  () => import("./hood-product-properties-panel").then((module) => module.HoodProductPropertiesPanel),
  { ssr: false, loading: () => <div className="min-h-32 rounded-[var(--radius-control)] border border-border/70 bg-muted/20" /> },
);
const KauflandProductDetailsPanel = dynamic(
  () => import("../../components/product-forms").then((module) => module.KauflandProductDetailsPanel),
  { ssr: false, loading: () => <div className="min-h-[32rem] rounded-[var(--radius-control)] border border-border/70 bg-muted/20" /> },
);
const XlCreateProductPanel = dynamic(
  () => import("../../components/product-forms").then((module) => module.XlCreateProductPanel),
  { ssr: false, loading: () => <div className="min-h-[32rem] rounded-[var(--radius-control)] border border-border/70 bg-muted/20" /> },
);
const JvCreateProductPanel = dynamic(
  () => import("../../components/product-forms").then((module) => module.JvCreateProductPanel),
  { ssr: false, loading: () => <div className="min-h-[32rem] rounded-[var(--radius-control)] border border-border/70 bg-muted/20" /> },
);
const OttoCreateProductPanel = dynamic(
  () => import("./otto-create-product-panel").then((module) => module.OttoCreateProductPanel),
  { ssr: false, loading: () => <div className="min-h-48 rounded-[var(--radius-control)] border border-border/70 bg-muted/20" /> },
);

const PAGE_TABS = [
  "jv",
  "xl",
  "hood_jv",
  "hood_xl",
  "kaufland_jv",
  "kaufland_xl",
  "otto_jv",
  "otto_xl",
  "ebay_jv",
  "ebay_xl",
  "ebay_dep",
  "temu_jv",
] as const;
type CreateProductTab = "main" | (typeof PAGE_TABS)[number];
type OttoCreateProductTab = "otto_jv" | "otto_xl";
type MarketplaceAccount = "JV" | "XL" | "DEP";
type MarketplaceReservationFamily = "jv" | "xl";
type CreateProductTabMeta = {
  label: string;
  sourceSite: "JV" | "XL" | "HOOD" | "KAUFLAND";
  mainEanFamily: MarketplaceReservationFamily;
  sourceSiteKey?: string;
  targetSiteIds: string[];
  marketplace?: "HOOD" | "KAUFLAND" | "OTTO" | "EBAY";
  account?: MarketplaceAccount;
};
const JV_RUBRIC_SITE_TABS = [
  { key: "JV_DE", label: "JV DE" },
  { key: "JV_AT", label: "JV AT" },
  { key: "JV_CH", label: "JV CH" },
  { key: "JV_CO_UK", label: "JV UK" },
] as const;
const JV_PUBLIC_BASE_BY_SITE_KEY: Record<string, string> = {
  JV_DE: "https://www.jvmoebel.de",
  JV_AT: "https://www.jvmoebel.at",
  JV_CH: "https://www.jvmoebel.ch",
  JV_CO_UK: "https://www.jvfurniture.co.uk",
};
const ALL_MARKETPLACE_SITE_IDS = allMarketplaceSites.map((site) => site.id);
const XL_MARKETPLACE_SITE_IDS = ["xlmoebel_de", "xlmoebel_ch", "xlmoebel_at"];
const PUBLISHABLE_SITE_FAMILIES = new Set<SiteFamily>(["JVMOEBEL", "XL", "HOOD", "KAUFLAND", "OTTO", "EBAY"]);
const JV_SITE_KEY_BY_MARKETPLACE_SITE_ID = {
  "jvmoebel-de": "JV_DE",
  "jvmoebel-at": "JV_AT",
  "jvmoebel-ch": "JV_CH",
  "jvmoebel-uk": "JV_CO_UK",
} as const;

function getSiteIdsByFamilyAndKind(family: "HOOD" | "KAUFLAND" | "OTTO" | "EBAY", kind: MarketplaceAccount): string[] {
  return allMarketplaceSites
    .filter((site) => site.family === family && site.kind === kind)
    .map((site) => site.id);
}

type JvContentRow = {
  language_code?: string;
  name?: string;
  description?: string;
  bezeichnung?: string;
  meta_title?: string;
  meta_description?: string;
  meta_keyword?: string;
  short_description_real?: string;
  kurzbeschreibung?: string;
};

type GalleryItem = CreateProductGalleryItem;
const EMPTY_GALLERY_ITEMS: GalleryItem[] = [];
type LocalDraftSnapshot<TDraft> = {
  sourceKey: string;
  sourceSnapshotKey?: string;
  draft: TDraft;
};

function readOttoText(value: unknown): string {
  if (typeof value === "string") return value.trim();
  return typeof value === "number" && Number.isFinite(value) ? String(value) : "";
}

function readOttoTextList(value: unknown): string[] {
  return Array.isArray(value)
    ? value.map(readOttoText).filter(Boolean)
    : [];
}

function readOttoProductAttributes(product: Record<string, unknown> | undefined): unknown {
  if (!product) return undefined;
  const description = product.productDescription;
  if (description && typeof description === "object" && !Array.isArray(description)) {
    return (description as Record<string, unknown>).attributes ?? product.attributes;
  }
  return product.attributes;
}

function buildOttoDraft(product: Record<string, unknown>, fallback: OttoCreateProductDraft): OttoCreateProductDraft {
  const description = product.productDescription && typeof product.productDescription === "object" && !Array.isArray(product.productDescription)
    ? product.productDescription as Record<string, unknown>
    : {};
  const bulletPoints = readOttoTextList(description.bulletPoints);

  return {
    ...fallback,
    productReference: readOttoText(product.productReference) || fallback.productReference,
    sku: readOttoText(product.sku) || fallback.sku,
    ean: readOttoText(product.ean) || fallback.ean,
    quantity: readOttoText(product.quantity) || fallback.quantity,
    price: readOttoText((product.pricing as Record<string, unknown> | undefined)?.standardPrice && ((product.pricing as Record<string, unknown>).standardPrice as Record<string, unknown>).amount) || fallback.price,
    deliveryTime: readOttoText((product.delivery as Record<string, unknown> | undefined)?.deliveryTime) || fallback.deliveryTime,
    shippingProfileId: readOttoText(product.shippingProfileId) || fallback.shippingProfileId,
    category: readOttoText(product.category) || readOttoText(description.category) || fallback.category,
    productLine: readOttoText(description.productLine) || readOttoText(description.title) || fallback.productLine,
    description: readOttoText(description.description) || readOttoText(description.text) || fallback.description,
    bulletPoints: bulletPoints.length > 0 ? bulletPoints : fallback.bulletPoints,
  };
}

type XlDescriptionFields = {
  name: string;
  seo_url: string;
  ean: string;
  price: string;
  uvp: string;
  manufacturer_id: string;
  description: string;
  tag: string;
  meta_title: string;
  meta_description: string;
  meta_keyword: string;
};

type KauflandDescriptionFields = {
  shortDescription: string;
  description: string;
};

type KauflandDisplayField = {
  label: string;
  value: string;
  path: string[];
};

const HIDDEN_KAUFLAND_FIELD_LABELS = new Set([
  "Manufacturer",
  "Mpn",
  "Parts Of Animal Origin",
  "Abnehmbarer Bezug",
  "Material Composition",
  "Price",
  "Location",
  "Condition",
  "Amount",
  "Id Product",
  "Id Unit",
  "Note",
  "Shipping Rate",
  "Shipping Group",
  "Warehouse",
  "Date Inserted",
  "Reference Price",
  "Date Lastchange",
  "Seller · Pseudonym",
]);

type RubricTreeNode = {
  id: number;
  category_id?: number;
  parent_id?: number;
  name?: string;
  children?: RubricTreeNode[];
};

type DeliveryOption = {
  id: number;
  lieferzeitid?: number;
  label?: string;
  is_default?: boolean;
};

type JvCreateAndPushPayload = {
  ean: string;
  source_model?: string;
  source_sku?: string;
  source_ean_field?: string;
  source_product_id?: number;
  price: string;
  quantity?: number;
  status: boolean;
  manufacturer_id?: number;
  stock_status_id?: number;
  tax_class_id?: number;
  image?: string;
  date_available?: string;
  categories?: Array<{ category_id: number; main_category: boolean }>;
  stores?: Array<{ store_id: number }>;
  images?: Array<{ image: string; sort_order: number }>;
  specials?: Array<{
    customer_group_id: number;
    priority: number;
    price: string;
    date_start?: string | null;
    date_end?: string | null;
  }>;
  translate_texts: boolean;
  translation_source_language: string;
  convert_currency: boolean;
  source_currency: string;
  locale_by_site_key: Record<string, string>;
  jv_fields: Record<string, unknown>;
};


type RubricTreeCache = Partial<Record<(typeof JV_RUBRIC_SITE_TABS)[number]["key"], RubricTreeNode[]>>;
type ExpandedRubricIdsBySite = Partial<Record<(typeof JV_RUBRIC_SITE_TABS)[number]["key"], Set<number>>>;
type SelectedRubricIdsBySite = Partial<Record<(typeof JV_RUBRIC_SITE_TABS)[number]["key"], Set<number>>>;
type MainRubricIdBySite = Partial<Record<(typeof JV_RUBRIC_SITE_TABS)[number]["key"], number | null>>;
type DeliveryOptionsCache = Partial<Record<(typeof JV_RUBRIC_SITE_TABS)[number]["key"], DeliveryOption[]>>;
type SelectedDeliveryIdsBySite = Partial<Record<(typeof JV_RUBRIC_SITE_TABS)[number]["key"], Set<number>>>;

function getCreateProductTabLabel(
  tab: CreateProductTab,
  t: ReturnType<typeof useLabels>
): string {
  switch (tab) {
    case "main":
      return t.createProductTabMain;
    case "jv":
      return t.channelJv;
    case "xl":
      return t.channelXl;
    case "hood_jv":
      return `${t.channelHood} JV`;
    case "hood_xl":
      return `${t.channelHood} XL`;
    case "kaufland_jv":
      return `${t.channelKaufland} JV`;
    case "kaufland_xl":
      return `${t.channelKaufland} XL`;
    case "otto_jv":
      return `${t.channelOtto} JV`;
    case "otto_xl":
      return `${t.channelOtto} XL`;
    case "ebay_jv":
      return `${t.channelEbay} JV`;
    case "ebay_xl":
      return `${t.channelEbay} XL`;
    case "ebay_dep":
      return `${t.channelEbay} DEP`;
    case "temu_jv":
      return "TEMU";
    default:
      return tab;
  }
}

function getCreateProductTabMeta(tab: CreateProductTab, t: ReturnType<typeof useLabels>): CreateProductTabMeta {
  switch (tab) {
    case "main":
      return {
        label: t.createProductTabMain,
        sourceSite: "JV",
        mainEanFamily: "jv",
        targetSiteIds: ALL_MARKETPLACE_SITE_IDS,
      };
    case "jv":
      return {
        label: t.channelJv,
        sourceSite: "JV",
        mainEanFamily: "jv",
        targetSiteIds: allMarketplaceSites.filter((site) => site.family === "JVMOEBEL").map((site) => site.id),
      };
    case "xl":
      return {
        label: t.channelXl,
        sourceSite: "XL",
        mainEanFamily: "jv",
        sourceSiteKey: CREATE_PRODUCT_XL_DEFAULT_SITE_KEY,
        targetSiteIds: XL_MARKETPLACE_SITE_IDS,
      };
    case "hood_jv":
      return {
        label: `${t.channelHood} JV`,
        sourceSite: "HOOD",
        mainEanFamily: "jv",
        sourceSiteKey: "HOOD_JV",
        targetSiteIds: getSiteIdsByFamilyAndKind("HOOD", "JV"),
        marketplace: "HOOD",
        account: "JV",
      };
    case "hood_xl":
      return {
        label: `${t.channelHood} XL`,
        sourceSite: "HOOD",
        mainEanFamily: "xl",
        sourceSiteKey: "HOOD_XL",
        targetSiteIds: getSiteIdsByFamilyAndKind("HOOD", "XL"),
        marketplace: "HOOD",
        account: "XL",
      };
    case "kaufland_jv":
      return {
        label: `${t.channelKaufland} JV`,
        sourceSite: "KAUFLAND",
        mainEanFamily: "jv",
        sourceSiteKey: "KAUFLAND_JV",
        targetSiteIds: getSiteIdsByFamilyAndKind("KAUFLAND", "JV"),
        marketplace: "KAUFLAND",
        account: "JV",
      };
    case "kaufland_xl":
      return {
        label: `${t.channelKaufland} XL`,
        sourceSite: "KAUFLAND",
        mainEanFamily: "xl",
        sourceSiteKey: "KAUFLAND_XL",
        targetSiteIds: getSiteIdsByFamilyAndKind("KAUFLAND", "XL"),
        marketplace: "KAUFLAND",
        account: "XL",
      };
    case "otto_jv":
      return {
        label: `${t.channelOtto} JV`,
        sourceSite: "JV",
        mainEanFamily: "jv",
        targetSiteIds: getSiteIdsByFamilyAndKind("OTTO", "JV"),
        marketplace: "OTTO",
        account: "JV",
      };
    case "otto_xl":
      return {
        label: `${t.channelOtto} XL`,
        sourceSite: "XL",
        mainEanFamily: "xl",
        sourceSiteKey: CREATE_PRODUCT_XL_DEFAULT_SITE_KEY,
        targetSiteIds: getSiteIdsByFamilyAndKind("OTTO", "XL"),
        marketplace: "OTTO",
        account: "XL",
      };
    case "ebay_jv":
      return {
        label: `${t.channelEbay} JV`,
        sourceSite: "JV",
        mainEanFamily: "jv",
        targetSiteIds: getSiteIdsByFamilyAndKind("EBAY", "JV"),
        marketplace: "EBAY",
        account: "JV",
      };
    case "ebay_xl":
      return {
        label: `${t.channelEbay} XL`,
        sourceSite: "XL",
        mainEanFamily: "xl",
        sourceSiteKey: CREATE_PRODUCT_XL_DEFAULT_SITE_KEY,
        targetSiteIds: getSiteIdsByFamilyAndKind("EBAY", "XL"),
        marketplace: "EBAY",
        account: "XL",
      };
    case "ebay_dep":
      return {
        label: `${t.channelEbay} DEP`,
        sourceSite: "JV",
        mainEanFamily: "jv",
        targetSiteIds: getSiteIdsByFamilyAndKind("EBAY", "DEP"),
        marketplace: "EBAY",
        account: "DEP",
      };
    default:
      return {
        label: String(tab),
        sourceSite: "JV",
        mainEanFamily: "jv",
        targetSiteIds: [],
      };
  }
}

function getSourceDiscoveryForTab(
  tab: CreateProductTab,
  sourceDiscoveryBySiteKey: Partial<Record<string, CreateProductSourceDiscovery>>,
  ottoProductsByProfile: Partial<Record<OttoProfile, Record<string, unknown>>>,
  ottoSearchErrors: Partial<Record<OttoProfile, string>>,
  ottoSearchLoading: boolean,
): CreateProductSourceDiscovery | null {
  if (tab === "otto_jv" || tab === "otto_xl") {
    const profile: OttoProfile = tab === "otto_xl" ? "xl" : "jv";
    if (ottoSearchLoading) return { status: "loading" };
    if (ottoProductsByProfile[profile]) return { status: "found" };
    const message = ottoSearchErrors[profile];
    return message ? { status: "error", message } : { status: "missing" };
  }
  const ebaySiteKeyByTab: Partial<Record<CreateProductTab, string>> = {
    ebay_jv: "EBAY_JV",
    ebay_xl: "EBAY_XL",
    ebay_dep: "EBAY_DEP",
  };
  const ebaySiteKey = ebaySiteKeyByTab[tab];
  if (ebaySiteKey) return sourceDiscoveryBySiteKey[ebaySiteKey] ?? null;
  if (tab === "jv") {
    const jvStatuses = ["JV_DE", "JV_AT", "JV_CH", "JV_CO_UK"]
      .map((siteKey) => sourceDiscoveryBySiteKey[siteKey])
      .filter((status): status is CreateProductSourceDiscovery => Boolean(status));
    if (jvStatuses.some((status) => status.status === "found")) return { status: "found" };
    if (jvStatuses.some((status) => status.status === "loading")) return { status: "loading" };
    if (jvStatuses.length > 0 && jvStatuses.every((status) => status.status === "missing")) {
      return { status: "missing" };
    }
    return jvStatuses.find((status) => status.status === "error") ?? null;
  }
  const siteKeyByTab: Partial<Record<CreateProductTab, string>> = {
    jv: "JV_DE",
    xl: CREATE_PRODUCT_XL_DEFAULT_SITE_KEY,
    hood_jv: "HOOD_JV",
    hood_xl: "HOOD_XL",
    kaufland_jv: "KAUFLAND_JV",
    kaufland_xl: "KAUFLAND_XL",
  };
  const siteKey = siteKeyByTab[tab];
  return siteKey ? sourceDiscoveryBySiteKey[siteKey] ?? null : null;
}

function getDiscoveryTabClass(status: CreateProductSourceDiscovery | null): string {
  if (status?.status === "found") return "border-emerald-400/70 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300";
  if (status?.status === "missing") return "border-rose-400/70 bg-rose-500/10 text-rose-700 dark:text-rose-300";
  if (status?.status === "error") return "border-amber-400/70 bg-amber-500/10 text-amber-800 dark:text-amber-300";
  if (status?.status === "loading") return "border-sky-400/70 bg-sky-500/10 text-sky-700 dark:text-sky-300";
  return "border-border/70 bg-card text-foreground";
}

function getDiscoveryTabMarker(status: CreateProductSourceDiscovery | null): string {
  if (status?.status === "found") return "✓";
  if (status?.status === "missing") return "×";
  if (status?.status === "error") return "!";
  if (status?.status === "loading") return "…";
  return "";
}

function pickPrimaryJvContentRow(rows: unknown[]): JvContentRow | null {
  const normalizedRows = rows.map((row) => ((row ?? {}) as JvContentRow));
  const germanRow = normalizedRows.find((row) => String(row.language_code || "").trim().toLowerCase() === "de");
  return germanRow ?? normalizedRows[0] ?? null;
}

function buildUrlKeyFromName(value: string): string {
  return String(value || "").trim().split(/\s+/).filter(Boolean).join("+");
}

function calculateUvpRoundedTo9(price: number): number {
  let value: number;
  if (price > 5000) {
    value = price * 1.1;
  } else if (price >= 2500 && price <= 4999) {
    value = price * 1.18;
  } else if (price >= 1000 && price <= 2499) {
    value = price * 1.25;
  } else {
    value = price * 1.35;
  }

  const rounded = Math.ceil(value);
  const lastDigit = rounded % 10;
  if (lastDigit === 9) {
    return rounded;
  }
  return rounded + (9 - lastDigit);
}

function computeEvpFromPrice(priceRaw: string): string {
  const normalized = String(priceRaw || "").replace(",", ".").trim();
  if (!normalized) {
    return "";
  }
  const parsed = Number(normalized);
  if (!Number.isFinite(parsed)) {
    return "";
  }
  return String(calculateUvpRoundedTo9(parsed));
}

function formatKauflandFieldLabel(path: string[]): string {
  const displayPath = path[0]?.toLowerCase() === "units" && /^\d+$/.test(path[1] || "")
    ? path.slice(2)
    : path;
  return displayPath
    .map((segment) => segment.replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase()))
    .join(" · ");
}

function flattenKauflandFields(value: unknown, path: string[] = []): KauflandDisplayField[] {
  if (value === null || value === undefined) {
    return [{ label: formatKauflandFieldLabel(path), value: "", path }];
  }
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return [{ label: formatKauflandFieldLabel(path), value: String(value), path }];
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return [{ label: formatKauflandFieldLabel(path), value: "", path }];
    if (value.every((item) => item === null || ["string", "number", "boolean"].includes(typeof item))) {
      return [{ label: formatKauflandFieldLabel(path), value: value.map((item) => String(item ?? "")).join("\n"), path }];
    }
    return value.flatMap((item, index) => flattenKauflandFields(item, [...path, String(index + 1)]));
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) return [{ label: formatKauflandFieldLabel(path), value: "", path }];
    return entries.flatMap(([key, item]) => flattenKauflandFields(item, [...path, key]));
  }
  return [{ label: formatKauflandFieldLabel(path), value: String(value), path }];
}

function firstKauflandText(value: unknown): string {
  if (Array.isArray(value)) return String(value[0] ?? "");
  return value == null ? "" : String(value);
}

function kauflandDraftFieldText(product: Record<string, unknown>, ...keys: string[]): string {
  for (const key of keys) {
    const value = product[key];
    if (Array.isArray(value)) {
      const values = value.map((item) => String(item ?? "").trim()).filter(Boolean);
      if (values.length > 0) return values.join(", ");
      continue;
    }
    const normalized = firstKauflandText(value).trim();
    if (normalized) return normalized;
  }
  return "";
}

function buildKauflandFieldsFromDraft(product: Record<string, unknown>): MainKauflandCreateFields {
  return {
    size: kauflandDraftFieldText(product, "size"),
    color: kauflandDraftFieldText(product, "color"),
    material: kauflandDraftFieldText(product, "material"),
    delivery: kauflandDraftFieldText(product, "delivery"),
    height: normalizeKauflandDimension(kauflandDraftFieldText(product, "height")),
    length: normalizeKauflandDimension(kauflandDraftFieldText(product, "length")),
    width: normalizeKauflandDimension(kauflandDraftFieldText(product, "width")),
    amount: kauflandDraftFieldText(product, "amount") || "20",
    idOffer: kauflandDraftFieldText(product, "id_offer") || kauflandDraftFieldText(product, "ean"),
    storefronts: kauflandDraftFieldText(product, "storefronts", "storefront") || "de, cz, sk, pl, at, fr, it",
  };
}

function sanitizeKauflandDraftProduct(product: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(product).filter(([key]) => !["undefined", "null"].includes(key.toLowerCase())),
  );
}

function formatKauflandPrice(value: unknown): string {
  const digits = String(value ?? "").replace(/\D/g, "");
  if (!digits) return "";
  const padded = digits.padStart(3, "0");
  return `${padded.slice(0, -2)},${padded.slice(-2)}`;
}

function buildKauflandDescriptionFields(product: Record<string, unknown>): KauflandDescriptionFields {
  return {
    shortDescription: firstKauflandText(product.short_description),
    description: firstKauflandText(product.description),
  };
}

function injectHoodPreviewBaseHref(html: string, baseHref: string): string {
  if (/<base\b/i.test(html)) {
    return html.replace(/<base\b[^>]*>/i, `<base href="${baseHref}" target="_blank" />`);
  }
  if (/<head\b[^>]*>/i.test(html)) {
    return html.replace(/<head\b[^>]*>/i, (match) => `${match}<base href="${baseHref}" target="_blank" />`);
  }
  return html;
}

function buildHoodDescriptionPreviewDocument(description: string, account: MarketplaceAccount | undefined): string {
  const baseHref = account === "XL" ? "https://www.xlmoebel.de/" : "https://www.jvmoebel.de/";
  const decoded = decodeHtmlEntities(description || "").trim();
  if (!decoded) return "";

  const withBaseHref = injectHoodPreviewBaseHref(decoded, baseHref);
  if (/<html[\s>]/i.test(withBaseHref)) return withBaseHref;

  return `<!doctype html><html lang="de"><head><meta charset="utf-8" /><meta name="viewport" content="width=device-width, initial-scale=1" /><base href="${baseHref}" target="_blank" /><style>html,body{margin:0;padding:0}img{max-width:100%;height:auto}</style></head><body>${withBaseHref}</body></html>`;
}

function buildKauflandDescriptionPreviewDocument(description: string): string {
  const source = String(description || "")
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "")
    .trim();
  if (!source) return "";

  const headMatch = source.match(/<head\b[^>]*>([\s\S]*?)<\/head>/i);
  const headContent = headMatch?.[1] ?? "";
  const bodyContent = source.replace(/<head\b[^>]*>[\s\S]*?<\/head>/i, "");

  return `<!doctype html><html lang="de"><head><meta charset="utf-8" /><meta name="viewport" content="width=device-width, initial-scale=1" /><base href="https://www.jvmoebel.de/" target="_blank" />${headContent}<style>html,body{margin:0;padding:0}img{max-width:100%;height:auto}</style></head><body>${bodyContent}</body></html>`;
}

function normalizeJvPreviewHtml(html: string, siteKey: string): string {
  const value = String(html || "");
  if (!value) {
    return "";
  }

  const publicBase = JV_PUBLIC_BASE_BY_SITE_KEY[String(siteKey || "").trim().toUpperCase()] || "";
  if (!publicBase) {
    return value;
  }

  return value.replace(
    /\s(src|href)=["']([^"']+)["']/gi,
    (_match, attr: string, rawUrl: string) => {
      const normalized = String(rawUrl || "").trim();
      if (!normalized) {
        return ` ${attr}=""`;
      }
      if (
        normalized.startsWith("http://") ||
        normalized.startsWith("https://") ||
        normalized.startsWith("data:") ||
        normalized.startsWith("blob:") ||
        normalized.startsWith("mailto:") ||
        normalized.startsWith("tel:")
      ) {
        return ` ${attr}="${normalized}"`;
      }

      const absoluteUrl = normalized.startsWith("/")
        ? `${publicBase}${normalized}`
        : `${publicBase}/${normalized}`;
      return ` ${attr}="${absoluteUrl}"`;
    }
  );
}

function collectExpandableRubricIds(nodes: RubricTreeNode[]): number[] {
  return nodes.flatMap((node) => {
    const children = Array.isArray(node.children) ? node.children : [];
    const ownId = children.length > 0 ? [node.id] : [];
    return [...ownId, ...collectExpandableRubricIds(children)];
  });
}

function collectRubricTreeIds(nodes: RubricTreeNode[]): Set<number> {
  const ids = new Set<number>();

  function visit(items: RubricTreeNode[]) {
    for (const item of items) {
      ids.add(item.id);
      const children = Array.isArray(item.children) ? item.children : [];
      if (children.length > 0) {
        visit(children);
      }
    }
  }

  visit(nodes);
  return ids;
}

function updateKauflandProductField(product: Record<string, unknown>, path: string[], value: string): Record<string, unknown> {
  const next = structuredClone(product) as Record<string, unknown>;
  let target: Record<string, unknown> | unknown[] = next;
  for (const segment of path.slice(0, -1)) {
    const key = Array.isArray(target) ? Number(segment) - 1 : segment;
    const child = target[key as never];
    if (!child || typeof child !== "object") return product;
    target = child as Record<string, unknown> | unknown[];
  }
  const finalKey = Array.isArray(target) ? Number(path.at(-1)) - 1 : path.at(-1)!;
  const targetRecord = target as Record<string, unknown>;
  const original = targetRecord[String(finalKey)];
  targetRecord[String(finalKey)] = Array.isArray(original)
    ? value.split(/\r?\n/).map((item) => item.trim()).filter(Boolean)
    : typeof original === "number" ? Number(value) : typeof original === "boolean" ? value === "true" : value;
  return next;
}

function KauflandDeliveryTimeRange({ product, onProductChange, label }: {
  product: Record<string, unknown>;
  onProductChange: (product: Record<string, unknown>) => void;
  label: string;
}) {
  const deliveryFields = flattenKauflandFields(product)
    .filter((field) => field.label === "Delivery Time Min" || field.label === "Delivery Time Max");
  const minField = deliveryFields.find((field) => field.label === "Delivery Time Min");
  const maxField = deliveryFields.find((field) => field.label === "Delivery Time Max");
  const sourceMin = Math.min(30, Math.max(1, Number(minField?.value) || 1));
  const sourceMax = Math.min(30, Math.max(sourceMin, Number(maxField?.value) || sourceMin));
  const [range, setRange] = useState<[number, number]>([sourceMin, sourceMax]);
  useEffect(() => {
    const next: [number, number] = [sourceMin, sourceMax];
    setRange(next);
  }, [sourceMin, sourceMax]);
  if (!minField || !maxField) return null;

  const updateRange = (next: [number, number]) => {
    const normalized: [number, number] = [Math.min(30, Math.max(1, next[0])), Math.min(30, Math.max(Math.min(30, Math.max(1, next[0])), next[1]))];
    setRange(normalized);
    const withMin = updateKauflandProductField(product, minField.path, String(normalized[0]));
    onProductChange(updateKauflandProductField(withMin, maxField.path, String(normalized[1])));
  };

  return (
    <section className="flex flex-col gap-4 rounded-[var(--radius-control)] border border-border/70 bg-background p-4">
      <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-muted-foreground">{label}</div>
      <div className="grid grid-cols-2 gap-3">
        <label className="flex flex-col gap-1.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-muted-foreground">Min
          <Input type="number" min={1} max={30} value={range[0]} onChange={(event) => {
            const nextMin = Math.min(30, Math.max(1, Number(event.target.value) || 1));
            updateRange([nextMin, Math.max(nextMin, range[1])]);
          }} />
        </label>
        <label className="flex flex-col gap-1.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-muted-foreground">Max
          <Input type="number" min={range[0]} max={30} value={range[1]} onChange={(event) => updateRange([range[0], Math.min(30, Math.max(range[0], Number(event.target.value) || range[0]))])} />
        </label>
      </div>
      <Slider value={range} min={1} max={30} step={1} onValueChange={(values) => {
        const nextValues = Array.isArray(values) ? values : [values];
        const minValue = nextValues[0] ?? 0;
        updateRange([minValue, Math.max(minValue, nextValues[1] ?? minValue)]);
      }} />
    </section>
  );
}

function collectRubricNodesById(nodes: RubricTreeNode[]): Map<number, RubricTreeNode> {
  const nodesById = new Map<number, RubricTreeNode>();

  function visit(items: RubricTreeNode[]) {
    for (const item of items) {
      nodesById.set(item.id, item);
      const children = Array.isArray(item.children) ? item.children : [];
      if (children.length > 0) {
        visit(children);
      }
    }
  }

  visit(nodes);
  return nodesById;
}

function normalizeRubricTreeNodes(value: unknown): RubricTreeNode[] {
  if (!Array.isArray(value)) {
    return [];
  }

  return value
    .map((row): RubricTreeNode | null => {
      const record = row && typeof row === "object" ? (row as Record<string, unknown>) : {};
      const id = asIntegerOrUndefined(record.id ?? record.category_id);
      if (!id) {
        return null;
      }
      return {
        ...record,
        id,
        category_id: asIntegerOrUndefined(record.category_id) ?? id,
        parent_id: asIntegerOrUndefined(record.parent_id) ?? 0,
        name: asTrimmedString(record.name) || `Category ${id}`,
        children: normalizeRubricTreeNodes(record.children),
      };
    })
    .filter((node): node is RubricTreeNode => Boolean(node));
}

function buildRubricTreeFromFlatNodes(nodes: RubricTreeNode[]): RubricTreeNode[] {
  if (nodes.length === 0) {
    return [];
  }

  const byId = new Map<number, RubricTreeNode>();
  const childIds = new Set<number>();

  for (const node of nodes) {
    byId.set(node.id, {
      ...node,
      children: [],
    });
  }

  for (const node of byId.values()) {
    if (!node.parent_id || !byId.has(node.parent_id)) {
      continue;
    }
    byId.get(node.parent_id)?.children?.push(node);
    childIds.add(node.id);
  }

  const roots = Array.from(byId.values()).filter((node) => !childIds.has(node.id));
  return roots.length > 0 ? roots : Array.from(byId.values());
}

function normalizeRubricTreePayload(payload: unknown): RubricTreeNode[] {
  const record = payload && typeof payload === "object" ? (payload as Record<string, unknown>) : {};
  const flatTree = buildRubricTreeFromFlatNodes(normalizeRubricTreeNodes(record.items));
  if (flatTree.length > 0) {
    // `tree` contains only branches reachable from a root category. XL can return
    // an active category whose parent is unavailable, while keeping that category
    // in `items`. Building from the complete list preserves its real name.
    return flatTree;
  }

  return normalizeRubricTreeNodes(Array.isArray(payload) ? payload : record.tree);
}

function extractSourceCategories(payload: Record<string, unknown>): Array<{ category_id: number; main_category: boolean }> {
  const rows = Array.isArray(payload.categories) ? payload.categories : [];
  return rows
    .map((row) => {
      const record = row && typeof row === "object" ? (row as Record<string, unknown>) : {};
      const categoryId = asIntegerOrUndefined(record.category_id);
      if (!categoryId) {
        return null;
      }
      return {
        category_id: categoryId,
        main_category: Boolean(Number(record.main_category)),
      };
    })
    .filter((row): row is { category_id: number; main_category: boolean } => Boolean(row));
}

function normalizeDecimalPrice(value: string): string {
  const normalized = String(value || "").replace(",", ".").trim();
  const parsed = Number(normalized);
  if (!Number.isFinite(parsed)) {
    return "0.0000";
  }
  return parsed.toFixed(4);
}

function asNumberOrUndefined(value: unknown): number | undefined {
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : undefined;
}

function asIntegerOrUndefined(value: unknown): number | undefined {
  const parsed = typeof value === "number" ? value : Number.parseInt(String(value || ""), 10);
  return Number.isInteger(parsed) ? parsed : undefined;
}

function asTrimmedString(value: unknown): string {
  return typeof value === "string" ? value.trim() : typeof value === "number" ? String(value) : "";
}

function normalizeStores(value: unknown): Array<{ store_id: number }> {
  if (!Array.isArray(value)) {
    return [];
  }

  return value
    .map((row) => {
      const record = row as Record<string, unknown>;
      const storeId = asIntegerOrUndefined(record.store_id ?? record.id);
      if (!storeId) {
        return null;
      }
      return { store_id: storeId };
    })
    .filter((row): row is { store_id: number } => Boolean(row));
}

function normalizeSpecials(value: unknown): Array<{
  customer_group_id: number;
  priority: number;
  price: string;
  date_start?: string | null;
  date_end?: string | null;
}> {
  if (!Array.isArray(value)) {
    return [];
  }

  const normalized: Array<{
    customer_group_id: number;
    priority: number;
    price: string;
    date_start?: string | null;
    date_end?: string | null;
  }> = [];

  for (const row of value) {
      const record = row as Record<string, unknown>;
      const price = asTrimmedString(record.price);
      if (!price) {
        continue;
      }
      normalized.push({
        customer_group_id: asIntegerOrUndefined(record.customer_group_id) ?? 1,
        priority: asIntegerOrUndefined(record.priority) ?? 0,
        price: normalizeDecimalPrice(price),
        date_start: asTrimmedString(record.date_start) || null,
        date_end: asTrimmedString(record.date_end) || null,
      });
    }

  return normalized;
}

function guessFileNameFromUrl(url: string, fallbackIndex: number): string {
  try {
    const pathname = new URL(url).pathname;
    const rawName = pathname.split("/").pop() || "";
    if (rawName.trim()) {
      return rawName.trim();
    }
  } catch {
    // ignore malformed URLs and fall back below
  }
  return `gallery-${fallbackIndex + 1}.jpg`;
}

function normalizeSourceImagePath(value: unknown): string {
  const normalized = asTrimmedString(value);
  if (!normalized) {
    return "";
  }
  if (normalized.startsWith("http://") || normalized.startsWith("https://") || normalized.startsWith("blob:") || normalized.startsWith("data:")) {
    return "";
  }
  return normalized;
}

function resolveGallerySourceUrl(item: GalleryItem, sourceSiteKey: string): string {
  const src = asTrimmedString(item.src);
  if (src.startsWith("http://") || src.startsWith("https://")) {
    return src;
  }
  const sourcePath = normalizeSourceImagePath(item.sourcePath || src);
  if (!sourcePath) {
    return "";
  }
  const publicBase = JV_PUBLIC_BASE_BY_SITE_KEY[String(sourceSiteKey || "").trim().toUpperCase()] || "";
  if (!publicBase) {
    return "";
  }
  return sourcePath.startsWith("/") ? `${publicBase}${sourcePath}` : `${publicBase}/${sourcePath}`;
}

// Resolve a source image reference to an absolute URL for display. The backend
// usually returns absolute public URLs, but when its public base is missing it
// falls back to a bare relative path (e.g. "cosmoshop/default/pix/..."). Rendering
// that relative path resolves against the app origin and hits the POST-only
// /api/v1/uploads/images/ route (HTTP 405), so resolve relatives against the JV
// site's public media host instead.
function resolveDisplaySrc(rawSrc: string, sourceSiteKey: string): string {
  const src = asTrimmedString(rawSrc);
  if (!src) {
    return "";
  }
  if (src.startsWith("http://") || src.startsWith("https://") || src.startsWith("blob:") || src.startsWith("data:")) {
    return src;
  }
  const base = JV_PUBLIC_BASE_BY_SITE_KEY[String(sourceSiteKey || "").trim().toUpperCase()] || "";
  if (!base) {
    return src;
  }
  return `${base}/${src.replace(/^\/+/, "")}`;
}

function buildSourceGalleryItems(
  payload: Record<string, unknown>,
  publicUrls: string[],
  sourceSiteKey: string
): GalleryItem[] {
  const items: GalleryItem[] = [];
  const seen = new Set<string>();
  const pushUnique = (item: GalleryItem) => {
    const key = item.src;
    if (!key || seen.has(key)) {
      return;
    }
    seen.add(key);
    items.push(item);
  };

  const mainSourcePath = normalizeSourceImagePath(payload.image);
  const mainPublicUrl = asTrimmedString(payload.image_public_url);
  const mainSrc = resolveDisplaySrc(mainPublicUrl || publicUrls[0] || mainSourcePath, sourceSiteKey);

  if (mainSrc) {
    pushUnique({
      id: "remote-main",
      src: mainSrc,
      sourcePath: mainSourcePath || undefined,
      isLocal: false,
    });
  }

  const galleryRows = [payload.images_public_urls, payload.images]
    .flatMap((value) => Array.isArray(value) ? value : []);

  galleryRows.forEach((row, index) => {
    const record = row && typeof row === "object" && !Array.isArray(row) ? row as Record<string, unknown> : {};
    const sourcePath = normalizeSourceImagePath(typeof row === "string" ? row : record.image);
    const publicUrl = typeof row === "string"
      ? row
      : asTrimmedString(record.public_url) || asTrimmedString(record.url);
    const src = resolveDisplaySrc(publicUrl || sourcePath, sourceSiteKey);
    if (!src) return;
    pushUnique({
      id: `remote-gallery-${index}`,
      src,
      sourcePath: sourcePath || undefined,
      isLocal: false,
    });
  });

  // Some GET responses expose only fully resolved URLs. Preserve every URL from
  // the normalized snapshot even when the raw payload has no gallery metadata.
  publicUrls.forEach((url, index) => {
    const src = resolveDisplaySrc(url, sourceSiteKey);
    if (!src) return;
    pushUnique({
      id: `remote-url-${index}`,
      src,
      isLocal: false,
    });
  });

  return items;
}

function buildXlSourceGalleryItems(payload: Record<string, unknown>, sourceSiteKey: string): GalleryItem[] {
  const rows = [payload.images_public_urls, payload.images]
    .flatMap((value) => Array.isArray(value) ? value : []);
  const items: Array<GalleryItem & { sortOrder: number }> = [];
  const seen = new Set<string>();
  rows.forEach((row, index) => {
    const record = row && typeof row === "object" && !Array.isArray(row) ? row as Record<string, unknown> : {};
    const sourcePath = normalizeSourceImagePath(typeof row === "string" ? row : record.image);
    const publicUrl = typeof row === "string"
      ? row
      : asTrimmedString(record.public_url) || asTrimmedString(record.url);
    const src = toXljvImageUrl("XL", sourceSiteKey || CREATE_PRODUCT_XL_DEFAULT_SITE_KEY, publicUrl || sourcePath);
    if (!src) return;
    const dedupeKey = src.toLowerCase();
    if (seen.has(dedupeKey)) {
      return;
    }
    seen.add(dedupeKey);
    const sortOrderRaw = Number(record.sort_order);
    const sortOrder = Number.isFinite(sortOrderRaw) ? sortOrderRaw : index + 1;
    items.push({
      id: `xl-gallery-${items.length}-${sortOrder}-${src}`,
      src,
      sourcePath: sourcePath || undefined,
      isLocal: false,
      sortOrder,
    });
  });

  return items
    .sort((left, right) => left.sortOrder - right.sortOrder)
    .map(({ sortOrder: _sortOrder, ...item }) => item);
}

function buildKauflandSourceGalleryItems(imageUrls: string[]): GalleryItem[] {
  const seen = new Set<string>();
  return imageUrls.flatMap((url, index) => {
    const sourceUrl = asTrimmedString(url);
    if (!sourceUrl || seen.has(sourceUrl)) return [];
    seen.add(sourceUrl);
    return [{
      id: `kaufland-gallery-${index}`,
      src: sourceUrl,
      sourcePath: sourceUrl,
      isLocal: false,
    }];
  });
}

function buildOttoSourceGalleryItems(product: Record<string, unknown> | undefined): GalleryItem[] {
  return extractOttoMediaUrls(product).map((src) => ({
    id: `otto-gallery-${src}`,
    src,
    sourcePath: src,
    isLocal: false,
  }));
}

function pickPrimaryDescriptionRecord(payload: Record<string, unknown>): Record<string, unknown> {
  const descriptions = Array.isArray(payload.descriptions) ? payload.descriptions : [];
  const records = descriptions.filter((row): row is Record<string, unknown> => Boolean(row && typeof row === "object"));
  return (
    records.find((row) => asTrimmedString(row.language_code).toLowerCase() === "de") ??
    records.find((row) => Number(row.language_id) === 1) ??
    records[0] ??
    {}
  );
}

function buildXlDescriptionFields(payload: Record<string, unknown>): XlDescriptionFields {
  const primaryDescription = pickPrimaryDescriptionRecord(payload);
  const specials = Array.isArray(payload.specials) ? payload.specials : [];
  const primarySpecial = specials.find((row): row is Record<string, unknown> => Boolean(row && typeof row === "object"));
  const price = asTrimmedString(primarySpecial?.price);
  const name = asTrimmedString(primaryDescription.name);
  return {
    name,
    seo_url:
      asTrimmedString(primaryDescription.seo_url) ||
      asTrimmedString(payload.seo_url) ||
      buildUrlKeyFromName(name),
    ean: asTrimmedString(payload.ean),
    price,
    uvp: asTrimmedString(payload.price) || computeEvpFromPrice(price),
    manufacturer_id: asTrimmedString(payload.manufacturer_id),
    description: asTrimmedString(primaryDescription.description),
    tag: asTrimmedString(primaryDescription.tag),
    meta_title: asTrimmedString(primaryDescription.meta_title),
    meta_description: asTrimmedString(primaryDescription.meta_description),
    meta_keyword: asTrimmedString(primaryDescription.meta_keyword),
  };
}

async function galleryItemToFile(item: GalleryItem, index: number, t: Record<string, string>): Promise<File> {
  if (item.file instanceof File) {
    return item.file;
  }

  const response = await fetch(item.src);
  if (!response.ok) {
    throw new Error(
      t.createProductFailedDownloadGalleryImage
        .replace("{index}", String(index + 1))
        .replace("{status}", String(response.status))
    );
  }

  const blob = await response.blob();
  const fileName = guessFileNameFromUrl(item.src, index);
  return new File([blob], fileName, { type: blob.type || "image/jpeg" });
}

import { MarketplaceFormFeedback, useMarketplaceFeedback } from "../../components/product-forms/marketplace-form-feedback";

export default function CreateProductPage() {
  const t = useLabels();
  const searchParams = useSearchParams();
  const sofortListReturnHref = getSofortListReturnHref(searchParams.get("returnTo"));
  const { showToast } = useToast();
  const [activeTab, setActiveTab] = useState<CreateProductTab>("jv");
  const [isPublishSitesDialogOpen, setIsPublishSitesDialogOpen] = useState(false);
  const temuDraftHandle = useRef<TemuV16DraftHandle>(null);
  const [temuCandidate, setTemuCandidate] = useState<{ value: TemuV16Candidate; expires: number } | null>(null);
  const [selectedTemu, setSelectedTemu] = useState(false);
  const [temuTileStatus, setTemuTileStatus] = useState<TemuTileStatus>("checking");
  const [temuChooserObservation, setTemuChooserObservation] = useState(0);
  const onVerifiedTemuChooser = useCallback(() => setTemuChooserObservation(count => count + 1), []);
  useEffect(() => {
    if (!isPublishSitesDialogOpen || activeTab !== "jv") return;
    const draft = temuDraftHandle.current?.capture();
    if (!draft) return;
    const stop = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    loadTemuV16PendingEligibility(draft.kidId, draft.sourceEan, stop.signal).then(permission => {
      if (stop.signal.aborted || permission.eligible !== true) return;
      setTemuCandidate({ value: draft, expires: Date.now() + 30_000 });
      timer = setTimeout(() => setTemuCandidate(null), 30_000);
    }).catch(() => { /* Keep disabled on an unverified response. */ });
    return () => { stop.abort(); clearTimeout(timer); };
  }, [isPublishSitesDialogOpen, activeTab, temuChooserObservation]);
  const [selectedPublishSiteIds, setSelectedPublishSiteIds] = useState<Set<string>>(new Set());
  const [publishingBatch, setPublishingBatch] = useState(false);
  const publishingBatchRef = useRef(false);
  const feedback = useMarketplaceFeedback(activeTab);
  const activeTabMeta = getCreateProductTabMeta(activeTab, t);
  const shopwareStageIntent = newShopwareSiteIntent(searchParams.get("kid"));
  const newShopwareJvTab = activeTab === "jv" && Boolean(shopwareStageIntent);
  const controller = useCreateProductController({
    t,
    showToast,
    sourceSite: activeTabMeta.sourceSite,
    mainEanFamily: activeTabMeta.mainEanFamily,
    preferredSourceSiteKey: activeTabMeta.sourceSiteKey,
    suppressLegacyJvSource: newShopwareJvTab,
    onFailure: feedback.report,
  });
  const [jvName, setJvName] = useState("");
  const [jvArtikelnr, setJvArtikelnr] = useState("");
  const [jvPrice, setJvPrice] = useState("");
  const [jvDescription, setJvDescription] = useState("");
  const [jvDescriptionMode, setJvDescriptionMode] = useState<"code" | "preview">("preview");
  const [jvBezeichnung, setJvBezeichnung] = useState("");
  const [jvMetaTitle, setJvMetaTitle] = useState("");
  const [jvMetaDescription, setJvMetaDescription] = useState("");
  const [jvMetaKeyword, setJvMetaKeyword] = useState("");
  const [jvShortDescriptionReal, setJvShortDescriptionReal] = useState("");
  const [jvKurzbeschreibung, setJvKurzbeschreibung] = useState("");
  const [jvIsActive, setJvIsActive] = useState(true);
  const [jvIsSofort, setJvIsSofort] = useState(true);
  const jvDraftRef = useRef<JvCreateProductFields>({
    name: "", urlKey: "", artikelnr: "", price: "", evp: "", bezeichnung: "", kurzbeschreibung: "", shortDescriptionReal: "", metaTitle: "", metaDescription: "", metaKeyword: "", description: "", isActive: true, isSofort: true,
  });
  const jvDraftContextKeyRef = useRef("");
  const createDraftContextKeyRef = useRef("");
  const jvPublishingSelectionsRef = useRef<JvPublishingSelections>({
    rubricIdsBySite: {},
    mainRubricIdBySite: {},
    deliveryIdsBySite: {},
  });
  const jvPublishingSelectionKeyRef = useRef("");
  const xlPublishingSelectionsRef = useRef<JvPublishingSelections>({ rubricIdsBySite: {}, mainRubricIdBySite: {}, deliveryIdsBySite: {} });
  const xlDraftRefByTab = useRef<Partial<Record<CreateProductTab, LocalDraftSnapshot<XlCreateProductDraft> & { sourceCurrency?: string }>>>({});
  const hoodDraftRefByTab = useRef<Partial<Record<CreateProductTab, LocalDraftSnapshot<HoodCreateProductDraft>>>>({});
  const hoodPublishDraftRef = useRef<{ draftKey: string; draft: HoodCreateProductDraft } | null>(null);
  const kauflandDraftRefByTab = useRef<Partial<Record<CreateProductTab, LocalDraftSnapshot<KauflandCreateProductDraft>>>>({});
  const ottoDraftRefByTab = useRef<Partial<Record<CreateProductTab, LocalDraftSnapshot<OttoCreateProductDraft> & { identityEdited?: boolean }>>>({});
  const ebayDraftRefByTab = useRef<Partial<Record<CreateProductTab, LocalDraftSnapshot<EbayCreateFields>>>>({});
  const ebayAutofillSourceByTabRef = useRef<Partial<Record<CreateProductTab, string>>>({});
  const [ottoCategoryByTab, setOttoCategoryByTab] = useState<Partial<Record<CreateProductTab, string>>>({});
  const [ottoCategoryNameByTab, setOttoCategoryNameByTab] = useState<Partial<Record<CreateProductTab, string>>>({});
  const [ottoProductsByProfile, setOttoProductsByProfile] = useState<Partial<Record<OttoProfile, Record<string, unknown>>>>({});
  const [ottoSearchErrors, setOttoSearchErrors] = useState<Partial<Record<OttoProfile, string>>>({});
  const [reservedMarketplaceEans, setReservedMarketplaceEans] = useState<Partial<Record<MarketplaceReservationFamily, string>>>({});
  const [ebayDraftVersionByTab, setEbayDraftVersionByTab] = useState<Partial<Record<CreateProductTab, number>>>({});
  const [ottoSearchLoading, setOttoSearchLoading] = useState(false);
  const [ebaySourceLoading, setEbaySourceLoading] = useState(false);
  const [galleryItems, setGalleryItems] = useState<GalleryItem[]>([]);
  const [activeGalleryImageId, setActiveGalleryImageId] = useState("");
  const [tabGalleryItemsByTab, setTabGalleryItemsByTab] = useState<Partial<Record<CreateProductTab, GalleryItem[]>>>({});
  const [activeTabGalleryImageIdByTab, setActiveTabGalleryImageIdByTab] = useState<Partial<Record<CreateProductTab, string>>>({});
  const removedSourceGalleryItemIdsByTabRef = useRef<Partial<Record<CreateProductTab, Set<string>>>>({});
  const mainLocalImageFilesRef = useRef<File[]>([]);
  const [rubricTreesBySite, setRubricTreesBySite] = useState<RubricTreeCache>({});
  const [rubricTreeLoading, setRubricTreeLoading] = useState(false);
  const [rubricTreeError, setRubricTreeError] = useState("");
  const [rubricSearch, setRubricSearch] = useState("");
  const [rubricSiteKey, setRubricSiteKey] = useState<(typeof JV_RUBRIC_SITE_TABS)[number]["key"]>("JV_DE");
  const [showOnlySelectedRubrics, setShowOnlySelectedRubrics] = useState(false);
  const [expandedRubricIdsBySite, setExpandedRubricIdsBySite] = useState<ExpandedRubricIdsBySite>({});
  const [selectedRubricIdsBySite, setSelectedRubricIdsBySite] = useState<SelectedRubricIdsBySite>({});
  const [mainRubricIdBySite, setMainRubricIdBySite] = useState<MainRubricIdBySite>({});
  const [jvRubricSelectionSourceKey, setJvRubricSelectionSourceKey] = useState("");
  const [deliveryOptionsBySite, setDeliveryOptionsBySite] = useState<DeliveryOptionsCache>({});
  const [deliveryOptionsLoading, setDeliveryOptionsLoading] = useState(false);
  const [deliveryOptionsError, setDeliveryOptionsError] = useState("");
  const [deliverySearch, setDeliverySearch] = useState("");
  const [deliverySiteKey, setDeliverySiteKey] = useState<(typeof JV_RUBRIC_SITE_TABS)[number]["key"]>("JV_DE");
  const [showOnlySelectedDelivery, setShowOnlySelectedDelivery] = useState(false);
  const [selectedDeliveryIdsBySite, setSelectedDeliveryIdsBySite] = useState<SelectedDeliveryIdsBySite>({});
  const [sendAllSitesLoading, setSendAllSitesLoading] = useState(false);
  const [, setSendAllSitesStatus] = useState("");
  const localObjectUrlsRef = useRef<string[]>([]);
  // Tracks mount state so the background JV send can safely skip component state
  // updates after the user navigates away (the completion toast still fires via
  // the app-level toast provider).
  const isMountedRef = useRef(true);
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);
  const isLoading =
    controller.kidContextLoading || controller.sourceSitesLoading || controller.sourceSnapshotLoading;
  useEffect(() => {
    const eansByProfile: Record<OttoProfile, string> = {
      jv: controller.kidContext?.mainEanJv.trim() || "",
      xl: controller.kidContext?.mainEanXl.trim() || "",
    };
    if (!eansByProfile.jv && !eansByProfile.xl) {
      setOttoProductsByProfile({});
      setOttoSearchErrors({});
      setOttoSearchLoading(false);
      return;
    }

    let active = true;
    setOttoSearchLoading(true);
    setOttoProductsByProfile({});
    setOttoSearchErrors({});

    void Promise.allSettled((['jv', 'xl'] as OttoProfile[]).map(async (profile) => {
      const sku = eansByProfile[profile];
      if (!sku) return;
      try {
        const product = await fetchOttoProductBySku(profile, sku);
        if (active) {
          setOttoProductsByProfile((current) => ({ ...current, [profile]: product }));
        }
      } catch (error) {
        if (active) {
          const message = error instanceof Error ? error.message : "OTTO product search failed.";
          setOttoSearchErrors((current) => ({
            ...current,
            [profile]: message,
          }));
          showToast(message, "error");
        }
      }
    })).finally(() => {
      if (active) setOttoSearchLoading(false);
    });

    return () => {
      active = false;
    };
  }, [controller.kidContext?.mainEanJv, controller.kidContext?.mainEanXl, showToast]);
  const galleryImages = useMemo(() => controller.sourceSnapshot?.imageUrls ?? [], [controller.sourceSnapshot?.imageUrls]);
  const jvUrlKey = useMemo(() => buildUrlKeyFromName(jvName), [jvName]);
  const jvEvp = useMemo(() => computeEvpFromPrice(jvPrice), [jvPrice]);
  const rubricTree = useMemo(() => rubricTreesBySite[rubricSiteKey] ?? [], [rubricSiteKey, rubricTreesBySite]);
  const expandedRubricIds = useMemo(
    () => expandedRubricIdsBySite[rubricSiteKey] ?? new Set<number>(),
    [expandedRubricIdsBySite, rubricSiteKey]
  );
  const selectedRubricIds = useMemo(
    () => selectedRubricIdsBySite[rubricSiteKey] ?? new Set<number>(),
    [rubricSiteKey, selectedRubricIdsBySite]
  );
  const selectedRubricCountBySite = useMemo(
    () =>
      Object.fromEntries(
        JV_RUBRIC_SITE_TABS.map((site) => [site.key, (selectedRubricIdsBySite[site.key] ?? new Set<number>()).size])
      ) as Record<(typeof JV_RUBRIC_SITE_TABS)[number]["key"], number>,
    [selectedRubricIdsBySite]
  );
  const mainRubricId = useMemo(
    () => mainRubricIdBySite[rubricSiteKey] ?? null,
    [mainRubricIdBySite, rubricSiteKey]
  );
  const deliveryOptions = useMemo(() => deliveryOptionsBySite[deliverySiteKey] ?? [], [deliveryOptionsBySite, deliverySiteKey]);
  const selectedDeliveryIds = useMemo(
    () => selectedDeliveryIdsBySite[deliverySiteKey] ?? new Set<number>(),
    [deliverySiteKey, selectedDeliveryIdsBySite]
  );
  const sourcePayload = useMemo(
    () => (controller.sourceSnapshot?.rawPayload && typeof controller.sourceSnapshot.rawPayload === "object"
      ? controller.sourceSnapshot.rawPayload
      : {}) as Record<string, unknown>,
    [controller.sourceSnapshot?.rawPayload]
  );
  const sourceJvFields = useMemo(
    () => (sourcePayload.jv_fields && typeof sourcePayload.jv_fields === "object"
      ? sourcePayload.jv_fields
      : {}) as Record<string, unknown>,
    [sourcePayload]
  );
  const kauflandProduct = useMemo(
    () => (controller.sourceSnapshot?.siteKey === activeTabMeta.sourceSiteKey
      && controller.sourceSnapshot?.ean === controller.activeMainEan
      && sourcePayload.response_data && typeof sourcePayload.response_data === "object" && !Array.isArray(sourcePayload.response_data)
      ? sourcePayload.response_data
      : {}) as Record<string, unknown>,
    [activeTabMeta.sourceSiteKey, controller.activeMainEan, controller.sourceSnapshot?.ean, controller.sourceSnapshot?.siteKey, sourcePayload],
  );
  const sourceCategories = useMemo(() => extractSourceCategories(sourcePayload), [sourcePayload]);
  const jvInitialSelections = useMemo<JvPublishingSelections>(() => {
    const rubricIdsBySite: JvPublishingSelections["rubricIdsBySite"] = {};
    const mainRubricIdBySite: JvPublishingSelections["mainRubricIdBySite"] = {};
    const deliveryIdsBySite: JvPublishingSelections["deliveryIdsBySite"] = {};

    for (const site of JV_RUBRIC_SITE_TABS) {
      const snapshot = controller.jvSourceSnapshotsBySiteKey[site.key];
      if (!snapshot) continue;

      const payload = snapshot.rawPayload && typeof snapshot.rawPayload === "object"
        ? snapshot.rawPayload
        : {};
      const categories = extractSourceCategories(payload);
      rubricIdsBySite[site.key] = categories.map((category) => category.category_id);
      mainRubricIdBySite[site.key] =
        categories.find((category) => category.main_category)?.category_id ??
        categories[0]?.category_id ??
        null;

      const jvFields = payload.jv_fields && typeof payload.jv_fields === "object"
        ? payload.jv_fields as Record<string, unknown>
        : {};
      const deliveryId = asIntegerOrUndefined(jvFields.lieferzeitid);
      deliveryIdsBySite[site.key] = deliveryId === undefined ? [] : [deliveryId];
    }

    return { rubricIdsBySite, mainRubricIdBySite, deliveryIdsBySite };
  }, [controller.jvSourceSnapshotsBySiteKey]);
  const jvInitialSelectionKey = [
    controller.kidContext?.kidNumber?.trim() || "",
    controller.kidContext?.mainEanJv?.trim() || "",
    controller.kidContext?.mainEanXl?.trim() || "",
  ].filter(Boolean).join(":");

  function getEffectiveJvPublishingSelections(
    siteKey: (typeof JV_RUBRIC_SITE_TABS)[number]["key"],
  ) {
    const currentSelections = jvPublishingSelectionKeyRef.current === jvInitialSelectionKey
      ? jvPublishingSelectionsRef.current
      : { rubricIdsBySite: {}, mainRubricIdBySite: {}, deliveryIdsBySite: {} };
    const hasSelectedRubrics = Object.hasOwn(currentSelections.rubricIdsBySite, siteKey);
    const hasSelectedMainRubric = Object.hasOwn(currentSelections.mainRubricIdBySite, siteKey);
    const hasSelectedDelivery = Object.hasOwn(currentSelections.deliveryIdsBySite, siteKey);
    const draftRubrics = jvInitialSelections.rubricIdsBySite[siteKey] ?? [];
    const rubricIds = hasSelectedRubrics
      ? currentSelections.rubricIdsBySite[siteKey] ?? []
      : draftRubrics;
    const mainRubricId = hasSelectedMainRubric
      ? currentSelections.mainRubricIdBySite[siteKey] ?? null
      : jvInitialSelections.mainRubricIdBySite[siteKey] ?? draftRubrics[0] ?? null;
    const deliveryIds = hasSelectedDelivery
      ? currentSelections.deliveryIdsBySite[siteKey] ?? []
      : jvInitialSelections.deliveryIdsBySite[siteKey] ?? [];

    return { rubricIds, mainRubricId, deliveryIds };
  }
  const rememberedJvPublishingSelections = JV_RUBRIC_SITE_TABS.reduce<JvPublishingSelections>(
    (selections, site) => {
      const effective = getEffectiveJvPublishingSelections(site.key);
      selections.rubricIdsBySite[site.key] = effective.rubricIds;
      selections.mainRubricIdBySite[site.key] = effective.mainRubricId;
      selections.deliveryIdsBySite[site.key] = effective.deliveryIds;
      return selections;
    },
    { rubricIdsBySite: {}, mainRubricIdBySite: {}, deliveryIdsBySite: {} },
  );
  const sourceContentRows = useMemo(
    () => (Array.isArray(sourceJvFields.content_by_language) ? sourceJvFields.content_by_language : []) as unknown[],
    [sourceJvFields]
  );
  const sourceGalleryItems = useMemo(
    () => buildSourceGalleryItems(sourcePayload, galleryImages, controller.sourceSnapshot?.siteKey || ""),
    [galleryImages, sourcePayload, controller.sourceSnapshot?.siteKey]
  );
  const xlSourceGalleryItems = useMemo(
    () => buildXlSourceGalleryItems(sourcePayload, controller.sourceSnapshot?.siteKey || CREATE_PRODUCT_XL_DEFAULT_SITE_KEY),
    [sourcePayload, controller.sourceSnapshot?.siteKey]
  );
  const kauflandSourceGalleryItems = useMemo(
    () => buildKauflandSourceGalleryItems(galleryImages),
    [galleryImages],
  );
  const activeTabSourceGalleryItems = useMemo(
    () => {
      if (activeTabMeta.sourceSite === "XL") return xlSourceGalleryItems;
      if (activeTabMeta.sourceSite === "KAUFLAND") return kauflandSourceGalleryItems;
      if (activeTabMeta.marketplace === "OTTO") {
        const profile: OttoProfile = activeTabMeta.account === "XL" ? "xl" : "jv";
        return buildOttoSourceGalleryItems(ottoProductsByProfile[profile]);
      }
      return sourceGalleryItems;
    },
    [activeTabMeta.account, activeTabMeta.marketplace, activeTabMeta.sourceSite, kauflandSourceGalleryItems, ottoProductsByProfile, sourceGalleryItems, xlSourceGalleryItems]
  );
  const primaryContentRow = useMemo(() => pickPrimaryJvContentRow(sourceContentRows), [sourceContentRows]);
  const normalizedDescriptionPreviewHtml = useMemo(
    () => normalizeJvPreviewHtml(jvDescription, controller.sourceSnapshot?.siteKey || ""),
    [controller.sourceSnapshot?.siteKey, jvDescription]
  );
  const filteredRubricTree = useMemo(() => {
    const query = rubricSearch.trim().toLowerCase();
    if (!query && !showOnlySelectedRubrics) {
      return rubricTree;
    }

    // The selected-only view is intentionally flat. Re-walking a full JV
    // taxonomy (and recreating every branch) on a simple toggle made the UI
    // freeze for large storefront trees.
    if (showOnlySelectedRubrics) {
      const nodesById = collectRubricNodesById(rubricTree);
      return Array.from(selectedRubricIds)
        .map((id) => nodesById.get(id) ?? { id, name: `Category ${id}`, children: [] })
        .filter((node) => {
          const label = String(node.name || "").toLowerCase();
          return !query || label.includes(query) || String(node.id).includes(query);
        })
        .map((node) => ({ ...node, children: [] }));
    }

    function filterNodes(nodes: RubricTreeNode[]): RubricTreeNode[] {
      const next: RubricTreeNode[] = [];
      for (const node of nodes) {
        const label = String(node.name || "").toLowerCase();
        const code = String(node.id || "");
        const children = Array.isArray(node.children) ? filterNodes(node.children) : [];
        const matchesQuery = !query || label.includes(query) || code.includes(query);
        const matchesSelection = !showOnlySelectedRubrics || selectedRubricIds.has(node.id);

        if ((!matchesQuery || !matchesSelection) && children.length === 0) {
          continue;
        }

        next.push({
          ...node,
          children,
        });
      }
      return next;
    }

    return filterNodes(rubricTree);
  }, [rubricSearch, rubricTree, selectedRubricIds, showOnlySelectedRubrics]);
  const filteredDeliveryOptions = useMemo(() => {
    const query = deliverySearch.trim().toLowerCase();

    return deliveryOptions.filter((option) => {
      const label = String(option.label || "").toLowerCase();
      const code = String(option.id ?? option.lieferzeitid ?? "");
      const matchesQuery = !query || label.includes(query) || code.includes(query);
      const matchesSelection = !showOnlySelectedDelivery || selectedDeliveryIds.has(option.id);
      return matchesQuery && matchesSelection;
    });
  }, [deliveryOptions, deliverySearch, selectedDeliveryIds, showOnlySelectedDelivery]);
  const expandableRubricIds = useMemo(() => collectExpandableRubricIds(filteredRubricTree), [filteredRubricTree]);
  const areAllRubricsExpanded = useMemo(
    () => expandableRubricIds.length > 0 && expandableRubricIds.every((id) => expandedRubricIds.has(id)),
    [expandableRubricIds, expandedRubricIds]
  );
  const activeMarketplaceSiteIds = activeTabMeta.targetSiteIds;
  const publishSiteOptions: PublishSiteOption[] = allMarketplaceSites
    .filter((site) => PUBLISHABLE_SITE_FAMILIES.has(site.family) && (site.family !== "XL" || XL_MARKETPLACE_SITE_IDS.includes(site.id)))
    .map((site) => ({ id: site.id, label: site.name, family: site.family as PublishSiteOption["family"] }));
  const isEbayMarketplace = activeTabMeta.marketplace === "EBAY";
  const canCreateProduct = activeTab === "jv" || activeTab === "main" || activeMarketplaceSiteIds.length > 0;
  const primaryActionLoading = publishingBatch || sendAllSitesLoading || controller.submitting;
  const primaryActionLabel = primaryActionLoading ? t.createProductCreatingAction : t.createProductCreateAction;
  const tabGalleryItems = useMemo(
    () => tabGalleryItemsByTab[activeTab] ?? EMPTY_GALLERY_ITEMS,
    [activeTab, tabGalleryItemsByTab],
  );
  const activeTabGalleryImageId = activeTabGalleryImageIdByTab[activeTab] ?? "";
  const activeXlDescriptionFields = useMemo(
    () => buildXlDescriptionFields(sourcePayload),
    [sourcePayload],
  );
  const requestedKidId = Number(searchParams.get("kid"));
  const newShopwareSite = controller.kidContext?.kidId === shopwareStageIntent?.kidId ? shopwareStageIntent : null;
  const activeReservationFamily: MarketplaceReservationFamily | null =
    newShopwareJvTab ? null : activeTabMeta.marketplace ? activeTabMeta.mainEanFamily : null;
  const activeReservedMarketplaceEan = activeReservationFamily
    ? reservedMarketplaceEans[activeReservationFamily] ?? ""
    : "";
  const activeXlSeoUrl = buildUrlKeyFromName(activeXlDescriptionFields.name) || activeXlDescriptionFields.seo_url;
  const activeSourceSnapshotKey = [
    controller.sourceSnapshot?.siteKey || CREATE_PRODUCT_XL_DEFAULT_SITE_KEY,
    controller.sourceSnapshot?.ean || "",
    controller.sourceSnapshot?.sourceProductId || "",
  ].join(":");
  const activeDraftContextKey = [
    controller.kidContext?.kidId,
    controller.kidContext?.kidNumber?.trim() || "",
    controller.kidContext?.mainEanJv?.trim() || "",
    controller.kidContext?.mainEanXl?.trim() || "",
  ].filter(Boolean).join(":") || "new-product";
  const activeXlSourceKey = activeDraftContextKey;
  const activeJvSourceKey = activeDraftContextKey;
  const activeEbayDraftSnapshot = ebayDraftRefByTab.current[activeTab]?.sourceKey === activeDraftContextKey
    ? ebayDraftRefByTab.current[activeTab]
    : undefined;
  const activeEbaySourceSnapshot = isEbayMarketplace
    && controller.activeMainEan
    && controller.ean === controller.activeMainEan
    && controller.sourceSnapshot
    && (activeTabMeta.sourceSite === "XL"
      ? controller.sourceSnapshot.siteKey === CREATE_PRODUCT_XL_DEFAULT_SITE_KEY
      : controller.sourceSnapshot.siteKey.startsWith("JV_"))
      ? controller.sourceSnapshot
      : null;
  const activeEbayInitialFields = useMemo<EbayCreateFields>(() => activeEbayDraftSnapshot?.draft ?? ({
    ean: controller.activeMainEan || controller.ean,
    productEan: /^\d{13}$/.test(controller.activeMainEan || controller.ean) ? (controller.activeMainEan || controller.ean) : "",
    brand: "", mpn: "", upc: "", isbn: "", epid: "", subtitle: "",
    title: activeEbaySourceSnapshot?.productName || (controller.activeMainEan ? "" : controller.productName),
    description: activeEbaySourceSnapshot?.description || "",
    listingDescription: "",
    price: activeEbaySourceSnapshot?.price || (controller.activeMainEan ? "" : controller.price),
    quantity: "1",
    condition: "NEW",
    conditionDescription: "",
    packageWeightAndSizeText: "",
    categoryId: "",
    secondaryCategoryId: "",
    storeCategoryNamesText: "",
    regulatoryText: "",
    aspectsText: "",
    merchantLocationKey: "",
    fulfillmentPolicyId: "",
    paymentPolicyId: "",
    returnPolicyId: "",
  }), [activeEbayDraftSnapshot?.draft, activeEbaySourceSnapshot, controller.activeMainEan, controller.ean, controller.price, controller.productName]);
  const activeEbayDraftVersion = ebayDraftVersionByTab[activeTab] ?? 0;
  const activeHoodSnapshot = controller.sourceSnapshot?.siteKey === activeTabMeta.sourceSiteKey
    ? controller.sourceSnapshot
    : null;
  const activeHoodSourceKey = [
    activeDraftContextKey,
    activeTabMeta.sourceSiteKey || "",
  ].join(":");
  const activeKauflandSourceKey = activeDraftContextKey;
  const activeKauflandDescriptionFields = useMemo(
    () => buildKauflandDescriptionFields(kauflandProduct),
    [kauflandProduct],
  );
  const sourceKauflandDraft = useMemo<KauflandCreateProductDraft>(() => ({
    title: firstKauflandText(kauflandProduct.title),
    ean: activeReservedMarketplaceEan || firstKauflandText(kauflandProduct.ean),
    price: formatKauflandPrice(firstKauflandText(kauflandProduct.price)),
    product: kauflandProduct,
    ...activeKauflandDescriptionFields,
  }), [activeKauflandDescriptionFields, activeReservedMarketplaceEan, kauflandProduct]);
  const activeXlDraftSnapshot = xlDraftRefByTab.current[activeTab]?.sourceKey === activeDraftContextKey
    ? xlDraftRefByTab.current[activeTab]
    : undefined;
  const activeHoodDraftSnapshot = hoodDraftRefByTab.current[activeTab]?.sourceKey === activeHoodSourceKey
    ? hoodDraftRefByTab.current[activeTab]
    : undefined;
  const activeKauflandDraftSnapshot = kauflandDraftRefByTab.current[activeTab]?.sourceKey === activeDraftContextKey
    ? kauflandDraftRefByTab.current[activeTab]
    : undefined;
  const activeXlInitialDraft = activeXlDraftSnapshot
    ? activeXlDraftSnapshot.draft
    : activeXlDescriptionFields;
  const activeHoodInitialDraft = activeHoodDraftSnapshot
    ? activeHoodDraftSnapshot.draft
    : { name: controller.productName, price: controller.price, ...controller.hoodFields, ean: activeReservedMarketplaceEan || controller.ean };
  const activeKauflandInitialDraft = activeKauflandDraftSnapshot
    ? activeKauflandDraftSnapshot.sourceSnapshotKey === activeSourceSnapshotKey
      ? activeKauflandDraftSnapshot.draft
      : {
          ...sourceKauflandDraft,
          ...activeKauflandDraftSnapshot.draft,
          title: activeKauflandDraftSnapshot.draft.title || sourceKauflandDraft.title,
          price: activeKauflandDraftSnapshot.draft.price || sourceKauflandDraft.price,
          description: activeKauflandDraftSnapshot.draft.description || sourceKauflandDraft.description,
          shortDescription: activeKauflandDraftSnapshot.draft.shortDescription || sourceKauflandDraft.shortDescription,
          product: { ...sourceKauflandDraft.product, ...activeKauflandDraftSnapshot.draft.product },
        }
    : sourceKauflandDraft;
  const activeOttoProfile: OttoProfile | null = activeTabMeta.marketplace === "OTTO"
    ? (activeTabMeta.account === "XL" ? "xl" : "jv")
    : null;
  const activeOttoProduct = activeOttoProfile ? ottoProductsByProfile[activeOttoProfile] : undefined;
  const activeOttoSourceKey = activeTabMeta.sourceSite === "XL"
    ? activeXlSourceKey
    : activeJvSourceKey;
  const activeOttoDraftSnapshot = ottoDraftRefByTab.current[activeTab]?.sourceKey === activeDraftContextKey
    ? ottoDraftRefByTab.current[activeTab]
    : undefined;
  const activeOttoInitialDraft = activeOttoDraftSnapshot
    ? activeOttoDraftSnapshot.draft
    : applyReservedOttoIdentity(buildOttoDraft(activeOttoProduct ?? {}, {
      ...EMPTY_OTTO_CREATE_PRODUCT_DRAFT,
      productLine: activeTabMeta.sourceSite === "XL" ? activeXlDescriptionFields.name : jvName,
      ean: activeReservedMarketplaceEan || (activeTabMeta.sourceSite === "XL" ? activeXlDescriptionFields.ean : String(controller.sourceSnapshot?.ean || "")),
      sku: activeReservedMarketplaceEan || (activeTabMeta.sourceSite === "XL" ? activeXlDescriptionFields.ean : String(controller.sourceSnapshot?.ean || "")),
      productReference: activeTabMeta.sourceSite === "XL" ? activeXlDescriptionFields.ean : String(controller.sourceSnapshot?.ean || ""),
      category: ottoCategoryNameByTab[activeTab] ?? "",
    }), activeReservedMarketplaceEan);
  const activeXlDraftKey = activeXlDraftSnapshot ? activeDraftContextKey : activeSourceSnapshotKey;
  const activeHoodDraftKey = activeHoodDraftSnapshot ? activeHoodSourceKey : [
    activeHoodSourceKey,
    activeHoodSnapshot?.ean || "",
    activeHoodSnapshot?.sourceProductId || "",
  ].join(":");
  const activeKauflandDraftKey = `${activeDraftContextKey}:${activeSourceSnapshotKey}`;

  useEffect(() => {
    if (createDraftContextKeyRef.current === activeDraftContextKey) {
      return;
    }

    createDraftContextKeyRef.current = activeDraftContextKey;
    jvDraftContextKeyRef.current = "";
    jvDraftRef.current = {
      name: "", urlKey: "", artikelnr: "", price: "", evp: "", bezeichnung: "", kurzbeschreibung: "", shortDescriptionReal: "", metaTitle: "", metaDescription: "", metaKeyword: "", description: "",
    };
    jvPublishingSelectionsRef.current = {
      rubricIdsBySite: {},
      mainRubricIdBySite: {},
      deliveryIdsBySite: {},
    };
    jvPublishingSelectionKeyRef.current = "";
    xlDraftRefByTab.current = {};
    xlPublishingSelectionsRef.current = { rubricIdsBySite: {}, mainRubricIdBySite: {}, deliveryIdsBySite: {} };
    hoodDraftRefByTab.current = {};
    kauflandDraftRefByTab.current = {};
    ottoDraftRefByTab.current = {};
    ebayDraftRefByTab.current = {};
    ebayAutofillSourceByTabRef.current = {};
    setEbayDraftVersionByTab({});
    hoodPublishDraftRef.current = null;
    setReservedMarketplaceEans({});
    setOttoCategoryByTab({});
    setOttoCategoryNameByTab({});
    setGalleryItems([]);
    setActiveGalleryImageId("");
    setTabGalleryItemsByTab({});
    setActiveTabGalleryImageIdByTab({});
    removedSourceGalleryItemIdsByTabRef.current = {};
  }, [activeDraftContextKey]);

  useEffect(() => {
    if (!activeEbaySourceSnapshot) return;
    const sourceKey = `${activeDraftContextKey}:${controller.activeMainEan}:${activeEbaySourceSnapshot.siteKey}:${activeEbaySourceSnapshot.sourceProductId ?? ""}`;
    if (ebayAutofillSourceByTabRef.current[activeTab] === sourceKey) return;

    const existingDraft = ebayDraftRefByTab.current[activeTab];
    const current = existingDraft?.sourceKey === activeDraftContextKey
      ? existingDraft.draft
      : activeEbayInitialFields;
    ebayDraftRefByTab.current[activeTab] = {
      sourceKey: activeDraftContextKey,
      draft: {
        ...current,
        ean: current.ean || controller.activeMainEan,
        title: current.title || activeEbaySourceSnapshot.productName,
        description: current.description || activeEbaySourceSnapshot.description,
        price: current.price || activeEbaySourceSnapshot.price,
      },
    };
    ebayAutofillSourceByTabRef.current[activeTab] = sourceKey;
    setEbayDraftVersionByTab((current) => ({
      ...current,
      [activeTab]: (current[activeTab] ?? 0) + 1,
    }));
    const tab = activeTab;
    void fetchCreateProductEbayListingDetails(controller.activeMainEan, activeTabMeta.account ?? "JV")
      .then((listing) => {
        if (!listing || ebayAutofillSourceByTabRef.current[tab] !== sourceKey) return;
        const saved = ebayDraftRefByTab.current[tab];
        if (!saved || saved.sourceKey !== activeDraftContextKey) return;
        const draft = saved.draft;
        ebayDraftRefByTab.current[tab] = {
          ...saved,
          draft: {
            ...draft,
            ...Object.fromEntries(Object.entries(listing).filter(([key, value]) => !draft[key as keyof EbayCreateFields] && value)),
            productEan: draft.productEan && draft.productEan !== controller.activeMainEan ? draft.productEan : (listing.productEan || draft.productEan),
          },
        };
        setEbayDraftVersionByTab((current) => ({ ...current, [tab]: (current[tab] ?? 0) + 1 }));
      })
      .catch((error: unknown) => {
        showToast(error instanceof Error ? error.message : "eBay category and aspects could not be loaded.", "error");
      });
  }, [activeDraftContextKey, activeEbayInitialFields, activeEbaySourceSnapshot, activeTab, activeTabMeta.account, controller.activeMainEan, showToast]);

  useEffect(() => {
    const kidNumber = controller.kidContext?.kidNumber.trim() || "";
    const kidId = controller.kidContext?.kidId;
    if (!activeReservationFamily || !kidNumber || !kidId) {
      return;
    }

    let active = true;
    void claimEanForKid({ kidId, kidNumber, reservationFamily: activeReservationFamily })
      .then(({ ean, errorText }) => {
        if (!active) return;
        if (!ean) {
          showToast(errorText || "Unable to reserve a marketplace EAN.", "error");
          return;
        }
        if (activeTabMeta.marketplace === "HOOD") {
          const current = hoodDraftRefByTab.current[activeTab]?.sourceKey === activeHoodSourceKey
            ? hoodDraftRefByTab.current[activeTab].draft
            : null;
          if (current) {
            hoodDraftRefByTab.current[activeTab] = {
              sourceKey: activeHoodSourceKey,
              draft: { ...current, ean },
            };
          }
        } else if (activeTabMeta.marketplace === "KAUFLAND") {
          const current = kauflandDraftRefByTab.current[activeTab]?.sourceKey === activeKauflandSourceKey
            ? kauflandDraftRefByTab.current[activeTab].draft
            : sourceKauflandDraft;
          kauflandDraftRefByTab.current[activeTab] = {
            sourceKey: activeKauflandSourceKey,
            sourceSnapshotKey: kauflandDraftRefByTab.current[activeTab]?.sourceSnapshotKey,
            draft: { ...current, ean },
          };
        }
        setReservedMarketplaceEans((current) =>
          current[activeReservationFamily] === ean
            ? current
            : { ...current, [activeReservationFamily]: ean },
        );
      })
      .catch(() => {
        if (active) showToast("Unable to reserve a marketplace EAN.", "error");
      });
    return () => {
      active = false;
    };
  }, [activeReservationFamily, activeDraftContextKey, controller.kidContext?.kidId, controller.kidContext?.kidNumber, showToast]);

  useEffect(() => {
    if (activeTab !== "jv" || !controller.sourceSnapshot?.rawPayload) {
      return;
    }
    if (jvDraftContextKeyRef.current === activeDraftContextKey) {
      return;
    }

    const jvFields = controller.sourceSnapshot?.rawPayload?.jv_fields;
    const contentByLanguage = Array.isArray((jvFields as { content_by_language?: unknown })?.content_by_language)
      ? ((jvFields as { content_by_language?: unknown[] }).content_by_language as unknown[])
      : [];

    const primaryRow = pickPrimaryJvContentRow(contentByLanguage);
    const nextJvFields = {
      name: String(primaryRow?.name || controller.sourceSnapshot.productName || ""),
      artikelnr: String((jvFields as { artikelnr?: unknown })?.artikelnr || controller.sourceSnapshot.ean || ""),
      price: String(controller.sourceSnapshot?.rawPayload?.price || controller.sourceSnapshot.price || ""),
      description: String(primaryRow?.description || controller.sourceSnapshot.description || ""),
      bezeichnung: String(primaryRow?.bezeichnung || ""),
      metaTitle: String(primaryRow?.meta_title || ""),
      metaDescription: String(primaryRow?.meta_description || ""),
      metaKeyword: String(primaryRow?.meta_keyword || ""),
      shortDescriptionReal: String(primaryRow?.short_description_real || ""),
      kurzbeschreibung: String(primaryRow?.kurzbeschreibung || ""),
      isActive: Number((jvFields as { inaktiv?: unknown })?.inaktiv ?? 0) !== 1,
      isSofort: Number((jvFields as { is_sofort?: unknown })?.is_sofort ?? 1) === 1,
    };
    jvDraftContextKeyRef.current = activeDraftContextKey;
    jvDraftRef.current = { ...nextJvFields, urlKey: buildUrlKeyFromName(nextJvFields.name), evp: computeEvpFromPrice(nextJvFields.price) };
    setJvName(nextJvFields.name);
    setJvArtikelnr(nextJvFields.artikelnr);
    setJvPrice(nextJvFields.price);
    setJvDescription(nextJvFields.description);
    setJvBezeichnung(nextJvFields.bezeichnung);
    setJvMetaTitle(nextJvFields.metaTitle);
    setJvMetaDescription(nextJvFields.metaDescription);
    setJvMetaKeyword(nextJvFields.metaKeyword);
    setJvShortDescriptionReal(nextJvFields.shortDescriptionReal);
    setJvKurzbeschreibung(nextJvFields.kurzbeschreibung);
    setJvIsActive(nextJvFields.isActive);
    setJvIsSofort(nextJvFields.isSofort);
  }, [activeDraftContextKey, activeTab, controller.sourceSnapshot]);

  useEffect(() => {
    setGalleryItems((current) => {
      if (activeTab !== "jv") {
        return current;
      }
      const localItems = current.filter((item) => item.isLocal);
      const removedIds = removedSourceGalleryItemIdsByTabRef.current.jv ?? new Set<string>();
      const remoteItems = sourceGalleryItems.filter((item) => !removedIds.has(item.id));
      return [...remoteItems, ...localItems];
    });
  }, [activeTab, sourceGalleryItems]);

  useEffect(() => {
    const firstImageId = galleryItems[0]?.id ?? "";
    setActiveGalleryImageId((current) => {
      if (current && galleryItems.some((item) => item.id === current)) {
        return current;
      }
      return firstImageId;
    });
  }, [galleryItems]);

  useEffect(() => {
    const firstImageId = tabGalleryItems[0]?.id ?? "";
    setActiveTabGalleryImageIdByTab((current) => {
      const currentImageId = current[activeTab] ?? "";
      const nextImageId =
        currentImageId && tabGalleryItems.some((item) => item.id === currentImageId)
          ? currentImageId
          : firstImageId;
      if ((current[activeTab] ?? "") === nextImageId) {
        return current;
      }
      return {
        ...current,
        [activeTab]: nextImageId,
      };
    });
  }, [activeTab, tabGalleryItems]);

  useEffect(() => {
    if (activeTab === "jv") {
      return;
    }
    setTabGalleryItemsByTab((current) => {
      const currentItems = current[activeTab] ?? [];
      const localItems = currentItems.filter((item) => item.isLocal);
      const removedIds = removedSourceGalleryItemIdsByTabRef.current[activeTab] ?? new Set<string>();
      return {
        ...current,
        [activeTab]: [
          ...activeTabSourceGalleryItems.filter((item) => !removedIds.has(item.id)),
          ...localItems,
        ],
      };
    });
  }, [activeTab, activeTabSourceGalleryItems]);


  useEffect(() => {
    if (activeTabMeta.sourceSite !== "JV" || jvRubricSelectionSourceKey === activeJvSourceKey) {
      return;
    }

    const sourceSiteKey = String(controller.sourceSnapshot?.siteKey || "").trim().toUpperCase();
    const sourceSite = JV_RUBRIC_SITE_TABS.find((site) => site.key === sourceSiteKey);
    if (!sourceSite) {
      return;
    }

    const selectedCategoryIds = sourceCategories.map((category) => category.category_id);
    const mainCategoryId =
      sourceCategories.find((category) => category.main_category)?.category_id ??
      selectedCategoryIds[0] ??
      null;

    setSelectedRubricIdsBySite((current) => ({
      ...current,
      [sourceSite.key]: new Set(selectedCategoryIds),
    }));
    setMainRubricIdBySite((current) => ({
      ...current,
      [sourceSite.key]: mainCategoryId,
    }));
    setRubricSiteKey(sourceSite.key);
    setJvRubricSelectionSourceKey(activeJvSourceKey);
  }, [
    activeJvSourceKey,
    activeTabMeta.sourceSite,
    controller.sourceSnapshot?.siteKey,
    jvRubricSelectionSourceKey,
    sourceCategories,
  ]);

  useEffect(() => {
    return () => {
      localObjectUrlsRef.current.forEach((url) => URL.revokeObjectURL(url));
      localObjectUrlsRef.current = [];
    };
  }, []);

  useEffect(() => {
    if (activeTab !== "main") {
      return;
    }
    setRubricSiteKey("JV_DE");
    setDeliverySiteKey("JV_DE");
  }, [activeTab]);



  useEffect(() => {
    const sourceDeliveryId = asIntegerOrUndefined(sourceJvFields.lieferzeitid);
    if (Object.keys(deliveryOptionsBySite).length === 0) {
      return;
    }

    setSelectedDeliveryIdsBySite((current) => {
      let changed = false;
      const next: SelectedDeliveryIdsBySite = { ...current };

      for (const site of JV_RUBRIC_SITE_TABS) {
        if ((current[site.key] ?? new Set<number>()).size > 0) {
          continue;
        }

        const options = deliveryOptionsBySite[site.key] ?? [];
        const preferred =
          options.find((option) => option.id === sourceDeliveryId) ??
          options.find((option) => option.is_default) ??
          options[0];

        if (!preferred) {
          continue;
        }

        next[site.key] = new Set<number>([preferred.id]);
        changed = true;
      }

      return changed ? next : current;
    });
  }, [deliveryOptionsBySite, sourceJvFields]);

  function handleGalleryUpload(files: FileList | null) {
    if (!files || files.length === 0) {
      return;
    }

    const nextItems = Array.from(files).map((file, index) => ({
      id: `local-${Date.now()}-${index}-${file.name}`,
      src: URL.createObjectURL(file),
      file,
      isLocal: true,
    }));
    nextItems.forEach((item) => localObjectUrlsRef.current.push(item.src));

    setGalleryItems((current) => [...current, ...nextItems]);
    setActiveGalleryImageId((current) => current || nextItems[0]?.id || "");
  }

  function handleDeleteGalleryItem(itemId: string) {
    setGalleryItems((current) => {
      const target = current.find((item) => item.id === itemId);
      if (target?.isLocal) {
        URL.revokeObjectURL(target.src);
        localObjectUrlsRef.current = localObjectUrlsRef.current.filter((url) => url !== target.src);
      } else if (target) {
        const removedIds = new Set(removedSourceGalleryItemIdsByTabRef.current.jv ?? []);
        removedIds.add(itemId);
        removedSourceGalleryItemIdsByTabRef.current = {
          ...removedSourceGalleryItemIdsByTabRef.current,
          jv: removedIds,
        };
      }
      return current.filter((item) => item.id !== itemId);
    });
  }

  function handleMoveGalleryItem(sourceItemId: string, targetItemId: string) {
    if (!sourceItemId || !targetItemId || sourceItemId === targetItemId) {
      return;
    }

    setGalleryItems((current) => {
      const sourceIndex = current.findIndex((item) => item.id === sourceItemId);
      const targetIndex = current.findIndex((item) => item.id === targetItemId);
      if (sourceIndex < 0 || targetIndex < 0) {
        return current;
      }

      const next = [...current];
      const [movedItem] = next.splice(sourceIndex, 1);
      next.splice(targetIndex, 0, movedItem);
      return next;
    });
  }

  function handleTabGalleryUpload(files: FileList | null) {
    if (!files || files.length === 0) {
      return;
    }

    const nextItems = Array.from(files).map((file, index) => ({
      id: `${activeTab}-local-${Date.now()}-${index}-${file.name}`,
      src: URL.createObjectURL(file),
      file,
      isLocal: true,
    }));
    if (activeTab === "main") {
      mainLocalImageFilesRef.current = [
        ...mainLocalImageFilesRef.current,
        ...nextItems.flatMap((item) => item.file instanceof File ? [item.file] : []),
      ];
    }
    nextItems.forEach((item) => localObjectUrlsRef.current.push(item.src));

    setTabGalleryItemsByTab((current) => ({
      ...current,
      [activeTab]: [...(current[activeTab] ?? []), ...nextItems],
    }));
    setActiveTabGalleryImageIdByTab((current) => ({
      ...current,
      [activeTab]: current[activeTab] || nextItems[0]?.id || "",
    }));
  }

  function getLocalImageFiles(items: GalleryItem[]): File[] {
    return items
      .flatMap((item) => item.isLocal && item.file instanceof File ? [item.file] : []);
  }

  function getActiveTabLocalImageFiles(): File[] {
    return getLocalImageFilesForTab(activeTab);
  }

  async function handleLoadEbaySourceProduct(ean: string) {
    setEbaySourceLoading(true);
    try {
      const [snapshot, listingResult] = await Promise.all([
        controller.loadSourceByEan(ean),
        fetchCreateProductEbayListingDetails(ean, activeTabMeta.account ?? "JV")
          .then((listing) => ({ listing, error: null }))
          .catch((error: unknown) => ({ listing: null, error })),
      ]);
      if (listingResult.error) {
        showToast(listingResult.error instanceof Error ? listingResult.error.message : "eBay listing details could not be loaded.", "error");
      }
      const listing = listingResult.listing;
      const current = ebayDraftRefByTab.current[activeTab]?.sourceKey === activeDraftContextKey
        ? ebayDraftRefByTab.current[activeTab].draft
        : activeEbayInitialFields;
      ebayDraftRefByTab.current[activeTab] = {
        sourceKey: activeDraftContextKey,
        draft: {
          ...current,
          ean: snapshot.ean,
          title: snapshot.productName,
          description: snapshot.description || current.description,
          price: snapshot.price,
          categoryId: current.categoryId || listing?.categoryId || "",
          aspectsText: current.aspectsText || listing?.aspectsText || "",
          ...Object.fromEntries(Object.entries(listing ?? {}).filter(([key, value]) => key !== "categoryId" && key !== "aspectsText" && !current[key as keyof EbayCreateFields] && value)),
          productEan: current.productEan && current.productEan !== ean ? current.productEan : (listing?.productEan || (/^\d{13}$/.test(snapshot.ean) ? snapshot.ean : current.productEan)),
        },
      };
      setEbayDraftVersionByTab((currentVersions) => ({
        ...currentVersions,
        [activeTab]: (currentVersions[activeTab] ?? 0) + 1,
      }));
    } finally {
      setEbaySourceLoading(false);
    }
  }

  function getLocalImageFilesForTab(tab: CreateProductTab): File[] {
    if (tab === "main") {
      return mainLocalImageFilesRef.current;
    }
    const items = tab === "jv"
      ? galleryItems
      : tabGalleryItemsByTab[tab] ?? [];
    return getLocalImageFiles(items);
  }

  function handleDeleteTabGalleryItem(itemId: string) {
    setTabGalleryItemsByTab((current) => {
      const currentItems = current[activeTab] ?? [];
      const target = currentItems.find((item) => item.id === itemId);
      if (activeTab === "main" && target?.file instanceof File) {
        mainLocalImageFilesRef.current = mainLocalImageFilesRef.current.filter((file) => file !== target.file);
      }
      if (target?.isLocal) {
        URL.revokeObjectURL(target.src);
        localObjectUrlsRef.current = localObjectUrlsRef.current.filter((url) => url !== target.src);
      } else if (target) {
        const removedIds = new Set(removedSourceGalleryItemIdsByTabRef.current[activeTab] ?? []);
        removedIds.add(itemId);
        removedSourceGalleryItemIdsByTabRef.current = {
          ...removedSourceGalleryItemIdsByTabRef.current,
          [activeTab]: removedIds,
        };
      }
      return {
        ...current,
        [activeTab]: currentItems.filter((item) => item.id !== itemId),
      };
    });
  }

  function handleMoveTabGalleryItem(sourceItemId: string, targetItemId: string) {
    if (!sourceItemId || !targetItemId || sourceItemId === targetItemId) {
      return;
    }

    setTabGalleryItemsByTab((current) => {
      const currentItems = current[activeTab] ?? [];
      const sourceIndex = currentItems.findIndex((item) => item.id === sourceItemId);
      const targetIndex = currentItems.findIndex((item) => item.id === targetItemId);
      if (sourceIndex < 0 || targetIndex < 0) {
        return current;
      }

      const next = [...currentItems];
      const [movedItem] = next.splice(sourceIndex, 1);
      next.splice(targetIndex, 0, movedItem);
      return {
        ...current,
        [activeTab]: next,
      };
    });
  }

  function toggleSelectedRubric(rubricId: number) {
    setSelectedRubricIdsBySite((current) => {
      const currentSet = current[rubricSiteKey] ?? new Set<number>();
      const next = new Set(currentSet);
      if (next.has(rubricId)) {
        next.delete(rubricId);
      } else {
        next.add(rubricId);
      }
      return {
        ...current,
        [rubricSiteKey]: next,
      };
    });
    setMainRubricIdBySite((current) => {
      if ((current[rubricSiteKey] ?? null) !== rubricId || selectedRubricIds.has(rubricId)) {
        if (selectedRubricIds.has(rubricId)) {
          return {
            ...current,
            [rubricSiteKey]: null,
          };
        }
      }
      return current;
    });
  }

  function toggleMainRubric(rubricId: number) {
    setMainRubricIdBySite((current) => ({
      ...current,
      [rubricSiteKey]: current[rubricSiteKey] === rubricId ? null : rubricId,
    }));
  }



  function toggleSelectedDelivery(deliveryId: number) {
    setSelectedDeliveryIdsBySite((current) => {
      const currentSet = current[deliverySiteKey] ?? new Set<number>();
      const next = currentSet.has(deliveryId) ? new Set<number>() : new Set<number>([deliveryId]);
      return {
        ...current,
        [deliverySiteKey]: next,
      };
    });
  }

  async function uploadGalleryForSite(siteKey: (typeof JV_RUBRIC_SITE_TABS)[number]["key"], ean: string, jvFields: JvCreateProductFields) {
    if (galleryItems.length === 0) {
      return {
        image: undefined,
        images: [] as Array<{ image: string; sort_order: number }>,
      };
    }

    // cosmoshop serves the gallery from a folder named after the artikelnr (the
    // media key), so the gallery files must land there. Use the same value that
    // buildPayloadForSite writes as the article's artikelnr.
    const artikelnr = (jvFields.artikelnr || ean).trim();

    const uploadOne = async (index: number, item: (typeof galleryItems)[number]): Promise<string> => {
      // Any non-local (marketplace source) image must be relayed through the backend, which
      // downloads it server-side. Fetching it in the browser fails CORS — the source domains
      // (e.g. jvmoebel.de) don't send Access-Control-Allow-Origin. resolveGallerySourceUrl
      // returns the http(s) src directly, or rebuilds it from the source path.
      if (!item.isLocal) {
        const sourceUrl = resolveGallerySourceUrl(item, controller.sourceSnapshot?.siteKey || "");
        if (!sourceUrl) {
          throw new Error(
            t.createProductMissingSourceImageUrl
              .replace("{site}", siteKey)
              .replace("{index}", String(index + 1))
          );
        }
        const { response, payload } = await xljvUploadImages({
          site: "JV",
          siteKey,
          ean,
          artikelnr,
          files: [],
          sourceUrls: [sourceUrl],
          imageRole: index === 0 ? "main" : "additional",
        });

        const uploadedImage = asTrimmedString(payload.image);
        const uploadedList = Array.isArray(payload.uploaded_image_urls)
          ? payload.uploaded_image_urls.map((value) => asTrimmedString(value)).filter(Boolean)
          : [];
        const uploadedPath = uploadedImage || uploadedList[0] || "";
        if (!response.ok || !uploadedPath) {
          throw new Error(
            asTrimmedString(payload.detail) ||
              t.createProductImageRelayUploadFailed
                .replace("{site}", siteKey)
                .replace("{index}", String(index + 1))
                .replace("{status}", String(response.status))
          );
        }
        return uploadedPath;
      }

      const file = await galleryItemToFile(item, index, t);
      const { response, payload } = await xljvUploadImages({
        site: "JV",
        siteKey,
        ean,
        artikelnr,
        files: [file],
        imageRole: index === 0 ? "main" : "additional",
      });

      const uploadedImage = asTrimmedString(payload.image);
      const uploadedList = Array.isArray(payload.uploaded_image_urls)
        ? payload.uploaded_image_urls.map((value) => asTrimmedString(value)).filter(Boolean)
        : [];
      const uploadedPath = uploadedImage || uploadedList[0] || "";

      if (!response.ok || !uploadedPath) {
        throw new Error(
          asTrimmedString(payload.detail) ||
            t.createProductImageUploadFailed
              .replace("{site}", siteKey)
              .replace("{index}", String(index + 1))
              .replace("{status}", String(response.status))
        );
      }

      return uploadedPath;
    };

    // Upload a site's photos with bounded concurrency. Each photo hits the same site FTP
    // host (and itself fans out to a few sequential STOR connections), so cap parallelism to
    // avoid overwhelming the server. Results are written back by index to preserve order
    // (index 0 = main image, the rest = ordered gallery).
    const IMAGE_UPLOAD_CONCURRENCY = 4;
    const uploadedPaths: string[] = new Array(galleryItems.length);
    let cursor = 0;
    const runWorker = async () => {
      for (let index = cursor++; index < galleryItems.length; index = cursor++) {
        uploadedPaths[index] = await uploadOne(index, galleryItems[index]);
      }
    };
    const workerCount = Math.min(IMAGE_UPLOAD_CONCURRENCY, galleryItems.length);
    await Promise.all(Array.from({ length: workerCount }, () => runWorker()));

    return {
      image: uploadedPaths[0] || undefined,
      images: uploadedPaths.slice(1).map((image, index) => ({
        image,
        sort_order: index,
      })),
    };
  }

  function buildPayloadForSite(
    siteKey: (typeof JV_RUBRIC_SITE_TABS)[number]["key"],
    uploadedGallery: { image?: string; images: Array<{ image: string; sort_order: number }> },
    jvFields: JvCreateProductFields,
  ): JvCreateAndPushPayload {
    const ean = asTrimmedString(
      jvFields.artikelnr || controller.kidContext?.mainEanJv || controller.sourceSnapshot?.ean || sourcePayload.ean,
    );
    const price = normalizeDecimalPrice(jvFields.price || asTrimmedString(sourcePayload.price));
    const { rubricIds: selectedRubrics, mainRubricId: mainRubric, deliveryIds } =
      getEffectiveJvPublishingSelections(siteKey);
    const selectedDeliveryId = deliveryIds[0];
    const orderedRubrics = selectedRubrics.slice().sort((left, right) => {
      if (left === mainRubric) return -1;
      if (right === mainRubric) return 1;
      return 0;
    });

    return {
      ean,
      source_model: (jvFields.artikelnr || ean).trim(),
      source_sku: asTrimmedString(sourcePayload.source_sku ?? sourceJvFields.jfsku),
      source_ean_field: asTrimmedString(sourcePayload.source_ean_field ?? sourceJvFields.ean ?? ean),
      price,
      quantity: 1,
      status: jvFields.isActive ?? true,
      manufacturer_id: asIntegerOrUndefined(sourcePayload.manufacturer_id),
      stock_status_id: asIntegerOrUndefined(sourcePayload.stock_status_id),
      tax_class_id: asIntegerOrUndefined(sourcePayload.tax_class_id),
      image: uploadedGallery.image,
      date_available: asTrimmedString(sourcePayload.date_available) || undefined,
      categories: orderedRubrics.map((categoryId) => ({
        category_id: categoryId,
        main_category: categoryId === mainRubric,
      })),
      stores: normalizeStores(sourcePayload.stores),
      images: uploadedGallery.images,
      specials: normalizeSpecials(sourcePayload.specials),
      translate_texts: siteKey === "JV_CO_UK",
      translation_source_language: "de",
      convert_currency: siteKey === "JV_CH" || siteKey === "JV_CO_UK",
      source_currency: "EUR",
      locale_by_site_key: {
        [siteKey]: siteKey === "JV_CO_UK" ? "en" : "de",
      },
      jv_fields: {
        artikelnr: (jvFields.artikelnr || ean).trim(),
        jfsku: asTrimmedString(sourceJvFields.jfsku),
        inaktiv: (jvFields.isActive ?? true) ? 0 : 1,
        ean,
        urlkey: buildUrlKeyFromName(jvFields.name) || undefined,
        mwstid: asTrimmedString(sourceJvFields.mwstid) || "3",
        lieferzeitid: selectedDeliveryId,
        lieferzeit: selectedDeliveryId,
        lieferzeit_id: selectedDeliveryId,
        einheitid: asTrimmedString(sourceJvFields.einheitid) || "6",
        grundeinheit: asTrimmedString(sourceJvFields.grundeinheit) || "6",
        vpe: "1",
        is_sofort: (jvFields.isSofort ?? true) ? 1 : 0,
        preisbasis: asTrimmedString(sourceJvFields.preisbasis) || "brutto",
        preisfilter: asTrimmedString(sourceJvFields.preisfilter) || "default",
        content_by_language: [
            {
            language_code: "de",
            name: jvFields.name.trim(),
            description: jvFields.description,
            bezeichnung: jvFields.bezeichnung,
            meta_title: jvFields.metaTitle,
            meta_description: jvFields.metaDescription,
            meta_keyword: jvFields.metaKeyword,
            keywords: jvFields.metaKeyword,
            short_description_real: jvFields.shortDescriptionReal,
            kurzbeschreibung: jvFields.kurzbeschreibung,
          },
        ],
      },
    };
  }

  async function handleSendToAllJvSites(targetSiteKeys = JV_RUBRIC_SITE_TABS.map((site) => site.key)) {
    const jvFields = jvDraftRef.current;
    const ean = asTrimmedString(
      jvFields.artikelnr || controller.kidContext?.mainEanJv || controller.sourceSnapshot?.ean || sourcePayload.ean,
    );
    if (!jvFields.name.trim()) {
      showToast(t.createProductNameRequiredBeforeSend, "error");
      return;
    }
    if (!jvFields.artikelnr.trim()) {
      showToast(t.createProductArtikelnrRequiredBeforeSend, "error");
      return;
    }

    const validationErrors: string[] = [];
    const targetSites = JV_RUBRIC_SITE_TABS.filter((site) => targetSiteKeys.includes(site.key));
    if (targetSites.some((site) => optedInShopwareStageSite(site.key))) {
      showToast("Use the Shopware Stage workbench for those JV storefronts. No legacy FTP upload or job was started.", "error");
      return;
    }

    for (const site of targetSites) {
      const {
        rubricIds: selectedRubrics,
        mainRubricId: mainRubric,
        deliveryIds: selectedDelivery,
      } = getEffectiveJvPublishingSelections(site.key);

      if (selectedRubrics.length === 0) {
        validationErrors.push(t.createProductSelectAtLeastOneRubric.replace("{site}", site.label));
      }
      if (!mainRubric || !selectedRubrics.includes(mainRubric)) {
        validationErrors.push(t.createProductSelectMainRubric.replace("{site}", site.label));
      }
      if (selectedDelivery.length !== 1) {
        validationErrors.push(t.createProductSelectExactlyOneDelivery.replace("{site}", site.label));
      }
    }

    if (validationErrors.length > 0) {
      const message = validationErrors.join(" ");
      setSendAllSitesStatus(message);
      showToast(message, "error");
      return;
    }

    if (!window.confirm(t.createProductConfirmJvCreate.replace("{ean}", ean))) {
      return;
    }

    setSendAllSitesLoading(true);
    setSendAllSitesStatus(t.createProductQueueingJvJob);
    showToast(
      t.createProductJvQueuedToast,
      "info"
    );

    // Upload galleries + build the per-site payloads on click, then hand the
    // slow create-and-push work to a server-side job (run by the JV batch
    // worker) so it survives page reloads and the user can keep working.
    await (async () => {
      try {
        if (isMountedRef.current) {
          setSendAllSitesStatus(t.createProductUploadingImagesForSites.replace("{count}", String(targetSites.length)));
        }
        // Upload every site's gallery concurrently — one "worker" per site. Each JV site
        // is a separate FTP host, so parallel uploads hit different servers and don't
        // contend. Promise.all preserves order and fails fast on the first error, matching
        // the previous sequential behaviour.
        const sites: Array<{
          site: string;
          site_key: string;
          domain?: string;
          payload: Record<string, unknown>;
        }> = await Promise.all(
          targetSites.map(async (site) => {
            const uploadedGallery = await uploadGalleryForSite(site.key, ean, jvFields);
            const payload = buildPayloadForSite(site.key, uploadedGallery, jvFields);
            return {
              site: "JV",
              site_key: site.key,
              domain: JV_PUBLIC_BASE_BY_SITE_KEY[site.key] ?? "",
              payload: payload as unknown as Record<string, unknown>,
            };
          })
        );

        const { response, payload: responsePayload } = await xljvEnqueueCreateJob({
          ean,
          name: jvFields.name.trim(),
          sites,
        });

        if (!response.ok) {
          const message = feedback.report({ status: response.status, payload: responsePayload },
            t.createProductFailedQueueJob.replace("{status}", String(response.status)));
          if (isMountedRef.current) {
            setSendAllSitesStatus(message);
            setSendAllSitesLoading(false);
          }
          showToast(message, "error");
          return;
        }

        const job = (responsePayload.job ?? {}) as JvBatchJobStatus;
        const jobId = Number(job.id);
        if (!Number.isFinite(jobId)) {
          const message = t.createProductQueueAcceptedNoJobId;
          if (isMountedRef.current) {
            setSendAllSitesStatus(message);
            setSendAllSitesLoading(false);
          }
          showToast(message, "error");
          return;
        }

        if (isMountedRef.current) {
          setSendAllSitesStatus(
            t.createProductJvJobQueuedBackground
              .replace("{jobId}", String(jobId))
              .replace("{count}", String(targetSites.length))
          );
        }
        if (isMountedRef.current) {
          setSendAllSitesLoading(false);
        }
      } catch (error) {
        const message = feedback.report(error, t.createProductJvBackgroundFailed);
        if (isMountedRef.current) {
          setSendAllSitesStatus(message);
          setSendAllSitesLoading(false);
        }
        showToast(message, "error");
      }
    })();
  }

  function renderRubricTree(nodes: RubricTreeNode[], level = 0): ReactNode[] {
    return nodes.flatMap((node) => {
      const label = String(
        node.name || t.createProductRubricLabel.replace("{id}", String(node.id || ""))
      ).trim();
      const children = Array.isArray(node.children) ? node.children : [];
      const isExpanded = expandedRubricIds.has(node.id);
      const hasChildren = children.length > 0;
      const isSelected = selectedRubricIds.has(node.id);
      const isMain = mainRubricId === node.id;

      return [
        <div
          key={`${level}-${node.id}`}
          className="flex items-center gap-2 rounded-[var(--radius-control)] px-2 py-1.5 text-sm text-foreground"
        >
          <div className="flex w-10 shrink-0 items-center gap-1">
            <input
              type="checkbox"
              checked={isSelected}
              onChange={() => toggleSelectedRubric(node.id)}
              className="size-4 rounded-[4px] border border-[#cfd8e3] bg-white accent-[#1677ff]"
            />
            <input
              type="checkbox"
              checked={isMain}
              onChange={() => toggleMainRubric(node.id)}
              disabled={!isSelected}
              className="size-4 rounded-[4px] border border-[#cfd8e3] bg-white accent-[#1677ff] disabled:cursor-not-allowed disabled:opacity-40"
              aria-label={t.createProductMainRubricAria.replace("{label}", label)}
            />
          </div>
          <div
            className="flex min-w-0 items-center gap-2"
            style={{ paddingLeft: `${level * 18 + 8}px` }}
          >
            {hasChildren ? (
              <button
                type="button"
                onClick={() =>
                  setExpandedRubricIdsBySite((current) => {
                    const currentSet = current[rubricSiteKey] ?? new Set<number>();
                    const next = new Set(currentSet);
                    if (next.has(node.id)) {
                      next.delete(node.id);
                    } else {
                      next.add(node.id);
                    }
                    return {
                      ...current,
                      [rubricSiteKey]: next,
                    };
                  })
                }
                className="flex size-5 shrink-0 items-center justify-center rounded-[var(--radius-pill)] border border-border/70 bg-background text-xs text-muted-foreground transition hover:text-foreground"
                aria-label={
                  isExpanded
                    ? t.createProductCollapseRubricAria.replace("{label}", label)
                    : t.createProductExpandRubricAria.replace("{label}", label)
                }
              >
                {isExpanded ? "-" : "+"}
              </button>
            ) : (
              <span className="inline-block size-5 shrink-0" />
            )}
            <span className="min-w-0">{label}</span>
          </div>
        </div>,
        ...(hasChildren && isExpanded ? renderRubricTree(children, level + 1) : []),
      ];
    });
  }


  function submitKauflandCreate(siteIds: string[], kauflandTab: CreateProductTab, draft: KauflandCreateProductDraft) {
    return controller.handleCreateProduct({}, siteIds, {
      kauflandDescription: draft.description,
      kauflandShortDescription: draft.shortDescription,
      kauflandTitle: draft.title,
      kauflandEan: draft.ean,
      kauflandPrice: draft.price,
      kauflandImageUrls: (tabGalleryItemsByTab[kauflandTab] ?? []).filter((item) => !item.isLocal).map((item) => item.src),
      kauflandFields: buildKauflandFieldsFromDraft(draft.product),
      kauflandOverrides: {
        ...sanitizeKauflandDraftProduct(draft.product),
        title: draft.title,
        ean: draft.ean,
        price: draft.price,
      },
    }, getLocalImageFilesForTab(kauflandTab));
  }

  async function submitOttoCreate(
    siteIds: string[],
    ottoTab: OttoCreateProductTab = activeTabMeta.account === "XL" ? "otto_xl" : "otto_jv",
  ) {
    const profile: OttoProfile = ottoTab === "otto_xl" ? "xl" : "jv";
    const draftSnapshot = ottoDraftRefByTab.current[ottoTab]?.sourceKey === activeDraftContextKey
      ? ottoDraftRefByTab.current[ottoTab]
      : undefined;
    const reservedEan = reservedMarketplaceEans[profile] ?? "";
    const fallbackEan = reservedEan || (
      profile === "xl"
        ? activeXlDescriptionFields.ean
        : String(controller.sourceSnapshot?.ean || "")
    );
    const draft = draftSnapshot?.draft ?? applyReservedOttoIdentity(buildOttoDraft(ottoProductsByProfile[profile] ?? {}, {
      ...EMPTY_OTTO_CREATE_PRODUCT_DRAFT,
      productLine: profile === "xl" ? activeXlDescriptionFields.name : jvName,
      ean: fallbackEan,
      sku: fallbackEan,
      productReference: profile === "xl"
        ? activeXlDescriptionFields.ean
        : String(controller.sourceSnapshot?.ean || ""),
      category: ottoCategoryNameByTab[ottoTab] ?? "",
    }), reservedEan);
    const ottoGalleryItems = tabGalleryItemsByTab[ottoTab] ?? EMPTY_GALLERY_ITEMS;
    const imageUrls = ottoGalleryItems.map((item) => item.src.trim()).filter(Boolean);
    const identityEan = draft.ean.trim();
    const sku = draft.sku.trim();
    const productReference = draft.productReference.trim();
    const rejectField = (field: string, message: string) => {
      showToast(feedback.report({ field_errors: { [field]: message } }, "", ottoTab), "error");
    };
    if (!sku) {
      rejectField("sku", "Enter a SKU for OTTO.");
      return;
    }
    if (!productReference) {
      rejectField("productReference", "Enter a product reference for OTTO.");
      return;
    }
    if (!isOttoProductLineValid(draft.productLine)) {
      rejectField("productLine", "OTTO product line must contain at most 70 characters.");
      return;
    }
    const ean = identityEan;
    const price = parseOttoPrice(draft.price.trim() || controller.price.trim());
    if (price === null) {
      rejectField("price", t.validationPriceNumeric);
      return;
    }
    const quantity = Number(draft.quantity);
    if (!Number.isInteger(quantity) || quantity < 1) {
      rejectField("quantity", "Enter a positive whole quantity for OTTO.");
      return;
    }
    const deliveryTime = Number(draft.deliveryTime);
    if (!Number.isInteger(deliveryTime) || deliveryTime < 1) {
      rejectField("deliveryTime", "Enter a delivery time in whole days for OTTO.");
      return;
    }
    const shippingProfileId = draft.shippingProfileId?.trim() ?? "";
    if (!shippingProfileId) {
      rejectField("shippingProfileId", "Select a shipping profile for OTTO.");
      return;
    }
    const categoryId = ottoCategoryByTab[ottoTab];
    if (!categoryId) {
      rejectField("category", "Select an OTTO category before creating the product.");
      return;
    }
    const productAttributes = readOttoProductAttributes(ottoProductsByProfile[profile]);
    let attributeDraft: OttoCreateProductDraft;
    try {
      const categoryAttributes = await fetchOttoCategoryAttributes(categoryId, profile);
      attributeDraft = applyOttoDefaultAttributes(draft, productAttributes, categoryAttributes);
    } catch (error) {
      rejectField("category", error instanceof Error ? error.message : "OTTO category attributes could not be loaded.");
      return;
    }
    const attributes = deduplicateOttoAttributes(
      buildOttoPayloadAttributes({
        productAttributes,
        additionalAttributes: attributeDraft.additionalAttributes,
        attributeOverrides: attributeDraft.attributeOverrides,
        attributeNames: attributeDraft.attributeNames,
        removedAttributeIds: attributeDraft.removedAttributeIds,
      }),
    );
    return controller.handleCreateProduct({}, siteIds, {
      ottoEan: ean,
      ottoTitle: draft.productLine.trim(),
      ottoPrice: String(price),
      ottoImageUrls: imageUrls,
      ottoPayload: {
        productReference,
        sku,
        ean,
        quantity,
        shippingProfileId,
        productDescription: {
          category: draft.category.trim(),
          productLine: draft.productLine.trim(),
          description: draft.description.trim(),
          bulletPoints: draft.bulletPoints.map((value) => value.trim()).filter(Boolean),
          attributes,
        },
        mediaAssets: imageUrls.map((location) => ({
          type: "IMAGE",
          location,
          filename: location.split("/").pop() || productReference,
        })),
        pricing: { standardPrice: { amount: price, currency: "EUR" }, vat: "FULL" },
        delivery: { type: "PARCEL", deliveryTime },
        order: { maxOrderQuantity: 1 },
        compliance: { productSafety: {} },
      },
    }, getLocalImageFilesForTab(ottoTab));
  }

  function openPublishSitesDialog() {
    if (publishingBatchRef.current || primaryActionLoading) return;
    setTemuCandidate(null);
    setSelectedTemu(false);
    setTemuTileStatus("checking");
    setSelectedPublishSiteIds(
      new Set(
        activeTab === "jv"
          ? Object.keys(JV_SITE_KEY_BY_MARKETPLACE_SITE_ID)
          : activeTab === "xl"
            ? XL_MARKETPLACE_SITE_IDS
            : isEbayMarketplace ? activeMarketplaceSiteIds : [],
      ),
    );
    setIsPublishSitesDialogOpen(true);
  }

  async function confirmPublishSites() {
    if (publishingBatchRef.current || primaryActionLoading) return;
    const currentTemu = selectedTemu && activeTab === "jv" ? temuDraftHandle.current?.capture() : null;
    if (selectedTemu && (!temuCandidate || Date.now() >= temuCandidate.expires
        || !currentTemu || JSON.stringify(currentTemu) !== JSON.stringify(temuCandidate.value))) {
      setTemuCandidate(null);
      setSelectedTemu(false);
      showToast("TEMU: reopen publishing after rechecking the draft.", "error");
      return;
    }
    const selectedEbaySites = allMarketplaceSites.filter((site) => site.family === "EBAY" && selectedPublishSiteIds.has(site.id));
    const ebayPublications = selectedEbaySites.map((site) => {
      const tab = `ebay_${site.kind.toLowerCase()}` as CreateProductTab;
      const snapshot = ebayDraftRefByTab.current[tab];
      return { site, tab, draft: snapshot?.sourceKey === activeDraftContextKey ? snapshot.draft : undefined };
    });
    const missingEbayDraft = ebayPublications.find((publication) => !publication.draft);
    if (missingEbayDraft) {
      showToast(`Open ${missingEbayDraft.site.name} and complete its product and seller settings before publishing.`, "error");
      return;
    }
    const selectedJvSiteKeys = Array.from(selectedPublishSiteIds)
      .map((siteId) => JV_SITE_KEY_BY_MARKETPLACE_SITE_ID[siteId as keyof typeof JV_SITE_KEY_BY_MARKETPLACE_SITE_ID])
      .filter((siteKey): siteKey is (typeof JV_RUBRIC_SITE_TABS)[number]["key"] => Boolean(siteKey));
    const selectedNonJvSiteIds = Array.from(selectedPublishSiteIds).filter(
      (siteId) => !(siteId in JV_SITE_KEY_BY_MARKETPLACE_SITE_ID) && !selectedEbaySites.some((site) => site.id === siteId),
    );
    if (selectedJvSiteKeys.length === 0 && selectedNonJvSiteIds.length === 0 && selectedEbaySites.length === 0 && !currentTemu) {
      showToast("Выберите хотя бы один сайт для публикации.", "error");
      return;
    }

    const tasks: Array<() => Promise<unknown> | void> = [];
    if (ebayPublications.length > 0) {
      tasks.push(async () => {
        for (const { site, tab, draft } of ebayPublications) {
          if (!draft) continue;
          await controller.handleCreateProduct({}, [site.id], {
            ebayFields: draft,
            ebayImageUrls: (tabGalleryItemsByTab[tab] ?? []).filter((item) => !item.isLocal).map((item) => item.src),
          }, getLocalImageFilesForTab(tab));
        }
      });
    }
    if (selectedJvSiteKeys.length > 0) {
      tasks.push(() => handleSendToAllJvSites(selectedJvSiteKeys));
    }
    const requireDraft = (available: boolean, label: string) => {
      if (available) return true;
      showToast(`Open ${label} and complete its draft before publishing.`, "error");
      return false;
    };
    const selectedXlSiteIds = selectedNonJvSiteIds.filter((id) => XL_MARKETPLACE_SITE_IDS.includes(id));
    if (selectedXlSiteIds.length > 0) {
      const snapshot = xlDraftRefByTab.current.xl;
      const draft = snapshot?.sourceKey === activeDraftContextKey ? snapshot.draft : activeTab === "xl" ? activeXlInitialDraft : undefined;
      if (!requireDraft(Boolean(draft), "XL") || !draft) return;
      const selections = xlPublishingSelectionsRef.current;
      const categoriesBySite = Object.fromEntries(Object.entries(selections.rubricIdsBySite).map(([key, ids]) => [key, ids.map((category_id) => ({ category_id, main_category: category_id === (selections.mainRubricIdBySite[key as keyof typeof selections.mainRubricIdBySite] ?? ids[0]) }))]));
      const manufacturerBySite = Object.fromEntries(Object.entries(selections.deliveryIdsBySite).filter(([, ids]) => ids.length === 1).map(([key, ids]) => [key, ids[0]]));
      tasks.push(() => controller.handleCreateProductForXlDefaultSite(draft, getLocalImageFilesForTab("xl"), {
        siteKeys: selectedXlSiteIds.map((id) => id.toUpperCase()), categoriesBySite, manufacturerBySite,
        imageUrls: (tabGalleryItemsByTab.xl ?? []).filter((item) => !item.isLocal).map((item) => item.src),
        sourceCurrency: snapshot?.sourceCurrency ?? (activeTab === "xl" && controller.sourceSnapshot?.siteKey === "XLMOEBEL_CH" ? "CHF" : "EUR"),
      }));
    }
    for (const siteId of selectedNonJvSiteIds.filter((id) => !XL_MARKETPLACE_SITE_IDS.includes(id))) {
      const site = allMarketplaceSites.find((candidate) => candidate.id === siteId);
      if (!site) return;
      const tab = `${site.family.toLowerCase()}_${site.kind.toLowerCase()}` as CreateProductTab;
      if (site.family === "OTTO") {
        const snapshot = ottoDraftRefByTab.current[tab];
        if (!requireDraft(snapshot?.sourceKey === activeDraftContextKey, site.name)) return;
        tasks.push(() => submitOttoCreate([site.id], tab as OttoCreateProductTab));
      }
      if (site.family === "HOOD") {
        const sourceKey = `${activeDraftContextKey}:HOOD_${site.kind}`;
        const snapshot = hoodDraftRefByTab.current[tab];
        const draft = activeTab === tab && hoodPublishDraftRef.current?.draftKey === `${activeHoodDraftKey}:${activeReservedMarketplaceEan}`
          ? hoodPublishDraftRef.current.draft
          : snapshot?.sourceKey === sourceKey ? snapshot.draft : activeTab === tab ? activeHoodInitialDraft : undefined;
        if (!requireDraft(Boolean(draft), site.name) || !draft) return;
        tasks.push(() => controller.handleCreateProductForHoodSiteIds([site.id], {
          name: draft.name,
          ean: draft.ean,
          price: draft.price,
          imageUrls: (tabGalleryItemsByTab[tab] ?? []).filter((item) => !item.isLocal).map((item) => item.src),
          fields: {
            description: draft.description,
            quantity: draft.quantity,
            condition: draft.condition,
            itemMode: draft.itemMode,
            itemNumber: draft.itemNumber,
            productPropertiesText: snapshot?.sourceKey === sourceKey
              ? snapshot.draft.productPropertiesText
              : draft.productPropertiesText,
          },
        }, getLocalImageFilesForTab(tab)));
      }
      if (site.family === "KAUFLAND") {
        const snapshot = kauflandDraftRefByTab.current[tab];
        const draft = snapshot?.sourceKey === activeDraftContextKey ? snapshot.draft : activeTab === tab ? sourceKauflandDraft : undefined;
        if (!requireDraft(Boolean(draft), site.name) || !draft) return;
        tasks.push(() => submitKauflandCreate([site.id], tab, draft));
      }
    }
    if (currentTemu) {
      tasks.push(async () => {
        try {
          const reply = await submitTemuV16PendingIntake(
            currentTemu.kidId, currentTemu.sourceEan, currentTemu.categorySchemaVersion, currentTemu.draft);
          if (!Number.isSafeInteger(reply.local_source_revision) || reply.local_source_revision < 1
              || !/^\d{13}$/.test(reply.temu_ean)) throw new Error("pending result unverified");
          showToast("TEMU: заявка сохранена в WareHub, не опубликована.", "success");
        } catch {
          showToast("TEMU: приём не подтверждён. Проверьте статус перед повтором.", "error");
        }
      });
    }
    publishingBatchRef.current = true;
    setPublishingBatch(true);
    setIsPublishSitesDialogOpen(false);
    try {
      const results = await Promise.allSettled(tasks.map((task) => Promise.resolve().then(task)));
      for (const result of results) {
        if (result.status === "rejected") showToast(feedback.report(result.reason), "error");
      }
    } finally {
      publishingBatchRef.current = false;
      setPublishingBatch(false);
    }
  }

  const temuflowKidId = controller.kidContext?.kidId === requestedKidId ? requestedKidId : null;

  return (
    <AppShell
      title={t.createProduct}
      subtitle={t.createProduct}
    >
      <div className="mb-4">
        <Link href={sofortListReturnHref} className={buttonVariants({ variant: "outline" })}>
          {t.back}: {t.navSofortList}
        </Link>
      </div>
      <MarketplaceFormFeedback failure={feedback.failure} clear={feedback.clear}>
      <div className="rounded-[var(--radius-card)] border border-border/70 bg-card p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap gap-2">
            {PAGE_TABS.map((tab) => {
              const isActive = tab === activeTab;
              const discovery = getSourceDiscoveryForTab(
                tab,
                controller.sourceDiscoveryBySiteKey,
                ottoProductsByProfile,
                ottoSearchErrors,
                ottoSearchLoading,
              );
              const marker = getDiscoveryTabMarker(discovery);

              return (
                <button
                  key={tab}
                  type="button"
                  onClick={() => setActiveTab(tab)}
                  aria-pressed={isActive}
                  className={[
                    "h-10 min-w-[110px] rounded-[var(--radius-control)] border px-4 text-xs font-semibold uppercase tracking-normal shadow-sm transition-colors hover:border-primary/35 hover:bg-primary/5",
                    getDiscoveryTabClass(discovery),
                    isActive ? "ring-2 ring-primary/30" : "",
                  ].join(" ")}
                >
                  {getCreateProductTabLabel(tab, t)}{marker ? ` ${marker}` : ""}
                </button>
              );
            })}
          </div>

          {activeTab !== "temu_jv" && <div className="flex min-h-10 items-center justify-end gap-3">
            {!newShopwareJvTab && <CreateProductEanPoolPanel />}
            <button
              type="button"
              onClick={openPublishSitesDialog}
              disabled={primaryActionLoading || !canCreateProduct || newShopwareJvTab}
              className="flex min-h-10 items-center justify-center rounded-[var(--radius-control)] bg-primary px-4 py-2 text-sm font-semibold uppercase tracking-[0.08em] text-primary-foreground transition hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-60"
              title={
                activeTab === "jv"
                  ? t.createProductOnJvSites
                  : t.createProductOnAllSelectedSites
              }
            >
              {primaryActionLabel}
            </button>
            {isLoading ? (
              <div
                className="size-5 animate-spin rounded-full border-2 border-primary/25 border-t-primary"
                aria-label={t.createProductLoadingSourceData}
              />
            ) : null}
          </div>}
        </div>

        <div hidden={activeTab !== "temu_jv"}>
          <TemuJvCreatePanel key={temuflowKidId ?? "no-kid"} kidId={temuflowKidId} active={activeTab === "temu_jv"}
            chooserOpen={isPublishSitesDialogOpen && activeTab === "jv"}
            onVerifiedChooser={onVerifiedTemuChooser} onChooserStatus={setTemuTileStatus} draftHandle={temuDraftHandle} />
        </div>
        <PublishSitesDialog
          open={isPublishSitesDialogOpen && !newShopwareJvTab}
          title={activeTabMeta.label}
          sites={publishSiteOptions}
          selectedSiteIds={selectedPublishSiteIds}
          onOpenChange={setIsPublishSitesDialogOpen}
          onSelectedSiteIdsChange={setSelectedPublishSiteIds}
          onConfirm={confirmPublishSites}
          temuTarget={activeTab === "jv" ? {
            eligible: temuCandidate !== null,
            selected: selectedTemu,
            onSelect: setSelectedTemu,
            status: temuTileStatus,
          } : undefined}
        />

        {activeTab === "jv" ? (
          <div className="mt-4 rounded-[var(--radius-control)] border border-border/70 bg-background p-4">
            {newShopwareJvTab ? (newShopwareSite
              ? <NewShopwareSitePanel key={newShopwareSite.kidId} {...newShopwareSite} />
              : <p className="text-sm text-muted-foreground">Waiting for the approved WareHub KID. No legacy source is loaded.</p>)
            : <ShopwareStageWorkbench key={jvArtikelnr || "new-jv"} original={{
              article: jvArtikelnr, ean: asTrimmedString(controller.kidContext?.mainEanJv || sourcePayload.ean),
              name: jvName, description: jvDescription, gross: jvPrice, metaTitle: jvMetaTitle,
              metaDescription: jvMetaDescription, keywords: jvMetaKeyword,
            }} legacyEvidence={{
              jfsku: asTrimmedString(sourcePayload.source_sku ?? sourceJvFields.jfsku),
              plain_copy: jvBezeichnung, short_copy: jvShortDescriptionReal || jvKurzbeschreibung,
              legacy_url_key: jvUrlKey, source_ean_field: asTrimmedString(sourcePayload.source_ean_field ?? sourceJvFields.ean),
              is_sofort: jvIsSofort,
              price_basis: asTrimmedString(sourceJvFields.preisbasis) || "brutto",
              price_filter: asTrimmedString(sourceJvFields.preisfilter) || "default",
              legacy_unit_id: asIntegerOrUndefined(sourceJvFields.einheitid) ?? 6,
              legacy_reference_unit_id: asIntegerOrUndefined(sourceJvFields.grundeinheit) ?? 6,
              legacy_package_count: 1,
            }} />}
            {!newShopwareJvTab && (
            <div className="flex flex-col gap-4 xl:flex-row xl:items-start">
              <JvCreateProductPanel
                fields={{ name: jvName, urlKey: jvUrlKey, artikelnr: jvArtikelnr, price: jvPrice, evp: jvEvp, bezeichnung: jvBezeichnung, kurzbeschreibung: jvKurzbeschreibung, shortDescriptionReal: jvShortDescriptionReal, metaTitle: jvMetaTitle, metaDescription: jvMetaDescription, metaKeyword: jvMetaKeyword, description: jvDescription, isActive: jvIsActive, isSofort: jvIsSofort }}
                previewHtml={normalizedDescriptionPreviewHtml}
                descriptionMode={jvDescriptionMode}
                labels={{ name: t.name, urlKey: t.xljvUrlKey, artikelnr: t.createProductArtikelnr, price: t.price, bezeichnung: t.bezeichnungLabel, kurzbeschreibung: t.kurzbeschreibungLabel, shortDescriptionReal: t.createProductShortDescriptionReal, metaTitle: t.metaTitle, metaDescription: t.metaDescription, metaKeyword: t.metaKeyword, description: t.description, keywordPlaceholder: t.createProductKeywordPlaceholder, code: t.codeLabel, preview: t.previewLabel, active: t.active, isSofort: t.xljvIsSofort }}
                onFieldDraftChange={(key, value) => {
                  const nextDraft = { ...jvDraftRef.current, [key]: value };
                  jvDraftRef.current = nextDraft;
                  if (key === "name") setJvName(value);
                  if (key === "artikelnr") setJvArtikelnr(value);
                  if (key === "price") setJvPrice(value);
                  if (key === "description") setJvDescription(value);
                  if (key === "bezeichnung") setJvBezeichnung(value);
                  if (key === "metaTitle") setJvMetaTitle(value);
                  if (key === "metaDescription") setJvMetaDescription(value);
                  if (key === "metaKeyword") setJvMetaKeyword(value);
                  if (key === "shortDescriptionReal") setJvShortDescriptionReal(value);
                  if (key === "kurzbeschreibung") setJvKurzbeschreibung(value);
                }}
                onActiveChange={(isActive) => {
                  jvDraftRef.current = { ...jvDraftRef.current, isActive };
                  setJvIsActive(isActive);
                }}
                onIsSofortChange={(isSofort) => {
                  jvDraftRef.current = { ...jvDraftRef.current, isSofort };
                  setJvIsSofort(isSofort);
                }}
                onDescriptionModeChange={setJvDescriptionMode}
                buildUrlKey={buildUrlKeyFromName}
                computeEvp={computeEvpFromPrice}
              />

              <div className="w-full space-y-3 xl:ml-auto xl:w-[520px] xl:flex-none">
                <CreateProductImageGallery
                  items={galleryItems}
                  activeItemId={activeGalleryImageId}
                  previewAlt={t.createProductJvGalleryPreview}
                  emptyPreviewLabel={t.noImagesInGallery}
                  emptyGalleryLabel={t.createProductNoGalleryImages}
                  uploadLabel={t.productEditorUploadImagesAction}
                  thumbnailAlt={(index) => t.createProductJvGalleryThumbnail.replace("{index}", String(index + 1))}
                  deleteAlt={(index) => t.createProductDeleteImage.replace("{index}", String(index + 1))}
                  onActiveItemChange={setActiveGalleryImageId}
                  onFilesSelected={handleGalleryUpload}
                  onDeleteItem={handleDeleteGalleryItem}
                  onMoveItem={handleMoveGalleryItem}
                />
                <JvPublishingOptionsPanel
                  sourceSiteKey={controller.sourceSnapshot?.siteKey}
                  sourceCategories={sourceCategories}
                  sourceDeliveryId={asIntegerOrUndefined(sourceJvFields.lieferzeitid)}
                  initialSelections={controller.jvSourceSnapshotsReady ? rememberedJvPublishingSelections : undefined}
                  initialSelectionKey={controller.jvSourceSnapshotsReady ? jvInitialSelectionKey : undefined}
                  onSelectionsChange={(selections) => {
                    jvPublishingSelectionsRef.current = selections;
                    jvPublishingSelectionKeyRef.current = jvInitialSelectionKey;
                  }}
                />
              </div>
            </div>)}
          </div>
        ) : null}

        {activeTab !== "jv" && activeTab !== "temu_jv" && !isEbayMarketplace ? (
          <div className="mt-4 rounded-[var(--radius-control)] border border-border/70 bg-background p-4">
            <div className={[
              "flex flex-col gap-4 xl:flex-row",
              activeTabMeta.sourceSite === "HOOD" ? "xl:items-stretch" : "xl:items-start",
            ].join(" ")}>
              <div className={[
                "min-w-0 flex-1",
                activeTabMeta.sourceSite === "HOOD" ? "xl:flex xl:flex-col" : "",
              ].join(" ")}>
                {activeTabMeta.sourceSite === "HOOD" ? (
                  <HoodCreateProductPanel
                    key={activeHoodSourceKey}
                    initialDraft={activeHoodInitialDraft}
                    draftKey={`${activeHoodDraftKey}:${activeReservedMarketplaceEan}`}
                    publishDraftRef={hoodPublishDraftRef}
                    codeLabel={t.codeLabel}
                    previewLabel={t.previewLabel}
                    previewDocumentFor={(description) => makeHoodDescriptionPreviewEditableDocument(buildHoodDescriptionPreviewDocument(description, activeTabMeta.account))}
                    onDraftChange={(draft) => {
                      const current = hoodDraftRefByTab.current[activeTab];
                      hoodDraftRefByTab.current[activeTab] = {
                        sourceKey: activeHoodSourceKey,
                        draft: {
                          ...draft,
                          productPropertiesText: current?.sourceKey === activeHoodSourceKey
                            ? current.draft.productPropertiesText
                            : draft.productPropertiesText,
                        },
                      };
                    }}
                  />
                ) : null}
                {activeTabMeta.sourceSite === "KAUFLAND" ? (
                  <KauflandProductDetailsPanel
                    initialDraft={activeKauflandInitialDraft}
                    draftKey={`${activeTab}:${activeKauflandDraftKey}:${activeReservedMarketplaceEan}`}
                    sourceLoaded={Object.keys(kauflandProduct).length > 0}
                    codeLabel={t.codeLabel}
                    previewLabel={t.previewLabel}
                    previewDocumentFor={(description) => makeHoodDescriptionPreviewEditableDocument(buildKauflandDescriptionPreviewDocument(description))}
                    renderProductFields={(product, onProductChange) => (
                      <KauflandProductFields product={product} onProductChange={onProductChange} />
                    )}
                    deliveryPortalId="kaufland-delivery-time-range"
                    renderDeliveryTimeRange={(product, onProductChange) => (
                      <KauflandDeliveryTimeRange product={product} onProductChange={onProductChange} label={t.ottoDeliveryTimeDays} />
                    )}
                    onDraftChange={(draft) => {
                      kauflandDraftRefByTab.current[activeTab] = { sourceKey: activeKauflandSourceKey, sourceSnapshotKey: activeSourceSnapshotKey, draft };
                    }}
                  />
                ) : null}
                {activeTabMeta.marketplace === "OTTO" ? (
                  <div className="space-y-3">
                    {ottoSearchLoading ? (
                      <div className="text-sm text-muted-foreground">{t.ottoProductSearchLoading}</div>
                    ) : null}
                    {!ottoSearchLoading && activeOttoProfile && !activeOttoProduct && !ottoSearchErrors[activeOttoProfile] ? (
                      <div className="text-sm text-muted-foreground">{t.ottoNoProductForEan}</div>
                    ) : null}
                    <OttoCreateProductPanel
                      showMissingRequiredAttributes
                      key={activeTab}
                      initialDraft={activeOttoInitialDraft}
                      draftKey={`${activeTab}:${activeDraftContextKey}`}
                      reservedEan={activeReservedMarketplaceEan}
                      identityEdited={activeOttoDraftSnapshot?.identityEdited ?? false}
                      profile={activeOttoProfile ?? "jv"}
                      categoryId={ottoCategoryByTab[activeTab] ?? ""}
                      categoryName={ottoCategoryNameByTab[activeTab] ?? ""}
                      productAttributes={readOttoProductAttributes(activeOttoProduct)}
                      sourceProduct={{ product: activeOttoProduct ?? {}, source: controller.sourceSnapshot ?? {} }}
                      onDraftChange={(draft, identityEdited) => {
                        const previous = ottoDraftRefByTab.current[activeTab];
                        ottoDraftRefByTab.current[activeTab] = {
                          sourceKey: activeOttoSourceKey, draft,
                          identityEdited: identityEdited || (previous?.sourceKey === activeOttoSourceKey && previous.identityEdited) || false,
                        };
                      }}
                    />
                  </div>
                ) : null}
                {activeTabMeta.sourceSite === "XL" && activeTabMeta.marketplace !== "OTTO" ? (
                  <p className="text-sm text-muted-foreground">Price currency: {controller.sourceSnapshot?.siteKey === "XLMOEBEL_CH" ? "CHF" : "EUR"}. XL CH receives CHF; XL DE/AT receive EUR. Conversion runs on the server.</p>
                ) : null}
                {activeTabMeta.sourceSite === "XL" && activeTabMeta.marketplace !== "OTTO" ? (
                  <XlCreateProductPanel
                    showManufacturer={false}
                    initialFields={activeXlInitialDraft}
                    draftKey={activeXlDraftKey}
                    codeLabel={t.codeLabel}
                    previewLabel={t.previewLabel}
                    onDraftChange={(draft) => {
                      xlDraftRefByTab.current[activeTab] = { sourceKey: activeXlSourceKey, draft, sourceCurrency: controller.sourceSnapshot?.siteKey === "XLMOEBEL_CH" ? "CHF" : "EUR" };
                    }}
                  />
                ) : null}
              </div>
              <div className="w-full space-y-3 xl:ml-auto xl:w-[520px] xl:flex-none">
                <CreateProductImageGallery
                  items={tabGalleryItems}
                  activeItemId={activeTabGalleryImageId}
                  previewAlt={t.createProductJvGalleryPreview}
                  emptyPreviewLabel={t.noImagesInGallery}
                  emptyGalleryLabel={t.createProductNoGalleryImages}
                  uploadLabel={t.productEditorUploadImagesAction}
                  thumbnailAlt={(index) => t.createProductJvGalleryThumbnail.replace("{index}", String(index + 1))}
                  deleteAlt={(index) => t.createProductDeleteImage.replace("{index}", String(index + 1))}
                  onActiveItemChange={(itemId) =>
                    setActiveTabGalleryImageIdByTab((current) => ({
                      ...current,
                      [activeTab]: itemId,
                    }))
                  }
                  onFilesSelected={handleTabGalleryUpload}
                  onDeleteItem={handleDeleteTabGalleryItem}
                  onMoveItem={handleMoveTabGalleryItem}
                />
                {activeTabMeta.marketplace === "OTTO" ? (
                  <OttoCategoriesPanel
                    selectedCategoryId={ottoCategoryByTab[activeTab] ?? ""}
                    onSelectedCategoryChange={(category) => {
                      setOttoCategoryByTab((current) => ({ ...current, [activeTab]: category.id }));
                      setOttoCategoryNameByTab((current) => ({ ...current, [activeTab]: category.name }));
                    }}
                  />
                ) : null}
                {activeTabMeta.sourceSite === "KAUFLAND" ? <div id="kaufland-delivery-time-range" /> : null}
                {activeTabMeta.sourceSite === "HOOD" ? (
                  <HoodProductPropertiesPanel
                    key={activeHoodSourceKey}
                    initialValue={activeHoodInitialDraft.productPropertiesText}
                    draftKey={activeHoodDraftKey}
                    onDraftChange={(productPropertiesText) => {
                      const current = hoodDraftRefByTab.current[activeTab]?.sourceKey === activeHoodSourceKey
                        ? hoodDraftRefByTab.current[activeTab].draft
                        : activeHoodInitialDraft;
                      hoodDraftRefByTab.current[activeTab] = {
                        sourceKey: activeHoodSourceKey,
                        draft: { ...current, productPropertiesText },
                      };
                    }}
                  />
                ) : null}
                {activeTabMeta.sourceSite === "XL" && activeTabMeta.marketplace !== "OTTO" && controller.sourceSnapshot?.siteKey.startsWith("XL") ? (
                  <JvPublishingOptionsPanel
                    key={activeXlSourceKey}
                    family="XL"
                    sourceSiteKey={controller.sourceSnapshot?.siteKey ?? CREATE_PRODUCT_XL_DEFAULT_SITE_KEY}
                    sourceCategories={sourceCategories}
                    sourceDeliveryId={Number(activeXlInitialDraft.manufacturer_id) || undefined}
                    initialSelections={Object.keys(xlPublishingSelectionsRef.current.rubricIdsBySite).length ? xlPublishingSelectionsRef.current : undefined}
                    initialSelectionKey={activeXlSourceKey}
                    onSelectionsChange={(selections) => { xlPublishingSelectionsRef.current = selections; }}
                  />
                ) : null}
              </div>
            </div>
          </div>
        ) : null}

        {isEbayMarketplace ? (
          <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_420px]">
            <EbaySellerSetupPanel
              account={activeTabMeta.account ?? "JV"}
              draftKey={activeDraftContextKey}
              draftVersion={activeEbayDraftVersion}
              initialFields={activeEbayInitialFields}
              publishSku={activeReservedMarketplaceEan}
              sourceShortDescription={activeEbaySourceSnapshot?.shortDescription}
              sourceLoading={ebaySourceLoading}
              onLoadSource={(ean) => {
                void handleLoadEbaySourceProduct(ean);
              }}
              onDraftChange={(draft) => {
                ebayDraftRefByTab.current[activeTab] = { sourceKey: activeDraftContextKey, draft };
              }}
            />
            <div className="mt-4 min-w-0 rounded-[var(--radius-control)] border border-border/70 bg-background p-4">
              <CreateProductImageGallery
                items={tabGalleryItems}
                activeItemId={activeTabGalleryImageId}
                previewAlt={t.createProductJvGalleryPreview}
                emptyPreviewLabel={t.noImagesInGallery}
                emptyGalleryLabel={t.createProductNoGalleryImages}
                uploadLabel={t.productEditorUploadImagesAction}
                thumbnailAlt={(index) => t.createProductJvGalleryThumbnail.replace("{index}", String(index + 1))}
                deleteAlt={(index) => t.createProductDeleteImage.replace("{index}", String(index + 1))}
                onActiveItemChange={(itemId) => setActiveTabGalleryImageIdByTab((current) => ({ ...current, [activeTab]: itemId }))}
                onFilesSelected={handleTabGalleryUpload}
                onDeleteItem={handleDeleteTabGalleryItem}
                onMoveItem={handleMoveTabGalleryItem}
              />
              <p className="mt-2 text-xs text-muted-foreground">{tabGalleryItems.length} / {EBAY_IMAGES_MAX_COUNT} images for a standard eBay listing.</p>
              {!tabGalleryItems.length || tabGalleryItems.length > EBAY_IMAGES_MAX_COUNT ? <p role="alert" className="text-sm text-destructive">Add between 1 and {EBAY_IMAGES_MAX_COUNT} product images before publishing.</p> : null}
            </div>
          </div>
        ) : null}

      </div>
      </MarketplaceFormFeedback>
    </AppShell>
  );
}
