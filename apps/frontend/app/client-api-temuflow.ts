import { validObservedSchema } from "./create-product/temu-observed-schema";
import type { TemuAttribute, TemuCategory, TemuCategorySchema } from "./create-product/temu-category-picker";
import { authorizedFetch, DEFAULT_API_BASE, getAuthSessionVersion, readAuth } from "./client-api-shared";
import { fetchCurrentUser } from "./client-api-auth";

const base = "/api/v1/orchestrator/temuflow";

export type TemuflowOperation = "create" | "update" | "set_source_price" | "set_stock";
type DayType = "business" | "calendar";
export type TemuflowAvailabilityType = "in_stock" | "made_to_order";
export type TemuflowFulfillment = {
  market: "DE";
  handling_days: number;
  transit_min_days: number;
  transit_max_days: number;
} & ({ day_type: DayType } | {
  handling_day_type: DayType;
  transit_day_type: DayType;
  availability_type?: TemuflowAvailabilityType;
});
export type TemuflowSnapshot = {
  inventory: { kid_id: number; eans: string[]; recorded_quantity: number | null; available_quantity: number | null };
  publication: { state: string; fulfillment?: TemuflowFulfillment | null; version?: number; revision?: number; blockers?: string[]; error?: string };
};
type TemuflowJob = {
  job_id: string;
  status: string;
  error?: { message: string };
  result?: { results: Array<{
    data?: { command_id?: string; temu_apply?: string };
    error?: { code: string; details?: { errors?: Array<{ field: string; code: string }> } };
  }> };
};

async function request<Result>(path: string, init?: RequestInit, retryOnUnauthorized = true): Promise<Result> {
  const response = await authorizedFetch(path, init, { retryOnUnauthorized });
  const data = await response.json();
  if (!response.ok) {
    const errors = data.details?.errors ?? data.detail;
    if (Array.isArray(errors)) {
      throw new Error(errors.map((entry: { loc: string[]; msg: string }) => `${entry.loc.slice(1).join(".")}: ${entry.msg}`).join("; "));
    }
    throw new Error(typeof data.detail === "string" ? data.detail : (data.code || `HTTP ${response.status}`));
  }
  return data as Result;
}

export function loadTemuflowProduct(kidId: number, signal: AbortSignal) {
  return request<TemuflowSnapshot>(`${base}/${kidId}`, { signal });
}

export function enqueueTemuflowProduct(kidId: number, submissionId: string, ean: string, draft: object) {
  return request<TemuflowJob>(`${base}/${kidId}/jobs`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ submission_id: submissionId, ean, draft }),
  });
}

export function loadTemuflowJob(jobId: string, signal: AbortSignal) {
  return request<TemuflowJob>(`/api/v1/orchestrator/jobs/${encodeURIComponent(jobId)}`, { signal });
}

export function submitTemuflowPendingIntake(kidId: number, ean: string, draft: object) {
  return request<{ local_source_revision: number }>(`${base}/${kidId}/pending-intake`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ean, draft }),
  }, false);
}


export function loadTemuflowPendingMode(signal: AbortSignal) {
  return request<{ enabled: boolean; authoring_enabled?: boolean }>(`${base}/pending-ui-mode`, { signal });
}

export function submitTemuV16PendingIntake(kidId: number, sourceEan: string, categorySchemaVersion: string, draft: object) {
  if (!TEMU_SCHEMA_VERSION.test(categorySchemaVersion)) throw new Error("Verified category schema version required");
  return request<{ local_source_revision: number; temu_ean: string }>(`${base}/${kidId}/pending-intake-v1-6`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ source_ean: sourceEan, category_schema_version: categorySchemaVersion, draft }),
  }, false);
}

export function loadTemuV16PendingEligibility(kidId: number, sourceEan: string, signal: AbortSignal) {
  const query = new URLSearchParams({ source_ean: sourceEan });
  return request<{ eligible: boolean }>(`${base}/${kidId}/pending-eligibility-v1-6?${query}`, { signal }, false);
}

const TEMU_ID = /^[0-9]{1,18}$/;
const TEMU_SCHEMA_VERSION = /^[a-f0-9]{16}$/;
const TEMU_CATALOG_MAX_AGE = 7 * 24 * 60 * 60 * 1000;

export function isFreshTemuCatalogObservation(value: unknown, now = Date.now()): boolean {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(value)) return false;
  const observed = Date.parse(value);
  return Number.isFinite(observed) && observed <= now && now - observed <= TEMU_CATALOG_MAX_AGE;
}
const text = (value: unknown, limit = 500): value is string => typeof value === "string" && value.trim().length > 0 && value.length <= limit;
const obj = (value: unknown): value is Record<string, unknown> => Boolean(value && typeof value === "object" && !Array.isArray(value));

