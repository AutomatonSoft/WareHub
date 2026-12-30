import os
from datetime import UTC, datetime
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command, CommandError
from django.test import TestCase

from database.models import IdempotencyRecord, InventoryChangeLog, Kid, ProductAttributes
from jv_services import sofort_stage_transport as transport
from jv_services.sofort_stage_view import SCOPE


class StockSyncTest(TestCase):
    def setUp(self):
        self.kid = Kid.objects.create(account="JV")
        self.attrs = ProductAttributes.objects.create(kid=self.kid, quantity=1)
        self.key = f"WH-KID-{self.kid.pk}"
        self.receipt = dict(externalId=self.key, productId="a"*32, productNumber="123-S1",
                            stock=1, stockRevision=1, active=True)
        IdempotencyRecord.objects.create(scope=SCOPE, idem_key=self.key, state="completed",
            response_payload=self.receipt, expires_at=datetime(9999,1,1,tzinfo=UTC))
        self.enterContext(patch.dict(os.environ, {"APP_ENV":"stage","JV_SHOPWARE_STAGE_INTAKE_ENABLED":"true",
            "JV_SHOPWARE_STAGE_INTAKE_KID_ID":str(self.kid.pk),"JV_SHOPWARE_STAGE_INTAKE_CLIENT_ID":"test",
            "JV_SHOPWARE_STAGE_INTAKE_CLIENT_SECRET":"test"}))
        self.page=self.enterContext(patch.object(transport,"stock_page"))
        self.submit=self.enterContext(patch.object(transport,"submit"))
        self.lookup=self.enterContext(patch.object(transport,"lookup"))
        self.lookup.return_value=(200,self.receipt)
        self.feed()

    def feed(self,*rows):
        self.page.return_value=(200,dict(items=list(rows), nextCursor="next", hasMore=False))

    def sync(self,*options):
        call_command("sync_sofort_stock",*options,stdout=StringIO())
        self.attrs.refresh_from_db()

    def test_consume_sale_return_and_duplicates_no_loop(self):
        sale={**self.receipt,"stock":0,"stockRevision":2}
        self.feed(sale)
        self.sync("--push")
        self.assertEqual(self.attrs.quantity,0)
        self.sync("--push")
        self.page.assert_called_with(cursor="next")
        self.assertEqual(InventoryChangeLog.objects.get().changes,[{"field":"attributes.quantity","before":1,"after":0}])
        self.feed({**self.receipt,"stockRevision":3,"active":False})
        self.sync("--push")
        self.assertEqual(self.attrs.quantity,1)
        self.submit.assert_not_called()

    def test_outbound_empty_feed_and_stale_event(self):
        self.attrs.quantity=2
        self.attrs.save()
        self.lookup.return_value=(200,self.receipt)
        self.submit.return_value=(200,{**self.receipt,"stock":2,"stockRevision":2})
        self.sync("--push")
        self.submit.assert_called_once_with({"externalId":self.key,"stock":2,"stockRevision":1})
        self.feed(self.receipt)
        self.sync("--push")
        self.assertEqual(self.attrs.quantity,2)
        self.assertEqual(self.submit.call_count,1)

    def test_concurrent_changes_leave_cursor_and_stock(self):
        self.attrs.quantity=2
        self.attrs.save()
        self.lookup.return_value=(200,{**self.receipt,"stock":0,"stockRevision":2})
        with self.assertRaisesMessage(CommandError,"Both stocks"): self.sync("--push")
        self.assertFalse(IdempotencyRecord.objects.filter(scope=SCOPE+".stock-sync").exists())
        self.assertEqual(ProductAttributes.objects.get().quantity,2)
        self.submit.assert_not_called()

    def test_failed_push_does_not_advance_cursor(self):
        self.attrs.quantity=2
        self.attrs.save()
        self.lookup.return_value=(200,self.receipt)
        self.submit.return_value=(409,{"errors":[]})
        with self.assertRaises(CommandError): self.sync("--push")
        self.assertFalse(IdempotencyRecord.objects.filter(scope=SCOPE+".stock-sync").exists())

    def test_scope_other_account_and_stage(self):
        self.feed({**self.receipt,"externalId":"WH-KID-999999","stock":0,"stockRevision":2})
        self.sync()
        self.assertEqual(self.attrs.quantity,1)
        self.page.reset_mock()
        with patch.dict(os.environ,{"APP_ENV":"production"}), self.assertRaises(CommandError): self.sync("--push")
        self.page.assert_not_called()

    def test_visibility_alone_never_changes_quantity(self):
        self.feed({**self.receipt,"active":False})
        self.sync("--push")
        self.assertEqual(self.attrs.quantity,1)
        self.assertEqual(InventoryChangeLog.objects.count(),0)
        self.submit.assert_not_called()

    def test_empty_final_feed_checks_for_removed_item_and_keeps_cursor(self):
        self.lookup.return_value=(404,{"code":"unknown_external_id"})
        with self.assertRaisesMessage(CommandError,"404"): self.sync()
        self.assertFalse(IdempotencyRecord.objects.filter(scope=SCOPE+".stock-sync").exists())
        self.submit.assert_not_called()

    def test_watch_waits_two_minutes_before_second_page(self):
        with patch("jv_services.management.commands.sync_sofort_stock.time.sleep",side_effect=KeyboardInterrupt) as sleep:
            with self.assertRaises(KeyboardInterrupt): self.sync("--watch")
        sleep.assert_called_once_with(120)
        self.page.assert_called_once_with(cursor=None)
