# Internal WareHub pending admission (not activated)

The public gateway currently sends the TEMUFLOW prefix through the frontend.
The frontend revalidates the browser bearer at WareHub `/auth/me` and forwards
a derived login/name, but the existing orchestrator route accepts a nonempty
actor header. The general gateway has a direct orchestrator fallback for
other paths; the orchestrator also has internal peers. Neither the existing
actor header nor a service token meant for inventory alone is sufficient
proof of an employee's permission to submit for a particular seller.

Before exposing any new route, keep browser and alternate gateway paths from
reaching a restricted internal handler directly. Strip inbound actor/proxy
assertion headers; bind the internal handler to authenticated trusted ingress
with a dedicated, narrowly scoped identity (or independently revalidate the
WareHub user credential server-side). Check a stable account ID and the actual
marketplace seller/KID permission in a trusted entitlement service; do not
promote `auth/me` login, a generic logged-in role or request-supplied seller to
a grant. No seller-scoped entitlement implementation was found attached to
the current TEMUFLOW route. Retest direct-route bypass and unprivileged actors
before rollout.

The helper starts disabled, only accepts server-loaded stage policy, requires
explicit entitlement and authoritative inventory functions, and receives the
already verified subject ID from that future trusted entry point. It then
persists only the pending frozen submission and its first actor/policy
attribution. The result is a local source revision, not upstream acceptance
or publication. No keys, owner grant fields, URL or seller are accepted from
the employee form. No public route, worker, send, stock action or entitlement
adapter exists in this candidate. Provision storage explicitly against the
current local schema before wiring; this feature branch has not been deployed.
