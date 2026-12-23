# Explicit Stage record-only prepare-only step

Existing paired v1.6 provider pin includes a hash of the actual idempotency key.
The normal ledger generates that key when preparing the frozen intent. Before
arming the sender, prepare the one approved, already allocated and frozen intent
locally, using the same ledger and the same exclusive worker lock. This is
not a publication, provider request or test substitute for actual intake.

Separate approval is required for the actual prepare operation. Only after the
normal authenticated pending-intake path has verified the complete draft and
allocated one official target, create the exact local PilotPin using the frozen
source digest and the record-only provider fingerprint. Keep worker and send
flags 0, and do not mount the provider API key in this dedicated process.
Use the reviewed Stage configuration, exact pinned KID and existing private
journal; do not provision or modify an existing journal as part of this action.

```bash
TEMUFLOW_RECORD_ONLY_PREPARE_ONLY_ENABLED=1 python -m src.sofort_orchestrator.application.temuflow_prepare_only
```

No arguments, arbitrary KID, body or path are accepted; its Stage gate defaults
off. Current authoritative allocated inventory is read (GET only, never a new
allocation), and the existing staff eligibility decision is rechecked.
Only the real existing ledger can create PREPARED. Output contains only source
revision, SHA-256 of canonical body and SHA-256 of generated idempotency key.
The exact unchanged PREPARED receipt can be read back after a lost output without
issuing a new key. Any drift, already-started/unknown/accepted/rejected receipt
or mismatched binding stops; never delete, rewrite or re-arm it.

Use these digests for the separate protected provider pin. Normal worker then
resumes that exact PREPARED intent under its existing approved sender gates.
Do not enable the worker or send until the matching provider pin, held ingress
ACL/network/route and single real submission have been reviewed and approved.
