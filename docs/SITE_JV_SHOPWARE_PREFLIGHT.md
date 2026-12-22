# SITE JV: Cosmoshop to Shopware preflight

Source: WareHub ae026288f7e0904997d3c23f67482cf29afe20f6. Stage public OpenAPI and entity schema under https://stage.jvmeubles.be/api/_info/{openapi3.json,open-api-schema.json} returned HTTP 200 without credentials; Shopware 6.7.15.1. No business data read, no API writes. Do not commit downloaded full schema files.

| Concern | Current WareHub | Shopware preflight mapping |
| --- | --- | --- |
| Identity | ImportedProduct.id plus site/site_key/BigInteger source_product_id; source_model=artikelnr unique per site, EAN not unique across Sofort variants | Preserve legacy/local IDs. Separate provider/instance/site binding to 32hex product ID; exact existing productNumber matching with duplicate/mismatch quarantine. Never match solely by EAN or automatically create after uncertain response. |
| Product details | jfsku, EAN, JVMOEBEL manufacturer and JVM+EAN manufacturer article number; HTML/plain/short/SEO/search; locale conversion and Sofort transforms | productNumber, ean, manufacturerId/Number, approved language translations and SEO mappings; descriptionTeaser is computed, no automatic short-text destination. Keep independent Sofort articles unless actual migration ownership explicitly establishes parent/children relations. |
| Price/stock | gross/net basis, currency, UVP, tax; creates initial stock 1; legacy reader quantity None, no continuous stock writer | Explicit gross/net/link/currencyId/taxId and review listPrice/UVP. Shopware stock writable; availability and availableStock read-only. Confirm stock ownership and rules; do not invent synchronizer or reset stock during updates. |
| Delivery/category | old rubric tree and main rubric/priority, old lieferzeit numeric profile | map category associations and per-sales-channel MainCategory; map deliveryTimeId by approved duration/unit; no conversion of legacy integer IDs to remote IDs. |
| Media | Create Product and edit upload folders via FTP, then image order + shopmedia; shared Cosmoshop gallery is also a read source | approved binary media upload, media ID vs ProductMedia ID, position, coverId references ProductMedia, verify final association/order; preserve shared legacy reads/FTP paths for other channels. |
| Activation | explicit status switch, including special Sofort path; no product delete | active is product-global, use only if exclusive to intended channels. Visibility 10 still accessible by direct URL, 20 hides listings, 30 visible. No product delete; scoped visibility-link removal requires separate approval and no use until proven. |

## Covered paths

- Frontend Create Product upload/enqueue, xljv create/edit panels and Product Editor JV panel. API split routes lookup/sync, rubrics/delivery metadata, create-and-push, create-job, update, batch plan/apply/jobs, and readback; see database_service/urls.py.
- jv_services/views_write.py, create_service.py, batch_service.py, source_push.py and database/marketplace_deactivate_service.py (general and Sofort toggles); run_jv_batch_worker consumes durable jobs. run_gallery_mapping_worker and shared media readers are OUT of scope.
- Keep shared inventory cosmoshop_ean, Cosmoshop media source/HOOD HTML rewriting, XL, eBay, OTTO, Kaufland, HOOD and Temu behavior unchanged. Do not switch generic source_client/DB/FTP or broad JV family dispatch.

## Recommended first implementation (offline)

Add an explicit JV website provider registry scoped by allowlisted site_key and instance, typed ID binding/intent and strict mappings, no default routes or working transport. Separate mapping/readback from writes, and handle uncertain remote response via exact binding readback. Verify off/unknown configurations and non-JV channels preserve old behavior. Stage publication still blocked pending exact old site_key → new salesChannel/domain/language mappings, verified existing catalog correspondence/visibility, UUID configuration and scoped credentials. Do not infer from .be host. No deletes and no bulk sync in first slice.

## Scope decision and first offline seam

Owner confirmed all regional SITE JV sites move to Shopware, and no other marketplace does. This is not a mapping approval: distinct legacy keys (JV_DE, JV_MAIN, JV_AT, JV_CH, JV_CO_UK plus configured regional keys if present) still require confirmed target instance, sales channel, language and currency. A domain alone supplies none of those values. The isolated shopware_identity module has no callers, default targets, HTTP client, database changes or write methods.

