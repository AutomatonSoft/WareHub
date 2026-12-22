# WareHub automatic intake: source snapshot only

No sender, queue wiring, stock updates, startup migration, deployment flags or
activation are part of this candidate. The database-service adds an internal,
service-token and allowed-host protected GET using one SELECT with the existing
KID/EAN/quantity one-to-one relationships. The legacy inventory route is
unchanged. A missing quantity is not interpreted as zero.

The orchestrator helper takes this authoritative inventory envelope and the
authenticated employee's validated form input (price, structured delivery, media,
product fields). It does not infer which inventory price is the approved retail
price or guess missing fields. Construct/freeze the request under a trusted
owner-configured source/seller policy; do not accept these binding identifiers or
inventory envelope from the external client/browser. The snapshot is a coherent
inventory read at a point in time, not a lock across WareHub and TEMUFLOW.

Provision the intent schema explicitly in the private persistent service store;
do not run the schema automatically or connect this helper to requests yet.
Under a transaction, the same seller/namespace/KID and frozen content always
return the original intent (including if later intake is unknown). New content
gets the next monotonic local intent revision; old content does not re-arm.
All bodies here are CREATE revision 1 / If-Match 0; a new local revision is not
permission to send another CREATE. The one-shot intake journal remains the
send fence, including when a revised form arrives after acceptance or unknown.

Before wiring automatic intake: authenticate and authorize the WareHub employee,
confirm the owner-configured provider policy and operational allowlist, establish
the trusted internal service connection and durable shared store, recheck source
drift and claim once before the single request. Until provider CREATE readback is
verified, make no automatic stock/update actions; accepted is not published.
