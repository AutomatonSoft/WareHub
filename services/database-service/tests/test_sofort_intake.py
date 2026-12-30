"""Isolated Stage contract/DB/view tests: never access a provider."""
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.urls import resolve
from rest_framework.test import APIRequestFactory
from database.models import Ean, Kid, ProductAttributes, IdempotencyRecord
from jv_services.sofort_intake import parse
from jv_services.sofort_stage_view import SofortStageAPIView
from jv_services import sofort_stage_transport as transport

G="a"*32
P="b"*32


class SofortTest(TestCase):
    def setUp(self):
        self.kid=Kid.objects.create(account="JV",photo=["https://photos.example.org/chair.jpg"])
        Ean.objects.bulk_create([Ean(kid=self.kid,main_ean_jv="4062292000935")])
        self.attrs=ProductAttributes.objects.create(kid=self.kid,quantity=1,price=Decimal("125.49"),currency="EUR")
        self.path=f"/api/v1/jv/shopware/sofort/{self.kid.pk}/"
        self.assertIs(resolve(self.path).func.view_class,SofortStageAPIView)
        self.draft={"name":"Sessel","categoryId":G,"attributes":[{"propertyGroupId":P,"values":["Grün"]}]}
        self.key=f"WH-KID-{self.kid.pk}"
        self.receipt={"externalId":self.key,"result":"created_new","originalProductId":G,"productId":P,
                      "productNumber":"123-S1","stock":1,"stockRevision":1,"active":True}
        self.enterContext(patch.dict("os.environ", {"APP_ENV":"stage","JV_SHOPWARE_STAGE_INTAKE_ENABLED":"true",
            "JV_SHOPWARE_STAGE_INTAKE_KID_ID":str(self.kid.pk), "JV_SHOPWARE_STAGE_INTAKE_CLIENT_ID":"synthetic",
            "JV_SHOPWARE_STAGE_INTAKE_CLIENT_SECRET":"synthetic"}))
        self.sender=self.enterContext(patch.object(transport,"submit",return_value=(200,self.receipt)))

    def call(self,action,draft=True,role="admin",csrf=True,**extra):
        data={"action":action,**extra}
        if draft:
            data["draft"]=self.draft
        req=APIRequestFactory(enforce_csrf_checks=True).post(self.path,data,format="json",
            HTTP_ORIGIN="https://stagewarehub.automatonsoft.de",HTTP_X_CSRFTOKEN="z"*32 if csrf else "")
        req.COOKIES["csrftoken"]="z"*32
        req.session={"user":"operator","role":role,"auth_source":"backend_token_bridge"}
        return resolve(self.path).func(req,pk=self.kid.pk)

    def test_preview_submit_receipt_and_double_click(self):
        pre=self.call("preview")
        self.assertEqual((pre.status_code,pre.data["payload"]["price"],pre.data["payload"]["externalId"]),(200,125.49,self.key))
        self.sender.assert_not_called()
        self.assertEqual(self.call("submit",fingerprint=pre.data["fingerprint"]).data,self.receipt)
        self.assertEqual(self.call("submit",fingerprint=pre.data["fingerprint"]).data,{**self.receipt,"cached":True})
        self.sender.assert_called_once()
        self.assertEqual(IdempotencyRecord.objects.get().response_payload["stockRevision"],1)

    def test_csrf_getter_has_no_provider_io(self):
        req = APIRequestFactory().get(self.path)
        req.session = {"user":"operator","role":"admin","auth_source":"backend_token_bridge"}
        with patch.object(transport,"lookup") as lookup:
            response = resolve(self.path).func(req,pk=self.kid.pk)
            self.assertEqual(response.status_code,200)
            self.assertTrue(response.data["submitEnabled"])
            self.assertEqual(len(response.data["csrf_token"]),64)
            self.assertEqual(response["Cache-Control"],"no-store")
            req.session["role"] = "viewer"
            self.assertEqual(resolve(self.path).func(req,pk=self.kid.pk).status_code,403)
            lookup.assert_not_called()
            self.sender.assert_not_called()

    def test_candidate_images(self):
        candidates=[{"productId":P,"imageUrl":"javascript:alert(1)"},{"productId":G,"imageUrl":"https://images.example.org/photo.jpg","name":"Sofa"}]
        errors=[{"code":"JV_STOCK_ITEM__CHOICE_REQUIRED","meta":{"parameters":{"candidates":candidates}}}]
        result=parse(409,{"errors":errors},self.key)["errors"][0]["meta"]["parameters"]["candidates"]
        self.assertIsNone(result[0]["imageUrl"])
        self.assertEqual(result[1],candidates[1])

    def test_price_change_and_invalid_override(self):
        before=self.call("preview").data["fingerprint"]
        self.attrs.price=Decimal("105.00");self.attrs.save()
        self.assertEqual(self.call("submit",fingerprint=before).status_code,409)
        self.draft["stock"]=99
        self.assertEqual(self.call("preview").status_code,422)
        self.sender.assert_not_called()

    def test_requires_stage_admin_csrf_and_switch(self):
        self.assertEqual(self.call("preview",role="viewer").status_code,403)
        self.assertEqual(self.call("preview",csrf=False).status_code,403)
        with patch.dict("os.environ",{"APP_ENV":"production"}): self.assertEqual(self.call("preview").status_code,404)
        with patch.dict("os.environ",{"JV_SHOPWARE_STAGE_INTAKE_ENABLED":"false"}):
            self.assertEqual(self.call("submit",fingerprint=self.call("preview").data["fingerprint"]).status_code,503)
        with patch.dict("os.environ",{"JV_SHOPWARE_STAGE_INTAKE_KID_ID":str(self.kid.pk + 1)}):
            self.assertEqual(self.call("submit",fingerprint=self.call("preview").data["fingerprint"]).status_code,503)
        self.sender.assert_not_called()

    def test_choices_and_unknown_outcome_not_retried_automatically(self):
        choice={"code":"JV_STOCK_ITEM__CHOICE_REQUIRED","meta":{"parameters":{"candidates":[{"productId":P}]}}}
        self.sender.return_value=(409,parse(409,{"errors":[choice]},self.key))
        self.draft["decision"]={"productId":P}
        def send(): return self.call("submit",fingerprint=self.call("preview").data["fingerprint"])
        self.assertEqual(send().data["code"],"choice_requires_previous_conflict")
        del self.draft["decision"]
        self.assertEqual(send().data["errors"][0]["meta"]["parameters"]["candidates"],[{"productId":P,"imageUrl":None}])
        self.draft["decision"]={"productId":P}
        self.sender.side_effect=TimeoutError()
        self.assertEqual(send().status_code,502)
        self.assertEqual(self.sender.call_count,2)

    def test_eligible_inventory_and_urls(self):
        self.kid.b_ware=True;self.kid.save()
        self.assertEqual(self.call("preview").status_code,422)
        self.kid.b_ware=False;self.kid.photo=["https://127.0.0.1/test.jpg"];self.kid.save()
        self.assertEqual(self.call("preview").status_code,422)

    def test_lookup_is_read_only_and_stock_conflict_preserved(self):
        with patch.object(transport,"lookup",return_value=(404,{"code":"unknown_external_id"})) as read:
            self.assertEqual(self.call("lookup",draft=False).status_code,404)
            read.assert_called_once_with(self.kid.pk)
        self.sender.assert_not_called()
        err={"code":"JV_STOCK_ITEM__STOCK_CHANGED","meta":{"parameters":{"stock":0,"stockRevision":2}}}
        self.assertEqual(parse(409,{"errors":[err]},self.key)["errors"],[err])
        with self.assertRaises(ValueError): parse(200,self.receipt,"other")

    def test_stock_uses_warehouse_count_and_explicit_observed_revision(self):
        pre=lambda rev:self.call("preview_stock",draft=False,stockRevision=rev)
        self.assertEqual(pre(None).status_code,422)
        out=pre(7)
        self.assertEqual(out.data["payload"],{"externalId":self.key,"stock":1,"stockRevision":7})
        self.assertEqual(self.call("submit_stock",draft=False,stockRevision=7,fingerprint=out.data["fingerprint"]).status_code,200)
        self.sender.assert_called_once_with(out.data["payload"])
        self.kid.stock_status="out";self.kid.save()
        self.assertEqual(pre(None).data["payload"],{"externalId":self.key,"stock":0})

    def test_single_fixed_lookup_route(self):
        with patch.object(transport,"_request",return_value=(404,{})) as req:
            self.assertEqual(transport.lookup(self.kid.pk)[0],404)
            req.assert_called_once_with("GET",transport.PATH+"/"+self.key)


