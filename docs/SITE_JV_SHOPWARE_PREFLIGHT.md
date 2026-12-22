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
