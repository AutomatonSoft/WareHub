# SITE JV — external Sofort Stage intake (SPEC-080)

WareHub Create Product → SITE JV drafts the selected category and values, previews the
exact KID payload and requires an explicit Stage submission. Existing inventory EAN
(main_ean_jv), unit quantity, EUR gross price and the KID's photos are the source of truth.
The stable externalId is WH-KID-<database pk>, not a new EAN or repeated display KID.
No ordinary Shopware product write, manual matching, or automatic createNew is performed.

API: authenticated Stage admin session and CSRF. Preview is local, does not invoke Shopware,
and returns the exact payload and fingerprint. Submit re-builds the payload and checks
the fingerprint before one POST /api/_action/jv-stock-item/intake. HTTP 409 choice
requires a prior exact conflict; operator can select a returned product/options or explicitly
confirm creation. HTTP 400 errors are shown. Unknown outcomes are not silently resubmitted;
lookup uses GET by the same externalId. Cached receipts are labelled historical, with
explicit current-stock readback. A separately tested read-only cursor reader supports
later inventory reconciliation; automatic polling and writes to WareHub/other marketplaces
are not enabled until ownership and concurrent-sale handling are approved.

Stage deployment defaults to read-only preview. Separate read catalogue credentials and
dedicated Sofort intake credentials (Shopware privileges jv_stock_item_intake:read/write)
must be configured in the Stage environment, never production credentials:

- STAGE_SHOPWARE_READ_CLIENT_ID / STAGE_SHOPWARE_READ_CLIENT_SECRET (catalogue)
- STAGE_SHOPWARE_INTAKE_CLIENT_ID / STAGE_SHOPWARE_INTAKE_CLIENT_SECRET (intake)
- Stage variables STAGE_SHOPWARE_INTAKE_ENABLED=false (default), STAGE_SHOPWARE_INTAKE_KID_ID
  (the exact separately approved single pilot record; required when enabling).

Provider must confirm JvStockItem.config.externalIntakeEnabled and the SPEC rollout,
including migrated Sofort markings and standalone display. No real intake POST by this PR.
The Stage-only external nginx template increases intake timeout to 180s, provider client
uses 150s, and actual external proxy/Cloudflare timeout must be verified before live testing.
The ordinary JV/Cosmoshop, other marketplace and production paths remain unchanged.