function categoryRow(value: unknown): value is TemuCategory {
  return obj(value) && typeof value.category_id === "string" && TEMU_ID.test(value.category_id)
    && text(value.name) && (value.parent_id === null || typeof value.parent_id === "string" && TEMU_ID.test(value.parent_id))
    && typeof value.selectable === "boolean" && (value.schema_version === null || typeof value.schema_version === "string" && TEMU_SCHEMA_VERSION.test(value.schema_version))
    && value.selectable === (value.schema_version !== null)
    && (value.draft_selectable === undefined || typeof value.draft_selectable === "boolean" && (!value.selectable || value.draft_selectable))
    && (!Object.hasOwn(value, "observed_schema") || value.selectable === false && value.draft_selectable === true
      && value.schema_version === null && validObservedSchema(value.observed_schema, value.category_id));
}

export async function loadTemuCategories(signal: AbortSignal): Promise<{ rows: TemuCategory[]; observedAt: string } | null> {
  const value = await request<unknown>(`${base}/catalog/categories`, { signal });
  if (!obj(value) || value.tree !== "AVAILABLE" || !isFreshTemuCatalogObservation(value.observed_at)
      || typeof value.observed_at !== "string" || !Array.isArray(value.categories)
      || value.categories.length > 10000 || !value.categories.every(categoryRow)) return null;
  const rows = value.categories as TemuCategory[];
  const parents = new Set(rows.map(row => row.parent_id));
  if (new Set(rows.map(row => row.category_id)).size !== rows.length
      || rows.some(row => (row.selectable || row.draft_selectable) && parents.has(row.category_id))) return null;
  return { rows, observedAt: value.observed_at };
}

function attributeRow(value: unknown): value is TemuAttribute {
  if (!obj(value) || typeof value.key !== "string" || !TEMU_ID.test(value.key)
      || !text(value.name, 180) || typeof value.required !== "boolean"
      || !(value.control_type === null || typeof value.control_type === "number" && Number.isSafeInteger(value.control_type))
      || !Array.isArray(value.allowed_values) || value.allowed_values.length > 1000
      || !value.allowed_values.every(entry => obj(entry) && typeof entry.id === "string" && TEMU_ID.test(entry.id) && text(entry.value, 180))) return false;
  return new Set(value.allowed_values.map(entry => entry.id)).size === value.allowed_values.length
    && new Set(value.allowed_values.map(entry => entry.value)).size === value.allowed_values.length
    && "units" in value && "depends_on" in value
    && (value.input_kind === "unsupported" || value.input_kind === "single_select");
}

export async function loadTemuCategorySchema(id: string, signal: AbortSignal): Promise<TemuCategorySchema | null> {
  if (!TEMU_ID.test(id)) return null;
  const value = await request<unknown>(`${base}/catalog/categories/${id}/schema`, { signal });
  if (!obj(value) || value.category_id !== id || typeof value.schema_version !== "string" || !TEMU_SCHEMA_VERSION.test(value.schema_version)
      || !isFreshTemuCatalogObservation(value.observed_at)
      || !obj(value.constraints) || Object.keys(value.constraints).length !== 3
      || value.constraints.country_of_origin_required !== true || value.constraints.variations_required !== true
      || value.constraints.packages !== "exactly one" || !Array.isArray(value.attributes) || value.attributes.length > 200
      || !value.attributes.every(attributeRow)
      || new Set(value.attributes.map(attr => attr.key)).size !== value.attributes.length) return null;
  return value as TemuCategorySchema;
}

async function verifyAuthoringSession(actorId: string): Promise<number> {
  const auth = readAuth();
  const session = getAuthSessionVersion();
  if (!auth || auth.user.id !== actorId) throw new Error("WAREHUB_AUTHORIZATION_REQUIRED");
  // The normal read-only profile request refreshes an expired token. Never
  // replay the draft write itself merely because authentication expired.
  const verified = await fetchCurrentUser(DEFAULT_API_BASE, auth.token);
  if (verified.id !== actorId || readAuth()?.user.id !== actorId || getAuthSessionVersion() !== session) {
    throw new Error("WAREHUB_AUTHORIZATION_REQUIRED");
  }
  return session;
}

function requireAuthoringSession(actorId: string, session: number) {
  if (readAuth()?.user.id !== actorId || getAuthSessionVersion() !== session) throw new Error("WAREHUB_AUTHORIZATION_REQUIRED");
}

export async function loadTemuAuthoringDraft(kidId: number, signal: AbortSignal, actorId: string) {
  const session = await verifyAuthoringSession(actorId);
  requireAuthoringSession(actorId, session);
  return request<{source_ean: string; revision: number; draft: unknown}>(`${base}/${kidId}/authoring-draft`, { signal }, false);
}

export async function saveTemuAuthoringDraft(kidId: number, sourceEan: string, expectedRevision: number,
  draft: import("./create-product/temu-authoring-draft").TemuAuthoringDraft, actorId: string) {
  const body = JSON.stringify({ source_ean: sourceEan, expected_revision: expectedRevision, draft });
  const session = await verifyAuthoringSession(actorId);
  requireAuthoringSession(actorId, session);
  const response = await authorizedFetch(`${base}/${kidId}/authoring-draft`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body,
  }, { retryOnUnauthorized: false });
  if (response.status === 409) return { conflict: true } as const;
  if (!response.ok) throw new Error("TEMUFLOW_AUTHORING_UNAVAILABLE");
  return { conflict: false, ...await response.json() } as {conflict: false; source_ean: string; revision: number};
}
