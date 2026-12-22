# WareHub one-item real intake journal (not wired or enabled)

The separate local journal is not a sender, grant issuer, UI, API route,
worker, migration or startup action. It approves nothing. A future manually
enabled stage-only operator workflow must bind trusted owner authorization
to the named actor, target seller, KID/EAN, actual verified source revision,
external product ID and exact one-SKU CREATE body. The existing inventory
endpoint provides no source revision; the caller must obtain a real,
authoritative comparable revision before using this primitive. Grant IDs
and clocks must come from the trusted workflow, never browser fields.

Provision a separate service-owned private directory and 0600 regular file
on a persistent local filesystem with SQLite locking and durable sync.
Set retention and private backup policy: the file contains request bytes
and key, never the provider bearer. Initialize explicitly, never from
service startup. Treat file absence, SQL failure, corrupt or restored stale
storage as a stop condition, not permission to create/reset a ledger.
Do not make multiple independent copies for the same canary authority.

One transaction freezes the bytes and both hashes; the next consumes
the PREPARED attempt into durable SEND_STARTED before anything may be sent.
A crash, missing lookup, fingerprint mismatch or unknown result never
permits another send. Valid evidence is the verified provider lookup by the
same key and canonical fingerprint; ACCEPTED proves intake only, not Temu
CREATE. This first-item ledger deliberately never frees seller-item keys
or re-arms attempts automatically, including on terminal readback or expiry.
No write workflow, publication grant, stock update or UI is implemented.
