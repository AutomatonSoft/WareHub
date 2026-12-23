"use client";

import { useMemo, useState } from "react";
import { Input } from "../../components/ui/input";
import { useLanguage } from "../use-labels";

import type { ObservedSchema } from "./temu-observed-schema";

export type TemuCategory = { category_id: string; name: string; parent_id: string | null; selectable: boolean; draft_selectable?: boolean; schema_version: string | null; observed_schema?: ObservedSchema };
export type TemuAttribute = { key: string; name: string; required: boolean; control_type: number | null;
  allowed_values: Array<{id: string; value: string}>; units: unknown; depends_on: unknown;
  input_kind: "unsupported" | "single_select" };
export type TemuCategorySchema = {
  category_id: string;
  schema_version: string;
  observed_at: string;
  constraints: unknown;
  attributes: TemuAttribute[];
};

const copy = {
  en: { filter: "Search categories", choose: "Choose a category", loading: "Loading TEMU categories…",
    unavailable: "TEMU categories are unavailable. The draft stays editable.", empty: "No matching categories",
    draftOnly: "Draft only — category requires verification before publication",
    fields: "Required category details", unsupported: "This category has required details whose rules are not verified.",
    schemaLoading: "Loading the category requirements…", schemaUnavailable: "Verified category requirements are unavailable." },
  ru: { filter: "Поиск по категориям", choose: "Выберите категорию", loading: "Загрузка категорий TEMU…",
    unavailable: "Категории TEMU недоступны. Черновик можно редактировать.", empty: "Нет подходящих категорий",
    draftOnly: "Только черновик — категория требует проверки перед публикацией",
    fields: "Обязательные параметры категории", unsupported: "Не все правила обязательных параметров этой категории подтверждены.",
    schemaLoading: "Загрузка требований категории…", schemaUnavailable: "Подтверждённые требования категории недоступны." },
  de: { filter: "Kategorien suchen", choose: "Kategorie auswählen", loading: "TEMU-Kategorien werden geladen…",
    unavailable: "TEMU-Kategorien sind nicht verfügbar. Der Entwurf kann bearbeitet werden.", empty: "Keine passenden Kategorien",
    draftOnly: "Nur Entwurf — Kategorie muss vor Veröffentlichung geprüft werden",
    fields: "Pflichtangaben der Kategorie", unsupported: "Nicht alle Regeln der Pflichtangaben sind bestätigt.",
    schemaLoading: "Kategorieanforderungen werden geladen…", schemaUnavailable: "Bestätigte Kategorieanforderungen sind nicht verfügbar." },
} as const;

export function isSelectableTemuCategory(row: TemuCategory, rows: TemuCategory[], parents?: ReadonlySet<string | null>) {
  const isParent = parents ? parents.has(row.category_id) : rows.some(child => child.parent_id === row.category_id);
  return row.selectable && row.draft_selectable !== false && Boolean(row.schema_version) && !isParent;
}

export function isDraftSelectableTemuCategory(row: TemuCategory, rows: TemuCategory[], parents?: ReadonlySet<string | null>) {
  const isParent = parents ? parents.has(row.category_id) : rows.some(child => child.parent_id === row.category_id);
  return !isParent && (isSelectableTemuCategory(row, rows, parents) || row.draft_selectable === true);
}

export function TemuCategoryPicker({ label, rows, loading, selected, onSelect }: {
  label: string; rows: TemuCategory[] | null; loading: boolean; selected: string; onSelect: (value: string) => void;
}) {
  const t = copy[useLanguage()];
  const [query, setQuery] = useState("");
  const byId = useMemo(() => new Map((rows ?? []).map(row => [row.category_id, row])), [rows]);
  const parents = useMemo(() => new Set((rows ?? []).map(row => row.parent_id)), [rows]);
  function path(row: TemuCategory): string {
    const names = [row.name];
    const seen = new Set([row.category_id]);
    let parent = row.parent_id;
    while (parent && !seen.has(parent) && names.length < 16) {
      seen.add(parent);
      const match = byId.get(parent);
      if (!match) break;
      names.unshift(match.name);
      parent = match.parent_id;
    }
    return names.join(" › ");
  }
  const q = query.trim().toLocaleLowerCase();
  const matches = (rows ?? []).filter(row => isDraftSelectableTemuCategory(row, rows ?? [], parents))
    .map(row => ({ id: row.category_id, name: path(row), verified: isSelectableTemuCategory(row, rows ?? [], parents) }))
    .filter(row => row.id === selected || row.name.toLocaleLowerCase().includes(q));
  const options = [...matches.filter(row => row.id === selected), ...matches.filter(row => row.id !== selected).slice(0, 100)];
  return <div className="space-y-2 md:col-span-2">
    <div className="text-sm font-medium">{label}</div>
    {loading ? <p role="status">{t.loading}</p> : !rows?.length ? <p role="status">{t.unavailable}</p> : <>
      <Input type="search" aria-label={t.filter} placeholder={t.filter} value={query} onChange={event => setQuery(event.target.value)} />
      <select aria-label={t.choose} value={selected} onChange={event => onSelect(event.target.value)}
        className="h-10 w-full rounded-[var(--radius-control)] border border-border bg-background px-3">
        <option value="">{options.length ? t.choose : t.empty}</option>
        {options.map(row => <option key={row.id} value={row.id}>{row.name}{!row.verified ? ` (${t.draftOnly})` : ""}</option>)}
      </select>
    </>}
  </div>;
}

export function categoryDetailsCopy(lang: keyof typeof copy) { return copy[lang]; }
