# TEMUFLOW 1.4 record-only intake

Provider artifact: warehub-v1-integration-1.4.0.zip, SHA-256 0d53bc3a51c46d6ff7ff54a98a4c101cda8f6c7067a4746f7bc242b2eb5d17fc; provider source 03f8768. The old 1.3 GET remains negative-only and is not interpreted as 1.4 readiness.

The new trusted caller verifies authenticated 1.4 client, source, seller, policy version (nullable before initial intake), scopes and strictly shaped status. It requires intake_ready and absence of an already accepted target before its one POST. The distinct ready flag, evidence ID, and accepted target convey operator evidence for that exact accepted work and never authorize a new POST or Temu dispatch. It sends exact persisted bytes once with durable Idempotency-Key, distinct persisted X-Request-Id, If-Match "0", and X-WareHub-Record-Only:true. Provider fingerprint includes a top-level record_only:true; the original frozen digest and legacy JSON fingerprint are independently checked. Omitting/changing the header, bytes or immutable pins is not a valid replay. This caller exposes no replay or repeat POST after SEND_STARTED, including 5xx, timeout, crash or 404.

Only authenticated exact-key/fingerprint GET resolves acceptance; a provisional HTTP 202 alone is not proof. GET may be repeated after process restart using the persisted claim. Once exact command acceptance is proven, the caller may read the exact revision-1 product; publication and buyer visibility remain separate facts. No Temu authorizer or publisher routes are used.

Install only in Stage with an explicitly approved client/source/seller and isolated single-writer durable journal. The opt-in caller and ledger require separate deliberate enable, and no route, worker, UI, credentials or scheduler are installed by this change. The source caller takes only trusted inputs; re-read the current authoritative source and recompute its frozen digest before calling, never take a browser digest as truth. Provision the revised journal schema explicitly; existing pre-1.4 rows must not be converted or re-armed. If storage is already provisioned, a checked schema migration (new nullable unique record_only_request_id; leave old rows NULL) is needed before use. Outbound network was not exercised in this change.

## Dormant WareHub runner and recovery

The existing authenticated `POST /api/v1/orchestrator/temuflow/{kid_id}/pending-intake` still does not call TEMUFLOW: it revalidates the employee against WareHub Auth, reads the internal inventory snapshot, and stores the draft and submitter identity. The Stage lifespan runner wakes every minute and looks up only the exact owner-pinned KID, local revision and submitter UUID in that same store; it does not send arbitrary pending drafts. The owner pin is the current local allowlist for this single initial pilot. It re-reads inventory through the established service-only namespace, compares exact seller/source/namespace, EAN/category, revision, frozen digest and provider fingerprint, then takes the one-shot ledger claim. Never persist a user bearer. No per-user action in TEMUFLOW is required.

- `TEMUFLOW_RECORD_ONLY_WORKER_ENABLED` and separately `TEMUFLOW_RECORD_ONLY_SEND_ENABLED` both default to 0. Enabling only the worker lets previously claimed operations reconcile; leaving send off or disabling new pending submissions does not resurrect or re-send them.
- `TEMUFLOW_RECORD_ONLY_PILOT_FILE` is protected server configuration: kid, local_source_revision, ean, category_id, source_digest, provider_fingerprint, submitter_id, client_id, source_id, seller_id, policy_version (nullable for first intake). Keep the exact local pin until unknown work is accounted for. For readback only policy version may evolve; scoped client/source/seller must still match. `TEMUFLOW_RECORD_ONLY_API_KEY_FILE` is separately provisioned through the secret store, not the journal.
- On restart, SEND_STARTED/UNKNOWN invokes only exact-key GET. ACCEPTED reads the exact command/product and records a sanitized status projection, stopping on confirmed/rejected CREATE. Intake acceptance and buyer visibility are different facts; the projector never asserts buyer visibility. No admin or Temu writes are permitted by this worker.
- Deploy with one Stage orchestrator replica (and one durable private journal); the SQLite lock still prevents duplicate POST on concurrent consumers. Provision the new journal or explicitly migrate an existing one: add nullable `record_only_request_id` (unique across non-NULL values) and nullable `record_only_status` using the appropriate reviewed migration process, never on application startup. Retain old records NULL and non-executable. No schema migration was run here.
- Source admission authenticates the employee at submission. Immediately before spending the local send claim, the worker asks the Stage backend's internal `POST /internal/temuflow/jv/employee-eligible` for the exact UUID. The backend queries its current authoritative users table and returns only a no-store eligibility boolean. Missing/deleted/non-approved users, unexpected role, service auth, malformed bodies and unavailable backend fail closed. Pre-send checks do not run for already attempted work: revocation never prevents read-only reconciliation. The public gateway explicitly denies this internal prefix. Keep the exact owner-configured pilot submitter; no browser bearer is saved or sent by the worker.
- Provision `TEMUFLOW_JV_ELIGIBILITY_TOKEN_FILE` out of Git, only in the two Stage services, with a distinct 32–128-character ASCII secret (letters/digits/hyphen/underscore). It is not the ordinary backend/browser, inventory-service or TEMUFLOW provider credential. Do not put it in shared environment config readable by other services. This new route accepts exactly one UUID, no listing or mutation. Current WareHub auth schema has global approved user/admin status, not a per-user JV membership table. The contract applies that existing approved-employee policy only within the separately verified JV owner/inventory scope; if a dedicated JV staff subset is required, add an authoritative membership field before broad enable. The worker remains dormant and initial pilot pins/one durable journal instance remain required.

