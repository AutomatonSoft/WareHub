from __future__ import annotations

import re
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, ValidationError, field_validator, model_validator


TemuflowOperation = Literal["create", "update", "set_source_price", "set_stock"]
MAX_AVAILABLE_QUANTITY = 10_000_000
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Days = Annotated[int, Field(strict=True, ge=0, le=365)]
PositiveInt = Annotated[int, Field(strict=True, gt=0)]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


DayType = Literal["business", "calendar"]


class _FulfillmentDays(ContractModel):
    market: Literal["DE"] = "DE"
    handling_days: Days
    transit_min_days: Days
    transit_max_days: Days

    @model_validator(mode="after")
    def validate_transit(self):
        if self.transit_min_days > self.transit_max_days:
            raise ValueError("Minimum transit days must not exceed maximum")
        return self


class Fulfillment(_FulfillmentDays):
    day_type: DayType


class SplitFulfillment(_FulfillmentDays):
    handling_day_type: DayType
    transit_day_type: DayType
    availability_type: Literal["in_stock", "made_to_order"] | None = None

    @field_validator("availability_type")
    @classmethod
    def reject_null_availability(cls, value):
        if value is None:
            raise ValueError("Omit an unspecified availability type")
        return value


_FULFILLMENT = TypeAdapter(Fulfillment | SplitFulfillment)


def record_only_delivery_contract(body: dict) -> str:
    terms = _FULFILLMENT.validate_python(body["product"]["fulfillment"])
    if isinstance(terms, SplitFulfillment):
        if terms.availability_type != "in_stock":
            raise ValueError("WareHub record-only intake requires in-stock terms for contract 1.5")
        variant, = body["product"]["variants"]
        if {"source_ean", "temu_ean", "temu_allocation_id"} & variant.keys():
            if "ean" in variant:
                raise ValueError("New and legacy GTIN representations cannot mix")
            TemuAllocatedIdentity.model_validate({key: variant.get(key)
                for key in ("source_ean", "temu_ean", "temu_allocation_id")})
            if not valid_available_quantity(variant.get("available_quantity")) or variant["available_quantity"] == 0:
                raise ValueError("Allocated intake requires positive stock")
            return "1.6.0"
        return "1.5.0"
    return "1.4.0"



class SourcePrice(ContractModel):
    amount_minor: int = Field(strict=True, ge=1, le=10**12)
    currency: Literal["EUR"] = "EUR"
    type: Literal["retail"] = "retail"
    tax_basis: Literal["gross"] = "gross"
    vat_rate_bps: int = Field(strict=True, ge=0, le=10000)


class Attribute(ContractModel):
    key: str = Field(pattern=r"^[0-9]{1,18}$")
    values: list[Text] = Field(min_length=1, max_length=20)


class Dimensions(ContractModel):
    length: PositiveInt
    width: PositiveInt
    height: PositiveInt


class Package(ContractModel):
    dimensions_mm: Dimensions
    weight_g: PositiveInt


class Variation(ContractModel):
    name: Text
    value: Text


class TemuflowDraft(ContractModel):
    operation: TemuflowOperation
    title: Text | None = None
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)] | None = None
    category_id: str | None = Field(default=None, pattern=r"^[0-9]{1,18}$")
    attributes: list[Attribute] | None = Field(default=None, max_length=200)
    images: list[Annotated[str, StringConstraints(max_length=2000)]] | None = Field(default=None, max_length=50)
    source_price: SourcePrice | None = None
    fulfillment: Fulfillment | SplitFulfillment | None = None
    country_of_origin: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    dimensions_mm: Dimensions | None = None
    weight_g: PositiveInt | None = None
    packages: list[Package] | None = Field(default=None, min_length=1, max_length=20)
    variations: list[Variation] | None = Field(default=None, min_length=1, max_length=5)

    @field_validator("images")
    @classmethod
    def validate_images(cls, images):
        for image in images or []:
            url = urlsplit(image)
            if url.scheme != "https" or not url.hostname or url.username is not None or url.fragment:
                raise ValueError("Images must be HTTPS URLs without credentials or fragments")
        return images

    @model_validator(mode="after")
    def validate_operation_fields(self):
        provided = self.model_fields_set - {"operation"}
        if self.operation == "create" and not self.title:
            raise ValueError("CREATE requires a title")
        if self.operation == "update" and (
            not provided or provided - {"title", "description", "category_id", "attributes", "images", "fulfillment"}
            or ("title" in provided and self.title is None)
        ):
            raise ValueError("UPDATE only accepts editable product fields and cannot clear the title")
        if self.operation == "set_source_price" and provided != {"source_price"}:
            raise ValueError("SET_SOURCE_PRICE requires a source_price field")
        if self.operation == "set_stock" and provided:
            raise ValueError("SET_STOCK reads availability from WareHub")
        return self


def valid_gtin(value: str) -> bool:
    if not re.fullmatch(r"(?:[0-9]{8}|[0-9]{12,14})", value):
        return False
    checksum = sum(int(digit) * (1 if index % 2 == 0 else 3) for index, digit in enumerate(reversed(value)))
    return checksum % 10 == 0


