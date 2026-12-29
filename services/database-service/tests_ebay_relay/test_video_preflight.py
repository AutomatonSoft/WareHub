import json
from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.test import APIRequestFactory
from ebay_service.client import EbayApiConfig, EbayApiError, EbayOAuthClient
from ebay_service.video_adapter import EbayHold, EbayListingRead, GRAPHQL, READ
from ebay_service.views import EbayListingEANLookupAPIView

EAN = "4071489460285"
ITEM = "206662835257"
SELLER = "jvmoebel_de"
TOKEN = "synthetic-only-token"
PROD = EbayApiConfig("fake", "fake", "https://api.ebay.com", "https://api.ebay.com/identity/v1/oauth2/token", 1, 1)


def listing(videos):
    return {
        "seller": SELLER, "item_id": ITEM, "listing_status": "Active", "marketplace_id": "EBAY_DE",
        "identifiers": {"EAN": [EAN]}, "variations": [], "video_ids": videos,
    }


def graph(videos):
    item = {"__typename": "SingleSkuListing", "listingId": ITEM, "marketplace": "EBAY_DE",
            "sellerProduct": {"videos": videos},
            "listingTerms": {"lifecycleTerms": {"listingStatus": "ACTIVE", "onHold": False}},
            "items": [{"itemSellerProduct": {"productIdentifiers": {"globalIdentifiers": {"ean": EAN}}}}]}
    return 200, {}, json.dumps({"data": {"sellerListings": {"__typename": "ListingsSuccess",
        "listings": [{"__typename": "ListingSuccess", "listingId": ITEM, "listing": item}]}}}).encode()


