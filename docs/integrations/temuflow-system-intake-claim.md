# System-owned real intake claim (storage candidate only)

Employees submit only in WareHub; the owner-configured source/seller/JV
policy replaces individual owner-issued grants for this workflow. The existing
pending route remains pending-only. This ledger is not reachable by any route,
worker, schedule, CLI, UI or network transport. The separate claim gate is
disabled by default. It is not the TEMUFLOW provider authorization for a real
Temu CREATE.

Provision the final frozen-submission schema and system-claim table explicitly
together in the same private, durable stage store. No automatic schema mutation,
state import, rearming or migration runs at startup. The previous schemas have
not been deployed by this work. If the pending schema has been independently
provisioned, plan an explicit checked migration for the recorded policy source
and do not backfill unverified attribution. The older manual journal is
unwired legacy preparation work; do not operate two claim ledgers for the same
seller/item. Existing attempted manual records, if any, must remain blocked
until jointly reconciled before this system ledger can claim that item.

A future trusted caller must validate the source owner policy and recompute the
digest from the current authoritative WareHub snapshot and the exact frozen
employee draft, never accept a digest supplied by the frontend. Preparation
persists immutable body identity, canonical fingerprint and a server-generated
idempotency key in a transaction. Start validates current latest frozen intent
and same policy, then commits PREPARED → SEND_STARTED once. A later revision,
expiry, restart, missing response or absent provider lookup cannot re-arm it.
Exact authenticated provider GET readback reconciles key and fingerprint only;
ACCEPTED means intake, not publication. No terminal state grants another send.

Before attaching an actual single POST transport, verify eligible provider
automatic system authorization, validated seller/source mapping, deploy and
owner scope, drift checking, no redirects/proxy and no outbound retries.
No stock or card updates may proceed before verified CREATE.
