# SITE JV: Shopware Stage category tree

Create Product → SITE JV contains an independent, read-only Stage catalogue. It does not
select a publishing target, allocate an EAN, create products, alter Cosmoshop, or call Sofort.
Each branch is loaded on demand and paginated at 100 rows, using Shopware UUIDs; inactive
categories are shown but cannot be selected. German and regional labels use Shopware's
effective translated name, not an invented mapping. The provider refuses outside-root IDs.

Attributes belong to the exact ancestor whose Shopware category level is 3. A third-level
category uses its own ID; a fourth or deeper category uses its confirmed third-level ancestor.
Levels 1–2 do not load attributes. The custom entity is `jv_catalog_category_attribute`,
officially listed in this instance's Admin OpenAPI. Active/enabled mappings are read by category
ID. Property option values are read only for the exact mapping's property group, when requested.
No unknown attribute type or storage value is translated into a create payload.

Use the existing Stage read-only integration with category, sales_channel_domain, sales_channel,
jv_catalog_category_attribute and property_group_option READ privileges. Set
`STAGE_SHOPWARE_READ_CLIENT_ID` and `STAGE_SHOPWARE_READ_CLIENT_SECRET` in the Stage GitHub
environment; the runtime uses `JV_SHOPWARE_STAGE_READ_CLIENT_ID` /
`JV_SHOPWARE_STAGE_READ_CLIENT_SECRET`. Do not use production access or grant write permissions.

Actual authenticated Stage read on 2026-12-30 confirmed the JV DE root (13 returned direct
categories, 11 active), Möbel & Wohnen (13 returned subcategories), and exact inheritance
Ansatztischplatten (level 4) → Küche & Esszimmer (level 3). Names come from translated.name
when direct name is null. The custom entity search returned non-JSON HTTP 403 while ordinary
category and property group reads succeeded. The actual attribute response/options cannot be
verified until the Stage administrator checks the access or edge rule for this endpoint.
The UI shows the refusal rather than an empty or synthetic catalogue. Only metadata is
read; no product or external write is enabled.
