# Automatic real intake transport: blocked, no POST implementation

The pinned provider contract at d1987b2 / OpenAPI 1.2.0 has no authenticated
capability preflight for the exact enabled automatic admission policy. It lists
the operation, schema, category, command and product routes; none attests
that this authenticated client is currently authorized for automatic real
intake for the intended source, seller and policy. A working OpenAPI/health
GET, a write scope, or stored categories do not establish that. Default-off
WareHub pending and read functionality is unchanged.

Before consuming a claim, require a provider-owned authenticated read contract
returning positive exact client/source/seller/policy identity, environment and
bound operation, automatic-admission eligibility and current capability
version/expiry. Missing, stale, disabled, ambiguous or contradictory responses
cannot claim or send. Provider must still enforce the policy again at intake
and before Temu CREATE; a preflight is not an authorization bypass.

No sender, credential configuration, queue or stock action is supplied here.
When that contract exists and staging activation is approved, the sender may
obtain the durable one-use claim then pass its exact bytes/key and If-Match
once to the fixed HTTPS operation on the approved origin. No proxy, redirects,
or transport retries. Use only the provider service key, never the employee
token. A 202 is provisional and does not include the stored request fingerprint;
the exact key lookup must correlate the command ID, original fingerprint and
known state before marking accepted. Missing, mismatch, network failure or crash
leaves SEND_STARTED/UNKNOWN locked; no response can authorize another POST.

## v1.3 binding report (negative only)

The local provider commit `3425354` adds the fixed authenticated GET
`/api/external/v1/capabilities/automatic-intake/`. The unwired stage reader
can decode it only with an explicitly enabled, trusted server configuration
of exact provider client, source, seller and policy version. It requires
products:read and products:write for this future automatic-intake binding;
a read-only credential may retrieve information but is not this preclaim
identity. Unknown versions/fields/blockers, missing config, absent scope,
or mismatched IDs fail closed. OpenAPI 1.3.0 permits only `ready: false`;
a purported true for 1.3.0 is rejected as malformed. Future positive
readiness needs an explicitly reviewed positive contract, exact owner
configuration, no blockers, and separate activation. None is provided
by this change.
