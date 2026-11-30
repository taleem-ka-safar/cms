"use client";

import { CheckIcon, PencilIcon, ScanTextIcon, TriangleAlertIcon } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { toast } from "sonner";

import { api } from "@/lib/api/client";
import { useApiMutation, useOcrWords, usePage, usePages, useSystemInfo } from "@/lib/api/queries";
import type { Extraction, PageDetail, PageSummary, ResourceDetail } from "@/lib/api/types";
import { formatDate, formatDuration, humanize } from "@/lib/format";
import { cn } from "@/lib/utils";

import { EmptyState, KeyValue, LoadingRows, Notice } from "../common/page";
import { ConfidenceBadge } from "../common/status";
import { Badge } from "../ui/badge";
import { Button } from "../ui/button";
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from "../ui/dialog";
import { Field, Select, Textarea } from "../ui/input";
import { Segmented, Switch } from "../ui/primitives";
import { PageImage } from "./page-image";

const LOW_CONFIDENCE = 60;

function PageListItem({ page, active, onSelect }: { page: PageSummary; active: boolean; onSelect: () => void }) {
  const low = page.ocr_status === "low_confidence";
  const failed = page.ocr_status === "failed";
  return (
    <button
      type="button"
      onClick={onSelect}
      className={cn(
        "flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[12.5px] transition-colors",
        active ? "bg-primary-soft text-primary" : "hover:bg-accent",
      )}
    >
      <span className="tabular w-8 shrink-0 font-medium">{page.page_number}</span>
      <span className="min-w-0 flex-1 truncate text-muted-foreground">
        {page.extraction_method === "ocr"
          ? "OCR"
          : page.extraction_method === "none"
            ? page.classification === "blank"
              ? "Blank"
              : "No text"
            : humanize(page.extraction_method)}
        {page.word_count ? ` · ${page.word_count} w` : ""}
      </span>
      {page.corrected && <PencilIcon className="size-3 text-info" aria-label="Corrected" />}
      {(low || failed) && (
        <TriangleAlertIcon
          className={cn("size-3.5", failed ? "text-destructive" : "text-warning")}
          aria-label={failed ? "OCR failed" : "Low confidence"}
        />
      )}
      {page.ocr_confidence !== null && (
        <span className="tabular w-8 text-right text-[11.5px] text-faint-foreground">{Math.round(page.ocr_confidence)}</span>
      )}
    </button>
  );
}

function OcrOverlay({ resourceId, page, enabled }: { resourceId: string; page: PageDetail; enabled: boolean }) {
  const { data } = useOcrWords(resourceId, page.page_number, enabled);
  const selected = page.extractions.find((e) => e.is_selected && e.method === "ocr");
  const settings = (selected?.settings ?? {}) as { rotation_applied?: number; skew_corrected?: number };
  if (!enabled || !data?.available || !data.image_width || !data.image_height) return null;
  if (settings.rotation_applied || settings.skew_corrected) return null; // coordinates refer to a corrected image
  return (
    <div className="pointer-events-none absolute inset-0">
      {data.words
        .filter((w) => w[1] >= 0 && w[1] < LOW_CONFIDENCE)
        .map((w, i) => (
          <div
            key={i}
            title={`${w[0]} (${w[1]}%)`}
            className="absolute rounded-[2px] border border-warning bg-warning/20"
            style={{
              left: `${(w[2] / data.image_width!) * 100}%`,
              top: `${(w[3] / data.image_height!) * 100}%`,
              width: `${(w[4] / data.image_width!) * 100}%`,
              height: `${(w[5] / data.image_height!) * 100}%`,
            }}
          />
        ))}
    </div>
  );
}

function LowConfidenceWords({ resourceId, page }: { resourceId: string; page: number }) {
  const { data } = useOcrWords(resourceId, page, true);
  const words = useMemo(() => (data?.words ?? []).filter((w) => w[1] >= 0 && w[1] < LOW_CONFIDENCE), [data]);
  if (!data?.available) return null;
  if (words.length === 0) return <p className="text-[12px] text-muted-foreground">No words below {LOW_CONFIDENCE}% confidence.</p>;
  return (
    <div className="flex flex-wrap gap-1">
      {words.slice(0, 80).map((w, i) => (
        <span
          key={i}
          className="rounded border border-warning/30 bg-warning-soft px-1.5 py-px font-mono text-[11.5px] text-[#7a4304]"
          title={`${w[1]}% confidence`}
        >
          {w[0]}
        </span>
      ))}
      {words.length > 80 && <span className="text-[12px] text-muted-foreground">+{words.length - 80} more</span>}
    </div>
  );
}

