import hashlib
import json
import os
from django.test import SimpleTestCase
from unittest.mock import Mock, patch
from django.test import override_settings
from rest_framework.test import APIRequestFactory
from ebay_service.video_wire import execute_wire
from ebay_service.video_wire_views import VGenEbayVideoAPIView

@override_settings(ALLOWED_HOSTS=["internal.example","public.example"])
class RelayViewTests(SimpleTestCase):
    def setUp(self):
        self.body=b"fixture"
        self.meta={"intent_uuid":"aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa","phase":"create","seller":"jv",
                   "ean":"4071489460285","item_id":"206662835257","listing_mode":"legacy",
                   "sha256":hashlib.sha256(self.body).hexdigest(),"size":len(self.body),"title":"EPS300","video_id":None}
        self.factory=APIRequestFactory()
    def post(self,host,token,body,meta):
        return VGenEbayVideoAPIView.as_view()(self.factory.generic("POST","/internal/vgen/ebay/video-phase/",body,
            content_type="application/octet-stream",HTTP_HOST=host,HTTP_X_VGEN_EBAY_SENDER=token,HTTP_X_VGEN_EBAY_META=json.dumps(meta)))
    def test_exact_private_sender_and_empty_status(self):
        oauth=Mock();oauth._seller_access_token.return_value="fixture"
        adapter=Mock();adapter.return_value.create.return_value="v1";adapter.return_value.status.return_value="LIVE"
        env={"VGEN_EBAY_RELAY_ENABLED":"true","VGEN_EBAY_RELAY_TOKEN":"x"*32,"VGEN_EBAY_RELAY_HOST":"internal.example"}
        def fake(*args):return execute_wire(*args,oauth=oauth,adapter_factory=adapter)
        with patch.dict(os.environ,env),patch("ebay_service.video_wire_views.execute_wire",side_effect=fake) as runner:
            self.assertEqual(self.post("internal.example","x"*32,self.body,self.meta).status_code,200)
            self.assertEqual(self.post("public.example","x"*32,self.body,self.meta).status_code,403)
            self.assertEqual(self.post("internal.example","",self.body,self.meta).status_code,403)
            self.assertEqual(runner.call_count,1)
            self.assertEqual(self.post("internal.example","x"*32,b"",self.meta|{"phase":"status","video_id":"v1"}).status_code,200)
        with patch.dict(os.environ,env|{"VGEN_EBAY_RELAY_ENABLED":"false"}):
            self.assertEqual(self.post("internal.example","x"*32,self.body,self.meta).status_code,403)
