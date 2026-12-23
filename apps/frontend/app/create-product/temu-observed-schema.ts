/** Observed template evidence for draft authoring only. Never a publication schema. */
const CATEGORY = "12145";
const VERSION = "92ed1d21b5e937870a521e1813f89bdd90d34b46f82f31c8a3b62dc6c67fb4b7";
const POWER = "1764971";
const REQUIRED = [POWER, "1764976", "1764972"] as const;
const ID = /^[1-9][0-9]{0,18}$/;
const observedAt = (value: unknown) => typeof value === "string"
  && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(value)
  && Number.isFinite(Date.parse(value)) && Date.parse(value) <= Date.now()
  && Date.now() - Date.parse(value) <= 7 * 24 * 60 * 60 * 1000;
const object = (value: unknown): value is Record<string, unknown> =>
  Boolean(value && typeof value === "object" && !Array.isArray(value));
const id = (value: unknown): value is string => typeof value === "string" && ID.test(value);
const label = (value: unknown): value is string => typeof value === "string" && !!value.trim()
  && value.length <= 180 && !/[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u.test(value);
const ids = (value: unknown, max = 100): value is string[] =>
  Array.isArray(value) && value.length > 0 && value.length <= max && value.every(id)
  && new Set(value).size === value.length;
const keys = (value: Record<string, unknown>, expected: string[]) =>
  Object.keys(value).length === expected.length && expected.every(k => Object.hasOwn(value, k));

export type ObservedOption = { vid: string; label: string; parent_vids: string[] | null };
type ParentCondition = { parent_vids: string[]; vids: string[] };
type ShowCondition = { parent_ref_pid: string; parent_vids: string[] };
export type ObservedAttribute = {
  template_pid: string; property_pid: string; ref_pid: string; name: string;
  required: boolean; property_value_type: number; control_type: number; show_type: number;
  input_kind: "single_select" | "unsupported"; parent_template_pid: string | null;
  options: ObservedOption[] | null; parent_conditions: ParentCondition[] | null;
  show_condition: ShowCondition[] | null; units: null; min_value: string; max_value: string;
  value_precision: number; value_rule: number; choose_max_num: number;
};
export type ObservedSchema = {
  status: "OBSERVED_CONTRACT_UNVERIFIED"; observed_version: string; observed_at: string;
  category_echo: boolean; attributes: ObservedAttribute[]; goods_spec_properties: null;
};

function option(value: unknown): value is ObservedOption {
  return object(value) && keys(value, ["vid", "label", "parent_vids"]) && id(value.vid)
    && label(value.label) && (value.parent_vids === null || ids(value.parent_vids));
}
function parentCondition(value: unknown): value is ParentCondition {
  return object(value) && keys(value, ["parent_vids", "vids"]) && ids(value.parent_vids) && ids(value.vids, 1000);
}
function showCondition(value: unknown): value is ShowCondition {
  return object(value) && keys(value, ["parent_ref_pid", "parent_vids"]) && id(value.parent_ref_pid) && ids(value.parent_vids);
}
function attribute(value: unknown): value is ObservedAttribute {
  if (!object(value) || !keys(value, ["template_pid", "property_pid", "ref_pid", "name", "required",
      "property_value_type", "control_type", "show_type", "input_kind", "parent_template_pid",
      "options", "parent_conditions", "show_condition", "units", "min_value", "max_value",
      "value_precision", "value_rule", "choose_max_num"])) return false;
  return id(value.template_pid) && id(value.property_pid) && id(value.ref_pid) && label(value.name)
    && typeof value.required === "boolean" && (value.parent_template_pid === null || id(value.parent_template_pid))
    && [value.property_value_type, value.control_type, value.show_type, value.value_precision,
      value.value_rule, value.choose_max_num].every(Number.isSafeInteger)
    && (value.input_kind === "single_select" || value.input_kind === "unsupported")
    && value.units === null && typeof value.min_value === "string" && value.min_value.length <= 100
    && typeof value.max_value === "string" && value.max_value.length <= 100
    && (value.options === null || Array.isArray(value.options) && value.options.length <= 1000
      && value.options.every(option) && new Set(value.options.map(o => o.vid)).size === value.options.length)
    && (value.parent_conditions === null || Array.isArray(value.parent_conditions)
      && value.parent_conditions.length <= 100 && value.parent_conditions.every(parentCondition))
    && (value.show_condition === null || Array.isArray(value.show_condition)
      && value.show_condition.length <= 100 && value.show_condition.every(showCondition));
}

export function validObservedSchema(value: unknown, categoryId: string): value is ObservedSchema {
  if (categoryId !== CATEGORY || !object(value) || !keys(value, ["status", "observed_version",
      "observed_at", "category_echo", "attributes", "goods_spec_properties"])
      || value.status !== "OBSERVED_CONTRACT_UNVERIFIED" || value.observed_version !== VERSION
      || !observedAt(value.observed_at) || typeof value.category_echo !== "boolean" || value.goods_spec_properties !== null
      || !Array.isArray(value.attributes) || value.attributes.length > 200 || !value.attributes.every(attribute)) return false;
  const attrs = value.attributes as ObservedAttribute[];
  const byId = new Map(attrs.map(attr => [attr.template_pid, attr]));
  if (byId.size !== attrs.length || new Set(attrs.map(attr => attr.property_pid)).size !== attrs.length
      || new Set(attrs.map(attr => attr.ref_pid)).size !== attrs.length
      || attrs.filter(attr => attr.required).length !== REQUIRED.length
      || REQUIRED.some(key => !byId.get(key)?.required)) return false;
  for (const attr of attrs) {
    const options = attr.options ?? [];
    if (attr.required && (attr.input_kind !== "single_select" || new Set(options.map(o => o.label)).size !== options.length)) return false;
    if (attr.input_kind === "single_select" && (attr.property_value_type !== 0 || attr.control_type !== 1
      || attr.choose_max_num !== 1 || !options.length || attr.show_condition !== null)) return false;
    const parent = attr.parent_template_pid === null ? null : byId.get(attr.parent_template_pid);
    if (attr.parent_template_pid === null) {
      if (attr.parent_conditions !== null || attr.show_condition !== null || options.some(o => o.parent_vids !== null)) return false;
    } else {
      if (!parent || parent === attr) return false;
      const vids = new Set((parent.options ?? []).map(o => o.vid));
      const conditions = attr.parent_conditions ?? [];
      if (conditions.some(c => c.parent_vids.some(v => !vids.has(v)))) return false;
      for (const o of options) {
        const covered = new Set(conditions.filter(c => c.vids.includes(o.vid)).flatMap(c => c.parent_vids));
        if (!o.parent_vids?.length || covered.size !== o.parent_vids.length
            || o.parent_vids.some(v => !covered.has(v) || !vids.has(v))) return false;
      }
      if (attr.show_condition?.some(c => c.parent_ref_pid !== parent.ref_pid || c.parent_vids.some(v => !vids.has(v)))) return false;
    }
    const seen = new Set([attr.template_pid]);
    let ancestor = parent;
    while (ancestor) {
      if (seen.has(ancestor.template_pid)) return false;
      seen.add(ancestor.template_pid);
      ancestor = ancestor.parent_template_pid ? byId.get(ancestor.parent_template_pid) : null;
    }
  }
  return byId.get(POWER)?.parent_template_pid === null
    && REQUIRED.slice(1).every(key => byId.get(key)?.parent_template_pid === POWER);
}

export function observedRequiredFields(schema: ObservedSchema, values: Record<string, string>) {
  const attrs = schema.attributes.filter(attr => attr.required);
  const power = attrs.find(attr => attr.template_pid === POWER);
  const parentVid = power?.options?.find(o => o.label === values[POWER])?.vid;
  return REQUIRED.map(key => {
    const attr = attrs.find(item => item.template_pid === key)!;
    const waitingForParent = key !== POWER && !parentVid;
    const options = (attr.options ?? []).filter(o => key === POWER || Boolean(parentVid && o.parent_vids?.includes(parentVid)));
    const stored = values[key] ?? "";
    return { attr, options, waitingForParent, stored, stale: Boolean(stored && !options.some(o => o.label === stored)) };
  });
}