function RerunOcrDialog({
  resource,
  page,
  open,
  onOpenChange,
}: {
  resource: ResourceDetail;
  page: number;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { data: system } = useSystemInfo();
  const [languages, setLanguages] = useState("eng");
  const [psm, setPsm] = useState("3");
  const [dpi, setDpi] = useState("300");
  const [allPages, setAllPages] = useState(false);
  const run = useApiMutation(
    () =>
      api.post(`/resources/${resource.id}/reprocess`, {
        mode: "ocr",
        pages: allPages ? null : [page],
        ocr: { languages, page_segmentation_mode: Number(psm), dpi: Number(dpi), mode: "force" },
      }),
    {
      onSuccess: () => {
        toast.success("OCR queued. Previous results are kept in the page history.");
        onOpenChange(false);
      },
    },
  );
  const langs = (system?.ocr.languages ?? ["eng"]).filter((l) => l !== "osd");
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="sm">
        <DialogHeader
          title={allPages ? "Re-run OCR on every page" : `Re-run OCR on page ${page}`}
          description="The new result is added to the history and selected; you can switch back at any time."
        />
        <DialogBody className="grid gap-3">
          {!system?.ocr.available && <Notice tone="warning">Tesseract is not installed on the server, so OCR cannot run.</Notice>}
          <Field label="Languages">
            <Select value={languages} onChange={(e) => setLanguages(e.target.value)}>
              {langs.map((l) => (
                <option key={l} value={l}>
                  {l}
                </option>
              ))}
              {langs.includes("urd") && langs.includes("eng") && <option value="eng+urd">eng+urd</option>}
            </Select>
          </Field>
          <Field label="Page layout" hint="Single block helps with cropped scans and dense columns.">
            <Select value={psm} onChange={(e) => setPsm(e.target.value)}>
              <option value="3">Automatic layout</option>
              <option value="4">Single column</option>
              <option value="6">Single uniform block</option>
              <option value="11">Sparse text</option>
            </Select>
          </Field>
          <Field label="Rendering DPI" hint="Higher DPI helps small print; it is slower.">
            <Select value={dpi} onChange={(e) => setDpi(e.target.value)}>
              <option value="200">200</option>
              <option value="300">300</option>
              <option value="400">400</option>
            </Select>
          </Field>
          <label className="flex items-center justify-between text-[13px]">
            Apply to all pages
            <Switch checked={allPages} onCheckedChange={setAllPages} />
          </label>
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={() => run.mutate(undefined)} disabled={run.isPending || !system?.ocr.available}>
            <ScanTextIcon /> Run OCR
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function ExtractionHistory({ resourceId, page }: { resourceId: string; page: PageDetail }) {
  const select = useApiMutation(
    (extraction: Extraction) =>
      api.post(`/resources/${resourceId}/pages/${page.page_number}/select-extraction`, { extraction_id: extraction.id }),
    { onSuccess: () => toast.success("Extraction selected") },
  );
  if (page.extractions.length === 0) return <p className="text-[12px] text-muted-foreground">No extraction attempts recorded.</p>;
  return (
    <ul className="divide-y rounded-md border">
      {page.extractions.map((e) => {
        const settings = e.settings as { languages?: string; psm?: number; dpi?: number; strategy?: string };
        return (
          <li key={e.id} className="flex items-center gap-3 px-3 py-2 text-[12.5px]">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <span className="font-medium">{e.method === "ocr" ? "OCR" : humanize(e.method)}</span>
                {e.is_selected && <Badge tone="primary">In use</Badge>}
                {e.confidence !== null && <ConfidenceBadge value={e.confidence} />}
              </div>
              <div className="truncate text-muted-foreground">
                {[
                  e.engine && `${e.engine}${e.engine_version ? ` ${e.engine_version}` : ""}`,
                  settings.languages,
                  settings.psm !== undefined && `psm ${settings.psm}`,
                  settings.dpi && `${settings.dpi} dpi`,
                  settings.strategy,
                  `${e.word_count} words`,
                  formatDuration(e.duration_ms),
                  formatDate(e.created_at, true),
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </div>
              {e.notes.length > 0 && <div className="text-[12px] text-warning">{e.notes.join("; ")}</div>}
            </div>
            {!e.is_selected && e.text && (
              <Button size="sm" variant="outline" onClick={() => select.mutate(e)} disabled={select.isPending}>
                Use this
              </Button>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function TextTab({ resource }: { resource: ResourceDetail }) {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const pageParam = Number(params.get("page") ?? "1") || 1;
  const { data: pages, isLoading } = usePages(resource.id);
  const { data: page } = usePage(resource.id, pageParam);
  const [layer, setLayer] = useState<"best" | "raw" | "cleaned">("best");
  const [editingPage, setEditingPage] = useState<number | null>(null);
  const editing = editingPage === pageParam;
  const setEditing = (value: boolean) => setEditingPage(value ? pageParam : null);
  const [draft, setDraft] = useState("");
  const [rerun, setRerun] = useState(false);
  const [highlight, setHighlight] = useState(true);
  const [filter, setFilter] = useState<"all" | "attention">("all");

  const save = useApiMutation(
    (text: string | null) => api.put(`/resources/${resource.id}/pages/${pageParam}/text`, { corrected_text: text }),
    {
      onSuccess: (_r, text) => {
        toast.success(text ? "Correction saved" : "Correction removed");
        setEditing(false);
      },
    },
  );

  const goTo = (n: number) => {
    const next = new URLSearchParams(params.toString());
    next.set("tab", "text");
    next.set("page", String(n));
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  };

  if (isLoading) return <LoadingRows rows={8} className="p-6" />;
  const items = pages?.items ?? [];
  if (items.length === 0) {
    return <EmptyState icon={ScanTextIcon} title="No pages yet" description="Pages appear after the metadata stage of processing." />;
  }
  const attention = items.filter(
    (p) => p.ocr_status === "low_confidence" || p.ocr_status === "failed" || (p.word_count === 0 && p.classification !== "blank"),
  );
  const listed = filter === "attention" ? attention : items;
  const canRender = resource.file_kind === "pdf" || resource.file_kind === "image" || !!resource.files.preview_pdf;
  const text = page ? (layer === "raw" ? page.raw_text : layer === "cleaned" ? page.cleaned_text : page.best_text) : "";
  const isOcrPage = page?.extraction_method === "ocr" || page?.extractions.some((e) => e.method === "ocr");
  const cleaning = page?.cleaning_report as Record<string, number | string[]> | undefined;

  return (
    <div className="grid min-h-[calc(100vh-170px)] grid-cols-[200px_minmax(0,1fr)_minmax(0,1fr)] border-t">
      <aside className="flex min-h-0 flex-col border-r">
        <div className="border-b p-2">
          <Segmented
            value={filter}
            onChange={setFilter}
            options={[
              { value: "all", label: `All ${items.length}` },
              { value: "attention", label: `Attention ${attention.length}` },
            ]}
          />
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-1.5" style={{ maxHeight: "calc(100vh - 220px)" }}>
          {listed.length === 0 ? (
            <p className="p-3 text-[12px] text-muted-foreground">No pages need attention.</p>
          ) : (
            listed.map((p) => (
              <PageListItem key={p.id} page={p} active={p.page_number === pageParam} onSelect={() => goTo(p.page_number)} />
            ))
          )}
        </div>
      </aside>

      <section className="min-w-0 border-r bg-surface p-4">
        <div className="mb-2 flex items-center justify-between text-[12.5px]">
          <span className="font-medium">
            {humanize(page?.unit ?? "page")} {pageParam}
            {page?.label && page.label !== String(pageParam) ? ` (printed ${page.label})` : ""}
          </span>
          {isOcrPage && canRender && (
            <label className="flex items-center gap-2 text-muted-foreground">
              Highlight low-confidence words
              <Switch checked={highlight} onCheckedChange={setHighlight} />
            </label>
          )}
        </div>
        {canRender ? (
          <div className="relative">
            <PageImage resourceId={resource.id} page={pageParam} width={1000} />
            {page && <OcrOverlay resourceId={resource.id} page={page} enabled={highlight && !!isOcrPage} />}
          </div>
        ) : (
          <EmptyState compact title="No page image" description="Office previews need LibreOffice on the server." />
        )}
      </section>

      <section className="flex min-w-0 flex-col">
        <div className="flex items-center justify-between gap-2 border-b px-4 py-2">
          <Segmented
            value={layer}
            onChange={(v) => {
              setLayer(v);
              setEditing(false);
            }}
            options={(
              [
                { value: "best", label: page?.corrected_text ? "Corrected" : "Cleaned" },
                { value: "cleaned", label: "Cleaned" },
                { value: "raw", label: "Raw" },
              ] as { value: typeof layer; label: string }[]
            ).filter((_, i) => i !== 1 || !!page?.corrected_text)}
          />
          <div className="flex items-center gap-1.5">
            {(resource.file_kind === "pdf" || resource.file_kind === "image") && (
              <Button size="sm" variant="outline" onClick={() => setRerun(true)}>
                <ScanTextIcon /> Re-run OCR
              </Button>
            )}
            {!editing && page && (
              <Button
                size="sm"
                variant="outline"
                onClick={() => {
                  setDraft(page.best_text);
                  setEditing(true);
                }}
              >
                <PencilIcon /> Correct text
              </Button>
            )}
          </div>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-4" style={{ maxHeight: "calc(100vh - 220px)" }}>
          {!page ? (
            <LoadingRows rows={6} />
          ) : editing ? (
            <div className="grid gap-2">
              <p className="text-[12px] text-muted-foreground">
                Your correction becomes the authoritative text for search and AI generation. Raw and cleaned extraction are kept unchanged.
              </p>
              <Textarea value={draft} onChange={(e) => setDraft(e.target.value)} className="text-layer min-h-[420px]" dir="auto" />
              <div className="flex justify-between">
                {page.corrected_text ? (
                  <Button size="sm" variant="destructive-outline" onClick={() => save.mutate(null)} disabled={save.isPending}>
                    Remove correction
                  </Button>
                ) : (
                  <span />
                )}
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" onClick={() => setEditing(false)}>
                    Cancel
                  </Button>
                  <Button size="sm" onClick={() => save.mutate(draft)} disabled={save.isPending}>
                    <CheckIcon /> Save correction
                  </Button>
                </div>
              </div>
            </div>
          ) : (
            <div className="grid gap-5">
              {page.ocr_status === "low_confidence" && (
                <Notice tone="warning" title={`Low OCR confidence (${Math.round(page.ocr_confidence ?? 0)}%)`}>
                  Compare the text with the page image. Try re-running OCR with another layout or a higher DPI, or correct the text.
                </Notice>
              )}
              {page.ocr_status === "failed" && (
                <Notice tone="danger" title="OCR failed on this page">
                  {page.extractions.find((e) => e.notes.length)?.notes.join("; ")}
                </Notice>
              )}
              {page.needs_ocr && page.ocr_status === "skipped" && (
                <Notice tone="warning" title="This page needs OCR, but OCR was skipped">
                  Enable OCR in Processing Settings or install Tesseract, then re-run OCR.
                </Notice>
              )}
              {text ? (
                <div className="text-layer" dir="auto" data-testid="page-text">
                  {text}
                </div>
              ) : (
                <p className="text-[13px] text-muted-foreground">No text for this layer.</p>
              )}
              {page.tables.length > 0 && (
                <p className="text-[12px] text-muted-foreground">
                  {page.tables.length} table(s) detected and kept as Markdown in the text.
                </p>
              )}
              <div className="grid gap-2 border-t pt-4">
                <h3 className="text-[12px] font-medium tracking-wide text-muted-foreground uppercase">Page details</h3>
                <KeyValue
                  items={[
                    { label: "Classification", value: humanize(page.classification ?? "unknown") },
                    { label: "Source", value: page.extraction_method === "ocr" ? "OCR" : humanize(page.extraction_method) },
                    { label: "OCR", value: page.ocr_status === "not_needed" ? "Not needed" : humanize(page.ocr_status) },
                    { label: "Confidence", value: <ConfidenceBadge value={page.ocr_confidence} /> },
                    { label: "Language", value: page.language ?? "—" },
                    { label: "Words", value: page.word_count },
                    {
                      label: "Text layer quality",
                      value: page.text_layer_quality !== null ? `${Math.round(page.text_layer_quality * 100)}%` : "—",
                    },
                    {
                      label: "Cleaning",
                      value: cleaning
                        ? [
                            Array.isArray(cleaning.removed_headers) && cleaning.removed_headers.length
                              ? `${cleaning.removed_headers.length} header line(s)`
                              : null,
                            Array.isArray(cleaning.removed_footers) && cleaning.removed_footers.length
                              ? `${cleaning.removed_footers.length} footer line(s)`
                              : null,
                            cleaning.page_numbers_removed ? `${cleaning.page_numbers_removed} page number(s)` : null,
                            cleaning.hyphenations_joined ? `${cleaning.hyphenations_joined} hyphenation(s) joined` : null,
                            cleaning.lines_joined ? `${cleaning.lines_joined} wrapped line(s) joined` : null,
                            cleaning.noise_lines_removed ? `${cleaning.noise_lines_removed} noise line(s)` : null,
                          ]
                            .filter(Boolean)
                            .join(", ") || "No changes"
                        : "—",
                    },
                  ]}
                />
                {isOcrPage && (
                  <div className="mt-2 grid gap-1.5">
                    <h4 className="text-[12px] font-medium text-muted-foreground">Low-confidence words</h4>
                    <LowConfidenceWords resourceId={resource.id} page={page.page_number} />
                  </div>
                )}
                <div className="mt-2 grid gap-1.5">
                  <h4 className="text-[12px] font-medium text-muted-foreground">Extraction history</h4>
                  <ExtractionHistory resourceId={resource.id} page={page} />
                </div>
              </div>
            </div>
          )}
        </div>
      </section>
      <RerunOcrDialog resource={resource} page={pageParam} open={rerun} onOpenChange={setRerun} />
    </div>
  );
}