def stock_only_warehub_intake(draft: TemuflowDraft) -> TemuflowDraft:
    terms = draft.fulfillment
    if not isinstance(terms, SplitFulfillment):
        return draft
    if terms.availability_type == "made_to_order":
        raise ValueError("WareHub intake does not accept made-to-order products")
    if terms.availability_type is None:
        return draft.model_copy(update={"fulfillment": terms.model_copy(update={"availability_type": "in_stock"})})
    return draft


def product_identity(namespace: str, kid_id: int) -> str:
    return f"{namespace}:kid:{kid_id}"


def valid_available_quantity(value: object) -> bool:
    return type(value) is int and 0 <= value <= MAX_AVAILABLE_QUANTITY


def product_fields(draft: TemuflowDraft, *, explicit: bool) -> dict:
    fields = draft.model_dump(
        include={"title", "description", "category_id", "attributes", "images", "fulfillment"},
        exclude_unset=explicit,
        exclude_none=not explicit,
    )
    if draft.description is not None:
        fields["description"] = {"format": "text", "value": draft.description}
    if draft.images is not None:
        fields["images"] = [
            {"url": url, "role": "main" if index == 0 else "gallery"}
            for index, url in enumerate(draft.images)
        ]
    return fields


class TemuAllocatedIdentity(ContractModel):
    """Server-owned proof only; never a field on the employee draft."""
    source_ean: str
    temu_ean: str
    temu_allocation_id: str

    @model_validator(mode="after")
    def exact_distinct_identity(self):
        if (
            not re.fullmatch(r"[0-9]{13}", self.source_ean)
            or not re.fullmatch(r"[0-9]{13}", self.temu_ean)
            or not valid_gtin(self.source_ean) or not valid_gtin(self.temu_ean)
            or self.source_ean.zfill(14) == self.temu_ean.zfill(14)
            or UUID(self.temu_allocation_id).int == 0
            or str(UUID(self.temu_allocation_id)) != self.temu_allocation_id
        ):
            raise ValueError("Distinct verified source/target EAN and canonical allocation UUID are required")
        return self


def operation_payload(draft: TemuflowDraft, *, product_id: str, revision: int, ean: str, availability: int | None,
                      allocation: TemuAllocatedIdentity | None = None) -> dict:
    if allocation is not None and (
        draft.operation != "create" or allocation.source_ean != ean
        or not isinstance(draft.fulfillment, SplitFulfillment) or draft.fulfillment.availability_type != "in_stock"
        or type(availability) is not int or availability <= 0
    ):
        raise ValueError("Contract 1.6 requires stock-only split terms and exact WareHub source allocation")
    if draft.operation in {"create", "set_stock"} and not valid_available_quantity(availability):
        raise ValueError("available_quantity must be an integer between 0 and 10000000")
    envelope = {"operation": draft.operation, "revision": revision}
    variant_id = f"{product_id}:v1"
    if draft.operation == "create":
        variant = draft.model_dump(
            include={"country_of_origin", "dimensions_mm", "weight_g", "packages", "variations", "source_price"},
            exclude_none=True,
        )
        return {**envelope, "product": {
            **product_fields(draft, explicit=False),
            "product_id": product_id,
            "locale": "de-DE",
            "variants": [{
                **variant, "variant_id": variant_id, "seller_sku": variant_id,
                **(allocation.model_dump() if allocation is not None else {"ean": ean}),
                "available_quantity": availability,
            }],
        }}
    if draft.operation == "update":
        return {**envelope, "changes": product_fields(draft, explicit=True)}
    if draft.operation == "set_source_price":
        return {**envelope, "variant_id": variant_id, "source_price": draft.model_dump()["source_price"]}
    return {**envelope, "variant_id": variant_id, "available_quantity": availability}


def publication_status(product: dict) -> dict:
    publication = product.get("publication") or {}
    payload = product.get("payload")
    try:
        fulfillment = _FULFILLMENT.validate_python(payload.get("fulfillment")).model_dump(exclude_none=True) if isinstance(payload, dict) else None
    except ValidationError:
        fulfillment = None
    preparation = publication.get("preparation") or {}
    review = publication.get("manual_review") or {}
    if publication.get("mock") is True or publication.get("temu_request") == "MOCK_ONLY" or publication.get("create_readback") == "MOCK_VERIFIED":
        state = "mock_only"
    elif publication.get("temu_request") == "UNKNOWN" or review.get("required") is True:
        state = "manual_review"
    elif product.get("listing_state") == "rejected" and publication.get("temu_request") == "REJECTED":
        state = "rejected"
    elif preparation.get("state") == "BLOCKED":
        state = "blocked"
    elif preparation.get("state") == "NOT_PREPARED":
        state = "not_prepared"
    else:
        state = "unknown"
    return {
        "state": state,
        "preparation": preparation.get("state"),
        "fulfillment": fulfillment,
        "blockers": preparation.get("blockers") or [],
        "version": product.get("version"),
        "revision": product.get("revision"),
        "temu_request": publication.get("temu_request"),
        "create_readback": publication.get("create_readback"),
        "error": publication.get("error"),
    }
