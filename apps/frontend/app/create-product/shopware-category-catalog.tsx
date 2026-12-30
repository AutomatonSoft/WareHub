"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "../../lib/api/client";
import { syncDatabaseServiceSession } from "../services-session";
import { Button } from "../../components/ui/button";

type Category = { id: string; name: string | null; level: number; childCount: number; type: string; active: boolean };
type Attribute = {
  id: string; attributeName: string; attributeType: string | number | null;
  multiValue: boolean; storage: string | null; propertyGroupId: string | null; customFieldName: string | null;
};
type Page<T> = { items: T[]; total: number; page: number; has_more: boolean };
type AttributePage = Page<Attribute> & { owner: { id: string; name: string; level: 3 } | null };
type Option = { id: string; name: string };

const sites = [["JV_DE", "JV DE"], ["JV_AT", "JV AT"], ["JV_CH", "JV CH"], ["JV_CO_UK", "JV UK"]] as const;

async function readCatalog<T>(site: string, params: Record<string, string>): Promise<T> {
  const url = "/api/v1/jv/shopware/catalog/?" + new URLSearchParams({ site_key: site, ...params });
  const response = await apiFetch(url);
  const data = await response.json() as T & { code?: string };
  if (!response.ok) {
    if (data.code === "catalog_read_http_403") throw new Error("Shopware отклонил чтение (403). Необходим доступ к справочнику.");
    if (data.code === "stage_read_not_configured") throw new Error("Не настроен доступ Shopware Stage.");
    throw new Error("Shopware Stage: " + (data.code || response.status));
  }
  return data;
}

