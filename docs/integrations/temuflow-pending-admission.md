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
WareHub user credential server-side). Revalidate the stable user UUID and approved account status with the trusted
backend; never promote a login header or caller-supplied seller to a grant.
Retest direct-route bypass and unapproved actors before rollout.

The helper starts disabled, only accepts server-loaded stage policy, uses
an authoritative inventory function, and receives the
already verified subject ID from that future trusted entry point. It then
persists only the pending frozen submission and its first actor/policy
attribution. The result is a local source revision, not upstream acceptance
or publication. No keys, owner grant fields, URL or seller are accepted from
the employee form. No public route, worker, send, stock action or authenticated route
adapter exists in this candidate. Provision storage explicitly against the
current local schema before wiring; this feature branch has not been deployed.

## Approved employee scope

The owner chose all approved WareHub employees for JV products. The
unwired adapter requires a verified canonical WareHub UUID and
`status=approved`; generic admin is not a bypass. It accepts no user grant
or user-selected seller/source, and requires the server's exact seller/source
mapping for the JV integration. Both policy account and authoritative
same-snapshot `Kid.account` must be JV; null or different accounts are
denied. The policy starts disabled. This is an intake entitlement, never a
Temu CREATE/publish authorization.