class TestModernPreflight(SimpleTestCase):
    def request(self, role="user", **params):
        request = APIRequestFactory().get("/api/v1/ebay/listings/by-ean/", dict(
            account="jv", marketplace_id="EBAY_DE", ean=EAN, verify_item_id=ITEM, modern_preflight="1") | params)
        request.session = {"role": role}
        return EbayListingEANLookupAPIView.as_view()(request)

    def test_existing_token_exact_read_only(self):
        for values, expected in [([], []), (None, None), ([{"videoId": "abc"}], ["abc"])]:
            client = EbayOAuthClient(config=PROD, ru_name="fake")
            with patch("ebay_service.views.EbayOAuthClient", return_value=client), \
                 patch.object(client, "seller_user_id", return_value=SELLER), \
                 patch.object(client, "listing", return_value=listing([])), \
                 patch.object(client, "_seller_access_token", return_value=TOKEN) as token, \
                 patch.object(client, "seller_user_id_for_token", return_value=SELLER) as owner, \
                 patch.object(EbayListingRead, "_http", return_value=graph(values)) as http:
                response = self.request()
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data["video_ids"], expected)
            self.assertIsNone(response.data["listing_mode"])
            self.assertTrue(response.data["candidate_only"])
            self.assertEqual(response["Cache-Control"], "no-store")
            token.assert_called_once_with(account="jv")
            owner.assert_called_once_with(access_token=TOKEN, marketplace_id="EBAY_DE")
            http.assert_called_once()
            method, url, headers, body = http.call_args.args
            self.assertEqual((method, url), ("POST", GRAPHQL))
            self.assertEqual(json.loads(body), {"query": READ, "variables": {"input": {"listings": [{"listingId": ITEM}]}}})
            self.assertEqual(headers["X-EBAY-C-MARKETPLACE-ID"], "EBAY_DE")
            self.assertNotIn(TOKEN, str(response.data))

    def test_explicit_auth_refusal_does_not_expose_token(self):
        with patch("ebay_service.views.EbayOAuthClient") as provider:
            c = provider.return_value
            c.seller_user_id.return_value = SELLER
            c.listing.return_value = listing([])
            for err in (EbayHold("EBAY_SELLER_AUTH_REFUSED"), EbayApiError(TOKEN, status_code=403, details=TOKEN)):
                c.video_listing_preflight.side_effect = err
                response = self.request()
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.data["status"], "modern_auth_refused")
                self.assertNotIn(TOKEN, str(response.data))

    def test_missing_or_wrong_scope_and_target_block_provider(self):
        with patch("ebay_service.views.EbayOAuthClient") as provider:
            self.assertEqual(self.request(role="").status_code, 403)
            for params in ({"account": "xl"}, {"verify_item_id": ""}, {"ean": "1234567890123"}):
                self.assertEqual(self.request(**params).status_code, 400)
            provider.assert_not_called()
            c = provider.return_value
            c.seller_user_id.return_value = "other"
            c.listing.return_value = listing([]) | {"seller": "other"}
            self.assertEqual(self.request().status_code, 409)
            c.seller_user_id.return_value = SELLER
            c.listing.return_value = listing([]) | {"variations": [{"identifiers": {"EAN": ["other"]}}]}
            self.assertEqual(self.request().status_code, 409)
            c.video_listing_preflight.assert_not_called()

    def test_no_sandbox_or_other_owner_query(self):
        sandbox = EbayOAuthClient(config=EbayApiConfig("fake", "fake", "https://api.sandbox.ebay.com", "fake", 1, 1), ru_name="fake")
        with patch.object(sandbox, "_seller_access_token") as token, patch.object(EbayListingRead, "_http") as http:
            with self.assertRaisesRegex(EbayHold, "PRODUCTION_ONLY"):
                sandbox.video_listing_preflight(item_id=ITEM, ean=EAN)
            token.assert_not_called()
            http.assert_not_called()
        client = EbayOAuthClient(config=PROD, ru_name="fake")
        with patch.object(client, "_seller_access_token", return_value=TOKEN), \
             patch.object(client, "seller_user_id_for_token", return_value="other"), \
             patch.object(EbayListingRead, "_http") as http:
            with self.assertRaisesRegex(EbayHold, "IDENTITY_UNKNOWN"):
                client.video_listing_preflight(item_id=ITEM, ean=EAN)
            http.assert_not_called()

    def test_graphql_error_and_mismatch_are_not_empty(self):
        client = EbayOAuthClient(config=PROD, ru_name="fake")
        wrong = json.loads(graph([])[2])
        wrong["data"]["sellerListings"]["listings"][0]["listing"]["listingId"] = "987654321"
        for payload in ({"errors": [{"message": TOKEN}]}, wrong):
            with patch("ebay_service.views.EbayOAuthClient", return_value=client), \
                 patch.object(client, "seller_user_id", return_value=SELLER), \
                 patch.object(client, "listing", return_value=listing([])), \
                 patch.object(client, "_seller_access_token", return_value=TOKEN), \
                 patch.object(client, "seller_user_id_for_token", return_value=SELLER), \
                 patch.object(EbayListingRead, "_http", return_value=(200, {}, json.dumps(payload).encode())) as http:
                response = self.request()
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.data["status"], "modern_read_unconfirmed")
            self.assertNotIn(TOKEN, str(response.data))
            self.assertNotIn("video_ids", response.data)
            http.assert_called_once()

    def test_documented_graphql_error_codes_are_classified_without_raw_data(self):
        client = EbayOAuthClient(config=PROD, ru_name="fake")
        cases = (
            ("FORBIDDEN", 403, "modern_auth_refused", None),
            ("BAD_INPUT_VALUE", 409, "modern_read_unconfirmed", "provider_bad_input"),
            ("RATE_LIMITED", 409, "modern_read_unconfirmed", "provider_rate_limited"),
            ("INTERNAL_SERVER_ERROR", 409, "modern_read_unconfirmed", "provider_internal"),
            (TOKEN, 409, "modern_read_unconfirmed", "provider_graphql_error"),
            (None, 409, "modern_read_unconfirmed", "provider_graphql_error"),
        )
        for code, status, outcome, reason in cases:
            result = {"errors": [{"message": TOKEN, "extensions": {"errorCode": code}}], "data": None}
            with patch("ebay_service.views.EbayOAuthClient", return_value=client), \
                 patch.object(client, "seller_user_id", return_value=SELLER), \
                 patch.object(client, "listing", return_value=listing([])), \
                 patch.object(client, "_seller_access_token", return_value=TOKEN), \
                 patch.object(client, "seller_user_id_for_token", return_value=SELLER), \
                 patch.object(EbayListingRead, "_http", return_value=(200, {}, json.dumps(result).encode())) as http:
                response = self.request()
            self.assertEqual(response.status_code, status)
            self.assertEqual(response.data["status"], outcome)
            self.assertEqual(response.data.get("reason"), reason)
            self.assertNotIn(TOKEN, str(response.data))
            self.assertNotIn("video_ids", response.data)
            http.assert_called_once()

    def test_listing_evidence_diagnostics_remain_holds(self):
        client = EbayOAuthClient(config=PROD, ru_name="fake")
        for key, reason in (("missing", "listing_ean_missing"), ("mismatch", "listing_ean_mismatch"),
                            ("status", "listing_status_unknown"), ("partial", "listing_partial"),
                            ("null", "listing_unavailable")):
            data = json.loads(graph([])[2])
            row = data["data"]["sellerListings"]["listings"][0]
            if key == "partial":
                row["__typename"] = "ListingPartialSuccess"
            elif key == "null":
                row["listing"] = None
            elif key == "status":
                row["listing"]["listingTerms"]["lifecycleTerms"]["onHold"] = None
            else:
                row["listing"]["items"][0]["itemSellerProduct"]["productIdentifiers"]["globalIdentifiers"]["ean"] = None if key == "missing" else "4067282074392"
            with patch("ebay_service.views.EbayOAuthClient", return_value=client), \
                 patch.object(client, "seller_user_id", return_value=SELLER), \
                 patch.object(client, "listing", return_value=listing([])), \
                 patch.object(client, "_seller_access_token", return_value=TOKEN), \
                 patch.object(client, "seller_user_id_for_token", return_value=SELLER), \
                 patch.object(EbayListingRead, "_http", return_value=(200, {}, json.dumps(data).encode())) as http:
                response = self.request()
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.data["reason"], reason)
            self.assertTrue(response.data["candidate_only"])
            self.assertNotIn("video_ids", response.data)
            http.assert_called_once()