Exact Create Product payload in buildPayloadForSite: ean, source_model, source_sku, source_ean_field, price, quantity=1, status, manufacturer_id, stock_status_id, tax_class_id, image, date_available, categories/main, stores, ordered images, specials, translation flags/locale, source_currency, and jv_fields including legacy content, product/tax/unit/price/availability/delivery/search/SEO values. Existing defaults (fallback from article to EAN, stock=1, global active, gross price, EUR and site conversions) are historical, not implicit Shopware mapping approvals. Stage Product schema requires id, taxId, price, productNumber, stock, name; Price requires currencyId, gross, net, linked. Advanced price, preservation of other currencies, category removals, variants, orphan cleanup and scoped visibility removal need verification before any related writes.

Independent Claude Pro Opus 5.6 Medium review: recommended not enabling writes; require exact article match (EAN cannot identify Sofort rows), immutable provider routing for future durable jobs, preserve ambiguous responses rather than retry or fall back, and reconcile migrated products before considering a create. The offline seam only produces identity findings, never write authorization.

## Offline payload and activation planning

shopware_payload composes an inactive new-product draft only from exact complete absence evidence for the explicitly routed instance/channel, owner-reviewed UUID mappings, approved independent EAN/article identity, explicit stock and positive Decimal prices, and already approved Media/ProductMedia IDs. The cover references the first ProductMedia link, not its Media ID. It does not assign visibility during create. Currency conversion, tax calculation, media uploads, and deriving IDs are outside this module. The plan keeps Decimal precision; configure JSON decimal serialization explicitly before adding transport.

Existing edits intentionally cover localized name, HTML description, meta title/description and search keywords only. They require exact authoritative product identity, nonvariant result and explicit proof the language is not shared with unintended storefronts. No existing price/categories/media/stock/active replacement until complete ownership snapshots, authenticated Stage verification of association semantics and approval. Declared language ID is transport-neutral; Stage schema does not establish how language context and translated associations are serialized, so verify before wiring. Preserve old SEO slugs rather than sending urlkey as an unproven field. Other still-unmapped legacy values: legacy short/plain text variants, UVP/list price and price filter, stores/specials, is_sofort, jfsku custom-field semantics, old units/pack settings, inventory policy and release date. No fallback.

Channel activation produces an exact-channel visibility intent only if the product is already globally active; otherwise it explicitly blocks. Deactivation of an assigned channel produces an approval-needed finding, never a delete request. Visibility 10 is not deactivation. Product-global active changes stay out of scope until actual exclusive ownership is established; this implementation does not emit them even for exclusive products. Caller must obtain complete per-product identity and visibility evidence for the configured instance, verify locale ownership, provide price/currency/tax and delivery mappings, and separately authorize the exact API mutation before any real action.

## Stage catalog reader (off and unwired)

shopware_stage_read is a server-only, unconfigured-by-default reader. Shopware OAuth `client_credentials` uses the exact Stage `/api/oauth/token` and keeps the bearer internal to each read; it neither requests write scope nor uses Administration passwords. Direct TLS with trusted roots and hostname verification, no redirect/proxy routing, an eight-second socket timeout, 1 MB body cap, 25 rows per page and 20-page maximum. There is no generic URL/criteria caller, no unfiltered product listing, and no product/media/customer/order mutation. Search POSTs are the read operations documented in the 6.7.15.1 instance schema. Projection deliberately excludes sales-channel accessKey/configuration, pricing, inventory, raw bodies and unneeded associations. Completeness across multiple pages is not inferred by the transport; a caller must reconcile changes in totals/records and stop at the page ceiling rather than claiming absence.

A separately approved, stage-only Shopware integration must grant READ for products, categories, main categories, sales channels/domain, language/locale, tax, currency, manufacturer, delivery times, media/folders, product media, and visibility. Exact role labels should be verified in that instance; no admin/all/write/customer/order privileges. Provision credentials through the agreed secure server configuration or secret manager, never in chat, repository, browser code or logs. No live run has occurred. Official OAuth and JSON projection docs: https://developer.shopware.com/docs/guides/development/integrations-api/ and https://developer.shopware.com/docs/guides/development/integrations-api/partial-data-loading.html .

## Existing field changes (offline only)

