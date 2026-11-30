"use client";

import { FilterIcon, LayoutGridIcon, LibraryIcon, ListIcon, SearchIcon, UploadIcon, XIcon } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import { useResources } from "@/lib/api/queries";
import type { ResourceSummary } from "@/lib/api/types";
import { formatBytes, formatDate, formatRelative, humanize } from "@/lib/format";
import { cn } from "@/lib/utils";

import { FileKindIcon, Thumbnail } from "../common/file-icon";
import { Snippet } from "../common/markdown";
import { EmptyState, ErrorState, LoadingRows, PageBody, PageHeader, Pagination } from "../common/page";
import { StatusBadge } from "../common/status";
import { ChapterSelect, ClassSelect, ResourceTypeSelect, SubjectSelect, TagSelect, TopicSelect } from "../taxonomy/selects";
import { Badge } from "../ui/badge";
import { Button } from "../ui/button";
import { Input, Select } from "../ui/input";
import { Checkbox, Popover, PopoverContent, PopoverTrigger, Segmented } from "../ui/primitives";
import { Table, TBody, TD, TH, THead, TR } from "../ui/table";
import { BulkActions } from "./bulk-actions";
import { ResourcePreview } from "./resource-preview";

const FILTER_KEYS = [
  "q", "class_id", "subject_id", "chapter_id", "topic_id", "tag_id", "resource_type_id", "file_kind", "processing_status",
  "ocr_status", "ai_status", "review", "archived", "date_from", "date_to", "unclassified", "sort", "batch_id",
] as const; // prettier-ignore

function useFilterState() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const filters = useMemo(() => {
    const out: Record<string, string> = {};
    for (const key of FILTER_KEYS) {
      const value = params.get(key);
      if (value) out[key] = value;
    }
    return out;
  }, [params]);
  const set = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(params.toString());
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    next.delete("page");
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  };
  const page = Number(params.get("page") ?? "1") || 1;
  const setPage = (value: number) => {
    const next = new URLSearchParams(params.toString());
    next.set("page", String(value));
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  };
  return { filters, set, page, setPage };
}

function Chip({ label, onRemove }: { label: string; onRemove: () => void }) {
  return (
    <span className="inline-flex h-6 items-center gap-1 rounded-md border bg-background pr-1 pl-2 text-[12px]">
      {label}
      <button
        type="button"
        onClick={onRemove}
        className="rounded p-0.5 text-muted-foreground hover:bg-accent hover:text-foreground"
        aria-label={`Remove ${label}`}
      >
        <XIcon className="size-3" />
      </button>
    </span>
  );
}

