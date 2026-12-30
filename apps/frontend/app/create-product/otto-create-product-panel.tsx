"use client";

import { Package, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { useLabels, useLanguage } from "../use-labels";
import { MarketplaceInput as Input, MarketplaceFieldGroup, useMarketplaceField } from "../../components/product-forms/marketplace-form-feedback";
import { Button } from "../../components/ui/button";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "../../components/ui/select";
import { Textarea } from "../../components/ui/textarea";
import { getOttoShippingProfiles, type OttoShippingProfileAccount } from "../../lib/otto-shipping-profiles";
import { fetchOttoCategoryAttributes, type OttoCategoryAttribute } from "./otto-categories-api";
import { applyOttoDefaultAttributes, getOttoAttributeImportance, getOttoAttributeChoices, normalizeOttoAttributeValues, normalizeOttoProductAttributes, OTTO_PRODUCT_LINE_MAX_LENGTH } from "./otto-create-product-model.mjs";
import { OttoAiAttributes } from "./otto-ai-attributes";

export type OttoCreateProductDraft = {
  productReference: string;
  sku: string;
  ean: string;
  quantity: string;
  price: string;
  deliveryTime: string;
  shippingProfileId: string;
  category: string;
  productLine: string;
  description: string;
  bulletPoints: string[];
  additionalAttributes: Record<string, string>;
  attributeOverrides: Record<string, string>;
  attributeNames: Record<string, string>;
  removedAttributeIds: string[];
};

export const EMPTY_OTTO_CREATE_PRODUCT_DRAFT: OttoCreateProductDraft = {
  productReference: "", sku: "", ean: "", quantity: "1", price: "", deliveryTime: "", shippingProfileId: "", category: "", productLine: "", description: "",
  bulletPoints: [], additionalAttributes: {}, attributeOverrides: {}, attributeNames: {}, removedAttributeIds: [],
};

type Props = {
  initialDraft: OttoCreateProductDraft;
  draftKey: string;
  reservedEan?: string;
  identityEdited?: boolean;
  showQuantity?: boolean;
  showMissingRequiredAttributes?: boolean;
  profile: OttoShippingProfileAccount;
  categoryId: string;
  categoryName: string;
  productAttributes: unknown;
  sourceProduct?: Record<string, unknown>;
  onDraftChange: (draft: OttoCreateProductDraft, identityEdited?: boolean) => void;
};

type OttoProductAttribute = { id: string; label: string; value: string };
type CategoryAttributeResult =
  | { key: string; items: OttoCategoryAttribute[] }
  | { key: string; error: string };
const EMPTY_CATEGORY_ATTRIBUTES: OttoCategoryAttribute[] = [];

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="flex min-w-0 flex-col gap-1.5"><span className="text-[11px] font-semibold uppercase tracking-[0.1em] text-foreground/65">{label}</span>{children}</label>;
}

function AttributeInput({ name, value, onChange, placeholder, allowedValues = [] }: {
  name: string; value: string; onChange: (value: string) => void; placeholder?: string; allowedValues?: string[];
}) {
  const choices = getOttoAttributeChoices(name, allowedValues);
  const multiple = name.trim().toLowerCase() === "zielgruppe";
  const selected = normalizeOttoAttributeValues(name, value, allowedValues);
  const normalized = selected.join(", ");
  const invalid = selected.filter((item) => !choices.includes(item));
  useEffect(() => {
    if (choices.length && invalid.length === 0 && value !== normalized) onChange(normalized);
  }, [choices.length, invalid.length, value, normalized, onChange]);
  if (!choices.length && name.trim().toLowerCase() !== "grundfarbe") return <Input aria-label={name} value={value} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} />;
  return <select
    aria-label={name}
    aria-invalid={invalid.length > 0}
    disabled={choices.length === 0}
    multiple={multiple}
    size={multiple ? choices.length : undefined}
    className={`${multiple ? "min-h-28" : "h-10"} w-full min-w-0 rounded-md border border-input bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring aria-invalid:border-destructive`}
    value={multiple ? selected : normalized}
    onChange={(event) => onChange(multiple ? Array.from(event.target.selectedOptions, (option) => option.value).join(", ") : event.target.value)}
  >
    {!multiple ? <option value="">—</option> : null}
    {invalid.map((item) => <option key={item} value={item} disabled>{item} — ✕</option>)}
    {choices.map((choice) => <option key={choice} value={choice}>{choice}</option>)}
  </select>;
}

