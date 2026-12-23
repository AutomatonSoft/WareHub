"use client";

import { useLanguage } from "../use-labels";
import { observedRequiredFields, type ObservedSchema } from "./temu-observed-schema";

const copy = {
  ru: { title: "Обязательные характеристики TEMU (черновик)", note: "Шаблон получен из TEMU. Публикация ещё не подтверждена.",
    choose: "Выберите значение", parent: "Сначала выберите источник питания.", noValues: "Нет применимых вариантов в полученном шаблоне.",
    stale: "Ранее сохранённое значение требует проверки:", clear: "Очистить значение" },
  en: { title: "Required TEMU attributes (draft)", note: "Template received from TEMU. Publication is not yet verified.",
    choose: "Choose a value", parent: "Choose the power supply first.", noValues: "No applicable options in the received template.",
    stale: "Previously saved value needs review:", clear: "Clear value" },
  de: { title: "TEMU-Pflichtangaben (Entwurf)", note: "Vorlage von TEMU erhalten. Veröffentlichung noch nicht bestätigt.",
    choose: "Wert auswählen", parent: "Zuerst die Stromversorgung auswählen.", noValues: "Keine passenden Optionen in der erhaltenen Vorlage.",
    stale: "Gespeicherten Wert prüfen:", clear: "Wert löschen" },
} as const;

export function TemuObservedFields({ schema, values, onValue }: {
  schema: ObservedSchema; values: Record<string, string>; onValue: (key: string, value: string) => void;
}) {
  const t = copy[useLanguage()];
  return <div className="space-y-3 md:col-span-2">
    <div className="text-sm font-medium">{t.title}</div>
    <p role="status" className="text-sm text-muted-foreground">{t.note}</p>
    {observedRequiredFields(schema, values).map(({attr, options, waitingForParent, stale, stored}) =>
      <div key={attr.template_pid} className="space-y-1">
        <label className="block space-y-1">
          <span>{attr.name}{options.length > 0 && " *"}</span>
          {options.length > 0 && <select
            aria-label={attr.name} value={options.find(o => o.label === stored)?.vid ?? ""}
            onChange={event => {
              const next = options.find(o => o.vid === event.target.value);
              onValue(attr.template_pid, next?.label ?? "");
            }}
            className="h-10 w-full rounded-[var(--radius-control)] border border-border bg-background px-3">
            <option value="">{t.choose}</option>
            {options.map(o => <option key={o.vid} value={o.vid}>{o.label}</option>)}
          </select>}
        </label>
        {!options.length && <p className="text-sm text-muted-foreground">{waitingForParent ? t.parent : t.noValues}</p>}
        {stale && <p role="status" className="text-sm">
          {t.stale} {stored}{" "}
          <button type="button" onClick={() => onValue(attr.template_pid, "")} className="underline">{t.clear}</button>
        </p>}
      </div>
    )}
  </div>;
}
