### Shopware Sofort stock (Stage only)

The optional Compose profile `sofort-stock` is **off by default**. It does not
publish ports, run migrations, or reuse the marketplace deactivation dispatcher.
Prerequisites: deployed Stage image, confirmed intake receipt and current pilot
KID + plugin access configured in the Stage environment. No production support.

From the Stage deploy directory, using the normal project name/environment:
- One pull/reconciliation, **no outbound stock POST**: `docker compose exec -T services python manage.py sync_sofort_stock`.
- After approval start pilot: `docker compose --profile sofort-stock up -d --no-deps sofort_stock_sync`.
- Check: `docker compose logs --tail 20 sofort_stock_sync`; stop: `docker compose stop sofort_stock_sync`.

Every two minutes a single page is consumed and its cursor is durably saved with
the stock revision. A Shopware sale/return updates the warehouse quantity; a local
change is sent only after matching a registered receipt and checking the remote
revision. No stock is changed in response to the active flag alone. A simultaneous
change, missing item, or failure stops the worker (no automatic restart). Resolve
the mismatch, confirm actual stock in both systems, then explicitly start again.
Never use stock=0 as a substitute for a channel-specific visibility toggle.
