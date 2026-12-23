# WareHub TEMU tab and 1.6 identity candidate

The `TEMU` tab is a regular Create Product marketplace tab. Its JV scope is
the current WareHub inventory account, not the presence of a site EAN. The
form is typed and locale-aware; it never shows the old JSON accordion, and
it never reserves an EAN, opens another marketplace's publish dialog, calls
the old mock job API or submits merely because the tab opened. Existing
stock fields are read-only and labelled recorded, not available for sale.

The additive allocation model binds one WareHub JV KID, its exact current
source EAN, one official imported pool entry, and the separate TEMU EAN to a
server UUID. Multiple KIDs may have the same authoritative legacy source
EAN; a new, globally distinct TEMU target EAN and allocation UUID are
still required per KID. The source may not be another KID's allocated
TEMU target. This does not authorize changing or duplicating catalogue
EANs in any legacy write path. The private allocator is off by default and reachable only from the authenticated,
owner-scoped pending flow when configured. It locks the authoritative source, quantity and
allocation when called; the exact pool row checks checksum, GTIN14 alias
collisions, and other EAN fields on the same item. The pending route verifies eligibility and the exact Stage KID before calling
this service. Existing linked TEMU EANs without allocation proof fail
closed. The allocator does not change any marketplace publication status.
Do not apply the migration or provision credentials for this source review.

For contract 1.6, the encoder replaces legacy variant `ean` with the
server-owned `source_ean`, `temu_ean` and `temu_allocation_id`. It leaves
`variant_id`, `seller_sku`, `available_quantity`, split terms and
`in_stock` unchanged. UI cannot assert the allocation. Legacy 1.4 and 1.5
request and journal shapes are untouched by this serializer.

## Default-off pending and worker wiring

The typed form submits only to Stage's authenticated
`/temuflow/{kid}/pending-intake-v1-6` (no legacy or mock fallback). The
server requires a current approved employee, pre-provisioned local journal,
and explicit exact `WAREHUB_TEMU_V16_KID_ID` on both services. The private
allocator is behind its own off-by-default flag, normal WareHub internal
service auth and the existing separate eligibility secret file, which needs
an approved read-only mount into services as well as orchestrator. The
public gateway denies the internal path. Browser fields cannot supply
target EAN, allocation UUID or quantity. A retry after a successful pool
reservation reuses the same allocation and a byte-equivalent frozen draft
reuses the same local revision; no automatic remote retry exists.

Before processing, both worker flags remain default-off. A new 1.6 POST
requires the separately approved exact pilot pin (local revision, SHA,
provider fingerprint, employee, client/source/seller, source EAN, target
EAN, allocation UUID, positive exact quantity), a matching fresh private
snapshot and successful employee recheck, and authenticated
`/api/external/v1/capabilities/automatic-intake/evidence-v1-6/` with positive
record-only intake readiness. Existing 1.4/1.5 claims remain readback-only;
no first POST is allowed for them in this candidate. The 1.6 POST keeps
`X-WareHub-Contract-Version: 1.6.0` and the existing record-only header,
bytes and stable idempotency key. A local receipt is not acceptance or
publication. Category-specific requirements may still block a card at
provider validation; the form does not fabricate unmapped characteristics.

Rollout separately requires review/applying 0055, existing durable store
verification, scoped Stage configuration, eligible exact real product data
and provider 1.6 readiness. No credentials, flags, live verification,
allocation, receipt, or provider request were used to prepare this change.

## Barcode rollout interlock

Keep allocation and sender disabled. Apply additive migration 0055 before
starting any build with the new guards. Drain all older database-service
instances and outstanding JV/XL/Shopware writer jobs; start only new
guarded code before enabling the first exact Stage allocation. Do not
allow old processes or direct database import/update utilities to coexist
with allocation: the shared PostgreSQL lock is an application protocol,
not a generic database trigger. Verify the PostgreSQL row/GTIN lock order,
both concurrent winners, historic imported-product/EANUsage aliases, and
catalogue query cost before any flag is changed. Rollback must first
disable intake and sending and drain active work; do not restore
unguarded writers while a durable paired allocation exists.

### Boundary of outbound barcode protection

The Stage guards cover the repository-owned barcode-bearing OTTO,
eBay Inventory and explicit Trading item specifics, Hood and Kaufland
write paths. Stage records a canonical hold before those sends, without
using a source SKU as proof and without releasing evidence on ambiguous
transport errors. JV/XL local catalog writes and the pinned Shopware
creation claim use the same lock.

An eBay Trading relist is different: its wire request passes only an
item ID, and this call site has no authoritative complete set of the
remote item's inherited product and variation identifiers. Its locally
linked source EAN cannot prove all of them. Other systems, direct
seller dashboards, older deployments and existing remote products
without canonical local evidence also remain outside this guarantee.
No generic shared-pool fallback is enabled by this source.

For the first Stage record-only pilot, require an exact dedicated
owner-authorized official EAN and verify its canonical aliases are not
already in use, including separately authorized read-only checks for
external channels with incomplete local evidence. Quiesce unguarded
writers and inherited relists during the exact pilot window; no new
provider calls were added to implement these guards. For general roll-
out, reserve the TEMU barcode namespace at import in a dedicated,
exclusive official pool and enforce that namespace across systems that
can publish, including any out-of-repository writer. The dedicated pool
and the external pilot evidence are not implemented or verified here.

### Exact Stage pin and guarded activation

The pilot now requires all four static settings before allocation:
`WAREHUB_TEMU_V16_KID_ID`, `WAREHUB_TEMU_V16_POOL_ID` (exact existing
official row), `WAREHUB_TEMU_V16_SOURCE_EAN`, and
`WAREHUB_TEMU_V16_POOL_EAN` (separate validated EAN-13). Changing a pin
does not retarget an existing allocation. No scanning or next-free
fallback; trusted user authorization, same-transaction quantity,
historical collisions and durable proof apply to that exact row.
Unknown/disputed identifiers or absent pool row block. Verification of
external lineage and owner approval precede configuring any real value.

Only the exact configured Stage pilot barcode accrues a new pre-send
hold, and only if `WAREHUB_TEMU_V16_BARCODE_GUARD_ENABLED=1`. Unrelated
barcodes and dormant setup add no new holds. Stage looks up exact
canonical potential allocations by index so a committed allocation
continues denying aliases even with guard/config off. The extra exact
lookup has not been measured. Before changing any pin/guard, apply
0055, stop admissions, drain old/in-flight writers, install identical
guard/pin in every approved writer from the same build, verify, then
allow the allocator separately. Never switch flags live while requests
that previously passed without a hold are in flight. Pending and
sender flags remain separate. Known bypasses remain pilot blockers.

Allocator/snapshot and scoped outbound hold inputs use a 750 ms
PostgreSQL lock wait budget per lock statement, not an end-to-end SLA.
A timeout returns a closed/unavailable response, not a retry. Review
transaction/query performance before activation. eBay checks centrally
before the actual inventory PUT and repeats conservatively only on the
path that might create a merchant location earlier; exact durable hold
is idempotent. No bypass token is passed to the client.
