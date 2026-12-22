# WareHub TEMU tab and 1.6 identity candidate

The `TEMU` tab is a regular Create Product marketplace tab. Its JV scope is
the current WareHub inventory account, not the presence of a site EAN. The
form is typed and locale-aware; it never shows the old JSON accordion, and
it never reserves an EAN, opens another marketplace's publish dialog, calls
the old mock job API or submits merely because the tab opened. Existing
stock fields are read-only and labelled recorded, not available for sale.

The additive allocation model binds one WareHub JV KID, its exact current
source EAN, one official imported pool entry, and the separate TEMU EAN to a
server UUID. The private allocator is off by default and reachable only from the authenticated,
owner-scoped pending flow when configured. It locks the authoritative source, quantity and
allocation when called; pool selection checks checksum, GTIN14 alias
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
Do not enable the generic shared-pool allocator on this evidence alone.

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
