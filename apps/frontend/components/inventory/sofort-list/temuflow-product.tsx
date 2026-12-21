"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  enqueueTemuflowProduct, loadTemuflowJob, loadTemuflowProduct,
  type TemuflowOperation, type TemuflowSnapshot,
} from "../../../app/client-api-temuflow";
import { Button } from "../../ui/button";

const operations: Array<{ value: TemuflowOperation; label: string }> = [
  { value: "create", label: "Create TEMUFLOW draft" },
  { value: "update", label: "Update TEMUFLOW draft" },
  { value: "set_source_price", label: "Update gross EUR source price" },
  { value: "set_stock", label: "Sync available stock" },
];
const templates: Record<TemuflowOperation, object> = {
  create: { title: "" },
  update: { title: "" },
  set_source_price: { source_price: { amount_minor: null, vat_rate_bps: null } },
  set_stock: {},
};
const states: Record<string, string> = {
  not_submitted: "Not submitted to TEMUFLOW",
  not_prepared: "Accepted by TEMUFLOW; preparation has not started",
  blocked: "Preparation blocked",
  mock_only: "Mock verified — not published",
  manual_review: "Manual review required — do not resend",
  rejected: "Rejected",
  unknown: "Publication not confirmed",
};

export function TemuflowProduct({ kidId }: { kidId: number }) {
  const [snapshot, setSnapshot] = useState<TemuflowSnapshot>();
  const [statusError, setStatusError] = useState("");
  const [jobMessage, setJobMessage] = useState("");
  const [jobId, setJobId] = useState("");
  const [busy, setBusy] = useState(false);
  const [operation, setOperation] = useState<TemuflowOperation>("create");
  const [ean, setEan] = useState("");
  const [fields, setFields] = useState(JSON.stringify(templates.create, null, 2));
  const submission = useRef<{ contents: string; id: string } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      let delay = 15000;
      try {
        const result = await loadTemuflowProduct(kidId, controller.signal);
        if (controller.signal.aborted) return;
        setSnapshot(result);
        setStatusError("");
      } catch (error) {
        if (controller.signal.aborted) return;
        const message = error instanceof Error ? error.message : String(error);
        setStatusError(message);
        if (message === "TEMUFLOW_DISABLED" || message === "WAREHUB_KID_NOT_FOUND") return;
        delay = 30000;
      }
      timer = setTimeout(poll, delay);
    }
    void poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [kidId, jobId]);

  useEffect(() => {
    if (!jobId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function pollJob() {
      try {
        const job = await loadTemuflowJob(jobId, controller.signal);
        if (controller.signal.aborted) return;
        const target = job.result?.results[0];
        if (target?.error) {
          setJobMessage([target.error.code, ...(target.error.details?.errors ?? []).map(error => `${error.field}: ${error.code}`)].join("; "));
        } else if (target?.data?.command_id) {
          setJobMessage(`Accepted by TEMUFLOW — not published. Command: ${target.data.command_id}${target.data.temu_apply ? ` · ${target.data.temu_apply}` : ""}`);
        } else if (job.status === "failed" || job.status === "completed") {
          setJobMessage(job.error?.message || "TEMUFLOW command not confirmed.");
        } else {
          timer = setTimeout(pollJob, 3000);
          return;
        }
        setBusy(false);
        setJobId("");
        submission.current = null;
      } catch (error) {
        if (controller.signal.aborted) return;
        setJobMessage(error instanceof Error ? error.message : String(error));
        timer = setTimeout(pollJob, 15000);
      }
    }
    void pollJob();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [jobId]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || statusError) return;
    try {
      const values: unknown = JSON.parse(fields);
      if (!values || typeof values !== "object" || Array.isArray(values)) throw new Error("Enter a JSON object.");
      const draft = { ...values, operation };
      const selectedEan = operation === "create" ? ean : "";
      const contents = JSON.stringify({ draft, selectedEan });
      if (submission.current?.contents !== contents) submission.current = { contents, id: crypto.randomUUID() };
      setBusy(true);
      setJobMessage("Waiting for the WareHub queue…");
      const job = await enqueueTemuflowProduct(kidId, submission.current.id, selectedEan, draft);
      setJobId(job.job_id);
    } catch (error) {
      setJobMessage(error instanceof Error ? error.message : String(error));
      setBusy(false);
    }
  }

  const state = snapshot?.publication.state;
  return (
    <section className="mx-auto max-w-3xl space-y-4 rounded-xl border p-5">
      <div role="status">
        <p>Isolated mock only. No Temu publication or change is performed.</p>
        {statusError ? <p>{statusError === "TEMUFLOW_DISABLED" ? "TEMUFLOW mock is disabled." : statusError}</p>
          : <p>{state ? states[state] ?? states.unknown : "Checking TEMUFLOW…"}</p>}
        {snapshot && <p>Available stock: {snapshot.inventory.available_quantity ?? "unknown"} · Recorded stock: {snapshot.inventory.recorded_quantity ?? "unknown"}</p>}
        {!!snapshot?.publication.blockers?.length && <ul className="break-all">{snapshot.publication.blockers.map(blocker => <li key={blocker}>{blocker}</li>)}</ul>}
        {snapshot?.publication.error && <p>{snapshot.publication.error}</p>}
      </div>
      <form className="space-y-3" onSubmit={submit}>
        <label className="block">Operation
          <select className="ml-2 rounded border p-2" value={operation} disabled={busy} onChange={event => {
            const next = event.target.value as TemuflowOperation;
            setOperation(next);
            setFields(JSON.stringify(templates[next], null, 2));
          }}>
            {operations.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
            <option disabled>Deactivate — unavailable</option>
            <option disabled>Reactivate — unavailable</option>
            <option disabled>Delete — unavailable</option>
          </select>
        </label>
        {operation === "create" && <label className="block">Linked EAN
          <select className="ml-2 rounded border p-2" value={ean} disabled={busy} required onChange={event => setEan(event.target.value)}>
            <option value="">Select EAN</option>
            {snapshot?.inventory.eans.map(value => <option key={value}>{value}</option>)}
          </select>
        </label>}
        {operation !== "set_stock" && <label className="block">Product data (JSON)
          <textarea className="block w-full rounded border p-3 font-mono" rows={12} value={fields} readOnly={busy}
            spellCheck={false} onChange={event => setFields(event.target.value)} />
        </label>}
        <Button type="submit" disabled={busy || !snapshot || !!statusError || state === "manual_review"
          || (operation === "create" ? state !== "not_submitted" : state === "not_submitted")}>Queue mock operation</Button>
        <p role="status" className="break-all">{jobMessage}</p>
      </form>
    </section>
  );
}
