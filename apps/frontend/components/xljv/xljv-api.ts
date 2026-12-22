import { RubricTreeNode, Site, XLAllSitesResult, XLJVResponse } from "./xljv-search-utils";
import { XLJVProduct } from "./xljv-edit-utils";
import { readStoredLabel } from "../../app/i18n";
import { apiFetch } from "../../lib/api/client";

type TakeNextFreeBody = Record<string, unknown>;
type CreateAndPushBody = Record<string, unknown>;
type SyncByEanBody = Record<string, unknown>;
type BatchApplyBody = Record<string, unknown>;
type UpdateByEanBody = Record<string, unknown>;

function buildQuery(params: Record<string, string>): string {
  const query = Object.entries(params)
    .filter(([, value]) => Boolean(value))
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`)
    .join("&");
  return query ? `?${query}` : "";
}

function xljvBasePath(site: Site): string {
  return site === "JV" ? "/api/v1/jv" : "/api/v1/xl";
}

function xljvIdentifierSegment(_site: Site): "by-ean" {
  return "by-ean";
}

function xljvLocalIdentifierSegment(site: Site): "local-by-artikelnr" | "local-by-ean" {
  return site === "JV" ? "local-by-artikelnr" : "local-by-ean";
}

function xljvUpdateIdentifierSegment(site: Site): "update-by-artikelnr" | "update-by-ean" {
  return site === "JV" ? "update-by-artikelnr" : "update-by-ean";
}

function xljvSyncIdentifierSegment(site: Site): "sync-by-artikelnr" | "sync-by-ean" {
  return site === "JV" ? "sync-by-artikelnr" : "sync-by-ean";
}

function xljvBatchIdentifierSegment(site: Site): "update-by-artikelnr" | "update-by-ean" {
  return site === "JV" ? "update-by-artikelnr" : "update-by-ean";
}

async function parseJsonSafe(response: Response): Promise<Record<string, unknown>> {
  const text = await response.text();
  if (!text) return {};
  try {
    return JSON.parse(text) as Record<string, unknown>;
  } catch {
    const snippet = text.slice(0, 200).replace(/\s+/g, " ").trim();
    return {
      detail: `Non-JSON response (HTTP ${response.status})`,
      raw_snippet: snippet
    };
  }
}

async function postJsonWithFallback(
  paths: string[],
  body: Record<string, unknown>
): Promise<{ response: Response; payload: Record<string, unknown> }> {
  let lastResponse: Response | null = null;
  let lastPayload: Record<string, unknown> = {};
  for (const path of paths) {
    const response = await apiFetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
    const payload = await parseJsonSafe(response);
    if (response.ok) {
      return { response, payload };
    }
    lastResponse = response;
    lastPayload = payload;
  }
  if (!lastResponse) {
    throw new Error(readStoredLabel("noFallbackEndpointResponded", "No fallback endpoint responded."));
  }
  return { response: lastResponse, payload: lastPayload };
}

async function postFormDataWithFallback(
  paths: string[],
  formData: FormData,
  params: Record<string, string>
): Promise<{ response: Response; payload: Record<string, unknown> }> {
  let lastResponse: Response | null = null;
  let lastPayload: Record<string, unknown> = {};
  for (const path of paths) {
    const response = await apiFetch(`${path}${buildQuery(params)}`, { method: "POST", body: formData });
    const payload = await parseJsonSafe(response);
    if (response.ok) {
      return { response, payload };
    }
    lastResponse = response;
    lastPayload = payload;
  }
  if (!lastResponse) {
    throw new Error(readStoredLabel("noFallbackEndpointResponded", "No fallback endpoint responded."));
  }
  return { response: lastResponse, payload: lastPayload };
}

export async function xljvGetProductByEan(params: {
  ean: string;
  site: Site;
  siteKey?: string;
}): Promise<{ response: Response; payload: XLJVResponse }> {
  const url = `${xljvBasePath(params.site)}/products/${xljvIdentifierSegment(params.site)}/${encodeURIComponent(params.ean)}${buildQuery({
    site: params.site,
    ...(params.siteKey?.trim() ? { site_key: params.siteKey.trim() } : {})
  })}`;
  const response = await apiFetch(url);
  const payload = (await parseJsonSafe(response)) as XLJVResponse;
  return { response, payload };
}

export async function xljvGetSitesByEan(params: {
  ean: string;
  site: Site;
}): Promise<{ response: Response; payload: XLAllSitesResult & { detail?: string } }> {
  const url = `${xljvBasePath(params.site)}/sites/${xljvIdentifierSegment(params.site)}/${encodeURIComponent(params.ean)}${buildQuery({
    site: params.site
  })}`;
  const response = await apiFetch(url);
  const payload = (await parseJsonSafe(response)) as XLAllSitesResult & { detail?: string };
  return { response, payload };
}

export async function xljvTakeNextEan(): Promise<{ response: Response; payload: Record<string, unknown> }> {
  return postJsonWithFallback(
    ["/api/v1/services/ean-pool/take-next-free/"],
    {} satisfies TakeNextFreeBody
  );
}

export async function xljvUploadImages(params: {
  site: Site | "OTTO";
  siteKey?: string;
  ean?: string;
  artikelnr?: string;
  files: File[];
  sourceUrls?: string[];
  imageRole?: "main" | "additional";
}): Promise<{ response: Response; payload: Record<string, unknown> }> {
  const normalizedSourceUrls = Array.isArray(params.sourceUrls)
    ? params.sourceUrls.map((value) => String(value || "").trim()).filter(Boolean)
    : [];
  if (params.files.length === 0 && normalizedSourceUrls.length > 0) {
    return postJsonWithFallback(
      ["/api/v1/uploads/images/"],
      {
        source_urls: normalizedSourceUrls,
        ...(params.site ? { site: params.site } : {}),
        ...(params.siteKey?.trim() ? { site_key: params.siteKey.trim() } : {}),
        ...(params.ean?.trim() ? { ean: params.ean.trim() } : {}),
        ...(params.artikelnr?.trim() ? { artikelnr: params.artikelnr.trim() } : {}),
        ...(params.imageRole ? { image_role: params.imageRole } : {}),
      }
    );
  }
  const formData = new FormData();
  for (const file of params.files) formData.append("images", file);
  if (normalizedSourceUrls.length > 0) formData.append("source_urls", JSON.stringify(normalizedSourceUrls));
  return postFormDataWithFallback(
    ["/api/v1/uploads/images/"],
    formData,
    {
      ...(params.site ? { site: params.site } : {}),
      ...(params.siteKey?.trim() ? { site_key: params.siteKey.trim() } : {}),
      ...(params.ean?.trim() ? { ean: params.ean.trim() } : {}),
      ...(params.artikelnr?.trim() ? { artikelnr: params.artikelnr.trim() } : {}),
      ...(params.imageRole ? { image_role: params.imageRole } : {})
    }
  );
}

export async function xljvCreateAndPush(params: {
  site: Site;
  siteKey?: string;
  payload: CreateAndPushBody;
}): Promise<{ response: Response; payload: Record<string, unknown> }> {
  const response = await apiFetch(
    `${xljvBasePath(params.site)}/products/create-and-push/${buildQuery({
      site: params.site,
      ...(params.siteKey?.trim() ? { site_key: params.siteKey.trim() } : {})
    })}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params.payload)
    }
  );
  const payload = await parseJsonSafe(response);
  return { response, payload };
}

