import hashlib,io,json,unittest
from unittest.mock import Mock
from ebay_service.video_wire import authorized,execute_wire,EbayHold
class TestRelay(unittest.TestCase):
    def setUp(self):
        self.blob=b"fixture";self.meta=dict(intent_uuid="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",phase="create",seller="jv",ean="4071489460285",item_id="206662835257",listing_mode="legacy",sha256=hashlib.sha256(self.blob).hexdigest(),size=len(self.blob),title="EPS300",video_id=None)
        self.oauth=Mock();self.oauth._seller_access_token.return_value="fixture"
        self.factory=Mock();self.a=self.factory.return_value
    def invoke(self,meta,blob,length=None):
        return execute_wire(json.dumps(meta),io.BytesIO(blob),str(len(blob)) if length is None else length,oauth=self.oauth,adapter_factory=self.factory)
    def test_full_phase_contract(self):
        self.a.create.return_value="v1";self.a.status.return_value="LIVE";self.a.attach.return_value="seller_verified"
        for phase,body,vid,receipt in (("create",self.blob,None,{"video_id":"v1"}),("upload",self.blob,"v1",{"uploaded":True}),("status",b"","v1",{"status":"LIVE"}),("attach",b"","v1",{"seller_verified":True})):
            response=self.invoke(self.meta|dict(phase=phase,video_id=vid),body)
            self.assertEqual(response,{"intent_uuid":self.meta["intent_uuid"],"phase":phase,"result":receipt})
        self.oauth._seller_access_token.assert_called_with(account="jv")
        self.a.create.assert_called_once_with(self.blob,self.meta["sha256"],"EPS300")
    def test_reject_without_credentials(self):
        for bad in ({"seller":"xl"},{"phase":"upload"},{"listing_mode":"inventory"},{"asset_url":"https://bad"},{"size":0},{"intent_uuid":"0"},{"ean":"0"*13},{"item_id":"foo"}):
            with self.assertRaises(EbayHold):self.invoke(self.meta|bad,self.blob)
        with self.assertRaises(EbayHold):self.invoke(self.meta,b"wrong")
        with self.assertRaises(EbayHold):self.invoke(self.meta,self.blob,"999999999")
        self.oauth._seller_access_token.assert_not_called()
    def test_unknown_attach_stays_unconfirmed(self):
        self.a.attach.return_value="unknown"
        with self.assertRaises(EbayHold):self.invoke(self.meta|dict(phase="attach",video_id="v1"),b"")
        self.a.attach.assert_called_once()
    def test_dedicated_permission(self):
        args=dict(supplied="x"*32,expected="x"*32,host="internal.example",allowed_host="internal.example",enabled="true")
        self.assertTrue(authorized(**args))
        for bad in ({"enabled":"false"},{"expected":""},{"supplied":"other"},{"host":"public.example"},{"allowed_host":""}):
            self.assertFalse(authorized(**(args|bad)))
