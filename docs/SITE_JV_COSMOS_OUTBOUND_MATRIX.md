# SITE JV: actual outgoing fields and Shopware disposition

Scope: legacy WareHub JV Create Product HTTP envelope
(`apps/frontend/app/create-product/page.tsx::buildPayloadForSite`), edit
serializers/helpers, and actual Cosmoshop branch
(`jv_services/source_writer_jv.py::_create_product_in_jv_source`,
`_push_product_to_jv_source`, and their metadata/category/media helpers).
This is source evidence for the `shopartikel*`/Cosmoshop writer, not a claim
that OpenCart-compatible branches, local tables, or every DTO member are
published. Existing Shopware write paths are disabled and were not exercised.

| Legacy outgoing effective value | Proven Shopware disposition / guard |
| --- | --- |
| `shopartikel.artikelnr`, EAN from original `source_ean_field` or EAN | Separate `productNumber`, EAN and Shopware UUID. If explicit old source EAN differs from the approved original EAN, stop; never overwrite an alternate identity. |
| JVMOEBEL forced manufacturer and supplier `liefernr = JVM<EAN>` | Exact approved manufacturer UUID must read back name JVMOEBEL; `manufacturerNumber` must be the same exact legacy value. Local numeric `manufacturer_id` was not exported verbatim. |
| First-tier price, `basis`, `filter`, `waehrung`; effective `uvp` column (legacy generated/rounded) | Exactly one original/base gross/net price, linked only if tax relationship matches; old gross/net basis explicit, non-default filter blocked. One same-currency nested `listPrice` only from owner-supplied exact old UVP gross/net/link where it is genuinely a higher reference price; no recalculation or alternate currency. Shopware handles storefront currency conversion. |
| Legacy `mwstid`; `lieferzeitid/lieferzeit/lieferzeit_id` | Approved exact tax UUID/rate and delivery UUID/min/max/unit checked against Shopware. Numeric aliases are not separate fields. Delivery is product-wide, never set according to locale or guessed from a duplicate label. |
| `einheitid`, `grundeinheit`, `vpe`; `inhalt` equal to vpe on create | Exact owner-approved legacy IDs/count plus explicit Shopware unit UUID/code and numeric purchase/reference quantities. Readback requires all three fields and expected quantities. No numeric-legacy-ID-as-UUID or assumed conversion. |
| Initial `shopartikelbestaende`: stock 1, min 0, ignore 0, storage `default` | Preserve exactly the **initial** one in Shopware stock; no ongoing stock write. COSMOS row/storage flags are not evidence of Shopware warehouse inventory semantics. |
| `inaktiv`, `is_sofort` | Preserve activation intent via separate exact channel/global scope after completion. No native same-semantics `is_sofort` proven; true is blocked until there is an approved equivalent/custom-field workflow, not guessed from Shopware stock or delivery. |
| Original `name`, `bezeichnung_html`, keywords and shopseo meta title/description/keywords | Exact original language name/body + exact native SEO fields; safe balanced inert HTML is sent unchanged, unsupported markup rejects rather than strips. No automatic translations; existing other-language text is untouched. |
| Distinct `jfsku`, `bezeichnung_plain`/brief copy, `kurzbeschreibung/kurzbezeichnung/bezeichnung_kurz/teaser`, `urlkey` | These were actually written, not merely local fields. Populated values now block CREATE while no exact business/custom-field mapping or URL redirect plan exists. A picker label or computed description teaser is not equivalent. |
| Derived `suchfeld` | Old denormalized search string built from title/plain text/EAN. Shopware indexes native content; reproducing the actual legacy custom search semantics needs separate owner approval/evidence. |
| Main rubric aliases and category associations | Exact pre-approved category UUIDs and per-selected-channel main category; no category creation/rename from IDs. |
| Main image, ordered gallery and `shopmedia` file rows | Existing verified Shopware Media UUIDs via ordered ProductMedia links and explicit cover. Cosmoshop FTP path and internal media storage flags are not portable. New media ingestion/wrong or missing assets block before claiming parity. |
| Storage mechanics: `auto`, `subsequent`, `type`, import/update timestamps, actor, zero JTL dimensions, price-row `staffel/prozent/auto/second_price`, cache invalidation | Not portable original-card values. Zero JTL placeholders are not real dimensions; no artificial dimensional/property data is emitted. Ordinary base-price/indexing semantics are separate. |

## Accepted by WareHub, not sent by this Cosmoshop writer

- `stock_status_id`, `tax_class_id`, `date_available`, `date_modified_in_source`,
  `stores`, `specials`, and ordinary update `quantity` can appear in DTO/local
  state. They do not become direct product/offer rows in the audited
  `shopartikel` writer. The actual JV tax value is `mwstid`; the actual stock
  effect is the hardcoded **new** stock row above.
- No material product-property or variant ID mapping is present in this
  writer; it initializes JTL length/width/height to zero on create only.
  No new Shopware properties, variants, dimensions or release dates are added
  from these placeholders. Shopware `available`/availableStock are read-only;
  releaseDate describes release/model semantics and is not an availability
  replacement. Do not add these simply because the Shopware schema has them.
- Request flags for translation and FX affected legacy preprocessing, not a
  portable field. Shopware owns storefront translation/conversion in the
  target workflow. Zero/one defaults and imported numeric source IDs are not
  carried to other marketplaces.

## Actual Stage proof and the first controlled product

Shopware Stage OAuth and exact channel/catalog metadata were previously read
without writes. An additional bounded unit lookup returned **10/10** Unit
rows, including Stück, kg, g, 100 g, m, m², cm, Liter, dl and ml. It proves
these units exist, not that Cosmoshop numeric ID 6 means any particular
Shopware UUID/scale. The Stage OpenAPI product schema exposes unitId,
purchaseUnit, referenceUnit and the optional same-currency Price.listPrice.
No exact product has been read or written to prove legacy value parity yet.

For one controlled trial, choose the exact article/source EAN and original
rich/SEO snapshot; original gross/net/base currency/tax and exact higher
legacy UVP (including approved net/link meaning); authoritative legacy unit
IDs and package content plus target UUID/unit code/purchase/reference value;
JVMOEBEL reference, precise delivery and mapped category/ordered Media UUIDs;
approved storefront channels/aliases; and explicit outcomes for JF SKU, brief
copy, special price filter, legacy URL and Sofort marker. If these populated
business fields require preservation and no reviewed exact mapping exists,
the real CREATE route rejects them. Need separately approved role, exact
canonical request and readback, with neither automatic retry nor live
activation. No current stage config or write was performed in this audit.