export type JvBatchJobItemStatus = {
  id: number;
  site: string;
  site_key: string;
  status: string;
  error_code?: string;
  error_text?: string;
  source_product_id?: number | null;
  details?: Record<string, unknown>;
};

export type JvBatchJobStatus = {
  id: number;
  status: string;
  operation?: string;
  ean?: string;
  result_summary?: Record<string, unknown>;
  items?: JvBatchJobItemStatus[];
};

export async function xljvEnqueueCreateJob(params: {
  ean: string;
  name?: string;
  sites: Array<{ site: string; site_key: string; domain?: string; payload: CreateAndPushBody }>;
}): Promise<{ response: Response; payload: Record<string, unknown> }> {
  const response = await apiFetch(`/api/v1/jv/products/create-job/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ean: params.ean, name: params.name ?? "", sites: params.sites })
  });
  const payload = await parseJsonSafe(response);
  return { response, payload };
}

export async function xljvGetBatchJob(
  jobId: number | string
): Promise<{ response: Response; payload: Record<string, unknown> }> {
  const response = await apiFetch(
    `/api/v1/jv/batch/jobs/${encodeURIComponent(String(jobId))}/`,
    {}
  );
  const payload = await parseJsonSafe(response);
  return { response, payload };
}

export async function xljvSyncByEan(params: {
  ean: string;
  site: Site;
  siteKey?: string;
  requestBody?: SyncByEanBody;
  batch?: boolean;
}): Promise<{ response: Response; text: string }> {
  const url = params.batch
    ? `${xljvBasePath(params.site)}/batch/${xljvBatchIdentifierSegment(params.site)}/${encodeURIComponent(params.ean)}/apply/${buildQuery({})}`
    : `${xljvBasePath(params.site)}/products/${xljvSyncIdentifierSegment(params.site)}/${encodeURIComponent(params.ean)}/${buildQuery({
        site: params.site,
        ...(params.siteKey?.trim() ? { site_key: params.siteKey.trim() } : {})
      })}`;
  const response = await apiFetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params.requestBody ?? {})
  });
  const text = await response.text();
  return { response, text };
}

export async function xljvBatchApplyByEan(params: {
  ean: string;
  site: Site;
  requestBody: BatchApplyBody;
}): Promise<{ response: Response; payload: Record<string, unknown> }> {
  const response = await apiFetch(
    `${xljvBasePath(params.site)}/batch/${xljvBatchIdentifierSegment(params.site)}/${encodeURIComponent(params.ean)}/apply/`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params.requestBody)
    }
  );
  const payload = await parseJsonSafe(response);
  return { response, payload };
}

export async function xljvLocalByEan(params: {
  ean: string;
  site: Site;
  siteKey?: string;
}): Promise<{ response: Response; payload: XLJVProduct }> {
  const response = await apiFetch(
    `${xljvBasePath(params.site)}/products/${xljvLocalIdentifierSegment(params.site)}/${encodeURIComponent(params.ean)}${buildQuery({
      site: params.site,
      ...(params.siteKey?.trim() ? { site_key: params.siteKey.trim() } : {})
    })}`,
    {}
  );
  const payload = (await parseJsonSafe(response)) as XLJVProduct;
  return { response, payload };
}

export async function xljvUpdateByEan(params: {
  ean: string;
  site: Site;
  siteKey?: string;
  payload: UpdateByEanBody;
}): Promise<{ response: Response; payload: XLJVProduct }> {
  const response = await apiFetch(
    `${xljvBasePath(params.site)}/products/${xljvUpdateIdentifierSegment(params.site)}/${encodeURIComponent(params.ean)}/${buildQuery({
      site: params.site,
      ...(params.siteKey?.trim() ? { site_key: params.siteKey.trim() } : {})
    })}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params.payload)
    }
  );
  const payload = (await parseJsonSafe(response)) as XLJVProduct;
  return { response, payload };
}

