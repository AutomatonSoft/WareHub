import hashlib,json,unittest
from copy import deepcopy
from unittest.mock import Mock
from ebay_service.video_adapter import EbayVideo,EbayHold,MEDIA,GRAPHQL,NoRedirect,READ,UPDATE

TARGET=dict(marketplace="ebay",account_reference="jv",storefront="EBAY_DE",locale="de-DE",listing_id="123456789012",source_ean="4067282074392",marketplace_ean="4067282074392")
BLOB=b"synthetic video fixture; not a real MP4"
DIGEST=hashlib.sha256(BLOB).hexdigest()
VID="synthetic-video-id"
def wire(data,status=200,headers=None):
    return status,headers or {},json.dumps(data).encode()
def listing(videos=None):
    return dict(__typename="SingleSkuListing",listingId=TARGET["listing_id"],marketplace="EBAY_DE",listingTerms={"lifecycleTerms":{"listingStatus":"ACTIVE","onHold":False}},items=[{"itemSellerProduct":{"productIdentifiers":{"globalIdentifiers":{"ean":TARGET["source_ean"]}}}}],sellerProduct={"videos":videos})
def read(videos):
    return wire({"data":{"sellerListings":{"__typename":"ListingsSuccess","listings":[{"__typename":"ListingSuccess","listingId":TARGET["listing_id"],"listing":listing(videos)}]}}})
def status(state):
    return wire(dict(videoId=VID,size=len(BLOB),classification=["ITEM"],status=state))
def update(mode):
    return wire({"data":{"updateListing":{"__typename":mode,"listing":listing([{"videoId":VID}])}}})

class TestAdapter(unittest.TestCase):
    def client(self,results):
        exchange=Mock(side_effect=results)
        return EbayVideo("not-a-real-token",TARGET,"legacy",exchange),exchange
    def test_explicit_http_auth_refusal_is_not_treated_as_unknown(self):
        from urllib.error import HTTPError
        from unittest.mock import patch
        for code in (401,403,503):
            c,_=self.client([])
            with patch("ebay_service.video_adapter.build_opener") as opener:
                opener.return_value.open.side_effect=HTTPError(GRAPHQL,code,"denied",{},None)
                expected="AUTH_REFUSED" if code in (401,403) else "OUTCOME_UNKNOWN"
                with self.assertRaisesRegex(EbayHold,expected):
                    c._http("POST",GRAPHQL,{},b"{}")
                opener.return_value.open.assert_called_once()

    def test_create_and_upload_exact_bytes(self):
        c,x=self.client([read([]),wire({},201,{"Location":MEDIA+"/"+VID}),status("PENDING_UPLOAD"),wire({})])
        self.assertEqual(c.create(BLOB,DIGEST,"Product video"),VID)
        c.upload(VID,BLOB,DIGEST)
        args=x.call_args_list[1].args
        self.assertEqual(args[:2],("POST",MEDIA))
        self.assertEqual(json.loads(args[3]),{"title":"Product video","size":len(BLOB),"classification":["ITEM"]})
        self.assertEqual(x.call_args.args[-1],BLOB)
        self.assertEqual(x.call_args.args[2]["Content-Type"],"application/octet-stream")
    def test_readback_and_partial_update_only(self):
        c,x=self.client([status("LIVE"),read([]),update("UpdateListingValidationSuccess"),read([]),update("UpdateListingSuccess"),read([{"videoId":VID}])])
        self.assertEqual(c.attach(VID,len(BLOB)),"seller_verified")
        for index,mode in [(2,"VALIDATE"),(4,"EXECUTE")]:
            method,url,h,body=x.call_args_list[index].args
            self.assertEqual((method,url,h["X-EBAY-C-MARKETPLACE-ID"]),("POST",GRAPHQL,"EBAY_DE"))
            self.assertEqual(json.loads(body)["variables"]["input"],{"listingIdentifier":{"listingId":TARGET["listing_id"]},"marketplace":"EBAY_DE","options":{"operationMode":mode},"product":{"videoIds":[VID]}})
    def test_existing_same_id_no_duplicate_execute(self):
        c,x=self.client([status("LIVE"),read([{"videoId":VID}])])
        self.assertEqual(c.attach(VID,len(BLOB)),"seller_verified");self.assertEqual(x.call_count,2)
    def test_existing_other_unknown_or_inactive_prevents_create(self):
        for videos in (None,[{"videoId":"other"}]):
            c,x=self.client([read(videos)])
            with self.assertRaises(EbayHold):c.create(BLOB,DIGEST,"Video")
            self.assertEqual(x.call_count,1)
        data=json.loads(read([])[2]);data["data"]["sellerListings"]["listings"][0]["listing"]["listingTerms"]["lifecycleTerms"]["listingStatus"]="ENDED"
        c,x=self.client([wire(data)])
        with self.assertRaises(EbayHold):c.create(BLOB,DIGEST,"Video")
    def test_wrong_ean_and_variations_block(self):
        for field,value in (("__typename","VariationListing"),("marketplace","EBAY_US")):
            data=json.loads(read([])[2]);data["data"]["sellerListings"]["listings"][0]["listing"][field]=value
            c,x=self.client([wire(data)])
            with self.assertRaises(EbayHold):c.create(BLOB,DIGEST,"Video")
        data=json.loads(read([])[2]);data["data"]["sellerListings"]["listings"][0]["listing"]["items"][0]["itemSellerProduct"]["productIdentifiers"]["globalIdentifiers"]["ean"]="4069424531299"
        c,x=self.client([wire(data)])
        with self.assertRaises(EbayHold):c.create(BLOB,DIGEST,"Video")
    def test_inventory_listing_and_wrong_account_held_before_wire(self):
        x=Mock()
        with self.assertRaisesRegex(EbayHold,"INVENTORY"):EbayVideo("fake",TARGET,"inventory",x)
        with self.assertRaises(EbayHold):EbayVideo("fake",TARGET|{"account_reference":"xl"},"legacy",x)
        x.assert_not_called()
    def test_processing_or_invalid_asset_prevents_upload_attach(self):
        c,x=self.client([status("PROCESSING")])
        with self.assertRaises(EbayHold):c.attach(VID,len(BLOB))
        self.assertEqual(x.call_count,1)
        c,x=self.client([])
        with self.assertRaises(EbayHold):c.upload(VID,BLOB,"0"*64)
        x.assert_not_called()
    def test_unknown_or_mismatched_validation_no_execute(self):
        c,x=self.client([status("LIVE"),read([]),wire({"errors":[{"message":"fixture error"}]})])
        with self.assertRaises(EbayHold):c.attach(VID,len(BLOB))
        self.assertEqual(x.call_count,3)
        c,x=self.client([status("LIVE"),read([]),update("UpdateListingValidationSuccess"),read([{"videoId":"other"}])])
        with self.assertRaises(EbayHold):c.attach(VID,len(BLOB))
        self.assertEqual(x.call_count,4)
    def test_no_redirect_and_create_location_unknown(self):
        self.assertIsNone(NoRedirect().redirect_request(None))
        c,x=self.client([read([]),wire({},201,{"Location":"https://other.example/video/x"})])
        with self.assertRaises(EbayHold):c.create(BLOB,DIGEST,"Video")
        self.assertEqual(x.call_count,2)
    def test_unknown_execute_stops_no_automatic_replay(self):
        c,x=self.client([status("LIVE"),read([]),update("UpdateListingValidationSuccess"),read([]),wire({},502)])
        with self.assertRaises(EbayHold):c.attach(VID,len(BLOB))
        self.assertEqual(x.call_count,5)

if __name__=="__main__":unittest.main()
