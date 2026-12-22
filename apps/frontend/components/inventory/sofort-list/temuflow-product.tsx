"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  enqueueTemuflowProduct, loadTemuflowJob, loadTemuflowProduct, loadTemuflowPendingMode, submitTemuflowPendingIntake,
  type TemuflowFulfillment, type TemuflowOperation, type TemuflowSnapshot,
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

const deliveryDayFields = [
  ["handling_days", "Days before dispatch"],
  ["transit_min_days", "Minimum transit days"],
  ["transit_max_days", "Maximum transit days"],
] as const;
const types = [["handling_day_type", "Dispatch day type"], ["transit_day_type", "Transit day type"]] as const;
const emptyDelivery = { handling_days: "", transit_min_days: "", transit_max_days: "", handling_day_type: "", transit_day_type: "" };

function parseDelivery(fields: typeof emptyDelivery, realIntake: boolean): TemuflowFulfillment {
  const days = deliveryDayFields.map(([key]) => {
    const raw = fields[key];
    if (!/^\d{1,3}$/.test(raw) || Number(raw) > 365) {
      throw new Error("Enter whole delivery days between 0 and 365.");
    }
    return Number(raw);
  });
  const [handling_days, transit_min_days, transit_max_days] = days;
  if (transit_min_days > transit_max_days) throw new Error("Minimum transit days cannot exceed maximum.");
  const { handling_day_type, transit_day_type } = fields;
  if ((handling_day_type !== "business" && handling_day_type !== "calendar")
    || (transit_day_type !== "business" && transit_day_type !== "calendar")) {
    throw new Error("Select the day type for both dispatch and transit.");
  }
  const daysForMarket = { market: "DE" as const, handling_days, transit_min_days, transit_max_days };
  if (realIntake) return { ...daysForMarket, handling_day_type, transit_day_type, availability_type: "in_stock" };
  if (handling_day_type !== transit_day_type) throw new Error("Different day types require real TEMUFLOW intake.");
  return { ...daysForMarket, day_type: handling_day_type };
}

export function TemuflowProductSection({ kidId }: { kidId: number }) {
  const [opened, setOpened] = useState(false);
  return (
    <details className="mb-4 rounded-[var(--radius-card)] border border-border/70 bg-card p-4"
      onToggle={event => { if (event.currentTarget.open) setOpened(true); }}>
      <summary className="cursor-pointer font-medium">TEMUFLOW</summary>
      {opened && <TemuflowProduct key={kidId} kidId={kidId} />}
    </details>
  );
}