shopware_existing_fields takes exact linked nonvariant leaf identity and a matching catalog snapshot. Unknown/absent snapshot is not permission to patch. For existing global fields require evidence the product is exclusive to this channel or explicit approved field ownership; inventory requires explicit stock ownership in either case. Supported plans are positive Decimal target price (keep every other simple currency entry), stock, manufacturer/delivery references, category append only, target-channel main category, and ProductMedia append/reorder/cover. Preserve all existing gallery links and their Media IDs and never delete, repoint, unassign or change active state. Existing tax changes remain out of scope because they change pricing semantics for all currencies. A target price plan is withheld if any existing currency record has non-round-trippable promotion/reference metadata. A scoped main category does not change another sales channel's main category. Localized content remains in shopware_payload under explicit language ownership.

Do not directly drive HTTP from this plan. Before enabling calls, bounded Stage verification must build these complete snapshots (prices, categories, media/cover, main categories, visibility, variants), establish actor ACL and field ownership, and guard freshness before replacement. Preserve target row and unrelated data under concurrent edits; if Stage provides no safe conditional/atomic write for a shared array, block that update instead of racing it. Parent/child inheritance, advanced pricing/UVP, tax changes, country/locale SEO and redirects, legacy SKU/Sofort/store/unit/specials semantics, file upload/lifecycle, category removals, and actual scoped deactivation remain unproven or deliberately out of scope. Prior single Stage read was denied; no subsequent request was made.

## Live read-only Stage evidence and exact route adapter

Using the existing credential file without copying or printing credentials,
Shopware Stage accepted OAuth and the catalog reads. The observed metadata
contained 43/43 domains, 31/31 channels, 11/11 currencies, three tax options
and 20 delivery options. An exact manufacturer lookup returned one JVMOEBEL.
These are admin metadata findings, not buyer availability or write permission.

The supplied local legacy config currently enables exactly JV_DE, JV_AT, JV_CH
and JV_CO_UK. The new read-only adapter independently confirmed these complete
channel/language/currency bindings using one Stage token:

| Existing key / diagnostic | Exact Shopware domain | Locale | Currency |
| --- | --- | --- | --- |
| JV_DE | jvmoebel.de | de-DE | EUR |
| JV_AT | jvmoebel.at | de-DE (separate language ID from DE) | EUR |
| JV_CH | jvmoebel.ch | de-DE | CHF |
| JV_CO_UK | jvfurniture.co.uk | en-GB | GBP |
| Distinct France, diagnostic only | jvmeubles.fr | fr-FR | EUR |
| Swiss French, diagnostic only | jvmoebel.ch/fr | fr-FR | CHF |
| Swiss Italian, diagnostic only | jvmoebel.ch/it | it-IT | CHF |

France and Germany have distinct channel IDs; Swiss locales share the Swiss
channel but have different language IDs. The DE stage alias points to the DE
channel, not to France or to JV_MAIN. JV_MAIN is a distinct legacy `main`
source, not in the current enabled list and intentionally excluded from
Product Editor. No fallback is configured. A separate French site requires
explicitly adding its approved legacy key and its target, not changing DE.
Duplicate Shopware delivery labels (including 8–12 and 4–8 weeks) cannot
select a delivery time. The new selector requires an approved exact UUID
for each site/language/legacy delivery ID, preserving ID zero.

`read_configured_jv_stage_targets` joins the existing
`source_config.jv_site_catalog` (also used by `views_read.JVSitesByEANAPIView`
and `batch_sites.sites_for_family`) to complete Shopware domain evidence;
it validates channel, locale, currency, and navigation identifiers. The
reader has no defaults; it uses one bounded Stage token and rejects missing,
extra or ambiguous approved domains. No existing HTTP entry point, Create
Product, Product Editor, batch/worker/toggle, provider setting, or import
flow has been switched. Next inputs for safe write planning remain exact
per-site delivery/category/tax ownership and an approved existing product for
identity readback. No authorized Shopware product write has occurred.

## Executable but disabled localized existing-product pilot

The Product Editor's separate **Save localized text to Shopware Stage** action
submits the explicit `shopware_localized` envelope to the existing
`PATCH /api/v1/jv/products/update-by-artikelnr/{article}/` branch. It is hidden
without the explicit frontend stage flag, and server execution also requires
a true Stage runtime, exact provider opt-in and an authenticated WareHub admin
session. The server config pins a single approved site domain, sales-channel,
language/locale, currency, article/EAN and distinct Shopware 32-hex product ID.
Credentials are separate stage read and write integrations, not legacy FTP
credentials or the authentication used to obtain the catalog evidence above.

