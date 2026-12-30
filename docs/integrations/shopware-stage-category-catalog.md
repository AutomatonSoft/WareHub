# SITE JV: Shopware Stage category tree

Create Product → SITE JV contains an independent, read-only Stage catalogue. It does not
select a publishing target, allocate an EAN, create products, alter Cosmoshop, or call Sofort.
Each branch is loaded on demand and paginated at 100 rows, using Shopware UUIDs; inactive
categories are shown but cannot be selected. German and regional labels use Shopware's
effective translated name, not an invented mapping. The provider refuses outside-root IDs.

For a selected category at level 3 or deeper, first read its own active/enabled mappings.
If there are none, use the nearest ancestor with mappings, stopping at level 3. Levels 1–2
never load attributes. The custom entity is `jv_catalog_category_attribute`,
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

After the Stage permission update, the custom entity returned HTTP 200 with 97,237 mappings.
Brausegarnituren (level 3) returned 73 active attributes and a property-group option read succeeded.
Wohnzimmer (level 3) has no active mappings, while Sideboards (level 4) has 159. The owner
confirmed selecting the deepest available category with fallback to the nearest mapped ancestor.

SPEC-080 also confirms German STRING options with free input, INTEGER/FLOAT numeric
input, and several values only for multiValue attributes. The UI collects draft values as
propertyGroupId + values, never by the legacy attribute ID. VARIATION_THEME entries are
sorted first over the entire mapped category before pagination. When no mappings exist at
the selected category or its eligible ancestors, the five general property groups are
resolved by exact unique German names; ambiguous or unavailable metadata is an error.
A shared Redis cache stores only successful Stage metadata for 24 hours, per integration
identity and exact resource/query/language/page. OAuth bearer tokens and failures are not
cached. The previously provisioned Stage Redis endpoint is used; unavailable cache fails
explicitly rather than repeatedly querying Shopware. The cache is lazy, so large category
trees do not need to be downloaded in one request.

Real Stage validation: Sideboards has 159 mappings (23 variation-priority in the first 100);
Duschsäule and Stangenbrause-Set inherit all 73 from Brausegarnituren. Empty Wohnzimmer
resolves uniquely to Farbe, Material, Breite, Höhe, Tiefe; the actual Farbe property group
contains 361 options. These reads did not create or update any entities.