export function TemuflowProduct({ kidId }: { kidId: number }) {
  const [realIntake, setRealIntake] = useState<boolean>();
  const [snapshot, setSnapshot] = useState<TemuflowSnapshot>();
  const [statusError, setStatusError] = useState("");
  const [jobMessage, setJobMessage] = useState("");
  const [jobId, setJobId] = useState("");
  const [busy, setBusy] = useState(false);
  const [operation, setOperation] = useState<TemuflowOperation>("create");
  const [ean, setEan] = useState("");
  const [delivery, setDelivery] = useState(emptyDelivery);
  const [editDelivery, setEditDelivery] = useState(false);
  const showDelivery = operation === "create" || (operation === "update" && editDelivery);
  const [fields, setFields] = useState(JSON.stringify(templates.create, null, 2));
  const submission = useRef<{ contents: string; id: string } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void loadTemuflowPendingMode(controller.signal).then(result => {
      if (!controller.signal.aborted && typeof result.enabled === "boolean") setRealIntake(result.enabled);
      else if (!controller.signal.aborted) setStatusError("TEMUFLOW intake mode could not be verified.");
    }).catch(() => {
      if (!controller.signal.aborted) setStatusError("TEMUFLOW intake mode could not be verified.");
    });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (realIntake !== false) return;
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
  }, [kidId, jobId, realIntake]);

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
    if (busy || statusError || realIntake === undefined) return;
    try {
      const values: unknown = JSON.parse(fields);
      if (!values || typeof values !== "object" || Array.isArray(values)) throw new Error("Enter a JSON object.");
      if ("fulfillment" in values) throw new Error("Enter the delivery terms in the dedicated delivery fields, not in JSON.");
      const draft = { ...values, operation, ...(showDelivery ? { fulfillment: parseDelivery(delivery, realIntake) } : {}) };
      const selectedEan = operation === "create" ? ean : "";
      if (realIntake) {
        setBusy(true);
        setJobMessage("Saving the submission in WareHub…");
        const result = await submitTemuflowPendingIntake(kidId, selectedEan, draft);
        if (!Number.isSafeInteger(result.local_source_revision) || result.local_source_revision < 1) {
          throw new Error("WareHub did not confirm the submission. Publication is not confirmed.");
        }
        setJobMessage(`Saved in WareHub (revision ${result.local_source_revision}). Not yet accepted or published by TEMUFLOW.`);
        setBusy(false);
        return;
      }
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

  if (realIntake === undefined) {
    return <p role="status">{statusError || "Checking TEMUFLOW intake mode…"}</p>;
  }
  const state = snapshot?.publication.state;
  return (
    <section className="mx-auto max-w-3xl space-y-4 rounded-xl border p-5">
      <div role="status">
        {realIntake ? <p>Save one product for TEMUFLOW intake. This does not confirm publication.</p> : <>
        <p>Isolated mock only. No Temu publication or change is performed.</p>
        {statusError ? <p>{statusError === "TEMUFLOW_DISABLED" ? "TEMUFLOW mock is disabled." : statusError}</p>
          : <p>{state ? states[state] ?? states.unknown : "Checking TEMUFLOW…"}</p>}
        {snapshot && <p>Available stock: {snapshot.inventory.available_quantity ?? "unknown"} · Recorded stock: {snapshot.inventory.recorded_quantity ?? "unknown"}</p>}
        {!!snapshot?.publication.blockers?.length && <ul className="break-all">{snapshot.publication.blockers.map(blocker => <li key={blocker}>{blocker}</li>)}</ul>}
        {snapshot?.publication.error && <p>{snapshot.publication.error}</p>}
        </>}
      </div>
      <form className="space-y-3" onSubmit={submit}>
        {!realIntake && <label className="block">Operation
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
        </label>}
        {realIntake ? <label className="block">Linked JV EAN
          <input className="ml-2 rounded border p-2" inputMode="numeric" pattern="[0-9]{8,14}" value={ean}
            disabled={busy} required onChange={event => setEan(event.target.value)} />
        </label> : operation === "create" && <label className="block">Linked EAN
          <select className="ml-2 rounded border p-2" value={ean} disabled={busy} required onChange={event => setEan(event.target.value)}>
            <option value="">Select EAN</option>
            {snapshot?.inventory.eans.map(value => <option key={value}>{value}</option>)}
          </select>
        </label>}
        {operation === "update" && <label className="block">
          <input type="checkbox" className="mr-2" checked={editDelivery} disabled={busy}
            onChange={event => {
              const enabled = event.target.checked;
              const stored = snapshot?.publication.fulfillment;
              if (enabled) setDelivery(stored ? {
                handling_days: String(stored.handling_days),
                transit_min_days: String(stored.transit_min_days),
                transit_max_days: String(stored.transit_max_days),
                handling_day_type: "day_type" in stored ? stored.day_type : stored.handling_day_type,
                transit_day_type: "day_type" in stored ? stored.day_type : stored.transit_day_type,
              } : emptyDelivery);
              setEditDelivery(enabled);
            }} />Change delivery terms
        </label>}
        {realIntake && <p>Product availability: In stock. WareHub verifies the actual quantity separately.</p>}
        {showDelivery && <fieldset className="space-y-2 rounded border p-3" disabled={busy}>
          <legend className="px-1 font-medium">Temu delivery terms · Germany</legend>
          <p className="text-xs text-muted-foreground">Use the terms for this product. The marketplace must support the selected terms before publication.</p>
          <div className="grid gap-2 sm:grid-cols-2">
            {deliveryDayFields.map(([key, label]) => <label key={key} className="block">
              {label}
              <input type="number" min={0} max={365} step={1} required className="block w-full rounded border p-2"
                name={key} value={delivery[key]} onChange={event => setDelivery({ ...delivery, [key]: event.target.value })} />
            </label>)}
            {types.map(([key, label]) => <label key={key} className="block">{label}
              <select className="block w-full rounded border p-2" name={key} required value={delivery[key]}
                onChange={event => setDelivery({ ...delivery, [key]: event.target.value })}>
                <option value="">Select day type</option>
                <option value="business">Working days</option>
                <option value="calendar">Calendar days</option>
              </select>
            </label>)}
          </div>
        </fieldset>}
        {operation !== "set_stock" && <label className="block">Product data (JSON)
          <textarea className="block w-full rounded border p-3 font-mono" rows={12} value={fields} readOnly={busy}
            spellCheck={false} onChange={event => setFields(event.target.value)} />
        </label>}
        <Button type="submit" disabled={busy || (!realIntake && (!snapshot || !!statusError || state === "manual_review"
          || (operation === "create" ? state !== "not_submitted" : state === "not_submitted")))}>{realIntake
          ? "Submit for TEMUFLOW intake" : "Queue mock operation"}</Button>
        <p role="status" className="break-all">{jobMessage}</p>
      </form>
    </section>
  );
}
