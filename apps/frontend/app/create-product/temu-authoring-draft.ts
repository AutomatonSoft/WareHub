/** Editable incomplete fields only; never an intake or publication payload. */
export const AUTHORING_FIELDS = [
  "gross", "vat", "country", "length", "width", "height", "weight",
  "variation_name", "variation_value", "handling", "min", "max", "handling_type", "transit_type",
] as const;

export type TemuAuthoringDraft = Record<typeof AUTHORING_FIELDS[number], string> & {
  title: string; description: string; category_id: string; photos: string[];
  attribute_values: Record<string, string>;
};

export function validTemuAuthoringDraft(value: unknown): value is TemuAuthoringDraft {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const draft = value as TemuAuthoringDraft;
  const text = (field: unknown, max: number) => typeof field === "string" && field.length <= max;
  return text(draft.title, 500) && text(draft.description, 20000)
    && typeof draft.category_id === "string" && /^(?:[1-9][0-9]{0,18})?$/.test(draft.category_id)
    && AUTHORING_FIELDS.every(field => text(draft[field], 100))
    && ["", "business", "calendar"].includes(draft.handling_type) && ["", "business", "calendar"].includes(draft.transit_type)
    && Array.isArray(draft.photos) && draft.photos.length <= 50 && new Set(draft.photos).size === draft.photos.length
    && draft.photos.every(value => {
      if (!text(value, 2000) || !value.startsWith("https://") || value.includes("#") || /\s/.test(value)) return false;
      try { const url = new URL(value); return url.protocol === "https:" && !!url.hostname && !url.username && !url.password; }
      catch { return false; }
    })
    && !!draft.attribute_values && typeof draft.attribute_values === "object" && !Array.isArray(draft.attribute_values)
    && Object.keys(draft.attribute_values).length <= 200
    && Object.entries(draft.attribute_values).every(([key, value]) => /^[1-9][0-9]{0,18}$/.test(key) && text(value, 180));
}
