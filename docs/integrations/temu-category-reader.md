# Stage Temu category reader and intake boundary

Separate from intake/send. WareHub's authenticated approved employees GET
only the fixed tree or exact category schema through the fixed Stage
orchestrator route. Shared browser Authorization goes only to the internal
WareHub verifier, never to TEMUFLOW. The fixed approved HTTPS destination
uses a separate private catalogue-only key, verified TLS, no proxies,
redirects, external write methods, retries or user-selected origin. Seller
FK is set by trusted configuration; the browser cannot set it.

Read-only provider source: TEMUFLOW `bc1d9fdd2201eb2e36ed6b54023361c4f4a8df60`
on the exact deployed provider base. Provider remains OFF until provisioned.
Deploy both readers and use a read-only private key mounted to the Stage
orchestrator only, with `TEMUFLOW_CATALOG_READ_ENABLED=1`,
`TEMUFLOW_CATALOG_JV_SELLER_ID` (provider database seller ID) and
`TEMUFLOW_CATALOG_KEY_FILE`. Do not change publishing flags. A missing key,
missing or stale snapshot, or unsupported required control blocks use;
nothing falls back to mock or numeric manually-entered category IDs.
The backend supports only provider-declared, independently verified
single-select fields without dependencies or units. The user-visible list is
searchable locally after receiving real tree labels and leaf metadata.

A distinct later pending-intake release requires
`TEMUFLOW_CATALOG_JV_POLICY_SELLER` to equal the already configured
local JV publication seller alias. The Stage operator must independently
verify that alias refers to the exact same provider seller FK pinned by
the catalogue reader and the future provider intake pin. The browser emits
`category_schema_version` alongside source_ean/draft; it is not sent as
an invented provider field. Before allocation, Stage revalidates the
approved employee, explicitly matched seller identity, fresh category
schema, exact version, confirmed country/package/variation constraints
and every supplied or required attribute against the current explicit
controls and allowed values. Browser and gateway accept at most 200
properties and require unique option IDs and display values; any unsupported
required control or unknown metadata leaves the draft editable but unsendable. It then rechecks the independent private
KID/ownership/pool eligibility through a no-write observation; only the
locked first-intake allocator can actually reserve an exact free GTIN. Unrecognized or required unsupported
controls fail closed; no creating local intent or selecting an EAN first.

No actual Stage, classification, category read, DB query, product
submission, or provider API call was used to prepare this branch.
