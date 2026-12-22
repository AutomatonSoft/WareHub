/** Typed browser draft only. This never grants eligibility or allocates an EAN. */
type DayType = "business" | "calendar";
export type TemuV16CreateDraft = {
  operation: "create";
  title: string;
  description: string;
  images: string[];
  category_id: string;
  attributes?: Array<{ key: string; values: string[] }>;
  country_of_origin: string;
  source_price: { amount_minor: number; currency: "EUR"; tax_basis: "gross"; type: "retail"; vat_rate_bps: number };
  packages: [{ dimensions_mm: { length: number; width: number; height: number }; weight_g: number }];
  variations: [{ name: string; value: string }];
  fulfillment: {
    market: "DE";
    availability_type: "in_stock";
    handling_days: number;
    transit_min_days: number;
    transit_max_days: number;
    handling_day_type: DayType;
    transit_day_type: DayType;
  };
};

type FieldReader = (key: string) => string;

export function parseTemuV16CreateDraft(read: FieldReader): TemuV16CreateDraft | null {
  const field = (key: string) => read(key).trim();
  const money = (key: string) => {
    const parts = field(key).match(/^(\d{1,9})(?:\.(\d{1,2}))?$/);
    return parts ? Number(parts[1]) * 100 + Number((parts[2] ?? "").padEnd(2, "0")) : NaN;
  };
  const integer = (key: string, min: number, max = Number.MAX_SAFE_INTEGER) => {
    const value = field(key);
    if (!/^\d+$/.test(value)) return NaN;
    const n = Number(value);
    return Number.isSafeInteger(n) && n >= min && n <= max ? n : NaN;
  };
  const dayType = (key: string): DayType | null => {
    const value = field(key);
    return value === "business" || value === "calendar" ? value : null;
  };
  const title = field("title");
  const description = field("description");
  const category = field("category");
  const country = field("country").toUpperCase();
  const name = field("variation_name");
  const value = field("variation_value");
  const amount = money("gross");
  const vat = money("vat");
  const handling = integer("handling", 0, 365);
  const min = integer("min", 0, 365);
  const max = integer("max", 0, 365);
  const handlingType = dayType("handling_type");
  const transitType = dayType("transit_type");
  const length = integer("length", 1);
  const width = integer("width", 1);
  const height = integer("height", 1);
  const weight = integer("weight", 1);
  const images = field("photos").split(/\r?\n/).map(x => x.trim()).filter(Boolean);
  const validPhoto = (value: string) => {
    if (value.length > 2000 || !value.startsWith("https://") || value.includes("#")) return false;
    try {
      const url = new URL(value);
      return url.protocol === "https:" && Boolean(url.hostname) && !url.username && !url.password;
    } catch {
      return false;
    }
  };
  if (!title || title.length > 500 || !description || description.length > 20000
      || !/^\d{1,18}$/.test(category) || !/^[A-Z]{2}$/.test(country)
      || !name || name.length > 100 || !value || value.length > 100
      || ![amount, vat, handling, min, max, length, width, height, weight].every(Number.isSafeInteger)
      || amount < 1 || vat > 10000 || min > max || !handlingType || !transitType
      || images.length < 1 || images.length > 50 || !images.every(validPhoto)) return null;
  return {
    operation: "create", title, description, images, category_id: category, country_of_origin: country,
    source_price: { amount_minor: amount, currency: "EUR", tax_basis: "gross", type: "retail", vat_rate_bps: vat },
    packages: [{ dimensions_mm: { length, width, height }, weight_g: weight }],
    variations: [{ name, value }],
    fulfillment: { market: "DE", availability_type: "in_stock", handling_days: handling,
      transit_min_days: min, transit_max_days: max, handling_day_type: handlingType, transit_day_type: transitType },
  };
}
