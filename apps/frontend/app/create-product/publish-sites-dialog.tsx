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

type PublishSitesDialogProps = {
  open: boolean;
  title: string;
  sites: PublishSiteOption[];
  selectedSiteIds: Set<string>;
  onOpenChange: (open: boolean) => void;
  onSelectedSiteIdsChange: (siteIds: Set<string>) => void;
  onConfirm: () => void;
  temuTarget?: { eligible: boolean; selected: boolean; onSelect: (selected: boolean) => void; onOpen: () => void };
};

const temuLabels = {
  en: {
    separate: "Not available in this batch. Complete the TEMU tab for a separate submission.",
    open: "Open TEMU setup",
    ready: "Eligible for separate WareHub pending intake; not a Temu publication.",
  },
  ru: {
    separate: "В общей отправке недоступен. Заполните вкладку TEMU для отдельной отправки.",
    open: "Открыть настройки TEMU",
    ready: "Можно сохранить отдельную заявку в WareHub. Это не публикация на Temu.",
  },
  de: {
    separate: "In dieser Sammelsendung nicht verfügbar. Füllen Sie den TEMU-Tab für eine separate Übermittlung aus.",
    open: "TEMU-Einstellungen öffnen",
    ready: "Separate Vormerkung in WareHub möglich; keine Veröffentlichung bei Temu.",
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
          {temuTarget && (
            <div className="flex flex-col gap-2 rounded-[var(--radius-control)] border border-border/70 bg-background p-3">
              <div className="flex items-center gap-3">
                <Checkbox checked={temuTarget.eligible && temuTarget.selected} disabled={!temuTarget.eligible}
                  onCheckedChange={checked => temuTarget.onSelect(checked === true)}
                  aria-labelledby="publish-temu-name" aria-describedby="publish-temu-status" />
                <span className="flex size-9 shrink-0 items-center justify-center rounded-[var(--radius-control)] bg-muted text-muted-foreground">
                  <StoreIcon aria-hidden="true" />
                </span>
                <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span id="publish-temu-name" className="text-sm font-semibold text-foreground">TEMU</span>
                  <span id="publish-temu-status" className="text-xs text-muted-foreground">{temuTarget.eligible ? temu.ready : temu.separate}</span>
                </span>
              </div>
              <Button type="button" variant="outline" className="min-h-11 self-start" onClick={temuTarget.onOpen}>
                {temu.open}
              </Button>
            </div>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t.cancel}</Button>
          <Button disabled={selectedSiteIds.size === 0 && !(temuTarget?.eligible && temuTarget.selected)} onClick={onConfirm}>{t.publishCreate}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
