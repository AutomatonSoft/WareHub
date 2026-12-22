# TEMU in the JV publication chooser

TEMU is separate from the normal site IDs and generic EAN pool. The checkbox
is disabled until an employee completes the typed TEMU form and an authorized,
nonmutating Stage eligibility GET confirms the exact current KID, employee JV
entitlement, one-item owner policy, positive authoritative quantity and the exact
owner-approved free pool row or a valid existing proof. It checks both the
frozen pending intent and worker journal before showing eligibility. Otherwise
the row explains separate setup and opens the typed TEMU tab without submitting.
The private GET uses a bounded read-only snapshot with no row/advisory locks,
allocations or claims; the response exposes only a boolean. First-time intake
can become selectable when the pinned official slot is still free and both
GTINs pass the same collision checks used by the atomic allocator.

Readiness is only a short-lived UI indication (30 seconds) paired with the exact
captured draft and source EAN. Confirmation re-captures and compares the draft,
then sends the existing protected 1.6 local-pending POST exactly once as its own
task. The POST remains authoritative and rechecks actor, draft, closed state,
owner pin and stock, and atomically reserves the exact pinned pool row if
still free; neither endpoint publishes to Temu. Its freeze transaction rejects
any conflicting second local intent even before the worker journal exists. The
legacy pending endpoint cannot handle the exact v1.6 pinned KID.
Results are reported separately and an uncertain result is not retried.
The normal channel selector, IDs and actions do not carry TEMU. No enablement
or real endpoint calls were performed in source validation.
