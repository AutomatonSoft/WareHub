# WareHub real CREATE presentation (unwired)

The separate pure projection reads only a command verified by the exact
idempotency-key lookup and the same current WareHub external product's
authenticated TEMUFLOW status. It compares the stored request fingerprint,
the product identity, and the initial provider version/revision. The local
intent revision is a separate value. HTTP 202 by itself is not accepted
command evidence. Accepted intake, preparing, blocked, and waiting for
CREATE confirmation have distinct WareHub-facing descriptions.

Real CREATE confirmation needs non-mock provider facts, same-version
confirmed CREATE readback, confirmed shop ownership, and a consistent
canonical goods ID. Missing, contradictory, older, unknown or mock
information fails closed. An ACTIVE_REPORTED listing can be described as
“Temu reports active,” not “published” and not proof of buyer visibility.
Canonical provider 1.3.0 exposes only NOT_PROVEN for buyer visibility.
Extending the separate visibility result to proven requires a reviewed
provider contract and its own buyer-facing evidence, never a status label.

The existing mock/legacy marketplace views, routes, worker and network use
are unchanged. These isolated types/labels are not yet called by the UI.
