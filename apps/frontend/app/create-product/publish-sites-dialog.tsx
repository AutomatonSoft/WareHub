"use client";

import { Building2Icon, CheckCircle2Icon, Globe2Icon, StoreIcon } from "lucide-react";

import { useLabels, useLanguage } from "../use-labels";
import { Button } from "../../components/ui/button";
import { Checkbox } from "../../components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "../../components/ui/dialog";
import { cn } from "../../lib/utils";

export type PublishSiteOption = {
  id: string;
  label: string;
  family: "JVMOEBEL" | "XL" | "HOOD" | "KAUFLAND" | "OTTO" | "EBAY";
};

export type TemuTileStatus = "checking" | "unavailable" | "disabled" | "category" | "ean";

type PublishSitesDialogProps = {
  open: boolean;
  title: string;
  sites: PublishSiteOption[];
  selectedSiteIds: Set<string>;
  onOpenChange: (open: boolean) => void;
  onSelectedSiteIdsChange: (siteIds: Set<string>) => void;
  onConfirm: () => void;
  temuTarget?: { eligible: boolean; selected: boolean; onSelect: (selected: boolean) => void; status: TemuTileStatus };
};

const temuLabels = {
  en: {
    checking: "Checking readiness",
    unavailable: "Not ready",
    disabled: "Submission is off",
    category: "Category not verified",
    ean: "JV EAN missing",
    ready: "Save request to WareHub",
  },
  ru: {
    checking: "Проверка готовности",
    unavailable: "Не готово к отправке",
    disabled: "Отправка выключена",
    category: "Категория не подтверждена",
    ean: "Нет EAN JV",
    ready: "Сохранить заявку в WareHub",
  },
  de: {
    checking: "Bereitschaft wird geprüft",
    unavailable: "Nicht sendebereit",
    disabled: "Übermittlung deaktiviert",
    category: "Kategorie nicht bestätigt",
    ean: "JV-EAN fehlt",
    ready: "Anfrage in WareHub speichern",
  },
} as const;

const iconByFamily = {
  JVMOEBEL: Building2Icon,
  XL: Globe2Icon,
  HOOD: StoreIcon,
  KAUFLAND: StoreIcon,
  OTTO: StoreIcon,
  EBAY: StoreIcon,
} as const;

export function PublishSitesDialog({ open, title, sites, selectedSiteIds, onOpenChange, onSelectedSiteIdsChange, onConfirm, temuTarget }: PublishSitesDialogProps) {
  const t = useLabels();
  const temu = temuLabels[useLanguage()];
  const toggleSite = (siteId: string) => {
    const next = new Set(selectedSiteIds);
    if (next.has(siteId)) next.delete(siteId);
    else next.add(siteId);
    onSelectedSiteIdsChange(next);
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>{t.publishSitesTitle}</DialogTitle>
          <DialogDescription>{title}</DialogDescription>
        </DialogHeader>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          {sites.map((site) => {
            const Icon = iconByFamily[site.family];
            const isSelected = selectedSiteIds.has(site.id);

            return (
              <label key={site.id} className={cn("group flex cursor-pointer items-center gap-3 rounded-[var(--radius-control)] border p-3 transition-colors duration-200", isSelected ? "border-primary bg-primary/5" : "border-border/70 bg-background hover:bg-muted/40")}>
                <Checkbox checked={isSelected} onCheckedChange={() => toggleSite(site.id)} />
                <span className={cn("flex size-9 items-center justify-center rounded-[var(--radius-control)]", isSelected ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground")}>
                  <Icon />
                </span>
                <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className="truncate text-sm font-semibold text-foreground">{site.label}</span>
                  <span className="text-xs text-muted-foreground">{site.family === "JVMOEBEL" ? "JV Möbel" : site.family}</span>
                </span>
                {isSelected ? <CheckCircle2Icon className="text-primary" aria-label={t.publishSelected} /> : null}
              </label>
            );
          })}
          {temuTarget && (() => {
            const checked = temuTarget.eligible && temuTarget.selected;
            const subtitle = temuTarget.eligible ? temu.ready : temu[temuTarget.status];
            return (
              <label className={cn(
                "group flex items-center gap-3 rounded-[var(--radius-control)] border p-3 transition-colors duration-200",
                checked ? "border-primary bg-primary/5" : "border-border/70 bg-background",
                temuTarget.eligible ? "cursor-pointer hover:bg-muted/40" : "cursor-not-allowed",
              )} title={subtitle}>
                <Checkbox checked={checked} disabled={!temuTarget.eligible}
                  onCheckedChange={value => temuTarget.onSelect(value === true)}
                  aria-labelledby="publish-temu-name" aria-describedby="publish-temu-status" />
                <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-[var(--radius-control)]",
                  checked ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground")}>
                  <StoreIcon aria-hidden="true" />
                </span>
                <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span id="publish-temu-name" className="text-sm font-semibold text-foreground">TEMU</span>
                  <span id="publish-temu-status" className="truncate text-xs text-muted-foreground">{subtitle}</span>
                </span>
                {checked ? <CheckCircle2Icon className="text-primary" aria-label={t.publishSelected} /> : null}
              </label>
            );
          })()}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t.cancel}</Button>
          <Button disabled={selectedSiteIds.size === 0 && !(temuTarget?.eligible && temuTarget.selected)} onClick={onConfirm}>{t.publishCreate}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
