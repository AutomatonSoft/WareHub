import { authorizedFetch } from "./client-api-shared";

const base = "/api/v1/orchestrator/temuflow";

export type TemuflowOperation = "create" | "update" | "set_source_price" | "set_stock";
export type TemuflowFulfillment = {
  market: "DE";
  handling_days: number;
  transit_min_days: number;
  transit_max_days: number;
  day_type: "business" | "calendar";
};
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

async function request<Result>(path: string, init?: RequestInit): Promise<Result> {
  const response = await authorizedFetch(path, init);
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
