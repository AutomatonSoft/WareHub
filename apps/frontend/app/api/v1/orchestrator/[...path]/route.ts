import { NextRequest, NextResponse } from "next/server";
import { createRequestId } from "../../../../../lib/api/request-id";
import { resolveBackendApiBaseCandidates, resolveOrchestratorApiBaseCandidates } from "../../../../../lib/api/upstream-base";

export const runtime = "nodejs";

function normalizeOrchestratorPath(rawPathPart: string): string {
  const trimmed = rawPathPart.replace(/^\/+|\/+$/g, "");
  return trimmed.replace(/^orchestrator\/?/i, "");
}

function resolveOrchestratorTarget(base: string, pathPart: string): string {
  const normalizedPath = normalizeOrchestratorPath(pathPart);
  const isControlPath = /^(healthz|readyz|metrics)(?:\/|$)/i.test(normalizedPath);
  if (isControlPath) {
    return `${base}/${normalizedPath}`;
  }
  return `${base}/orchestrator/${normalizedPath}`;
}

type VerifiedActor = {
  login: string;
  name: string;
};

function isMarketplaceToggleCreation(pathPart: string, method: string): boolean {
  return method === "POST" && normalizeOrchestratorPath(pathPart) === "marketplace/toggle-by-kid";
}

function requiresVerifiedActor(pathPart: string, method: string): boolean {
  if (/^temuflow(?:\/|$)/.test(normalizeOrchestratorPath(pathPart))) return true;
  if (method === "GET" && /^reviews(?:\/|$)/.test(normalizeOrchestratorPath(pathPart))) return true;
  return method === "POST" && (
    isMarketplaceToggleCreation(pathPart, method)
    || /^(jobs(?:\/batch)?|products\/[^/]+\/update)$/.test(normalizeOrchestratorPath(pathPart))
  );
}