class WireTest(TestCase):
    def test_wire_timeout_auth_path_and_response_validation(self):
        with patch.object(transport.ShopwareStageReader,"_token",return_value="synthetic"), patch.object(transport.http.client,"HTTPSConnection") as ctor:
            import json
            conn=ctor.return_value
            data={"result":"created_on_existing","externalId":"WH-KID-9","originalProductId":G,
                  "productId":P,"productNumber":"S-9","stock":1,"stockRevision":1,"active":True}
            response=conn.getresponse.return_value
            response.status=200;response.read.return_value=json.dumps(data).encode()
            self.assertEqual(transport.submit({"externalId":"WH-KID-9"}),(200,data))
            self.assertEqual(ctor.call_args.args,("stage.jvmeubles.be",))
            self.assertGreaterEqual(ctor.call_args.kwargs["timeout"],120)
            self.assertEqual(conn.request.call_args.args,("POST","/api/_action/jv-stock-item/intake"))
            response.status=302;response.read.return_value=b""
            self.assertEqual(transport.submit({"externalId":"WH-KID-9"})[0],502)
            self.assertEqual(conn.request.call_count,2)

    def test_read_only_stock_page_exact_cursor_and_receipt_validation(self):
        stock={"externalId":"WH-KID-9","productId":P,"productNumber":"S-9","stock":0,"stockRevision":7,
               "active":True,"updatedAt":"2027-01-14T09:31:05Z"}
        raw={"items":[stock],"nextCursor":"opaque/?=+", "hasMore":True}
        with patch.dict("os.environ", {"APP_ENV":"stage"}), patch.object(transport,"_request",return_value=(200,raw)) as request:
            self.assertEqual(transport.stock_page(cursor="previous/+=",limit=1),(200,raw))
            request.assert_called_once_with("GET",transport.PATH+"?limit=1&cursor=previous%2F%2B%3D")
            for change in ({"externalId":"other"},{"stock":True},{"stockRevision":-1},{"updatedAt":"2027-01-14T09:31:05"}):
                request.return_value=(200,{**raw,"items":[{**stock,**change}]})
                with self.assertRaises(ValueError): transport.stock_page()
            request.return_value=(200,{**raw,"nextCursor":"previous"})
            with self.assertRaises(ValueError): transport.stock_page(cursor="previous")
            request.return_value=(429,{})
            self.assertEqual(transport.stock_page(cursor="previous"),(429,{"code":"stock_page_unavailable"}))

    def test_stock_page_only_stage_and_lookup_requires_exact_identity(self):
        with patch.dict("os.environ", {"APP_ENV":"production"}), patch.object(transport,"_request") as request:
            with self.assertRaises(ValueError): transport.stock_page()
            request.assert_not_called()
        stock={"externalId":"WH-KID-10","productId":P,"productNumber":"S-9","stock":1,"stockRevision":1,
               "active":True,"updatedAt":"2027-01-14T09:31:05Z"}
        with patch.object(transport,"_request",return_value=(200,stock)):
            with self.assertRaises(ValueError): transport.lookup(9)