export async function xljvGetRubricsTree(params: {
  site: Site;
  siteKey?: string;
  language?: string;
}): Promise<{ response: Response; payload: { items?: RubricTreeNode[]; tree?: RubricTreeNode[]; detail?: string } }> {
  const response = await apiFetch(
    `${xljvBasePath(params.site)}/rubrics/tree${buildQuery({
      site: params.site,
      ...(params.siteKey?.trim() ? { site_key: params.siteKey.trim() } : {}),
      ...(params.language?.trim() ? { language: params.language.trim() } : {})
    })}`
  );
  const payload = (await parseJsonSafe(response)) as { items?: RubricTreeNode[]; tree?: RubricTreeNode[]; detail?: string };
  return { response, payload };
}

export async function xljvGetDeliveryOptions(params: {
  site: Site;
  siteKey?: string;
  language?: string;
}): Promise<{ response: Response; payload: { items?: Array<{ id: number; label: string; is_default?: boolean }>; detail?: string } }> {
  const response = await apiFetch(
    `${xljvBasePath(params.site)}/delivery-options${buildQuery({
      site: params.site,
      ...(params.siteKey?.trim() ? { site_key: params.siteKey.trim() } : {}),
      ...(params.language?.trim() ? { language: params.language.trim() } : {})
    })}`
  );
  const payload = (await parseJsonSafe(response)) as { items?: Array<{ id: number; label: string; is_default?: boolean }>; detail?: string };
  return { response, payload };
}

export async function xljvShopwareStageLocalizedUpdate(params: {
  article: string;
  siteKey: string;
  name: string;
  description: string;
}): Promise<{ confirmed: boolean; code?: string }> {
  const response = await apiFetch(
    `/api/v1/jv/products/update-by-artikelnr/${encodeURIComponent(params.article)}/${buildQuery({ site_key: params.siteKey })}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ shopware_localized: { name: params.name, description: params.description } }),
    },
  );
  const data = (await parseJsonSafe(response)) as { provider?: string; localized_readback?: string; code?: string };
  return {
    confirmed: response.ok && data.provider === "shopware-stage" && data.localized_readback === "confirmed",
    code: data.code,
  };
}
