"use client";
import { TemuObservedFields } from "./temu-observed-fields";
import { validObservedSchema } from "./temu-observed-schema";

import { useEffect, useImperativeHandle, useMemo, useRef, useState, type FormEvent, type Ref } from "react";
import type { TemuTileStatus } from "./publish-sites-dialog";
import { isFreshTemuCatalogObservation, loadTemuCategorySchema, loadTemuCategories, loadTemuflowPendingMode, loadTemuAuthoringDraft, saveTemuAuthoringDraft, submitTemuV16PendingIntake } from "../client-api-temuflow";
import { parseTemuV16CreateDraft, type TemuV16CreateDraft } from "./temu-v16-draft";
import { AUTHORING_FIELDS, validTemuAuthoringDraft, type TemuAuthoringDraft } from "./temu-authoring-draft";
import { useLanguage } from "../use-labels";
import { readAuth } from "../client-api-shared";
import { fetchInventoryRowsByKid } from "../../components/inventory/inventory-api";
import { normalizePhotoList } from "../../components/inventory/inventory-table-utils";
import { uploadProductImages } from "../../components/editor/product-image-api";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { categoryDetailsCopy, isDraftSelectableTemuCategory, isSelectableTemuCategory, TemuCategoryPicker, type TemuAttribute, type TemuCategory, type TemuCategorySchema } from "./temu-category-picker";
import { JvDescriptionEditor } from "./jv-description-editor";
import { CreateProductImageGallery, type CreateProductGalleryItem } from "./create-product-image-gallery";
import { normalizeHtmlToText } from "../../components/xljv/xljv-search-utils";

