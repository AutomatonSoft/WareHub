"""Default-off, dedicated VGen sender only. No seller OAuth token returned."""
import hmac
import json
import os
import re
import uuid

from .video_adapter import EbayVideo, EbayHold, MAX_BYTES, exact_target

HEX = re.compile(r"[a-f0-9]{64}\Z")
VID = re.compile(r"[A-Za-z0-9_-]{1,180}\Z")
FIELDS = {"intent_uuid","phase","seller","ean","item_id","listing_mode",
          "sha256","size","title","video_id"}

def authorized(*, supplied, host, enabled, expected, allowed_host):
    return (enabled == "true" and isinstance(expected,str) and len(expected) >= 32
            and expected.isascii() and isinstance(supplied,str) and supplied.isascii() and len(supplied) == len(expected)
            and hmac.compare_digest(supplied, expected) and bool(allowed_host)
            and host == allowed_host)

def parse_meta(raw):
    def unique(pairs):
        data={}
        for k,v in pairs:
            if k in data:
                raise ValueError
            data[k]=v
        return data
    try:
        if not isinstance(raw,str) or not 0 < len(raw) <= 2048:
            raise ValueError
        data=json.loads(raw,object_pairs_hook=unique)
        if type(data) is not dict or set(data)!=FIELDS:
            raise ValueError
        if (type(data["intent_uuid"]) is not str or str(uuid.UUID(data["intent_uuid"])) != data["intent_uuid"]
                or uuid.UUID(data["intent_uuid"]).int == 0 or data["seller"] != "jv"
                or data["phase"] not in ("create","upload","status","attach")
                or type(data["size"]) is not int or not 0 < data["size"] <= MAX_BYTES
                or not isinstance(data["sha256"],str) or not HEX.fullmatch(data["sha256"])
                or not isinstance(data["title"],str) or not data["title"].strip() or len(data["title"])>80
                or any(c in data["title"] for c in "<>")):
            raise ValueError
        vid=data["video_id"]
        if data["phase"]=="create":
            if vid is not None:raise ValueError
        elif not isinstance(vid,str) or not VID.fullmatch(vid):
            raise ValueError
        target={"marketplace":"ebay","account_reference":"jv","storefront":"EBAY_DE","locale":"de-DE",
                "listing_id":data["item_id"],"marketplace_ean":data["ean"],"source_ean":data["ean"]}
        exact_target(target,data["listing_mode"])
    except (ValueError,TypeError,KeyError,AttributeError):
        raise EbayHold("EBAY_RELAY_INVALID_METADATA") from None
    return data,target

def execute_wire(raw, stream, content_length, *, oauth=None, adapter_factory=EbayVideo):
    """Trust only the dedicated sender's claimed immutable phase, never a browser.
    Sender is solely responsible for its durable claim and no write replay.
    Body for create/upload is the verified asset from the sender's own object store.
    """
    import hashlib
    meta,target=parse_meta(raw)
    phase=meta["phase"]
    write_media=phase in ("create","upload")
    expected=meta["size"] if write_media else 0
    if expected == 0 and stream is None and content_length == "":
        content_length = "0"
    if type(content_length) is not str or not re.fullmatch(r"[0-9]{1,9}",content_length) or int(content_length)!=expected:
        raise EbayHold("EBAY_RELAY_BODY_LENGTH")
    blob=stream.read(expected+1) if expected else b""
    if not isinstance(blob,bytes) or len(blob)!=expected:
        raise EbayHold("EBAY_RELAY_BODY_LENGTH")
    if write_media and hashlib.sha256(blob).hexdigest()!=meta["sha256"]:
        raise EbayHold("EBAY_ASSET_MISMATCH")
    if oauth is None:
        from .client import EbayOAuthClient
        oauth=EbayOAuthClient()
    token=oauth._seller_access_token(account="jv")
    adapter=adapter_factory(token,target,meta["listing_mode"])
    vid=meta["video_id"]
    if phase=="create":
        result={"video_id":adapter.create(blob,meta["sha256"],meta["title"])}
    elif phase=="upload":
        adapter.upload(vid,blob,meta["sha256"]);result={"uploaded":True}
    elif phase=="status":
        result={"status":adapter.status(vid,meta["size"])}
    else:
        if adapter.attach(vid,meta["size"])!="seller_verified":
            raise EbayHold("EBAY_LINK_UNCONFIRMED")
        result={"seller_verified":True}
    return {"intent_uuid":meta["intent_uuid"],"phase":phase,"result":result}