export { AttributeInput };

export function OttoCreateProductPanel({ initialDraft, draftKey, reservedEan = "", identityEdited = false, showQuantity = true, showMissingRequiredAttributes = false, profile, categoryId, categoryName, productAttributes, sourceProduct, onDraftChange }: Props) {
  const t = useLabels();
  const lang = useLanguage();
  const [draft, setDraft] = useState<OttoCreateProductDraft>(initialDraft);
  const [attributeResult, setAttributeResult] = useState<CategoryAttributeResult | null>(null);
  const categoryKey = JSON.stringify([profile, categoryId]);
  const currentAttributeResult = categoryId && attributeResult?.key === categoryKey ? attributeResult : null;
  const categoryAttributes = currentAttributeResult && "items" in currentAttributeResult ? currentAttributeResult.items : EMPTY_CATEGORY_ATTRIBUTES;
  const attributeError = currentAttributeResult && "error" in currentAttributeResult ? currentAttributeResult.error : "";
  const attributesLoading = Boolean(categoryId && !currentAttributeResult);
  const onDraftChangeRef = useRef(onDraftChange);
  const sourceDraftRef = useRef(initialDraft);
  const dirtyDraftKeyRef = useRef<string | null>(null);
  const editedIdentityKeyRef = useRef<string | null>(identityEdited ? draftKey : null);
  const initialDraftSignature = JSON.stringify(initialDraft);

  onDraftChangeRef.current = onDraftChange;
  sourceDraftRef.current = initialDraft;
  useEffect(() => {
    dirtyDraftKeyRef.current = null;
    setDraft(sourceDraftRef.current);
  }, [draftKey]);
  useEffect(() => {
    if (dirtyDraftKeyRef.current === draftKey) return;
    setDraft(sourceDraftRef.current);
  }, [draftKey, initialDraftSignature]);
  useEffect(() => {
    if (!reservedEan || identityEdited || editedIdentityKeyRef.current === draftKey) return;
    setDraft((current) => {
      if (current.sku === reservedEan && current.ean === reservedEan) return current;
      const next = { ...current, sku: reservedEan, ean: reservedEan };
      onDraftChangeRef.current(next);
      return next;
    });
  }, [draftKey, reservedEan, identityEdited, initialDraftSignature]);
  useEffect(() => {
    if (!categoryName) return;
    setDraft((current) => {
      if (current.category === categoryName) return current;
      const next = { ...current, category: categoryName };
      onDraftChangeRef.current(next);
      return next;
    });
  }, [categoryName]);
  useEffect(() => {
    if (!categoryId) return;
    let active = true;
    void fetchOttoCategoryAttributes(categoryId, profile).then((items) => {
      if (active) setAttributeResult({ key: categoryKey, items });
    }).catch((error: unknown) => {
      if (active) {
        setAttributeResult({ key: categoryKey, error: error instanceof Error ? error.message : "OTTO category attributes could not be loaded." });
      }
    });
    return () => { active = false; };
  }, [categoryId, categoryKey, profile]);
  useEffect(() => {
    setDraft((current) => {
      const next = applyOttoDefaultAttributes(current, productAttributes, categoryAttributes);
      if (next !== current) onDraftChangeRef.current(next);
      return next;
    });
  }, [categoryAttributes, productAttributes, draftKey, initialDraftSignature]);
  useEffect(() => {
    const attributeNames = Object.fromEntries(
      normalizeOttoProductAttributes(productAttributes).map((attribute) => [attribute.id, attribute.label]),
    );
    if (Object.keys(attributeNames).length === 0) return;
    setDraft((current) => {
      const missingNames = Object.fromEntries(
        Object.entries(attributeNames).filter(([attributeId, name]) => current.attributeNames[attributeId] !== name),
      );
      const mirroredAttributes = Object.entries(current.additionalAttributes).filter(([id]) => id in attributeNames);
      if (Object.keys(missingNames).length === 0 && mirroredAttributes.length === 0) return current;
      const additionalAttributes = { ...current.additionalAttributes };
      const attributeOverrides = { ...current.attributeOverrides };
      for (const [id, value] of mirroredAttributes) {
        delete additionalAttributes[id];
        attributeOverrides[id] ??= value;
      }
      const next = { ...current, additionalAttributes, attributeOverrides, attributeNames: { ...current.attributeNames, ...missingNames } };
      onDraftChangeRef.current(next);
      return next;
    });
  }, [productAttributes]);

  const update = <Key extends keyof OttoCreateProductDraft>(key: Key, value: OttoCreateProductDraft[Key]) => {
    const next = { ...draft, [key]: value };
    const identityChanged = key === "sku" || key === "ean";
    if (identityChanged) editedIdentityKeyRef.current = draftKey;
    dirtyDraftKeyRef.current = draftKey;
    setDraft(next);
    onDraftChangeRef.current(next, identityChanged);
  };
  const updateBullet = (index: number, value: string) => {
    const next = Array.from({ length: Math.max(5, draft.bulletPoints.length) }, (_, itemIndex) => draft.bulletPoints[itemIndex] ?? "");
    next[index] = value;
    update("bulletPoints", next);
  };
  const bulletPoints = Array.from({ length: 5 }, (_, index) => draft.bulletPoints[index] ?? "");
  const sourceAttributes = normalizeOttoProductAttributes(productAttributes);
  const sourceAttributeIds = new Set(sourceAttributes.map((attribute) => attribute.id));
  const emptySuggestedSourceAttributes = showMissingRequiredAttributes
    ? Object.entries(initialDraft.attributeOverrides).flatMap(([id, value]) => {
        const label = initialDraft.attributeNames[id] ?? "";
        return !value.trim() && !sourceAttributeIds.has(id) && categoryAttributes.some((item) =>
          getOttoAttributeImportance(item) !== "optional" && (item.id === id || item.name.trim().toLowerCase() === label.trim().toLowerCase()),
        ) ? [{ id, label, values: [] }] : [];
      })
    : [];
  const selectedAttributes = [...sourceAttributes, ...emptySuggestedSourceAttributes]
    .filter((attribute) => !draft.removedAttributeIds.includes(attribute.id))
    .map((attribute) => ({ ...attribute, value: draft.attributeOverrides[attribute.id] ?? attribute.values.join(", ") }));
  const selectedAttributeNames = new Set(selectedAttributes.map((attribute) => attribute.label.trim().toLocaleLowerCase()));
  const additionalAttributes = categoryAttributes.filter((attribute) =>
    attribute.id in draft.additionalAttributes
    || (showMissingRequiredAttributes && !selectedAttributeNames.has(attribute.name.trim().toLocaleLowerCase())
      && (getOttoAttributeImportance(attribute) === "required"
        || (getOttoAttributeImportance(attribute) === "recommended" && !draft.removedAttributeIds.includes(attribute.id)))),
  );
  const additionalAttributeIds = new Set(additionalAttributes.map((attribute) => attribute.id));
  const availableCategoryAttributes = categoryAttributes.filter((attribute) =>
    !selectedAttributeNames.has(attribute.name.trim().toLocaleLowerCase()) && !additionalAttributeIds.has(attribute.id),
  );
  const attributePlaceholder = !categoryId ? t.ottoSelectCategoryFirst
    : attributesLoading ? t.ottoAttributesLoading
    : attributeError ? t.ottoAttributesUnavailable
    : availableCategoryAttributes.length > 0 ? t.ottoAddAttribute
    : categoryAttributes.length > 0 ? t.ottoNoMoreAttributes : t.ottoNoAttributes;
  const missingAttributeMessage = (name: string, value: string, metadata?: OttoCategoryAttribute) =>
    showMissingRequiredAttributes && metadata && getOttoAttributeImportance(metadata) === "required" && !normalizeOttoAttributeValues(name, value, metadata.allowedValues).length
      ? t.fieldRequired.replace("{field}", name)
      : "";
  const shippingProfiles = getOttoShippingProfiles(profile);
  const shippingFeedback = useMarketplaceField("shippingProfileId");
  const selectedShippingProfile = shippingProfiles.find((shippingProfile) => shippingProfile.id === draft.shippingProfileId) ?? null;
  const updateAdditionalAttribute = (attribute: OttoCategoryAttribute, value: string) => {
    const next = {
      ...draft,
      additionalAttributes: { ...draft.additionalAttributes, [attribute.id]: value },
      attributeNames: { ...draft.attributeNames, [attribute.id]: attribute.name },
      removedAttributeIds: draft.removedAttributeIds.filter((id) => id !== attribute.id),
    };
    dirtyDraftKeyRef.current = draftKey;
    setDraft(next);
    onDraftChangeRef.current(next);
  };
  const updateProductAttribute = (attribute: OttoProductAttribute, value: string) => {
    const next = {
      ...draft,
      attributeOverrides: { ...draft.attributeOverrides, [attribute.id]: value },
      attributeNames: { ...draft.attributeNames, [attribute.id]: attribute.label },
    };
    dirtyDraftKeyRef.current = draftKey;
    setDraft(next);
    onDraftChangeRef.current(next);
  };
  const removeProductAttribute = (attributeId: string) => {
    update("removedAttributeIds", [...draft.removedAttributeIds, attributeId]);
  };
  const removeAdditionalAttribute = (attributeId: string) => {
    const { [attributeId]: _removed, ...remaining } = draft.additionalAttributes;
    const next = { ...draft, additionalAttributes: remaining, removedAttributeIds: [...draft.removedAttributeIds, attributeId] };
    dirtyDraftKeyRef.current = draftKey;
    setDraft(next);
    onDraftChangeRef.current(next);
  };

  return (
    <div className="space-y-4">
      <Field label={t.ottoProductLine}><Input name="productLine" maxLength={OTTO_PRODUCT_LINE_MAX_LENGTH} value={draft.productLine} onChange={(event) => update("productLine", event.target.value)} /></Field>
      <div className="grid gap-3 md:grid-cols-3">
        <Field label={t.ottoProductReference}><Input name="productReference" value={draft.productReference} onChange={(event) => update("productReference", event.target.value)} /></Field>
        <Field label="SKU"><Input name="sku" value={draft.sku} onChange={(event) => update("sku", event.target.value)} /></Field>
        <Field label="EAN"><Input name="ean" value={draft.ean} onChange={(event) => update("ean", event.target.value)} /></Field>
      </div>
      {reservedEan && (draft.ean.trim() !== reservedEan || draft.sku.trim() !== reservedEan) ? (
        <p role="status" className="text-sm text-muted-foreground">
          {lang === "ru"
            ? `Резервный EAN: ${reservedEan}. В OTTO будут отправлены SKU и EAN из полей выше, без замены резервным номером.`
            : lang === "de"
              ? `Reservierte EAN: ${reservedEan}. An OTTO werden SKU und EAN aus den obigen Feldern unverändert gesendet.`
              : `Reserved EAN: ${reservedEan}. OTTO receives the SKU and EAN from the fields above, without replacing them with the reserved number.`}
        </p>
      ) : null}
      {showQuantity ? (
        <div className="grid gap-3 md:grid-cols-2">
          <Field label={t.ottoPriceEur}><Input name="price" inputMode="decimal" value={draft.price} onChange={(event) => update("price", event.target.value)} /></Field>
          <Field label={t.quantity}><Input name="quantity" type="number" min="1" step="1" inputMode="numeric" value={draft.quantity} onChange={(event) => update("quantity", event.target.value)} /></Field>
        </div>
      ) : <Field label={t.ottoPriceEur}><Input name="price" inputMode="decimal" value={draft.price} onChange={(event) => update("price", event.target.value)} /></Field>}
      <Field label={t.ottoDeliveryTimeDays}><Input name="deliveryTime" inputMode="numeric" value={draft.deliveryTime} onChange={(event) => update("deliveryTime", event.target.value)} /></Field>
      <Field label={t.ottoShippingProfile}>
        <MarketplaceFieldGroup name="shippingProfileId">
        <Select value={draft.shippingProfileId} onValueChange={(value) => { shippingFeedback.clear(); update("shippingProfileId", value ?? ""); }}>
          <SelectTrigger id="otto-shipping-profile" className="w-full"><SelectValue placeholder="Select shipping profile">{selectedShippingProfile?.name ?? null}</SelectValue></SelectTrigger>
          <SelectContent alignItemWithTrigger={false} style={{ width: "var(--anchor-width)" }}>
            <SelectGroup>
              {shippingProfiles.map((shippingProfile) => (
                <SelectItem key={shippingProfile.id} value={shippingProfile.id}>{shippingProfile.name}</SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
        </MarketplaceFieldGroup>
      </Field>
      <div className="grid gap-3">
        {bulletPoints.map((bulletPoint, index) => (
          <Field key={`bullet-${index}`} label={t.ottoBulletPoint.replace("{index}", String(index + 1))}>
            <Input value={bulletPoint} onChange={(event) => updateBullet(index, event.target.value)} />
          </Field>
        ))}
      </div>
      <MarketplaceFieldGroup name="description"><Field label={t.descriptionLabel}><Textarea value={draft.description} onChange={(event) => update("description", event.target.value)} className="min-h-40" /></Field></MarketplaceFieldGroup>
      {selectedAttributes.length > 0 || categoryId || draft.category ? (
        <MarketplaceFieldGroup name="attributes">
        <section className="flex flex-col gap-3" aria-label={t.ottoCategoryAttributes}>
          <OttoAiAttributes key={`${draftKey}:${categoryId}`} categoryId={categoryId} draftKey={draftKey} draft={draft} sourceProduct={sourceProduct} productAttributes={productAttributes} onChange={(next) => {
            dirtyDraftKeyRef.current = draftKey;
            setDraft(next);
            onDraftChangeRef.current(next);
          }} />
          {attributeError ? <p role="alert" className="text-sm text-destructive">{attributeError}</p> : null}
          <div className="flex items-center justify-between gap-3">
            <h3 className="text-sm font-semibold uppercase">{t.attributes}</h3>
            <Select
              value=""
              onValueChange={(attributeId) => {
                const attribute = categoryAttributes.find((item) => item.id === attributeId);
                if (attribute) updateAdditionalAttribute(attribute, "");
              }}
              disabled={!categoryId || availableCategoryAttributes.length === 0}
            >
                <SelectTrigger className="w-56"><SelectValue placeholder={attributePlaceholder} /></SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {availableCategoryAttributes.map((attribute) => <SelectItem key={attribute.id} value={attribute.id}>{attribute.name}</SelectItem>)}
                  </SelectGroup>
                </SelectContent>
            </Select>
          </div>
          {selectedAttributes.length > 0 ? (
            <dl className="grid gap-3">
            {selectedAttributes.map((attribute) => {
              const metadata = categoryAttributes.find((item) => item.id === attribute.id || item.name.trim().toLowerCase() === attribute.label.trim().toLowerCase());
              const message = missingAttributeMessage(attribute.label, attribute.value, metadata);
              return (
              <div key={attribute.id} className="flex min-w-0 flex-col gap-1">
                <dt className="text-xs font-medium text-muted-foreground">{attribute.label}{getOttoAttributeImportance(metadata) === "required" ? <span className="text-destructive"> *</span> : getOttoAttributeImportance(metadata) === "recommended" ? ` (${t.ottoAttributeRecommended})` : null}</dt>
                <dd className="flex min-w-0 gap-2">
                  <AttributeInput name={attribute.label} value={attribute.value} allowedValues={metadata?.allowedValues} onChange={(value) => updateProductAttribute(attribute, value)} />
                  <Button type="button" variant="ghost" size="icon" aria-label={t.ottoRemoveAttribute.replace("{name}", attribute.label)} onClick={() => removeProductAttribute(attribute.id)}>
                    <Trash2 />
                  </Button>
                </dd>
                {message ? <dd className="text-xs text-destructive">{message}</dd> : null}
              </div>
              );
            })}
            </dl>
          ) : null}
          {additionalAttributes.length > 0 ? (
            <div className="grid gap-3">
              {additionalAttributes.map((attribute) => {
                const message = missingAttributeMessage(attribute.name, draft.additionalAttributes[attribute.id] ?? "", attribute);
                return (
                <Field key={attribute.id} label={getOttoAttributeImportance(attribute) === "required" ? `${attribute.name} *` : getOttoAttributeImportance(attribute) === "recommended" ? `${attribute.name} (${t.ottoAttributeRecommended})` : attribute.name}>
                  <div className="flex min-w-0 gap-2">
                    <AttributeInput
                      name={attribute.name}
                      allowedValues={attribute.allowedValues}
                      value={draft.additionalAttributes[attribute.id] ?? ""}
                      onChange={(value) => updateAdditionalAttribute(attribute, value)}
                      placeholder={attribute.unit || attribute.type}
                    />
                    <Button type="button" variant="ghost" size="icon" aria-label={`Remove ${attribute.name}`} onClick={() => removeAdditionalAttribute(attribute.id)}>
                      <Trash2 />
                    </Button>
                  </div>
                  {message ? <span className="text-xs text-destructive">{message}</span> : null}
                </Field>
                );
              })}
            </div>
          ) : null}
        </section>
        </MarketplaceFieldGroup>
      ) : null}



    </div>
  );
}