const labels = {
  en: {
    title: "Product name", description: "Description", photos: "Product photos",
    category: "TEMU category", gross: "Retail price including VAT (EUR)", stock: "WareHub recorded stock",
    prepare: "Dispatch in", minimum: "Minimum transit days", maximum: "Maximum transit days",
    handlingType: "Dispatch day type", transitType: "Transit day type", choose: "Choose", working: "Working days",
    calendar: "Calendar days", sourceEan: "Original JV EAN", temuEan: "Linked TEMU EAN (not verified)",
    inStock: "In-stock products only. The available quantity is verified separately before submission.",
    missingKid: "Open Create Product from a WareHub stock item first.", loading: "Checking WareHub…",
    jvOnly: "Only items whose WareHub account is JV can be sent through this tab.",
    categoryAccountMissing: "This item has no WareHub account. TEMU categories are available only for JV items.",
    categoryJvOnly: "TEMU categories are available only for JV items.",
    disabled: "TEMU submission is disabled on this environment.",
    pendingIdentity: "Submission is paused until the verified separate TEMU EAN allocation and contract are available.",
    failed: "WareHub could not verify this product. No submission was made.",
    saveDraft: "Save draft in WareHub", loadDraft: "Load saved draft",
    draftNote: "A draft is not submitted, allocated an EAN or published.",
    draftSaved: "Draft saved in WareHub. Nothing submitted.", draftLoaded: "Saved draft loaded.",
    draftNotFound: "No saved draft for this item.", draftError: "Draft could not be saved or loaded. Your entered fields are unchanged.",
    draftConflict: "Draft has a newer saved revision. Your fields are unchanged; load the saved draft explicitly before saving again.",
    draftPhoto: "Upload local photos before saving a draft. No draft was changed.",
    draftReplace: "Replace the current TEMU fields with the saved draft?",
    submit: "Save TEMU request in WareHub", saved: "Saved in WareHub. Not accepted or published by TEMUFLOW yet.", notAllocated: "Not allocated", unknown: "Not verified",
  },
  ru: {
    title: "Название товара", description: "Описание", photos: "Фото товара",
    category: "Категория TEMU", gross: "Розничная цена с НДС (EUR)", stock: "Остаток по учёту WareHub",
    prepare: "Дней до отправки", minimum: "Минимум дней в пути", maximum: "Максимум дней в пути",
    handlingType: "Тип дней обработки", transitType: "Тип дней перевозки", choose: "Выберите", working: "Рабочие дни",
    calendar: "Календарные дни", sourceEan: "Исходный EAN JV", temuEan: "Привязанный EAN TEMU (не проверен)",
    inStock: "Только товары в наличии. Доступное количество проверяется отдельно перед отправкой.",
    missingKid: "Откройте создание товара из складского списка WareHub.", loading: "Проверка WareHub…",
    jvOnly: "В этой вкладке можно отправлять только товары аккаунта JV в WareHub.",
    categoryAccountMissing: "У товара не указан аккаунт WareHub. Категории TEMU доступны только для товаров JV.",
    categoryJvOnly: "Категории TEMU доступны только для товаров JV.",
    disabled: "Отправка в TEMU выключена на этом стенде.",
    pendingIdentity: "Отправка недоступна, пока не подтверждены отдельный EAN TEMU и контракт интеграции.",
    failed: "Не удалось проверить товар в WareHub. Ничего не отправлено.",
    saveDraft: "Сохранить черновик", loadDraft: "Загрузить черновик",
    draftNote: "Черновик не отправляется, EAN не выделяется, публикация не выполняется.",
    draftSaved: "Черновик сохранён в WareHub. Ничего не отправлено.", draftLoaded: "Черновик загружен.",
    draftNotFound: "Для этого товара нет сохранённого черновика.", draftError: "Не удалось сохранить или загрузить черновик. Введённые поля не изменены.",
    draftConflict: "Есть более новая сохранённая версия. Поля не изменены; перед повторным сохранением явно загрузите черновик.",
    draftPhoto: "Сначала загрузите локальные фотографии. Черновик не изменён.",
    draftReplace: "Заменить текущие поля TEMU сохранённым черновиком?",
    submit: "Сохранить заявку TEMU в WareHub", saved: "Сохранено в WareHub. Приём и публикация TEMUFLOW ещё не подтверждены.", notAllocated: "Не выделен", unknown: "Не подтверждено",
  },
  de: {
    title: "Produktname", description: "Beschreibung", photos: "Produktfotos",
    category: "TEMU-Kategorie", gross: "Verkaufspreis inkl. MwSt. (EUR)", stock: "Erfasster WareHub-Bestand",
    prepare: "Tage bis zum Versand", minimum: "Mindestlaufzeit in Tagen", maximum: "Höchstlaufzeit in Tagen",
    handlingType: "Tagesart für Versandvorbereitung", transitType: "Tagesart für Transport", choose: "Auswählen", working: "Werktage",
    calendar: "Kalendertage", sourceEan: "Ursprüngliche JV-EAN", temuEan: "Verknüpfte TEMU-EAN (nicht bestätigt)",
    inStock: "Nur Lagerware. Die verfügbare Menge wird vor dem Senden separat geprüft.",
    missingKid: "Öffnen Sie die Produkterstellung aus der WareHub-Bestandsliste.", loading: "WareHub wird geprüft…",
    jvOnly: "Nur WareHub-Artikel des Kontos JV können über diesen Tab gesendet werden.",
    categoryAccountMissing: "Dieser Artikel hat kein WareHub-Konto. TEMU-Kategorien sind nur für JV-Artikel verfügbar.",
    categoryJvOnly: "TEMU-Kategorien sind nur für JV-Artikel verfügbar.",
    disabled: "Der TEMU-Versand ist in dieser Umgebung deaktiviert.",
    pendingIdentity: "Versand erst nach bestätigter separater TEMU-EAN und geprüftem Integrationsvertrag.",
    failed: "WareHub konnte den Artikel nicht prüfen. Es wurde nichts gesendet.",
    saveDraft: "Entwurf in WareHub speichern", loadDraft: "Gespeicherten Entwurf laden",
    draftNote: "Entwürfe werden nicht gesendet, keine EAN wird zugeteilt und nichts veröffentlicht.",
    draftSaved: "Entwurf in WareHub gespeichert. Nichts gesendet.", draftLoaded: "Entwurf geladen.",
    draftNotFound: "Kein gespeicherter Entwurf für diesen Artikel.", draftError: "Entwurf konnte nicht gespeichert oder geladen werden. Eingaben bleiben unverändert.",
    draftConflict: "Es gibt eine neuere Version. Eingaben bleiben unverändert; laden Sie den Entwurf vor dem Speichern ausdrücklich.",
    draftPhoto: "Laden Sie lokale Bilder zuerst hoch. Entwurf unverändert.",
    draftReplace: "Aktuelle TEMU-Felder durch gespeicherten Entwurf ersetzen?",
    submit: "TEMU-Anfrage in WareHub vormerken", saved: "In WareHub gespeichert. Annahme und Veröffentlichung sind noch nicht bestätigt.", notAllocated: "Nicht zugeteilt", unknown: "Nicht bestätigt",
  },
} as const;

const packagingLabels = {
  en: ["VAT (%)", "Country of origin (ISO 2)", "Package length (mm)", "Package width (mm)", "Package height (mm)", "Package weight (g)", "Variant attribute", "Variant value"],
  ru: ["НДС (%)", "Страна происхождения (ISO 2)", "Длина упаковки (мм)", "Ширина упаковки (мм)", "Высота упаковки (мм)", "Вес упаковки (г)", "Характеристика варианта", "Значение характеристики"],
  de: ["MwSt. (%)", "Ursprungsland (ISO 2)", "Paketlänge (mm)", "Paketbreite (mm)", "Pakethöhe (mm)", "Paketgewicht (g)", "Variantenmerkmal", "Merkmalswert"],
} as const;