function useCatalogPage<T>(site: string, params: Record<string, string>, enabled = true) {
  const key = JSON.stringify([site, params]);
  const [state, setState] = useState<{ key: string; page: Page<T>; owner?: AttributePage["owner"] }>();
  const [requested, setRequested] = useState(1);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    setBusy(true);
    setError("");
    void readCatalog<Page<T> & { owner?: AttributePage["owner"] }>(site, { ...params, page: String(requested) })
      .then(result => {
        if (!active) return;
        setState(previous => ({
          key,
          page: { ...result, items: requested > 1 && previous?.key === key ? [...previous.page.items, ...result.items] : result.items },
          owner: result.owner,
        }));
      }).catch(e => { if (active) setError(e instanceof Error ? e.message : "Не удалось загрузить справочник."); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  // key serializes the exact request; callers remount when the category or site changes.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, enabled, requested]);
  return { data: state?.key === key ? state : undefined, error, busy, more: () => { if (!busy && state?.key === key && state.page.has_more) setRequested(state.page.page + 1); } };
}

function Branch({ site, parent, selected, onSelect }: {
  site: string; parent?: string; selected?: string; onSelect: (node: Category) => void;
}) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const { data, error, busy, more } = useCatalogPage<Category>(site, { kind: "children", ...(parent ? { parent_id: parent } : {}) });
  return <div className="space-y-1">
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {busy && <p role="status" className="text-sm text-muted-foreground">Загрузка категорий…</p>}
    {data?.page.total === 0 && <p className="text-sm text-muted-foreground">Нет подразделов</p>}
    <ul className="space-y-1" aria-label="Категории Shopware">
      {data?.page.items.map(node => <li key={node.id}>
        <div className="flex items-center gap-1">
          {node.active && node.childCount > 0
            ? <button type="button" className="w-7 shrink-0 rounded border px-1" aria-label={expanded.has(node.id) ? "Свернуть " + node.name : "Раскрыть " + node.name} aria-expanded={expanded.has(node.id)}
                onClick={() => setExpanded(previous => { const next = new Set(previous); next.has(node.id) ? next.delete(node.id) : next.add(node.id); return next; })}>{expanded.has(node.id) ? "−" : "+"}</button>
            : <span className="w-7 shrink-0" />}
          <button type="button" className={"rounded px-2 py-1 text-left text-sm " + (selected === node.id ? "bg-primary text-primary-foreground" : "hover:bg-muted")}
            disabled={!node.active || !node.name} onClick={() => onSelect(node)} aria-pressed={selected === node.id}>{node.name ?? "Без названия"} <span className="text-xs opacity-75">· ур. {node.level}{!node.active ? " · неактивна" : ""}</span></button>
        </div>
        {expanded.has(node.id) && <div className="ml-4 border-l pl-2"><Branch key={node.id} site={site} parent={node.id} selected={selected} onSelect={onSelect} /></div>}
      </li>)}
    </ul>
    {data?.page.has_more && <Button type="button" variant="outline" size="sm" disabled={busy || !!error} onClick={more}>Показать ещё</Button>}
  </div>;
}

function PropertyOptions({ site, category, attribute }: { site: string; category: string; attribute: Attribute }) {
  const [enabled, setEnabled] = useState(false);
  const { data, error, busy, more } = useCatalogPage<Option>(site, {
    kind: "options", category_id: category, attribute_id: attribute.id,
  }, enabled);
  return <div className="mt-1 space-y-1">
    {!enabled && <Button type="button" size="sm" variant="outline" onClick={() => setEnabled(true)}>Показать значения</Button>}
    {busy && <p role="status" className="text-xs text-muted-foreground">Загрузка значений…</p>}
    {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
    {data && <ul className="max-h-48 list-disc overflow-auto pl-5 text-xs">{data.page.items.map(o => <li key={o.id}>{o.name}</li>)}</ul>}
    {data?.page.total === 0 && <p className="text-xs text-muted-foreground">Нет значений</p>}
    {data?.page.has_more && <Button type="button" size="sm" variant="outline" disabled={busy || !!error} onClick={more}>Ещё значения</Button>}
  </div>;
}

function AttributeList({ site, node }: { site: string; node: Category }) {
  const { data, error, busy, more } = useCatalogPage<Attribute>(site, { kind: "attributes", category_id: node.id }, node.level >= 3);
  return <div className="space-y-2">
    <p className="font-medium">{node.name}</p>
    {node.level < 3 && <p className="text-sm text-muted-foreground">Выберите категорию третьего уровня или её подраздел.</p>}
    {busy && <p role="status" className="text-sm text-muted-foreground">Загрузка атрибутов…</p>}
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {data?.owner && <p className="text-sm text-muted-foreground">Атрибуты категории третьего уровня: {data.owner.name} · {data.page.total}</p>}
    {data?.owner && data.page.total === 0 && <p className="text-sm text-muted-foreground">Нет активных атрибутов</p>}
    {data?.page.items.map(attribute => <div key={attribute.id} className="rounded border p-2">
      <p className="text-sm font-medium">{attribute.attributeName}</p>
      <p className="text-xs text-muted-foreground">Тип: {attribute.attributeType ?? "не указан"}{attribute.multiValue ? " · Несколько значений" : ""}</p>
      {attribute.propertyGroupId && <PropertyOptions site={site} category={node.id} attribute={attribute} />}
    </div>)}
    {data?.page.has_more && <Button type="button" variant="outline" size="sm" disabled={busy || !!error} onClick={more}>Ещё атрибуты</Button>}
  </div>;
}

export function ShopwareCategoryCatalog() {
  const [stage, setStage] = useState(false);
  useEffect(() => { setStage(window.location.hostname === "stagewarehub.automatonsoft.de" || process.env.NEXT_PUBLIC_APP_ENV === "stage"); }, []);
  const [site, setSite] = useState<string>("JV_DE");
  const [opened, setOpened] = useState(false);
  const [selected, setSelected] = useState<Category>();
  const [error, setError] = useState("");
  if (!stage) return null;
  async function open() {
    setError("");
    try {
      if (!await syncDatabaseServiceSession("")) throw new Error("Войдите в WareHub, чтобы открыть каталог Stage.");
      setOpened(true);
    } catch (e) { setError(e instanceof Error ? e.message : "Не удалось открыть каталог."); }
  }
  return <section aria-label="Каталог Shopware Stage" className="mb-4 space-y-3 rounded-[var(--radius-control)] border border-border p-3">
    <h3 className="font-semibold">Shopware Stage · категории и атрибуты</h3>
    <p className="text-sm text-muted-foreground">Дерево категорий выбранной витрины. Неактивные категории недоступны для выбора. Атрибуты берутся с третьего уровня. Только просмотр, без создания товара.</p>
    <div className="flex flex-wrap items-center gap-2">
      <label className="text-sm">Витрина <select className="ml-2 rounded border bg-background p-1" value={site}
        onChange={event => {setSite(event.target.value);setSelected(undefined);setOpened(false);setError("");}}>
        {sites.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      {!opened && <Button type="button" variant="outline" onClick={() => void open()}>Загрузить дерево</Button>}
    </div>
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {opened && <div className="grid gap-3 lg:grid-cols-2">
      <div className="max-h-[32rem] overflow-auto rounded border p-2"><Branch key={site} site={site} selected={selected?.id} onSelect={setSelected} /></div>
      <div className="max-h-[32rem] overflow-auto rounded border p-3">{selected ? <AttributeList key={site + selected.id} site={site} node={selected} /> : <p className="text-sm text-muted-foreground">Выберите категорию, чтобы увидеть атрибуты</p>}</div>
    </div>}
  </section>;
}
