# WareHub TEMU tab and 1.6 identity candidate

The `TEMU` tab is a regular Create Product marketplace tab. Its JV scope is
the current WareHub inventory account, not the presence of a site EAN. The
form is typed and locale-aware; it never shows the old JSON accordion, and
it never reserves an EAN, opens another marketplace's publish dialog, calls
the old mock job API or submits merely because the tab opened. Existing
stock fields are read-only and labelled recorded, not available for sale.

The additive allocation model binds one WareHub JV KID, its exact current
source EAN, one official imported pool entry, and the separate TEMU EAN to a
server UUID. The private allocator is off by default and not invoked by any
route in this candidate. It locks the authoritative source, quantity and
allocation when called; pool selection checks checksum, GTIN14 alias
collisions, and other EAN fields on the same item. Real eligibility and
an exact create request must be verified before a future integration calls
this service. Existing linked TEMU EANs without allocation proof fail
closed. The allocator does not change any marketplace publication status.
Do not apply the migration or provision credentials for this source review.

For contract 1.6, the encoder replaces legacy variant `ean` with the
server-owned `source_ean`, `temu_ean` and `temu_allocation_id`. It leaves
`variant_id`, `seller_sku`, `available_quantity`, split terms and
`in_stock` unchanged. UI cannot assert the allocation. Legacy 1.4 and 1.5
request and journal shapes are untouched by this serializer.

**Intentional hold before rollout:** submit stays disabled. The pending
route needs an authenticated employee, an owner-approved policy and a
transaction-backed allocation + trusted inventory snapshot; the worker
must persist the 1.6 version/identity and prove readiness via
`/api/external/v1/capabilities/automatic-intake/evidence-v1-6/` before any
record-only send (header `X-WareHub-Contract-Version: 1.6.0`); never try
old source EAN as target or fall back on 1.5/mock. An authenticated category
catalog and structured complete supplier packaging/attributes read are
also still needed before a product can qualify. No remote requests or
runtime tests were made.