const galleryLabels = {
  en: { upload: "Upload photos", local: "Preview files without uploading", stockPhotos: "Use photos from this stock item",
    localOnly: "Local preview only. Files are not uploaded.", unavailable: "Photo unavailable", empty: "No photos yet", remove: "Remove photo",
    uploading: "Uploading photos to WareHub…", uploaded: "Photos uploaded to WareHub.",
    uploadFailed: "WareHub did not confirm all photos. Check the gallery; nothing will retry automatically.",
    invalidFiles: "Choose JPEG, PNG or WebP: up to 10 MB per file, 25 MB per upload, 50 photos total.",
    broken: "Remove or replace photos that failed to load.", details: "Product and shipping details",
    unknown: "WareHub intake not confirmed. Check its status before trying again." },
  ru: { upload: "Загрузить фото", local: "Выбрать файлы для предпросмотра", stockPhotos: "Добавить фото этого товара со склада",
    localOnly: "Только локальный предпросмотр. Файлы не загружены.", unavailable: "Фото недоступно", empty: "Пока нет фотографий", remove: "Удалить фото",
    uploading: "Загружаю фотографии в WareHub…", uploaded: "Фотографии загружены в WareHub.",
    uploadFailed: "WareHub не подтвердил все фотографии. Проверьте галерею; автоматического повтора не будет.",
    invalidFiles: "Выберите JPEG, PNG или WebP: до 10 МБ на файл, до 25 МБ за загрузку и не больше 50 фото всего.",
    broken: "Удалите или замените фотографии, которые не загрузились.", details: "Данные товара и доставки",
    unknown: "Приём заявки не подтверждён. Проверьте статус в WareHub перед повтором." },
  de: { upload: "Fotos hochladen", local: "Dateien ohne Upload ansehen", stockPhotos: "Fotos dieses Lagerartikels verwenden",
    localOnly: "Nur lokale Vorschau. Keine Dateien hochgeladen.", unavailable: "Foto nicht verfügbar", empty: "Noch keine Fotos", remove: "Foto entfernen",
    uploading: "Fotos werden in WareHub hochgeladen…", uploaded: "Fotos wurden in WareHub hochgeladen.",
    uploadFailed: "WareHub hat nicht alle Fotos bestätigt. Prüfen Sie die Galerie; kein automatischer Wiederholungsversuch.",
    invalidFiles: "JPEG, PNG oder WebP: je Datei bis 10 MB, je Upload bis 25 MB, insgesamt höchstens 50 Fotos.",
    broken: "Nicht geladene Fotos entfernen oder ersetzen.", details: "Produkt- und Versanddetails",
    unknown: "Annahme nicht bestätigt. Vor einem neuen Versuch den Status in WareHub prüfen.", link: "Foto hinzufügen" },
} as const;

function photoUrl(value: string): boolean {
  if (value.length > 2000 || !value.startsWith("https://") || value.includes("#")) return false;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && Boolean(url.hostname) && !url.username && !url.password;
  } catch { return false; }
}

function safeTextDocument(value: string) {
  return `<div style="white-space:pre-wrap">` + value.replace(/[&<>"']/g, c => ({
    "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;",
  })[c] ?? c) + "</div>";
}

function TemuVisualDescription({ value, label, onChange }: {
  value: string; label: string; onChange: (value: string) => void;
}) {
  // Freeze srcDoc for the editor's mount so typing doesn't recreate the
  // iframe. An authorized remount starts from the last plain draft value.
  const [preview] = useState(() => safeTextDocument(value));
  return <JvDescriptionEditor description={value} previewHtml={preview}
    mode="preview" previewOnly descriptionLabel={label} codeLabel="" previewLabel=""
    onModeChange={() => {}} onChange={html => onChange(normalizeHtmlToText(html.replace(/&nbsp;/gi, " ")))} />;
}

type Snapshot = { account: string | null; quantity: number | null; sourceEan: string | null; linkedTemuEan: string | null };
type WireInventory = { main_ean_jv?: unknown; temu_ean?: unknown };
const ean = (value: unknown) => typeof value === "string" && /^\d{13}$/.test(value) ? value : null;

export type TemuV16Candidate = { kidId: number; sourceEan: string; categorySchemaVersion: string; draft: TemuV16CreateDraft };
export type TemuV16DraftHandle = { capture: () => TemuV16Candidate | null };

