"""Official eBay video phases for the existing VGen listing/asset binding.

Caller owns the existing dispatch receipt and MarketplaceVideoReference;
store the create result before upload. No worker or API route is enabled here.
"""
import hashlib
import json
import re
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

MEDIA = "https://apim.ebay.com/commerce/media/v1_beta/video"
GRAPHQL = "https://graphqlapi.ebay.com/graphql"
MAX_BYTES = 157286400
ID = re.compile(r"[A-Za-z0-9_-]{1,180}\Z")
LISTING_FIELDS = """listingId marketplace
sellerProduct { videos { videoId } }
listingTerms { lifecycleTerms { listingStatus onHold } }
items { itemSellerProduct { productIdentifiers { globalIdentifiers { ean } } } }"""
READ = """query ReadListing($input: SellerListingsInput!) {
 sellerListings(input: $input) { __typename ... on ListingsSuccess {
   listings { __typename ... on ListingSuccess { listingId listing { __typename """ + LISTING_FIELDS + """ } } }
 } } }"""
UPDATE = """mutation AttachVideo($input: UpdateListingInput!) {
 updateListing(input: $input) { __typename
   ... on UpdateListingValidationSuccess { listing { listingId marketplace sellerProduct { videos { videoId } } } }
   ... on UpdateListingSuccess { listing { listingId marketplace sellerProduct { videos { videoId } } } }
   ... on UpdateListingValidationError { errorCode }
 } }"""