## Review and release separation

This is a source candidate only. Base Stage and production Compose are unchanged. The optional Stage-only overlay is not used by ordinary Stage CD. PR CI only renders it with dummy file paths and flags disabled. The overlay uses one existing orchestrator container with one Uvicorn process, the existing durable /app/data volume plus a private subdirectory, and a volume-local lock. Do not deploy parallel projects or volumes for the same pilot. Keep all three protected files 0600 and readable by the exact service UID, out of Git, shared .env, GitHub artifacts and unrelated services. The backend receives only the eligibility file; orchestrator receives the three files. No frontend, gateway, other marketplace or production service receives these mounts.

After separate dormant deployment and provisioning approval, validate fixed image SHAs and actual project/volume identity, backup any existing private journal with all old records and permissions preserved, stop this worker (and pause new pending requests), and run the explicit Stage-only journal provisioner as orchestrator service UID via one-off command: python -m src.sofort_orchestrator.infra.temuflow_journal_provision init for a fresh store, upgrade only for a backed-up known older schema, then verify. It uses only /app/data/temuflow/record-only.sqlite3 and the adjacent private worker lock. It does not contact PostgreSQL or TEMUFLOW and is not called by startup. Do not remove volumes or replace/reset a committed journal on rollback. Standard CI/CD neither installs this overlay nor arms or provisions it. When it is eventually activated, ordinary deploy must preserve its overlay/drain configuration or wait until all claims are resolved.

Smallest approvals: (1) push this exact isolated WareHub branch and open a review PR only, not merge or deploy. (2) separately deploy dormant Stage code and provision the private journal with send off. (3) separately approve one real record-only POST, specifying exact stage URL, seller/source/client, KID/EAN, category, local revision and request fingerprint, after provider 1.4 evidence confirms intake eligibility. That permits only persistence in TEMUFLOW, not Temu CREATE or other writes. Verify source readback/recovery, secure key placement, private journal evidence, other marketplace non-regression, actual Stage roles and CI before arming. All approved employees are intended for JV product intake without individual grants; this candidate still sends only the exact initial pilot pin and is not general rollout.

## WareHub 1.5 split delivery

The shared Create Product and Sofort TEMUFLOW forms collect dispatch and
transit day types separately. A legacy saved `day_type` populates both
controls with that same unit, preserving its old representation; the legacy
job route may still send only a single unit. A real Stage form may be enabled
by the frontend server's `TEMUFLOW_REAL_PENDING_UI_ENABLED=1`; it uses only the
authenticated pending-intake route, never the mock status/job routes. It saves
an immutable local revision; neither this response nor the UI claims a Temu
submission or publication. Disabled, unknown or unavailable mode does not
fall back after a real intake failure.

The real form sends `handling_day_type` and `transit_day_type` even when both
units agree. These keys are mutually exclusive with legacy `day_type`.
The system pilot pin must specify `contract_version: "1.5.0"` for split terms;
legacy pins remain 1.4.0. The frozen source records the 1.5 header choice and
canonical body; the existing request digest, idempotency key and exact body
checks remain in force. Version 1.5 requires the independent 1.5 capability
endpoint before a send (never retry against the 1.4 endpoint); the canonical
provider fingerprint wrapper is unchanged. A new version does not relax JV
account, claim, owner-policy, duplicate, provider readiness or marketplace
publication gates. No configuration or real submission is included here.

WareHub JV products are always stock-only. The real form has no availability
selector or numeric marketplace product type. New split records freeze
`fulfillment.availability_type: "in_stock"`; missing split input is filled
server-side, and made-to-order is rejected, not relabelled. Existing 1.4
bodies are untouched. An old split body without the required stock value
cannot pass the 1.5 send gate and is not rewritten. The type is not a claim
of sellable units: quantity remains the independently read WareHub value.