function readString(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

async function verifyActor(authorizationHeader: string | null): Promise<VerifiedActor | null> {
  if (!authorizationHeader?.trim()) {
    return null;
  }

  for (const base of resolveBackendApiBaseCandidates()) {
    try {
      const response = await fetch(`${base}/auth/me`, {
        headers: { Authorization: authorizationHeader, Accept: "application/json" },
        cache: "no-store",
      });
      if (!response.ok) {
        continue;
      }
      const payload = (await response.json()) as Record<string, unknown>;
      const login = readString(payload.login) || readString(payload.username);
      const name = [readString(payload.first_name), readString(payload.last_name)].filter(Boolean).join(" ") || login;
      if (login) {
        return { login, name };
      }
    } catch {
      // Try the next configured backend upstream.
    }
  }

  return null;
}

async function readBoundedAuthoringBody(request: Request): Promise<Buffer> {
  const limit = 256 * 1024;
  const declared = request.headers.get("content-length");
  if (declared !== null) {
    if (!/^\d+$/.test(declared)) throw new Error("Invalid body length");
    if (Number(declared) > limit) throw new RangeError("Draft too large");
  }
  if (!request.body) throw new Error("Missing body");
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let length = 0;
  try {
    for (;;) {
      const {value, done} = await reader.read();
      if (done) break;
      length += value.byteLength;
      if (length > limit) {
        await reader.cancel().catch(() => {});
        throw new RangeError("Draft too large");
      }
      chunks.push(value);
    }
    return Buffer.concat(chunks, length);
  } finally {
    reader.releaseLock();
  }
}

async function proxyToOrchestrator(request: NextRequest, path: string[]): Promise<NextResponse> {
  const query = request.nextUrl.search ?? "";
  const pathPart = path.join("/");
  const cookieHeader = request.headers.get("cookie") ?? "";
  const authorizationHeader = request.headers.get("authorization");
  const requestId = request.headers.get("x-request-id") ?? createRequestId();
  const idempotencyKey = request.headers.get("idempotency-key");
  const normalizedPath = normalizeOrchestratorPath(pathPart);
  const authoringEnabled = process.env.APP_ENV === "stage" && process.env.TEMUFLOW_AUTHORING_DRAFT_ENABLED === "1";
  const authoringPath = /^temuflow\/[1-9][0-9]*\/authoring-draft$/.test(normalizedPath);
  if (authoringPath) {
    const headers = { "cache-control": "no-store" };
    if (!authoringEnabled || query || !["GET", "PUT"].includes(request.method)) {
      return NextResponse.json({ code: "TEMUFLOW_AUTHORING_DISABLED" }, { status: 503, headers });
    }
    if (!authorizationHeader) {
      return NextResponse.json({ code: "WAREHUB_AUTHORIZATION_REQUIRED" }, { status: 401, headers });
    }
    const contentType = request.headers.get("content-type") ?? "";
    let draftBody: Buffer | undefined;
    if (request.method === "PUT") {
      if (contentType.split(";")[0].trim().toLowerCase() !== "application/json") {
        return NextResponse.json({ code: "TEMUFLOW_AUTHORING_INVALID" }, { status: 415, headers });
      }
      try {
        draftBody = await readBoundedAuthoringBody(request);
      } catch (error) {
        return NextResponse.json({ code: error instanceof RangeError ? "TEMUFLOW_AUTHORING_TOO_LARGE" : "TEMUFLOW_AUTHORING_INVALID" },
          { status: error instanceof RangeError ? 413 : 422, headers });
      }
    }
    try {
      const response = await fetch(resolveOrchestratorTarget("http://orchestrator:8011/api/v1", normalizedPath), {
        method: request.method, headers: { authorization: authorizationHeader, ...(draftBody ? {"content-type": "application/json"} : {}) },
        body: draftBody, cache: "no-store", redirect: "error",
      });
      return new NextResponse(await response.text(), { status: response.status,
        headers: { "content-type": "application/json", ...headers } });
    } catch {
      return NextResponse.json({ code: "TEMUFLOW_AUTHORING_UNAVAILABLE" }, { status: 503, headers });
    }
  }

  const body =
    request.method === "GET" || request.method === "HEAD"
      ? undefined
      : Buffer.from(await request.arrayBuffer());
  const realTemuflowUi = process.env.APP_ENV === "stage" && process.env.TEMUFLOW_REAL_PENDING_UI_ENABLED === "1";
  if (request.method === "GET" && normalizedPath === "temuflow/pending-ui-mode") {
    return NextResponse.json({ enabled: realTemuflowUi, authoring_enabled: authoringEnabled }, { headers: { "cache-control": "no-store" } });
  }
  if (realTemuflowUi && /^temuflow\/[1-9][0-9]*(?:\/jobs)?$/.test(normalizedPath)) {
    return NextResponse.json({ code: "TEMUFLOW_LEGACY_UI_DISABLED" }, { status: 503 });
  }

  const pendingEligibilityPath = request.method === "GET"
    && /^temuflow\/[1-9][0-9]*\/pending-eligibility-v1-6$/.test(normalizedPath);
  if (pendingEligibilityPath) {
    const headers = { "cache-control": "no-store" };
    const sourceEans = request.nextUrl.searchParams.getAll("source_ean");
    if (!realTemuflowUi || !authorizationHeader || sourceEans.length !== 1
        || !/^[0-9]{13}$/.test(sourceEans[0]) || Array.from(request.nextUrl.searchParams.keys()).length !== 1) {
      return NextResponse.json({ eligible: false }, { headers });
    }
    try {
      const response = await fetch(
        `${resolveOrchestratorTarget("http://orchestrator:8011/api/v1", normalizedPath)}?source_ean=${sourceEans[0]}`,
        { method: "GET", headers: { authorization: authorizationHeader }, cache: "no-store", redirect: "error" },
      );
      return NextResponse.json({ eligible: response.ok && (await response.json())?.eligible === true }, { headers });
    } catch {
      return NextResponse.json({ eligible: false }, { headers });
    }
  }
  const catalogPath = /^temuflow\/catalog\/categories(?:\/[1-9][0-9]{0,18}\/schema)?$/.test(normalizedPath);
  if (normalizedPath.startsWith("temuflow/catalog/")) {
    if (process.env.APP_ENV !== "stage" || !catalogPath || request.method !== "GET" || query) {
      return NextResponse.json({ code: "TEMUFLOW_CATEGORY_CATALOG_DISABLED" }, { status: 503, headers: { "cache-control": "no-store" } });
    }
    if (!authorizationHeader) {
      return NextResponse.json({ code: "warehub_authentication_required" }, { status: 401, headers: { "cache-control": "no-store" } });
    }
    try {
      const response = await fetch(
        resolveOrchestratorTarget("http://orchestrator:8011/api/v1", normalizedPath),
        { method: "GET", headers: { authorization: authorizationHeader }, cache: "no-store", redirect: "error" }
      );
      return new NextResponse(await response.text(), {
        status: response.status, headers: { "content-type": "application/json", "cache-control": "no-store" }
      });
    } catch {
      return NextResponse.json({ code: "TEMUFLOW_CATEGORY_CATALOG_UNAVAILABLE" }, { status: 503, headers: { "cache-control": "no-store" } });
    }
  }

  const pendingPath = request.method === "POST"
    && /^temuflow\/[1-9][0-9]*\/pending-intake(?:-v1-6)?$/.test(normalizedPath);
  if (pendingPath) {
    if (process.env.APP_ENV !== "stage") {
      return NextResponse.json({ code: "temuflow_pending_disabled" }, { status: 503 });
    }
    if (!authorizationHeader) {
      return NextResponse.json({ code: "warehub_authentication_required" }, { status: 401 });
    }
    try {
      const response = await fetch(
        resolveOrchestratorTarget("http://orchestrator:8011/api/v1", pathPart),
        {
          method: "POST",
          headers: { "content-type": "application/json", authorization: authorizationHeader },
          body,
          cache: "no-store",
          redirect: "error"
        }
      );
      return new NextResponse(await response.text(), {
        status: response.status,
        headers: { "content-type": "application/json", "cache-control": "no-store" }
      });
    } catch {
      return NextResponse.json({ code: "temuflow_pending_unavailable" }, { status: 502 });
    }
  }

  const actor = requiresVerifiedActor(pathPart, request.method)
    ? await verifyActor(authorizationHeader)
    : null;
  if (requiresVerifiedActor(pathPart, request.method) && actor === null) {
    return NextResponse.json(
      {
        code: "marketplace_toggle_authentication_required",
        message: "Sign in again before submitting marketplace changes.",
        request_id: requestId,
      },
      { status: 401, headers: { "x-request-id": requestId } }
    );
  }

  let lastError: unknown = null;
  const candidates = resolveOrchestratorApiBaseCandidates();

  for (const base of candidates) {
    const targetUrl = `${resolveOrchestratorTarget(base, pathPart)}${query}`;
    try {
      const response = await fetch(targetUrl, {
        method: request.method,
        headers: {
          "content-type": request.headers.get("content-type") ?? "application/json",
          cookie: cookieHeader,
          ...(requestId ? { "x-request-id": requestId } : {}),
          ...(idempotencyKey ? { "idempotency-key": idempotencyKey } : {}),
          ...(actor ? { "x-warehub-actor-login": actor.login, "x-warehub-actor-name": actor.name } : {}),
        },
        body,
        cache: "no-store"
      });

      const text = await response.text();
      return new NextResponse(text, {
        status: response.status,
        headers: {
          "content-type": response.headers.get("content-type") ?? "application/json",
          "x-request-id": response.headers.get("x-request-id") ?? requestId
        }
      });
    } catch (error) {
      lastError = error;
    }
  }

  const message = lastError instanceof Error ? lastError.message : "Orchestrator proxy failed.";
  return NextResponse.json(
    {
      code: "orchestrator_proxy_failed",
      message,
      request_id: requestId || "",
      details: {}
    },
    { status: 502, headers: { "x-request-id": requestId } }
  );
}

export async function POST(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  return proxyToOrchestrator(request, path);
}

export async function GET(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  return proxyToOrchestrator(request, path);
}

export async function PATCH(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  return proxyToOrchestrator(request, path);
}

export async function PUT(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  return proxyToOrchestrator(request, path);
}

export async function DELETE(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  return proxyToOrchestrator(request, path);
}

export async function HEAD(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  return proxyToOrchestrator(request, path);
}
