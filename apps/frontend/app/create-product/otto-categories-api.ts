import { apiFetch } from "../../lib/api/client";
import { normalizeOttoFeatureRelevance } from "./otto-create-product-model.mjs";

export type OttoCategory = {
  id: string;
  name: string;
};

export type OttoCategoryAttribute = {
  id: string;
  name: string;
  type: string;
  multiValue: boolean;
  unit: string;
  allowedValues: string[];
  defaultValue?: string;
  relevance: string;
  featureRelevance: string[];
};

export type OttoFullCacheSyncStatus = {
  status: "idle" | "running" | "completed" | "failed";
  phase: "idle" | "categories" | "attributes" | "completed" | "failed";
  total: number;
  completed: number;
  cached: number;
  failed: number;
  categoryCount: number;
  progressPercent: number;
  message: string;
  error: string;
};

type OttoCategoriesResponse = {
  categories?: unknown;
  attributes?: unknown;
  detail?: unknown;
};

type OttoFullCacheSyncResponse = Partial<OttoFullCacheSyncStatus> & {
  detail?: unknown;
};

function errorMessage(payload: OttoCategoriesResponse, status: number): string {
  return typeof payload.detail === "string" && payload.detail.trim()
    ? payload.detail.trim()
    : `OTTO categories request failed: HTTP ${status}`;
}

function normalizeCategory(value: unknown): OttoCategory | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const item = value as Record<string, unknown>;
  const id = String(item.id ?? item.categoryId ?? "").trim();
  const name = String(item.name ?? item.category ?? item.label ?? "").trim();
  return id && name ? { id, name } : null;
}

type FetchOttoCategoriesOptions = {
  query?: string;
  selectedCategoryId?: string;
};

export async function fetchOttoCategories({ query, selectedCategoryId }: FetchOttoCategoriesOptions = {}): Promise<OttoCategory[]> {
  const params = new URLSearchParams({ limit: "50" });
  if (query?.trim()) params.set("q", query.trim());
  if (selectedCategoryId?.trim()) params.set("selectedId", selectedCategoryId.trim());
  const response = await apiFetch(`/api/v1/services/otto/categories/?${params.toString()}`);
  const payload = await response.json() as OttoCategoriesResponse;
  if (!response.ok) {
    throw new Error(errorMessage(payload, response.status));
  }

  if (!Array.isArray(payload.categories)) {
    throw new Error("OTTO categories response did not contain categories.");
  }

  return payload.categories.map(normalizeCategory).filter((category): category is OttoCategory => Boolean(category));
}

function normalizeAttribute(value: unknown): OttoCategoryAttribute | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const item = value as Record<string, unknown>;
  const id = String(item.attributeId ?? item.attributeKey ?? "").trim();
  const name = String(item.name ?? item.attributeKey ?? "").trim();
  if (!id || !name) return null;
  return {
    id,
    name,
    type: String(item.type ?? "STRING").trim(),
    multiValue: item.multiValue === true,
    unit: String(item.unitDisplayName ?? item.unit ?? "").trim(),
    allowedValues: Array.isArray(item.allowedValues)
      ? item.allowedValues.map((allowedValue) => String(allowedValue).trim()).filter(Boolean)
      : [],
    defaultValue: typeof item.defaultValue === "string" ? item.defaultValue : undefined,
    relevance: String(item.relevance ?? "").trim().toUpperCase(),
    featureRelevance: normalizeOttoFeatureRelevance(item.featureRelevance),
  };
}

export async function fetchOttoCategoryAttributes(categoryId: string, profile?: "jv" | "xl"): Promise<OttoCategoryAttribute[]> {
  const response = await apiFetch("/api/v1/services/otto/attributes/", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ categoryId, profile }),
  });
  const payload = await response.json() as OttoCategoriesResponse;
  if (!response.ok) throw new Error(errorMessage(payload, response.status));
  if (!Array.isArray(payload.attributes)) throw new Error("OTTO attributes response did not contain attributes.");
  const attributes = payload.attributes.map(normalizeAttribute).filter((attribute): attribute is OttoCategoryAttribute => Boolean(attribute));
  if (payload.attributes.length > 0 && attributes.length === 0) {
    throw new Error("OTTO returned category attributes without usable IDs or names.");
  }
  return attributes;
}

export type OttoAttributeSuggestion = { id: string; name: string; value: string; evidence: string };

export async function suggestOttoAttributes(categoryId: string, product: Record<string, unknown>): Promise<OttoAttributeSuggestion[]> {
  const response = await apiFetch("/api/v1/services/otto/attributes/suggestions/", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ categoryId, product }),
  });
  const payload = await response.json() as { suggestions?: OttoAttributeSuggestion[]; detail?: string };
  if (!response.ok) throw new Error(payload.detail || `OTTO AI: HTTP ${response.status}`);
  if (!Array.isArray(payload.suggestions)) throw new Error("Invalid OTTO AI response.");
  return payload.suggestions;
}

function normalizeFullCacheSyncStatus(payload: OttoFullCacheSyncResponse): OttoFullCacheSyncStatus {
  const statusValue = String(payload.status ?? "idle");
  const phaseValue = String(payload.phase ?? "idle");
  const status = ["idle", "running", "completed", "failed"].includes(statusValue)
    ? statusValue as OttoFullCacheSyncStatus["status"]
    : "idle";
  const phase = ["idle", "categories", "attributes", "completed", "failed"].includes(phaseValue)
    ? phaseValue as OttoFullCacheSyncStatus["phase"]
    : "idle";
  const numberValue = (value: unknown) => typeof value === "number" && Number.isFinite(value) ? value : 0;

  return {
    status,
    phase,
    total: numberValue(payload.total),
    completed: numberValue(payload.completed),
    cached: numberValue(payload.cached),
    failed: numberValue(payload.failed),
    categoryCount: numberValue(payload.categoryCount),
    progressPercent: numberValue(payload.progressPercent),
    message: typeof payload.message === "string" ? payload.message : "",
    error: typeof payload.error === "string" ? payload.error : "",
  };
}

async function requestOttoFullCacheSync(method: "GET" | "POST"): Promise<OttoFullCacheSyncStatus> {
  const response = await apiFetch("/api/v1/services/otto/categories/full-sync/", { method });
  const responseText = await response.text();
  let payload: OttoFullCacheSyncResponse = {};
  try {
    payload = JSON.parse(responseText) as OttoFullCacheSyncResponse;
  } catch {
    throw new Error(`OTTO cache sync is temporarily unavailable: HTTP ${response.status}.`);
  }
  if (!response.ok) throw new Error(errorMessage(payload, response.status));
  return normalizeFullCacheSyncStatus(payload);
}

export function fetchOttoFullCacheSyncStatus(): Promise<OttoFullCacheSyncStatus> {
  return requestOttoFullCacheSync("GET");
}

export function startOttoFullCacheSync(): Promise<OttoFullCacheSyncStatus> {
  return requestOttoFullCacheSync("POST");
}