class EbayHold(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _json(body):
    if type(body) is not dict:
        raise EbayHold("EBAY_RESPONSE_UNKNOWN")
    return json.dumps(body, separators=(",", ":")).encode()


def _video_id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise EbayHold("EBAY_VIDEO_ID_INVALID")
    return value


def _ean(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9]{13}", value) and value != "0"*13 and sum(int(x)*(1 if i%2==0 else 3) for i,x in enumerate(value))%10==0


def exact_target(snapshot, listing_mode):
    """VGen DispatchIntent.target_snapshot, from a trusted active MarketplaceListing."""
    if listing_mode not in {"legacy", "listing"}:
        raise EbayHold("EBAY_INVENTORY_LISTING_REQUIRES_INVENTORY_API")
    return _exact_read_target(snapshot)


def _exact_read_target(snapshot):
    if (snapshot.get("marketplace"), snapshot.get("account_reference"), snapshot.get("storefront"), snapshot.get("locale")) != ("ebay", "jv", "EBAY_DE", "de-DE"):
        raise EbayHold("EBAY_TARGET_SCOPE")
    if not _ean(snapshot.get("source_ean")) or snapshot.get("marketplace_ean") != snapshot["source_ean"] or not isinstance(snapshot.get("listing_id"), str) or not re.fullmatch(r"[1-9][0-9]{0,18}",snapshot["listing_id"]):
        raise EbayHold("EBAY_TARGET_IDENTITY")
    return snapshot["listing_id"], snapshot["source_ean"]


def _bytes(blob, expected_sha256):
    if not isinstance(blob, bytes) or not 0 < len(blob) <= MAX_BYTES or hashlib.sha256(blob).hexdigest()!=expected_sha256:
        raise EbayHold("EBAY_ASSET_MISMATCH")
    return len(blob)


def _videos(value):
    if type(value) is not list:
        raise EbayHold("EBAY_EXISTING_VIDEO_UNKNOWN")
    return [_video_id(v.get("videoId") if type(v) is dict else None) for v in value]


class EbayListingRead:
    def __init__(self, access_token, snapshot, exchange=None):
        self.listing_id,self.ean=_exact_read_target(snapshot)
        if not isinstance(access_token,str) or not access_token or any(c in access_token for c in "\r\n"):
            raise EbayHold("EBAY_AUTH_REQUIRED")
        self._token=access_token
        self._exchange=exchange or self._http

    def _http(self, method,url,headers,body):
        opener=build_opener(ProxyHandler({}),NoRedirect())
        try:
            with opener.open(Request(url,method=method,headers=headers,data=body),timeout=90) as response:
                data=response.read(2*1024*1024+1)
                if len(data)>2*1024*1024:
                    raise EbayHold("EBAY_RESPONSE_TOO_LARGE")
                return response.status,dict(response.headers),data
        except HTTPError as exc:
            # The service can report auth refusal without logging headers or tokens.
            try:
                if exc.code in (401, 403):
                    raise EbayHold("EBAY_SELLER_AUTH_REFUSED") from None
                raise EbayHold("EBAY_WIRE_OUTCOME_UNKNOWN") from None
            finally:
                exc.close()
        except EbayHold:
            raise
        except (OSError,ValueError):
            raise EbayHold("EBAY_WIRE_OUTCOME_UNKNOWN") from None

    def _call(self,method,url,body=None,content_type=None,expected=200):
        if not (url==GRAPHQL or url==MEDIA or url.startswith(MEDIA+"/")):
            raise EbayHold("EBAY_ENDPOINT_INVALID")
        headers={"Authorization":"Bearer "+self._token,"Accept":"application/json","User-Agent":"VGen/1.0"}
        if url==GRAPHQL:headers["X-EBAY-C-MARKETPLACE-ID"]="EBAY_DE"
        if content_type:headers["Content-Type"]=content_type
        status,resp_headers,raw=self._exchange(method,url,headers,body)
        if status in (401, 403):raise EbayHold("EBAY_SELLER_AUTH_REFUSED")
        if status!=expected:raise EbayHold("EBAY_HTTP_OUTCOME_UNKNOWN")
        return resp_headers,raw

    def _graph(self,query,inp,field):
        _,raw=self._call("POST",GRAPHQL,_json({"query":query,"variables":{"input":inp}}),"application/json")
        try:
            obj=json.loads(raw)
            if obj.get("errors"):
                errors = obj["errors"]
                codes = {e["extensions"]["errorCode"] for e in errors
                         if isinstance(e,dict) and isinstance(e.get("extensions"),dict)
                         and isinstance(e["extensions"].get("errorCode"),str)} if isinstance(errors,list) else set()
                if "FORBIDDEN" in codes:raise EbayHold("EBAY_SELLER_AUTH_REFUSED")
                if "RATE_LIMITED" in codes:raise EbayHold("EBAY_GRAPHQL_RATE_LIMITED")
                if "BAD_INPUT_VALUE" in codes:raise EbayHold("EBAY_GRAPHQL_BAD_INPUT")
                if "INTERNAL_SERVER_ERROR" in codes:raise EbayHold("EBAY_GRAPHQL_INTERNAL")
                raise EbayHold("EBAY_GRAPHQL_ERROR")
            result=obj["data"][field]
            if type(result) is not dict:raise ValueError
            return result
        except EbayHold:
            raise
        except (KeyError,TypeError,AttributeError,ValueError):
            raise EbayHold("EBAY_GRAPHQL_OUTCOME_UNKNOWN") from None

    def read_listing(self):
        result=self._graph(READ,{"listings":[{"listingId":self.listing_id}]},"sellerListings")
        try:
            if result["__typename"]!="ListingsSuccess" or len(result["listings"])!=1:raise ValueError
            row=result["listings"][0]
            if row.get("__typename")=="ListingPartialSuccess":raise EbayHold("EBAY_LISTING_PARTIAL")
            listing=row["listing"]
            if listing is None:raise EbayHold("EBAY_LISTING_UNAVAILABLE")
            if row["__typename"]!="ListingSuccess" or row["listingId"]!=self.listing_id or listing["__typename"]!="SingleSkuListing" or listing["listingId"]!=self.listing_id or listing["marketplace"]!="EBAY_DE":raise ValueError
            terms=listing["listingTerms"]["lifecycleTerms"]
            items=listing["items"]
            if terms["listingStatus"]!="ACTIVE" or terms["onHold"] is not False:raise EbayHold("EBAY_LISTING_STATUS_UNKNOWN")
            if len(items)!=1:raise ValueError
            product=items[0].get("itemSellerProduct") or {}
            identifiers=product.get("productIdentifiers") or {}
            ean=(identifiers.get("globalIdentifiers") or {}).get("ean")
            if ean is None:raise EbayHold("EBAY_LISTING_EAN_MISSING")
            if ean!=self.ean:raise EbayHold("EBAY_LISTING_EAN_MISMATCH")
            product=listing.get("sellerProduct")
            videos=product.get("videos") if isinstance(product,dict) else None
            return _videos(videos) if videos is not None else None
        except EbayHold:
            raise
        except (KeyError,TypeError,ValueError,IndexError,AttributeError):
            raise EbayHold("EBAY_LISTING_NOT_PROVEN") from None


class EbayVideo(EbayListingRead):
    def __init__(self, access_token, snapshot, listing_mode, exchange=None):
        exact_target(snapshot,listing_mode)
        super().__init__(access_token,snapshot,exchange)

    def read_listing(self):
        videos=super().read_listing()
        if videos is None:raise EbayHold("EBAY_EXISTING_VIDEO_UNKNOWN")
        return videos

    def create(self,blob,expected_sha256,title):
        size=_bytes(blob,expected_sha256)
        if not isinstance(title,str) or not title.strip() or len(title)>80 or any(c in title for c in "<>"):raise EbayHold("EBAY_VIDEO_TITLE_INVALID")
        if self.read_listing()!=[]:raise EbayHold("EBAY_VIDEO_ALREADY_PRESENT")
        headers,_=self._call("POST",MEDIA,_json({"title":title,"size":size,"classification":["ITEM"]}),"application/json",201)
        loc=next((v for k,v in headers.items() if k.lower()=="location"),None)
        if not isinstance(loc,str) or not loc.startswith(MEDIA+"/"):raise EbayHold("EBAY_CREATE_ID_UNKNOWN")
        return _video_id(loc[len(MEDIA)+1:])

    def status(self,video_id,size):
        _,raw=self._call("GET",MEDIA+"/"+_video_id(video_id))
        try:
            obj=json.loads(raw);status=obj["status"]
            if obj["videoId"]!=video_id or str(obj["size"])!=str(size) or obj["classification"]!=["ITEM"] or status not in {"PENDING_UPLOAD","PROCESSING","LIVE","BLOCKED","PROCESSING_FAILED"}:raise ValueError
            return status
        except (KeyError,TypeError,ValueError):
            raise EbayHold("EBAY_MEDIA_STATUS_UNKNOWN") from None

    def upload(self,video_id,blob,expected_sha256):
        size=_bytes(blob,expected_sha256)
        if self.status(video_id,size)!="PENDING_UPLOAD":raise EbayHold("EBAY_UPLOAD_ALREADY_STARTED")
        self._call("POST",MEDIA+"/"+_video_id(video_id)+"/upload",blob,"application/octet-stream")

    def _association(self,video_id,mode):
        result=self._graph(UPDATE,{"listingIdentifier":{"listingId":self.listing_id},"marketplace":"EBAY_DE","options":{"operationMode":mode},"product":{"videoIds":[_video_id(video_id)]}},"updateListing")
        expected="UpdateListingValidationSuccess" if mode=="VALIDATE" else "UpdateListingSuccess"
        try:
            row=result["listing"]
            if result["__typename"]!=expected or row["listingId"]!=self.listing_id or row["marketplace"]!="EBAY_DE" or _videos(row["sellerProduct"]["videos"])!=[video_id]:raise ValueError
        except (KeyError,TypeError,ValueError):
            raise EbayHold("EBAY_LISTING_UPDATE_UNCONFIRMED") from None

    def attach(self,video_id,size):
        if self.status(video_id,size)!="LIVE":raise EbayHold("EBAY_VIDEO_NOT_LIVE")
        old=self.read_listing()
        if old==[video_id]:return "seller_verified"
        if old!=[]:raise EbayHold("EBAY_VIDEO_ALREADY_PRESENT")
        self._association(video_id,"VALIDATE")
        if self.read_listing()!=[]:raise EbayHold("EBAY_LISTING_CHANGED")
        self._association(video_id,"EXECUTE")
        if self.read_listing()!=[video_id]:raise EbayHold("EBAY_LINK_UNCONFIRMED")
        return "seller_verified"