export function TemuJvCreatePanel({ kidId, active, chooserOpen = false, onVerifiedChooser, onChooserStatus, draftHandle }: {
  kidId: number | null; active: boolean; chooserOpen?: boolean; onVerifiedChooser?: () => void;
  onChooserStatus?: (status: TemuTileStatus) => void;
  draftHandle?: Ref<TemuV16DraftHandle>;
}) {
  const lang = useLanguage();
  const t = labels[lang];
  const gallery = galleryLabels[lang];
  const [vat, country, length, width, height, weight, variantName, variantValue] = packagingLabels[lang];
  // A new identity is computed during render, so old account/mode evidence
  // cannot authorize file selection or submission before the effect rechecks.
  const observationEpoch = useMemo(() => ({ kidId, active, chooserOpen }), [kidId, active, chooserOpen]);
  const [observation, setObservation] = useState<{
    epoch: typeof observationEpoch; snapshot?: Snapshot; mode?: boolean; authoringMode?: boolean; modeFailed?: boolean; failed?: boolean;
  }>();
  const currentObservation = observation?.epoch === observationEpoch ? observation : undefined;
  const { snapshot, mode, authoringMode, modeFailed, failed = false } = currentObservation ?? {};
  const [stockGallery, setStockGallery] = useState<{ kidId: number; photos: string[] }>();
  const [name, setName] = useState("");
  const [descriptionText, setDescription] = useState("");
  const [items, setItems] = useState<CreateProductGalleryItem[]>();
  const [activePhoto, setActivePhoto] = useState("");
  const [broken, setBroken] = useState<Set<string>>(new Set());
  const uploadsInFlight = useRef(false);
  const mounted = useRef(false);
  const localPreviews = useRef(new Set<string>());
  const [uploading, setUploading] = useState(false);
  const [uploadMessage, setUploadMessage] = useState<string>();
  useEffect(() => {
    mounted.current = true;
    const urls = localPreviews.current;
    return () => {
      mounted.current = false;
      for (const url of urls) URL.revokeObjectURL(url);
      urls.clear();
    };
  }, []);
  const warehousePhotos = stockGallery?.kidId === kidId ? stockGallery?.photos ?? [] : [];
  const list = items ?? warehousePhotos.map(src => ({ id: src, src, isLocal: false }));
  const photoBlocked = list.some(photo => photo.isLocal || broken.has(photo.id));
  const [catalog, setCatalog] = useState<{ rows: TemuCategory[]; observedAt: string } | null>(null);
  const categoryAccess = kidId === null ? "missingKid" : failed ? "failed" : !snapshot ? "checking"
    : snapshot.account == null || snapshot.account === "" ? "missingAccount"
    : snapshot.account !== "JV" ? "jvOnly" : "eligible";
  const categories = categoryAccess === "eligible" && catalog && isFreshTemuCatalogObservation(catalog.observedAt) ? catalog.rows : null;
  const [categoryLoading, setCategoryLoading] = useState(false);
  const [categoryAttempted, setCategoryAttempted] = useState(false);
  const categoryNotice = categoryAccess === "missingKid" ? t.missingKid : categoryAccess === "failed" ? t.failed
    : categoryAccess === "checking" ? t.loading : categoryAccess === "missingAccount" ? t.categoryAccountMissing
    : categoryAccess === "jvOnly" ? t.categoryJvOnly : null;
  const [categoryId, setCategoryId] = useState("");
  const [schema, setSchema] = useState<TemuCategorySchema | null>(null);
  const [schemaLoading, setSchemaLoading] = useState(false);
  const [schemaReload, setSchemaReload] = useState(0);
  const [attributeValues, setAttributeValues] = useState<Record<string, string>>({});
  const details = categoryDetailsCopy(lang);
  const selectedCategory = (categories ?? []).find(row => row.category_id === categoryId && isSelectableTemuCategory(row, categories ?? []));
  const draftOnlyCategory = (categories ?? []).some(row => row.category_id === categoryId
    && isDraftSelectableTemuCategory(row, categories ?? []) && !isSelectableTemuCategory(row, categories ?? []));
  const observedSchema = draftOnlyCategory
    ? (categories ?? []).find(row => row.category_id === categoryId)?.observed_schema
    : undefined;
  const verifiedSchema = schema?.category_id === categoryId && schema.schema_version === selectedCategory?.schema_version ? schema : null;
  const required = verifiedSchema?.attributes.filter(attr => attr.required) ?? [];
  function attributeKind(attr: TemuAttribute): "select" | null {
    const dep = attr.depends_on;
    if (!dep || typeof dep !== "object" || Array.isArray(dep) || Object.keys(dep).length !== 3) return null;
    const neutral = dep as Record<string, unknown>;
    return attr.input_kind === "single_select" && neutral.parent_key === null
      && Array.isArray(neutral.parent_values) && !neutral.parent_values.length && neutral.show_condition === null
      && Array.isArray(attr.units) && !attr.units.length && attr.allowed_values.length ? "select" : null;
  }
  const unsupported = required.some(attr => attributeKind(attr) === null);
  const knownAttributes = Boolean(verifiedSchema) && !unsupported && required.every(attr => {
    const value = attributeValues[attr.key]?.trim();
    return Boolean(value) && (attributeKind(attr) !== "select" || attr.allowed_values.some(entry => entry.value === value));
  });
  function capturedDraft(form: HTMLFormElement) {
    const fields = new FormData(form);
    const draft = parseTemuV16CreateDraft(key => String(fields.get(key) ?? ""));
    if (!draft || !knownAttributes || !verifiedSchema || !isFreshTemuCatalogObservation(verifiedSchema.observed_at)
        || !isFreshTemuCatalogObservation(catalog?.observedAt)) return null;
    return { categorySchemaVersion: verifiedSchema.schema_version,
      draft: {...draft, ...(required.length ? { attributes: required.map(attr => ({key: attr.key, values: [attributeValues[attr.key].trim()]})) } : {})} };
  }
  function removePhoto(id: string) {
    if (draftInFlight.current || uploadsInFlight.current || kidId === null || busy) return;
    if (localPreviews.current.delete(id)) URL.revokeObjectURL(id);
    setItems(list.filter(photo => photo.id !== id));
  }
  async function addFiles(selection: FileList | null) {
    if (!active || kidId === null || busy || draftInFlight.current || uploadsInFlight.current) return;
    const files = Array.from(selection ?? []);
    if (!files.length) return;
    if (files.length + list.length > 50 || files.reduce((sum, file) => sum + file.size, 0) > 25_000_000 || files.some(file =>
      !["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size <= 0 || file.size > 10_000_000)) {
      setUploadMessage(gallery.invalidFiles);
      return;
    }
    if (!remoteUploadAllowed) {
      const previews = files.map(file => {
        const src = URL.createObjectURL(file);
        localPreviews.current.add(src);
        return {id: src, src, isLocal: true};
      });
      setItems([...list, ...previews]);
      setActivePhoto(previews[0].id);
      setUploadMessage(gallery.localOnly);
      return;
    }
    uploadsInFlight.current = true;
    setUploading(true);
    setUploadMessage(gallery.uploading);
    try {
      const urls = await uploadProductImages(files);
      if (!mounted.current) return;
      if (urls.length !== files.length || urls.some(url => !photoUrl(url))) throw new Error("Invalid WareHub upload confirmation");
      const known = new Set(list.map(item => item.src));
      const additions = [...new Set(urls)].filter(src => !known.has(src)).map(src => ({id: src, src, isLocal: false}));
      setItems([...list, ...additions]);
      if (additions.length) setActivePhoto(additions[0].id);
      setUploadMessage(gallery.uploaded);
    } catch {
      if (mounted.current) setUploadMessage(gallery.uploadFailed);
    } finally {
      uploadsInFlight.current = false;
      if (mounted.current) setUploading(false);
    }
  }
  const [busy, setBusy] = useState(false);
  const submitting = useRef(false);
  const formRef = useRef<HTMLFormElement>(null);
  const [result, setResult] = useState<string>();
  const [submissionUncertain, setSubmissionUncertain] = useState(false);
  const [allocatedEan, setAllocatedEan] = useState<string>();
  const [savedDraft, setSavedDraft] = useState<{ actorId: string; sourceEan: string; revision: number }>();
  const authoringActor = useRef<string | null>(null);
  useEffect(() => { authoringActor.current = readAuth()?.user.id ?? null; }, []);
  const [draftBusy, setDraftBusy] = useState(false);
  const draftInFlight = useRef(false);
  const [draftMessage, setDraftMessage] = useState<string>();

  useEffect(() => {
    const epoch = observationEpoch;
    if ((!epoch.active && !epoch.chooserOpen) || epoch.kidId === null) return;
    const exactKid = epoch.kidId;
    const stop = new AbortController();
    function observe(next: { snapshot?: Snapshot; mode?: boolean; authoringMode?: boolean; modeFailed?: boolean; failed?: boolean }) {
      if (!stop.signal.aborted) {
        setObservation(previous => ({
          ...(previous?.epoch === epoch ? previous : { epoch }), ...next,
        }));
      }
    }
    void loadTemuflowPendingMode(stop.signal).then(result => observe({ mode: result.enabled === true, authoringMode: result.authoring_enabled === true }))
      .catch(() => observe({ mode: false, authoringMode: false, modeFailed: true }));
    void fetchInventoryRowsByKid(exactKid, 1).then(response => {
      if (stop.signal.aborted) return;
      const rows = Array.isArray(response) ? response : response.results ?? [];
      const row = rows.length === 1 && rows[0].entity === "kid" && rows[0].kid_id === exactKid
        ? rows[0] as typeof rows[number] & WireInventory : null;
      if (!row) { observe({ failed: true }); return; }
      const photos = [...new Set(normalizePhotoList(row.photo).filter(photoUrl))].slice(0, 50);
      setStockGallery({ kidId: exactKid, photos });
      observe({ failed: false, snapshot: {
        account: row.kid_account ?? null,
        quantity: typeof row.quantity === "number" && Number.isSafeInteger(row.quantity) && row.quantity >= 0 ? row.quantity : null,
        sourceEan: ean(row.main_ean_jv),
        linkedTemuEan: ean(row.temu_ean),
      } });
    }).catch(() => observe({ failed: true }));
    return () => stop.abort();
  }, [observationEpoch]);

  const chooserVerified = chooserOpen && !failed && mode === true && snapshot?.account === "JV";
  useEffect(() => {
    if (chooserVerified) onVerifiedChooser?.();
  }, [chooserVerified, observationEpoch, onVerifiedChooser]);

  useEffect(() => {
    if (!active || snapshot?.account !== "JV" || kidId === null) return;
    const stop = new AbortController();
    setCategoryLoading(true);
    void loadTemuCategories(stop.signal).then(rows => {
      if (!stop.signal.aborted) setCatalog(rows);
    }).catch(() => { if (!stop.signal.aborted) setCatalog(null); })
      .finally(() => { if (!stop.signal.aborted) { setCategoryLoading(false); setCategoryAttempted(true); } });
    return () => stop.abort();
  }, [active, snapshot?.account, kidId]);

  useEffect(() => {
    if (!active || !selectedCategory?.schema_version) return;
    const stop = new AbortController();
    setSchemaLoading(true);
    void loadTemuCategorySchema(categoryId, stop.signal).then(value => {
      if (!stop.signal.aborted) setSchema(value);
    }).catch(() => { if (!stop.signal.aborted) setSchema(null); })
      .finally(() => { if (!stop.signal.aborted) setSchemaLoading(false); });
    return () => stop.abort();
  }, [active, categoryId, selectedCategory?.schema_version, schemaReload]);

  const remoteUploadAllowed = active && snapshot?.account === "JV" && !failed;
  const canAuthorDraft = active && authoringMode === true && !failed && kidId !== null && snapshot?.account === "JV" && !!snapshot.sourceEan;
  const ready = (active || chooserOpen) && !draftBusy && !uploading && !failed && !submissionUncertain && !allocatedEan && !photoBlocked && knownAttributes && mode === true && snapshot?.account === "JV" && Boolean(snapshot?.sourceEan)
    && (snapshot?.quantity ?? 0) > 0;
  const chooserStatus: TemuTileStatus = kidId === null || failed || modeFailed ? "unavailable"
    : mode === false ? "disabled"
    : !snapshot || mode === undefined ? "checking"
    : snapshot.account !== "JV" ? "unavailable"
    : !snapshot.sourceEan ? "ean"
    : !verifiedSchema || !isFreshTemuCatalogObservation(verifiedSchema.observed_at) ? "category"
    : "unavailable";
  useEffect(() => {
    if (chooserOpen) onChooserStatus?.(chooserStatus);
  }, [chooserOpen, chooserStatus, onChooserStatus]);

  useImperativeHandle(draftHandle, () => ({
    capture: () => {
      if (!ready || draftInFlight.current || uploadsInFlight.current || submitting.current || kidId === null || !snapshot?.sourceEan || !formRef.current) return null;
      const capture = capturedDraft(formRef.current);
      return capture === null ? null : { kidId, sourceEan: snapshot.sourceEan, ...capture };
    },
  }));

  if (kidId === null) return <p className="mt-4" role="status">{t.missingKid}</p>;
  const status = failed ? t.failed : !snapshot ? t.loading : snapshot.account !== "JV" ? t.jvOnly
    : mode ? (ready ? t.inStock : t.pendingIdentity) : t.disabled;
  async function saveAuthoringDraft() {
    if (!canAuthorDraft || kidId === null || !snapshot?.sourceEan || !formRef.current
        || draftInFlight.current || submitting.current || uploadsInFlight.current) return;
    const actorId = readAuth()?.user.id;
    if (!actorId || authoringActor.current !== null && authoringActor.current !== actorId) { setDraftMessage(t.draftError); return; }
    authoringActor.current = actorId;
    const draftRevision = savedDraft?.actorId === actorId && savedDraft.sourceEan === snapshot.sourceEan ? savedDraft.revision : 0;
    if (list.some(photo => photo.isLocal)) { setDraftMessage(t.draftPhoto); return; }
    const form = new FormData(formRef.current);
    const fields = Object.fromEntries(AUTHORING_FIELDS.map(field => [field, String(form.get(field) ?? "")])) as Record<typeof AUTHORING_FIELDS[number], string>;
    const draft: TemuAuthoringDraft = { ...fields, title: name, description: descriptionText,
      category_id: categoryId, photos: list.map(photo => photo.src), attribute_values: attributeValues };
    if (!validTemuAuthoringDraft(draft)) { setDraftMessage(t.draftError); return; }
    draftInFlight.current = true;
    setDraftBusy(true);
    try {
      const reply = await saveTemuAuthoringDraft(kidId, snapshot.sourceEan, draftRevision, draft, actorId);
      if (!mounted.current || readAuth()?.user.id !== actorId) return;
      if (reply.conflict) { setDraftMessage(t.draftConflict); return; }
      if (reply.source_ean !== snapshot.sourceEan || reply.revision !== draftRevision + 1) throw new Error();
      setSavedDraft({ actorId, sourceEan: snapshot.sourceEan, revision: reply.revision });
      setDraftMessage(t.draftSaved);
    } catch { if (mounted.current) setDraftMessage(t.draftError); }
    finally { draftInFlight.current = false; if (mounted.current) setDraftBusy(false); }
  }

  async function loadAuthoringDraft() {
    if (!canAuthorDraft || kidId === null || !snapshot?.sourceEan || !formRef.current
        || draftInFlight.current || submitting.current || uploadsInFlight.current) return;
    const actorId = readAuth()?.user.id;
    if (!actorId || authoringActor.current !== null && authoringActor.current !== actorId) { setDraftMessage(t.draftError); return; }
    authoringActor.current = actorId;
    if (!window.confirm(t.draftReplace)) return;
    draftInFlight.current = true;
    setDraftBusy(true);
    const controller = new AbortController();
    try {
      const reply = await loadTemuAuthoringDraft(kidId, controller.signal, actorId);
      if (!mounted.current || !formRef.current || readAuth()?.user.id !== actorId) return;
      if (reply.source_ean !== snapshot.sourceEan || !Number.isSafeInteger(reply.revision) || reply.revision < 0) throw new Error();
      if (reply.revision === 0 && reply.draft === null) { setDraftMessage(t.draftNotFound); return; }
      if (reply.revision < 1 || !validTemuAuthoringDraft(reply.draft)) throw new Error();
      const draft = reply.draft;
      const controls = AUTHORING_FIELDS.map(field => formRef.current!.elements.namedItem(field));
      if (controls.some(control => !(control instanceof HTMLInputElement || control instanceof HTMLSelectElement))) throw new Error();
      controls.forEach((control, index) => {
        if (control instanceof HTMLInputElement || control instanceof HTMLSelectElement) control.value = draft[AUTHORING_FIELDS[index]];
      });
      setName(draft.title); setDescription(draft.description);
      setItems(draft.photos.map(src => ({id: src, src, isLocal: false})));
      setActivePhoto(draft.photos[0] ?? ""); setBroken(new Set());
      setCategoryId(draft.category_id); setAttributeValues(draft.attribute_values);
      setSchema(null); setSchemaLoading(false); setSchemaReload(previous => previous + 1);
      setSavedDraft({ actorId, sourceEan: snapshot.sourceEan, revision: reply.revision }); setDraftMessage(t.draftLoaded);
    } catch { if (mounted.current) setDraftMessage(t.draftError); }
    finally { draftInFlight.current = false; if (mounted.current) setDraftBusy(false); }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!active || !ready || draftInFlight.current || uploadsInFlight.current || submitting.current || kidId === null || !snapshot?.sourceEan) return;
    const capture = capturedDraft(event.currentTarget);
    if (capture === null) {
      setResult(t.failed);
      return;
    }
    submitting.current = true;
    setBusy(true);
    setResult(undefined);
    try {
      const reply = await submitTemuV16PendingIntake(kidId, snapshot.sourceEan, capture.categorySchemaVersion, capture.draft);
      if (!Number.isSafeInteger(reply.local_source_revision) || reply.local_source_revision < 1 || !ean(reply.temu_ean)) {
        setSubmissionUncertain(true);
        setResult(gallery.unknown);
        return;
      }
      setAllocatedEan(reply.temu_ean);
      setResult(t.saved);
    } catch {
      setSubmissionUncertain(true);
      setResult(gallery.unknown);
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }
  return <section className="mt-4 space-y-4 rounded-[var(--radius-control)] border border-border/70 bg-background p-4" aria-labelledby="temu-jv-title">
    <h2 id="temu-jv-title" className="font-semibold">TEMU</h2>
    <p role="status">{status}</p>
    {!remoteUploadAllowed && <p className="text-sm text-muted-foreground">{gallery.localOnly}</p>}
    <form ref={formRef} className="space-y-4" onSubmit={submit} onInvalidCapture={event => {
      const section = (event.target as HTMLElement).closest("details");
      if (section) section.open = true;
    }}>
      <fieldset disabled={busy || draftBusy} className="min-w-0">
        <div className="flex min-w-0 flex-col items-start gap-4 xl:flex-row">
          <div className="grid w-full min-w-0 flex-1 gap-4 md:grid-cols-2">
            <label className="space-y-1">{t.sourceEan}<Input readOnly value={snapshot?.sourceEan ?? t.unknown} /></label>
            <label className="space-y-1">{t.temuEan}<Input readOnly value={allocatedEan ?? snapshot?.linkedTemuEan ?? t.notAllocated} /></label>
            <label className="space-y-1 md:col-span-2">{t.title}
              <Input name="title" required maxLength={500} value={name} onChange={e => setName(e.target.value)} />
            </label>
            <div className="md:col-span-2">
              {active && !busy && !draftBusy
                ? <TemuVisualDescription value={descriptionText} label={t.description} onChange={setDescription} />
                : <p className="whitespace-pre-wrap">{descriptionText}</p>}
              <input type="hidden" name="description" value={descriptionText} />
            </div>
            {categoryNotice ? <div className="space-y-2 md:col-span-2">
              <div className="text-sm font-medium">{t.category}</div>
              <p role="status">{categoryNotice}</p>
            </div> : <TemuCategoryPicker label={t.category} rows={categories} loading={categoryLoading || !categoryAttempted}
              selected={categoryId} onSelect={id => {
                setSchema(null);
                setSchemaLoading(false);
                setAttributeValues({});
                setCategoryId(id);
              }} />}
            <input type="hidden" name="category" value={selectedCategory?.category_id ?? ""} />
            {categoryAccess === "eligible" && categoryId && (draftOnlyCategory ? <>
                <p role="status">{details.draftOnly}</p>
                {observedSchema && validObservedSchema(observedSchema, categoryId) &&
                  <TemuObservedFields schema={observedSchema} values={attributeValues}
                    onValue={(key, value) => setAttributeValues(previous => ({...previous, [key]: value}))} />}
              </>
              : schemaLoading ? <p role="status">{details.schemaLoading}</p>
              : !verifiedSchema ? <p role="status">{details.schemaUnavailable}</p>
              : <div className="space-y-2 md:col-span-2">
                  {required.length > 0 && <div className="text-sm font-medium">{details.fields}</div>}
                  {unsupported && <p role="status">{details.unsupported}</p>}
                  {required.map(attr => {
                    const kind = attributeKind(attr);
                    const value = attributeValues[attr.key] ?? "";
                    const setValue = (next: string) => setAttributeValues(prev => ({...prev, [attr.key]:next}));
                    if (kind === "select") return <label key={attr.key} className="block space-y-1">{attr.name}
                      <select value={value} required onChange={event => setValue(event.target.value)}
                        className="h-10 w-full rounded-[var(--radius-control)] border border-border bg-background px-3">
                        <option value="">{t.choose}</option>
                        {attr.allowed_values.map(option => <option key={option.id} value={option.value}>{option.value}</option>)}
                      </select>
                    </label>;
                    return null;
                  })}
                </div>)}
            <label className="space-y-1">{t.gross}<Input name="gross" required type="number" min="0.01" step="0.01" /></label>
            <label className="space-y-1">{t.stock}<Input readOnly value={snapshot?.quantity ?? t.unknown} /></label>
            <p className="self-end text-sm text-muted-foreground">{t.inStock}</p>
            <details className="md:col-span-2">
              <summary className="cursor-pointer text-sm font-medium">{gallery.details}</summary>
              <div className="mt-3 grid gap-4 md:grid-cols-2">
            <label className="space-y-1">{vat}<Input name="vat" required type="number" min={0} max={100} step="0.01" /></label>
            <label className="space-y-1">{country}<Input name="country" required pattern="[A-Za-z]{2}" /></label>
            {[["length", length], ["width", width], ["height", height], ["weight", weight]].map(([key, text]) =>
              <label key={key} className="space-y-1">{text}<Input name={key} required type="number" min={1} step={1} /></label>)}
            <label className="space-y-1">{variantName}<Input name="variation_name" required maxLength={100} /></label>
            <label className="space-y-1">{variantValue}<Input name="variation_value" required maxLength={100} /></label>
            {[["handling", t.prepare], ["min", t.minimum], ["max", t.maximum]].map(([key, text]) => <label key={key} className="space-y-1">{text}
              <Input name={key} required type="number" min={0} max={365} step={1} />
            </label>)}
            {[["handling_type", t.handlingType], ["transit_type", t.transitType]].map(([key, text]) => <label key={key} className="space-y-1">{text}
              <select name={key} required defaultValue="" className="h-10 w-full rounded-[var(--radius-control)] border border-border bg-background px-3">
                <option value="">{t.choose}</option>
                <option value="business">{t.working}</option>
                <option value="calendar">{t.calendar}</option>
              </select>
            </label>)}
              </div>
            </details>
          </div>
          <aside className="w-full min-w-0 space-y-3 xl:ml-auto xl:w-[clamp(280px,32%,520px)] xl:flex-none">
            <CreateProductImageGallery items={list} activeItemId={activePhoto} previewAlt={t.photos}
              emptyPreviewLabel={gallery.empty} emptyGalleryLabel={gallery.empty} uploadLabel={remoteUploadAllowed ? gallery.upload : gallery.local}
              thumbnailAlt={index => `${t.photos} ${index + 1}`} deleteAlt={index => `${gallery.remove} ${index + 1}`}
              onActiveItemChange={setActivePhoto} onDeleteItem={removePhoto}
              unavailableItemIds={broken} unavailableLabel={gallery.unavailable}
              onImageError={id => setBroken(prev => prev.has(id) ? prev : new Set([...prev, id]))}
              onFilesSelected={files => void addFiles(files)}
              onMoveItem={(id, target) => {
                if (busy || draftInFlight.current || uploadsInFlight.current) return;
                const from = list.findIndex(photo => photo.id === id), to = list.findIndex(photo => photo.id === target);
                if (from < 0 || to < 0 || from === to) return;
                const moved = [...list];
                moved.splice(to, 0, moved.splice(from, 1)[0]);
                setItems(moved);
              }} />
            {warehousePhotos.some(src => !list.some(item => item.src === src) && !broken.has(src)) &&
              <Button type="button" variant="outline" disabled={uploading || list.length >= 50}
                onClick={() => {
                  if (draftInFlight.current || uploadsInFlight.current) return;
                  const known = new Set(list.map(item => item.src));
                  const add = warehousePhotos.filter(src => !known.has(src) && !broken.has(src))
                    .slice(0, 50 - list.length).map(src => ({id: src, src, isLocal: false}));
                  if (add.length) { setItems([...list, ...add]); setActivePhoto(add[0].id); }
                }}>{gallery.stockPhotos}</Button>}
            {uploadMessage && <p role="status" className="text-sm text-muted-foreground">{uploadMessage}</p>}
            {list.some(photo => broken.has(photo.id)) && <p role="status" className="text-sm text-muted-foreground">{gallery.broken}</p>}
            <input type="hidden" name="photos" value={list.filter(photo => !photo.isLocal && !broken.has(photo.id)).map(photo => photo.src).join("\n")} />
          </aside>
        </div>
      </fieldset>
      <div className="space-y-2">
        <p className="text-sm text-muted-foreground">{t.draftNote}</p>
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" disabled={!canAuthorDraft || busy || draftBusy || uploading} onClick={() => void saveAuthoringDraft()}>{t.saveDraft}</Button>
          <Button type="button" variant="outline" disabled={!canAuthorDraft || busy || draftBusy || uploading} onClick={() => void loadAuthoringDraft()}>{t.loadDraft}</Button>
          <Button type="submit" disabled={!ready || busy}>{t.submit}</Button>
        </div>
        {draftMessage && <p role="status">{draftMessage}</p>}
      </div>
      {result && <p role="status">{result}</p>}
    </form>
  </section>;
}
