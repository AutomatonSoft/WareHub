# Shopware Stage: NEW_SITE product, distinct from Cosmoshop

Disabled by default. No migration, automatic EAN allocation, local catalog
create, legacy import fallback, translation, FX, or automatic publication.
Legacy #465 payload and marker are unchanged.

UI handoff: from authenticated SITE JV Create Product, explicitly submit an
inactive draft using the existing JV POST endpoint
`/api/v1/jv/products/create-and-push/?site_key=<exact configured site>`, the
existing Stage admin token-bridge session, browser Origin and CSRF. Do not pass
through the multi-site legacy batch-create job. A single
`shopware_new_site_create` envelope contains origin NEW_SITE, exact numeric KID,
separately confirmed unique article and existing standard JV EAN, actual stock,
name and safe description, gross base price as decimal string, optional higher
uvp_gross, storefronts, sorted category_ids, ordered valid Shopware media_ids, and
active:false. An active form selection is not authorization to activate.
Browser must not manufacture a provider ID, derive the EAN, decide the tax rate,
edit pins or credentials, or list unresolved/broken preview assets as verified.

The route requires Stage, JV_SHOPWARE_STAGE_NEW_SITE_ENABLED=1, existing legacy
failure fence for that storefront, bounded separate owner-pinned policy and
separate approved Shopware READ/WRITE credentials. Pin must be prepared from
the frozen request and a trusted readback of the exact storefront/catalog
target, links/cover recipe, tax, manufacturer and delivery. Validity maximum
one hour. The same SKU/IP is not proof of EAN ownership: the service verifies
an exact existing official EANPool row (reserved, pinned owner string, not
used), authoritative JV Ean.main_ean_jv and current stock, other KID aliases,
catalogue article/EAN, and durable remote/Shopware claims. These checks run
before protected Shopware reads and again inside the durable reservation. Authorize
only one protected HTTP create under the existing precise Shopware client;
never try a new key after an unknown/transport failure.

Success means Shopware has an inactive scalar product with exact one linked
gross/net row in the approved base currency, optional linked UVP, and no
visibility. Media and category associations intentionally remain deferred; media
must nevertheless exist and be an allowed Shopware image type before scalar
CREATE. No known-new-site completion or activation permission is granted.
Shared scalar claims prevent collision across origins, but the distinct terminal
state new_site_verified cannot authorize legacy completion or toggle. Separate
NEW_SITE completion, readback and explicit activation approval are necessary;
existing safe deactivation fencing is unchanged. Until they exist, leave the
item inactive. The dedicated Stage Create Product panel is gated to an
exact loaded KID and public approved site selector. It obtains a fresh CSRF
token, sends only its NEW_SITE envelope, and does not run the legacy
completion loop. The server never exposes the private policy digest, pool
ID/owner, credentials or protected association IDs in preview. No browser
or Stage actions occurred as part of preparing this source.

The private policy now includes `ownership: {kid_id, pool_id, reserved_by}`
for the already-verified official pool entry. The frozen approved digest
covers this policy and full normalized NEW_SITE source including server-
inserted category and media references. The browser supplies only typed
source fields and storefront selection, not those references. On an
ambiguous attempt, the exact matching NEW_SITE recovery uses separate
READ credentials, exact same submitted content and frozen stock, and
remote product/zero visibility verification. A missing card never
releases the claim. No resend, automatic retry or legacy fallback.
Stage UI additionally requires `NEXT_PUBLIC_JV_SHOPWARE_STAGE_NEW_SITE_KEY`
and `NEXT_PUBLIC_JV_SHOPWARE_STAGE_NEW_SITE_KID`; on this exact JV tab
the requested URL KID selects the mode before any automatic discovery
can use the legacy JV EAN, and original title/description/gross are
blank rather than seeded from a previous source product. Leave flags unset until
separately authorized. If merging with TEMU shared lock changes, run the
NEW_SITE local ownership callback before a generic GTIN-only guard; keep
the lock order Kid/Ean/inventory/pool before canonical advisory keys.

KID4506: product origin is NEW SITE JV. The article shown in the editor is
ambiguous against another KID and not approved for either as part of this branch;
resolve unique article and exact existing source EAN independently. Confirm actual
stock, selected storefront(s), current Stage ids/units for tax and delivery,
manufacturer mapping, selected category UUIDs, and ordered valid image media
UUIDs/cover after the preview issue. Browser currently has unsaved user edits;
do not reload/save/alter them. No real Stage lookup or submission in source QA.
