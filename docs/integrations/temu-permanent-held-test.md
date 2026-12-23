# KID 4510: explicitly permanent Stage HELD test

This is an owner-confirmed one-time real transfer test with a deliberately
non-representative photograph. It can never be a valid public listing. The
existing v1.6 paired receiver permanently blocks changes, claim release,
preparation, authorization and publication. WareHub also reserves its
one official EAN and seller/KID submission slot indefinitely. A test namespace
does not make either resource reusable. No deletion or recovery by reset.

The new CLI is separate from the verified category admission API and has no
browser action or sender. Normal pending remains OFF. No new credentials,
schema migration, role, provider endpoint or category eligibility assertion.
Before any authorized run, deploy both source components and verify the exact
revision and current Stage flags. The database-service private allocator
supports an additive expected quantity/pool/target triple only for this exact
Stage test. With its separate test flag ON, even a legacy allocator POST
without this triple is rejected. Existing exact KID/pool approval and
row/advisory locks remain mandatory; quantity must match under the actual
ProductAttributes row lock before reservation.

## Protected pin

The private, mode-0600 pin file is canonical UTF-8 sorted compact JSON with no
line terminator and exactly the fields parsed by the CLI. It binds
PERMANENT_HELD_TEST_ONLY, permanent_reservation=true, current approved employee
UUID, JV seller alias/source/namespace, KID4510/source EAN4062292005305,
authoring revision5, category12145, quantity1, exact approved official target
EAN and pool id, saved and typed canonical SHA-256, exact image URL and byte
SHA-256, actual observed version/projection and rules receipt, and a timezone
aware validity window no longer than one hour. The expected pin SHA is the
existing policy id (64 hex characters). Keep the actual pin and sensitive
contents protected, never output them. Media is the owner-approved test
photo only, not evidence of product accuracy.

## Explicit operator execution: NOT performed by this source change

- The separate operator process receives TEMUFLOW_PERMANENT_HELD_TEST_ENABLED=1,
  protected TEMUFLOW_PERMANENT_HELD_TEST_PIN_FILE path and expected
  TEMUFLOW_PERMANENT_HELD_TEST_PIN_SHA256; existing Stage JV policy and
  TEMUFLOW_PENDING_POLICY_ID equals that digest. Ordinary pending, all sender/
  mock flags, worker and record-only API credentials remain disabled. Database
  service must separately enable WAREHUB_TEMU_PERMANENT_HELD_TEST_ENABLED=1
  only for the exact previously approved Stage allocator pool/KID/source/target.
  Existing service and eligibility tokens are reused; no TEMUFLOW sending key.
- Under the existing journal lock the CLI verifies no existing seller/KID
  intake, exact current saved actor revision, canonical typed data, current
  employee eligibility, actual authenticated local catalog projection
  (observed, not verified), non-electric required Power Supply only, exact one
  Stage media URL and downloaded content digest, current inventory and exact
  allocation eligibility. Reads are bounded; no direct provider access.
- It rechecks actor, current saved revision and expiry, writes an exclusive
  fsynced admission marker before the one private allocation request, then
  uses the existing locked allocator and frozen submission implementation.
  The marker remains on any failure, including lost allocation response.
  Stop and inspect; no repeat or reset. All claims are retained.
- Result is a local frozen intent only, not PREPARED, not transmitted and
  not public. A separately authorized existing prepare-only process can use
  the same owner policy digest and exact frozen pin, with pending enabled
  only in its isolated process, not on the ordinary web API. The subsequent
  separately approved one v1.6 record-only transmission must produce the
  permanent paired HELD receipt, with zero publish/authorization/attempts.
  No test data may be reclassified as a real listing.

Current category12145's real observed attribute projection is required and
checked, but seller eligibility, shipping and V3 origin contract remain
unverified. Neither the normal verified schema endpoint nor publication
gate is changed.


## Stage backend restart protection

A backend restart must not trigger an unrelated deletion. Stage startup now
skips both the automatic inactive-intake purge and automatic orphan-photo
cleanup scheduler regardless of their environment switch. Production and
ordinary non-startup request behavior are unchanged. The existing
SKIP_DB_MIGRATIONS=1 flag skips SQLx startup migration in Stage; no migration
files change in this source fix. Ordinary Stage CI/CD still performs its
existing migration checks and deployment; require read-only proof of zero
pending migrations beforehand. The later isolated held-test service restart
uses SKIP_DB_MIGRATIONS=1 after the same proof, with admin bootstrap disabled.
Do not bypass standard CI/CD or execute schema changes for this test.
No DELETE, cleanup, or migration was executed in this source change.