export function LibraryView() {
  const { filters, set, page, setPage } = useFilterState();
  const [view, setView] = useState<"list" | "grid">("list");
  const [pageSize, setPageSize] = useState(25);
  const [search, setSearch] = useState(filters.q ?? "");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [preview, setPreview] = useState<ResourceSummary | null>(null);
  const sort = filters.sort ?? (filters.q ? "relevance" : "newest");
  const query = { ...filters, sort, page, page_size: pageSize, unclassified: filters.unclassified === "true" ? true : undefined };
  const { data, error, isLoading, isFetching, refetch } = useResources(query);

  useEffect(() => {
    const handle = setTimeout(() => {
      if ((filters.q ?? "") !== search.trim()) set({ q: search.trim() || null });
    }, 300);
    return () => clearTimeout(handle);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  const items = data?.items ?? [];
  const allSelected = items.length > 0 && items.every((item) => selected.has(item.id));
  const someSelected = items.some((item) => selected.has(item.id));
  const toggle = (id: string) =>
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const activeChips = [
    filters.file_kind && { key: "file_kind", label: `Type: ${humanize(filters.file_kind)}` },
    filters.processing_status && { key: "processing_status", label: `Status: ${humanize(filters.processing_status)}` },
    filters.ocr_status && { key: "ocr_status", label: `OCR: ${humanize(filters.ocr_status)}` },
    filters.ai_status && { key: "ai_status", label: `AI: ${humanize(filters.ai_status)}` },
    filters.review && { key: "review", label: `Review: ${humanize(filters.review)}` },
    filters.class_id && { key: "class_id", label: "Class filter" },
    filters.subject_id && { key: "subject_id", label: "Subject filter" },
    filters.chapter_id && { key: "chapter_id", label: "Chapter filter" },
    filters.topic_id && { key: "topic_id", label: "Topic filter" },
    filters.tag_id && { key: "tag_id", label: "Tag filter" },
    filters.resource_type_id && { key: "resource_type_id", label: "Category filter" },
    filters.batch_id && { key: "batch_id", label: "Batch filter" },
    filters.unclassified && { key: "unclassified", label: "Unclassified" },
    filters.date_from && { key: "date_from", label: `From ${filters.date_from}` },
    filters.date_to && { key: "date_to", label: `To ${filters.date_to}` },
    filters.archived &&
      filters.archived !== "false" && { key: "archived", label: filters.archived === "true" ? "Archived" : "Including archived" },
  ].filter(Boolean) as { key: string; label: string }[];

  return (
    <>
      <PageHeader
        title="Resource Library"
        description="Search across titles, file names, tags, classification and the extracted text of every page."
        actions={
          <Button asChild>
            <Link href="/upload">
              <UploadIcon /> Upload
            </Link>
          </Button>
        }
      />
      <PageBody className="grid gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[260px] flex-1">
            <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-faint-foreground" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search resources and page text…"
              className="pl-8"
              aria-label="Search"
            />
          </div>
          <Select
            value={filters.file_kind ?? ""}
            onChange={(e) => set({ file_kind: e.target.value || null })}
            className="w-32"
            aria-label="File type"
          >
            <option value="">All files</option>
            <option value="pdf">PDF</option>
            <option value="image">Images</option>
            <option value="docx">DOCX</option>
            <option value="pptx">PPTX</option>
          </Select>
          <Select
            value={filters.processing_status ?? ""}
            onChange={(e) => set({ processing_status: e.target.value || null })}
            className="w-36"
            aria-label="Processing status"
          >
            <option value="">Any status</option>
            <option value="processed">Processed</option>
            <option value="partial">Processed with warnings</option>
            <option value="processing,queued">In progress</option>
            <option value="failed">Failed</option>
            <option value="uploaded">Not processed</option>
          </Select>
          <Popover>
            <PopoverTrigger asChild>
              <Button variant="outline">
                <FilterIcon /> Filters
                {activeChips.length > 0 && <Badge tone="primary">{activeChips.length}</Badge>}
              </Button>
            </PopoverTrigger>
            <PopoverContent className="w-[420px]" align="end">
              <div className="grid grid-cols-2 gap-3">
                <label className="grid gap-1 text-[12px] text-muted-foreground">
                  Class
                  <ClassSelect value={filters.class_id} onChange={(v) => set({ class_id: v || null })} />
                </label>
                <label className="grid gap-1 text-[12px] text-muted-foreground">
                  Subject
                  <SubjectSelect value={filters.subject_id} onChange={(v) => set({ subject_id: v || null })} />
                </label>
                <label className="grid gap-1 text-[12px] text-muted-foreground">
                  Chapter
                  <ChapterSelect
                    value={filters.chapter_id}
                    classId={filters.class_id}
                    subjectId={filters.subject_id}
                    onChange={(v) => set({ chapter_id: v || null })}
                  />
                </label>
                <label className="grid gap-1 text-[12px] text-muted-foreground">
                  Topic
                  <TopicSelect value={filters.topic_id} chapterId={filters.chapter_id} onChange={(v) => set({ topic_id: v || null })} />
                </label>
                <label className="grid gap-1 text-[12px] text-muted-foreground">
                  Resource category
                  <ResourceTypeSelect value={filters.resource_type_id} onChange={(v) => set({ resource_type_id: v || null })} />
                </label>
                <label className="grid gap-1 text-[12px] text-muted-foreground">
                  Tag
                  <TagSelect value={filters.tag_id} onChange={(v) => set({ tag_id: v || null })} />
                </label>
                <label className="grid gap-1 text-[12px] text-muted-foreground">
                  OCR
                  <Select value={filters.ocr_status ?? ""} onChange={(e) => set({ ocr_status: e.target.value || null })}>
                    <option value="">Any</option>
                    <option value="completed">Completed</option>
                    <option value="low_confidence">Low confidence</option>
                    <option value="partial,failed">Problems</option>
                    <option value="skipped">Needed but skipped</option>
                    <option value="not_needed">Not needed</option>
                  </Select>
                </label>
                <label className="grid gap-1 text-[12px] text-muted-foreground">
                  AI analysis
                  <Select value={filters.ai_status ?? ""} onChange={(e) => set({ ai_status: e.target.value || null })}>
                    <option value="">Any</option>
                    <option value="completed">Analyzed</option>
                    <option value="not_started">Not analyzed</option>
                    <option value="failed">Failed</option>
                  </Select>
                </label>
                <label className="grid gap-1 text-[12px] text-muted-foreground">
                  Review
                  <Select value={filters.review ?? ""} onChange={(e) => set({ review: e.target.value || null })}>
                    <option value="">Any</option>
                    <option value="needs_review">Has content to review</option>
                    <option value="approved">Has approved content</option>
                    <option value="none">No generated content</option>
                  </Select>
                </label>
                <label className="grid gap-1 text-[12px] text-muted-foreground">
                  Archive
                  <Select
                    value={filters.archived ?? "false"}
                    onChange={(e) => set({ archived: e.target.value === "false" ? null : e.target.value })}
                  >
                    <option value="false">Active only</option>
                    <option value="true">Archived only</option>
                    <option value="all">Everything</option>
                  </Select>
                </label>
                <label className="grid gap-1 text-[12px] text-muted-foreground">
                  Uploaded from
                  <Input type="date" value={filters.date_from ?? ""} onChange={(e) => set({ date_from: e.target.value || null })} />
                </label>
                <label className="grid gap-1 text-[12px] text-muted-foreground">
                  Uploaded until
                  <Input
                    type="date"
                    value={filters.date_to ?? ""}
                    onChange={(e) => set({ date_to: e.target.value ? `${e.target.value}T23:59:59` : null })}
                  />
                </label>
                <label className="col-span-2 flex items-center gap-2 text-[13px]">
                  <Checkbox
                    checked={filters.unclassified === "true"}
                    onCheckedChange={(checked) => set({ unclassified: checked ? "true" : null })}
                  />
                  Only unclassified resources (no class, subject or chapter)
                </label>
              </div>
            </PopoverContent>
          </Popover>
          <Select value={sort} onChange={(e) => set({ sort: e.target.value })} className="w-36" aria-label="Sort">
            {filters.q && <option value="relevance">Relevance</option>}
            <option value="newest">Newest first</option>
            <option value="oldest">Oldest first</option>
            <option value="updated">Recently updated</option>
            <option value="title">Title A–Z</option>
            <option value="size">Largest first</option>
            <option value="pages">Most pages</option>
          </Select>
          <Segmented
            value={view}
            onChange={setView}
            options={[
              { value: "list", label: <ListIcon />, title: "List view" },
              { value: "grid", label: <LayoutGridIcon />, title: "Grid view" },
            ]}
          />
        </div>

        {activeChips.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            {activeChips.map((chip) => (
              <Chip key={chip.key} label={chip.label} onRemove={() => set({ [chip.key]: null })} />
            ))}
            <button
              type="button"
              className="text-[12px] text-muted-foreground hover:text-foreground"
              onClick={() => set(Object.fromEntries(activeChips.map((c) => [c.key, null])))}
            >
              Clear all
            </button>
          </div>
        )}

        {selected.size > 0 && (
          <BulkActions ids={[...selected]} onClear={() => setSelected(new Set())} archivedView={filters.archived === "true"} />
        )}

        <div className={cn("rounded-lg border bg-background transition-opacity", isFetching && !isLoading && "opacity-80")}>
          {error ? (
            <ErrorState error={error} onRetry={() => refetch()} />
          ) : isLoading || !data ? (
            <LoadingRows rows={8} />
          ) : items.length === 0 ? (
            filters.q || activeChips.length ? (
              <EmptyState icon={SearchIcon} title="No matching resources" description="Try a different search or remove some filters." />
            ) : (
              <EmptyState
                icon={LibraryIcon}
                title="The library is empty"
                description="Uploaded resources appear here with their processing state, classification and generated content."
                action={
                  <Button asChild size="sm">
                    <Link href="/upload">Upload files</Link>
                  </Button>
                }
              />
            )
          ) : view === "list" ? (
            <Table>
              <THead>
                <tr>
                  <TH className="w-10">
                    <Checkbox
                      checked={allSelected ? true : someSelected ? "indeterminate" : false}
                      onCheckedChange={(checked) =>
                        setSelected((current) => {
                          const next = new Set(current);
                          for (const item of items) {
                            if (checked) next.add(item.id);
                            else next.delete(item.id);
                          }
                          return next;
                        })
                      }
                      aria-label="Select all on this page"
                    />
                  </TH>
                  <TH>Resource</TH>
                  <TH className="w-44">Classification</TH>
                  <TH className="w-20">Pages</TH>
                  <TH className="w-36">Size</TH>
                  <TH className="w-28">Processing</TH>
                  <TH className="w-28">Text</TH>
                  <TH className="w-28">Uploaded</TH>
                </tr>
              </THead>
              <TBody>
                {items.map((resource) => (
                  <TR key={resource.id} selected={selected.has(resource.id)}>
                    <TD>
                      <Checkbox
                        checked={selected.has(resource.id)}
                        onCheckedChange={() => toggle(resource.id)}
                        aria-label={`Select ${resource.title}`}
                      />
                    </TD>
                    <TD className="max-w-0">
                      <div className="flex items-start gap-2.5">
                        <FileKindIcon kind={resource.file_kind} className="mt-0.5" />
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <Link href={`/resources/${resource.id}`} className="truncate font-medium hover:underline">
                              {resource.title}
                            </Link>
                            <button
                              type="button"
                              className="shrink-0 text-[11.5px] text-faint-foreground hover:text-foreground"
                              onClick={() => setPreview(resource)}
                            >
                              Preview
                            </button>
                          </div>
                          <div className="truncate text-[12px] text-muted-foreground">
                            {resource.relative_path ? `${resource.relative_path}/` : ""}
                            {resource.original_filename}
                          </div>
                          {resource.matches?.length ? (
                            <div className="mt-1 grid gap-0.5">
                              {resource.matches.map((match) => (
                                <Link
                                  key={match.page}
                                  href={`/resources/${resource.id}?tab=text&page=${match.page}`}
                                  className="line-clamp-1 text-[12px] text-muted-foreground hover:text-foreground"
                                >
                                  <span className="mr-1 font-medium text-foreground">p. {match.page}</span>
                                  <Snippet text={match.snippet} />
                                </Link>
                              ))}
                            </div>
                          ) : null}
                          {resource.tags.length > 0 && (
                            <div className="mt-1 flex flex-wrap gap-1">
                              {resource.tags.map((tag) => (
                                <Badge key={tag.id} tone="outline">
                                  {tag.name}
                                </Badge>
                              ))}
                            </div>
                          )}
                        </div>
                      </div>
                    </TD>
                    <TD className="text-[12.5px]">
                      {resource.subject || resource.class_level ? (
                        <>
                          <div className="truncate">{resource.subject?.name ?? "—"}</div>
                          <div className="truncate text-muted-foreground">
                            {[resource.class_level?.name, resource.chapter?.name].filter(Boolean).join(" · ") || "—"}
                          </div>
                        </>
                      ) : (
                        <span className="text-faint-foreground">Unclassified</span>
                      )}
                    </TD>
                    <TD className="tabular text-muted-foreground">{resource.page_count ?? "—"}</TD>
                    <TD className="tabular text-[12.5px]">
                      {formatBytes(resource.size_bytes)}
                      {resource.optimized_size_bytes !== null && resource.optimized_size_bytes < resource.size_bytes && (
                        <div className="text-success">→ {formatBytes(resource.optimized_size_bytes)}</div>
                      )}
                    </TD>
                    <TD>
                      <StatusBadge status={resource.processing_status} />
                    </TD>
                    <TD>
                      <StatusBadge status={resource.ocr_status === "low_confidence" ? "low_confidence" : resource.text_status} />
                    </TD>
                    <TD className="text-[12.5px] text-muted-foreground" title={formatDate(resource.created_at, true)}>
                      {formatRelative(resource.created_at)}
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          ) : (
            <div className="grid grid-cols-2 gap-3 p-3 md:grid-cols-3 xl:grid-cols-5">
              {items.map((resource) => (
                <div
                  key={resource.id}
                  className={cn(
                    "group relative overflow-hidden rounded-lg border bg-background",
                    selected.has(resource.id) && "ring-2 ring-primary",
                  )}
                >
                  <button type="button" className="block w-full" onClick={() => setPreview(resource)}>
                    <Thumbnail
                      url={resource.thumbnail_url}
                      kind={resource.file_kind}
                      className="aspect-[3/4] w-full rounded-none border-0 border-b"
                    />
                  </button>
                  <div className="absolute top-2 left-2">
                    <Checkbox
                      checked={selected.has(resource.id)}
                      onCheckedChange={() => toggle(resource.id)}
                      aria-label={`Select ${resource.title}`}
                      className="bg-background/90"
                    />
                  </div>
                  <div className="p-2.5">
                    <Link href={`/resources/${resource.id}`} className="line-clamp-2 text-[12.5px] font-medium hover:underline">
                      {resource.title}
                    </Link>
                    <div className="mt-1.5 flex items-center justify-between gap-1">
                      <span className="truncate text-[11.5px] text-muted-foreground">
                        {resource.page_count ? `${resource.page_count} p · ` : ""}
                        {formatBytes(resource.size_bytes)}
                      </span>
                      <StatusBadge status={resource.processing_status} />
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
          {data && data.total > 0 && (
            <div className="flex items-center justify-between border-t">
              <div className="flex-1">
                <Pagination page={page} pageSize={pageSize} total={data.total} onPage={setPage} />
              </div>
              <Select
                value={String(pageSize)}
                onChange={(e) => setPageSize(Number(e.target.value))}
                className="mr-3 h-7 w-24 text-[12px]"
                aria-label="Page size"
              >
                <option value="25">25 / page</option>
                <option value="50">50 / page</option>
                <option value="100">100 / page</option>
              </Select>
            </div>
          )}
        </div>
      </PageBody>
      <ResourcePreview resource={preview} onOpenChange={(open) => !open && setPreview(null)} />
    </>
  );
}