The source-only preflight matches the channel/language/currency IDs and codes,
verifies a leaf product and exactly one current visibility association for the
approved channel, and requires explicit ownership of the language. It PATCHes
only plain name/description, with the exact language context and no fallback
to Cosmoshop, and reads plain (not inherited/translated) fields back through
the same language context. Persist one claim before PATCH; any uncertain result
holds that exact product/language lock and cannot resend automatically. The
write credential is never placed in a user response. Shopware's reference:
[language headers](https://developer.shopware.com/docs/guides/development/integrations-api/request-headers.html).

Price, stock, tax, manufacturer, product-wide delivery, categories/media,
visibility and Sofort toggles are explicitly not supported by this operation.
The ordinary Editor, generic/legacy source handlers, Create, batch, workers and
FTP have not been switched; this action does not call them. No Stage write
has been performed and no live configuration or credentials were provisioned
to activate the action. Before activation, verify write role, exact linked
article, ownership, and runtime controls with the owner.

## CREATE source candidate: inactive scalar phase, not finished product

A separate source-only Stage writer can assemble an explicit minimal inactive
product using the approved product UUID/article/GTIN, exact site-language/
currency binding and validated scalar references. It verifies the existing tax,
manufacturer and delivery UUIDs and checks absence of article, product UUID
and equivalent GTIN representations before the write. The write is a fixed
POST to the Stage product API, no retry; durable locks on product ID, article
and GTIN are saved first. Prices stay exact decimal JSON. Readback must verify
the same scalar fields, remain inactive, and have zero visibility links.
An uncertain outcome never resets the locks.

Catalog categories, scoped main category, media/cover, other locales, and
channel visibility are explicitly persisted as pending in the scalar progress
record. No activation is allowed. This path does not accept these associations
and pretend to apply them: their exact IDs and complete readback must be done
in separately staged follow-up operations. Shared categories must not be
upserted merely to guess association IDs; Stage uses separate primary category
and gallery objects that require exact product/channel/media links. Preserve
missing legacy field mappings as blockers rather than turn on a partial
product. This code has no UI, route, worker, configuration or credential setup.
No actual Shopware writes have been executed.

## Pinned Stage CREATE and explicit inactive completion

Existing JV `products/create-and-push/` understands three explicit Shopware
envelopes: `shopware_inactive_create` (scalar CREATE),
`shopware_reconcile_scalar` (read-only source evidence to resolve an uncertain
scalar claim), and `shopware_complete_step` (one named ordered phase). No
Shopware request is attempted unless the separately approved Stage provider
mode, backend-bridged administrator session, exact WareHub stage Origin, and
Django CSRF validation pass. The owner hash binds identity, site/channel and
language/locale/currency, mappings including tax rate and delivery range/unit,
exact scalar payload, and complete association recipe. Other fields are not
silently discarded. Stage write permissions and actual site configuration
are not enabled by the source change.

Follow the scalar readback with exact categories, site-scoped main category,
ordered ProductMedia records, verified cover link, explicit locale steps,
and lastly a visibility association. Before every phase, validate the same
inactive exact leaf product, currently approved mapping, and prior durable
evidence. Never overwrite an existing unreviewed association/link or add
visibility if the complete Shopware alias metadata differs from the approved
channel-domain set. Test source code uses distinct per-phase locks and exact
readback; an unknown result does not retry or advance. No path enables
`active`, and completed associations are not a storefront publication.
Automatic media upload, legacy HTML/SEO/advanced-price and other unreviewed
fields are outside the approved recipe; missing mappings remain blockers.

An optional separately activated Stage migrated-site fence blocks old local/
source mutations, unstamped legacy batch/create items, direct JV/Sofort
toggles, and site-specific FTP (including unscoped default uploads when the
fence cannot infer a site). Default-off preserves all current paths. Shared
legacy readers and other marketplaces are unchanged. This is not the complete
regional cutover: legacy read models still need proper Shopware switching,
media ingestion needs its own controls, and no real writes, provider toggle or
deployment were performed. Schedule an isolated owner-approved write window
only after the instance role and exact approved bindings are verified.

## Opted-in JV reads and pinned single-site status controls

The existing JV article lookup, rubric tree and delivery endpoints can select
the Stage Shopware reader only for keys in the explicit Stage read allowlist
or migrated-site fence. Missing, unverified and malformed opted-in site/locale/
reference configuration blocks there; there is no Cosmoshop fallback. The
native article lookup uses `provider=shopware`, verifies exact article/product
identity and language-selected status, and explicitly does not return a fake
legacy snapshot or overwrite the numeric local source ID. Mixed all-site
discovery retains original legacy results for other sites while native reads
are returned separately in `shopware_sites`; unmodified clients should not treat
missing legacy data as permission to create. Rubrics/delivery expose existing
UI numeric IDs only through explicit exact Shopware mappings. No category tree,
price, content or delivery defaults are inferred from the domain.

The existing explicit JV action and dedicated Sofort-by-KID action can accept
a single pinned `shopware_stage_toggle` envelope. Default-off Stage gate,
backend-bridged admin session, exact Origin, CSRF, and owner-approved request
plus config fingerprint are mandatory. Sofort additionally proves the exact JV
KID/EAN association and does not fan out to the legacy multi-site update or
change WareHub inventory state. Full channel-domain evidence must match the
explicit approved alias set. A product with only the exact owned channel may
change global active under its dedicated owner-approved mode; a shared active
product may add or remove only the exact pinned Shopware ProductVisibility
row while preserving every other visibility. No product is deleted. Existing
inactive CREATE candidates cannot activate before persisted recipe completion.
Successful readback proves the active flag/association state, not buyer
visibility. Unknown results retain the durable lock, without retries.
Legacy multi-site Sofort refuses before effects when a target is opted in.

These routes are local candidates, not enabled or run against Stage. Before a
controlled write, independently verify exact URL aliases, integration
role/scopes, admin/CSRF ingress and owner-approved target and operation; exercise
the exact read/payload contract with authorized Stage data and define manual
reconciliation/rollback. Full editor support for native product reads,
additional legacy fields and coordinated cutover remain separate. No blanket
provider substitution or rewiring of other marketplaces was performed.

## Owner-approved direction: one original card and base price, selected storefronts

This direction supersedes any earlier notes about per-country translations,
extra locale completion, multiple country product copies, or converting
amounts in WareHub. Create Product and Product Editor expose a gated Stage
workbench and native status/UUID readback. Before legacy FTP or queue calls,
the browser blocks selections containing opted-in sites; server-side legacy
fences remain separately required before rollout. Stage mode is off by default.

The workbench sends one owner-pinned scalar product revision containing only
the original-language content/SEO and one original currency price. The
chosen storefront keys are stored with the exact owner-approved request.
Candidates are resolved to explicit Shopware channel IDs, aliases of one
channel must agree and collapse to one assignment, and an unselected channel
is never modified. Selected channel display currencies can differ from the
base currency. WareHub neither converts the price nor writes additional
price rows. Shopware owns translation and price conversion; an original
localized field update does not overwrite other languages or price overrides.
Category and ordered media belong to the one product; scoped main category
and visibility are separate non-activating phases per selected channel.

The workbench shows explicit scope, category/delivery/media references, the
pending/verified/unknown gates, and separate one-site status actions (including
Sofort with exact linked KID). It never labels association/readback as buyer
publication. Its coverage manifest audits SITE JV Create Product fields:
article/EAN, original gross+net/base currency, quantity, tax/manufacturer,
exact delivery, original name/description/SEO, categories/main category,
existing media/order/cover and selected storefront visibility have proven
mappings. Legacy SKU markers, alternate short-copy formats, legacy SEO URL
migration, stock/availability semantics, volume/unit and display rules,
privileged specials/UVP, property/variant data and new image ingestion remain
explicitly unresolved. Sending the wide historical payload to the pilot is
rejected; the narrowed operation cannot silently present itself as full
Cosmoshop field parity. Historical implementation notes above are not new
authorization or evidence of live writes.

The Stage workbench uses one user-approved action for the original card,
then progresses the approved channel/association phases in order while each
prior result is verified. A new product POST is never repeated; uncertainty
stops the flow. A paused verified phase can be resumed without creating
another product. This is not a background worker or a permission to flip
active. The storefront chooser displays target currency only as metadata;
currency differences do not create or require additional local price rows.

See [the audited Cosmoshop outbound matrix](SITE_JV_COSMOS_OUTBOUND_MATRIX.md)
for the distinction between what is actually sent and what stays in WareHub.
The current candidate additionally preserves safe original rich HTML, the
actual initial stock of one (not ongoing inventory), exact JVMOEBEL/JVM+EAN,
owner-mapped units/reference amount, and explicit same-base-currency legacy
UVP as a nested reference price. No per-country content or FX is generated.
Populated JF SKU/brief copy/legacy SEO slug/Sofort and non-default price
controls without equivalence now stop the Stage attempt rather than disappear.
