from unittest.mock import patch
from django.test import SimpleTestCase
from django.urls import resolve
from rest_framework.test import APIRequestFactory
from jv_services import sofort_editor_view as view


class EditorRoutes(SimpleTestCase):
    def setUp(self):
        self.row = {"pk":4506,"account":"JV","archived":False,"ean__main_ean_jv":"4062292005305","photo":[]}
        self.link = {"productId":"a"*32,"productNumber":"4062292005305-1-S1"}
        self.path = "/api/v1/jv/shopware/sofort/4506/editor/"
        self.env = self.enterContext(patch.dict("os.environ", {"APP_ENV":"stage","JV_SHOPWARE_STAGE_INTAKE_ENABLED":"true",
            "JV_SHOPWARE_STAGE_INTAKE_KID_ID":"4506","JV_SHOPWARE_STAGE_INTAKE_CLIENT_ID":"test","JV_SHOPWARE_STAGE_INTAKE_CLIENT_SECRET":"test"}))
        self.enterContext(patch.object(view.Kid.objects,"filter")).return_value.values.return_value.first.return_value=self.row
        self.lookup=self.enterContext(patch.object(view.transport,"lookup",return_value=(200,self.link)))
        self.send=self.enterContext(patch.object(view.transport,"submit",return_value=(200,{**self.link,"result":"updated"})))

    def call(self,action="preview",role="admin",csrf=True,ean="4062292005305",edits=None,**fields):
        payload = {"action":action,"ean":ean,"edits":{"price":"129.99"} if edits is None else edits,**fields}
        req=APIRequestFactory(enforce_csrf_checks=True).post(self.path,payload,format="json",
            HTTP_ORIGIN="https://stagewarehub.automatonsoft.de",HTTP_X_CSRFTOKEN="z"*32 if csrf else "")
        req.COOKIES["csrftoken"]="z"*32
        req.session={"user":"operator","role":role,"auth_source":"backend_token_bridge"}
        return resolve(self.path).func(req,pk=4506)

    def test_preview_and_apply(self):
        pre=self.call(); self.assertEqual(pre.status_code,200)
        body={"externalId":"WH-KID-4506","price":129.99}
        self.assertEqual(pre.data["payload"],body)
        self.send.assert_not_called()
        self.assertEqual(self.call("apply",fingerprint=pre.data["fingerprint"]).data["result"],"updated")
        self.send.assert_called_once_with(body)
    def test_gates_and_wrong_identity(self):
        self.assertEqual(self.call(csrf=False).status_code,403)
        self.assertEqual(self.call(role="viewer").status_code,403)
        self.assertEqual(self.call(ean="0123456789").status_code,422)
        with patch.dict("os.environ",{"APP_ENV":"production"}): self.assertEqual(self.call().status_code,404)
        with patch.dict("os.environ",{"JV_SHOPWARE_STAGE_INTAKE_KID_ID":"4510"}):
            self.assertEqual(self.call("apply",fingerprint="x").status_code,503)
        self.lookup.assert_not_called(); self.send.assert_not_called()
    def test_cannot_create_rebind_or_change_stock(self):
        for key in ["stock","active","name","decision","productId","categoryId","attributes","externalId"]:
            self.assertEqual(self.call(edits={key:"bad"}).status_code,422)
        fingerprint=self.call().data["fingerprint"]
        self.lookup.return_value=(404,{"code":"unknown_external_id"})
        self.assertEqual(self.call("apply",fingerprint=fingerprint).status_code,404)
        self.lookup.return_value=(200,{**self.link,"productNumber":"NEW"})
        self.assertEqual(self.call("apply",fingerprint=fingerprint).status_code,409)
        self.send.assert_not_called()
    def test_reject_invalid_and_accept_optional_values(self):
        for bad in [{},{"price":0},{"shippingPrice":1000001},{"deliveryTime":{"min":1,"max":366,"unit":"day"}},{"useKidImages":True}]:
            self.assertEqual(self.call(edits=bad).status_code,422)
        edits={"shippingPrice":0,"deliveryTime":{"min":0,"max":365,"unit":"day"}}
        self.assertEqual(self.call(edits=edits).data["payload"],{"externalId":"WH-KID-4506",**edits})
