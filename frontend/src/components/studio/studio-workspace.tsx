"use client";

import { DownloadIcon, FileTextIcon, LayersIcon } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

import { apiUrl } from "@/lib/api/client";
import { useItems, usePage, useStudio } from "@/lib/api/queries";
import type { EntityType, ReviewItem, Section } from "@/lib/api/types";
import { downloadWithToast } from "@/lib/download";
import { humanize, pageRange } from "@/lib/format";
import { cn } from "@/lib/utils";

import { EmptyState, ErrorState, LoadingRows, PageHeader } from "../common/page";
import { StatusBadge } from "../common/status";
import { ItemCard } from "../review/item-card";
import { Button } from "../ui/button";
import { Input, Select } from "../ui/input";
import {
  Checkbox,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Progress,
  Tabs,
  TabsList,
  TabsTrigger,
} from "../ui/primitives";
import { AiStatusBanner } from "./ai-banner";
import { GeneratePanel, type Target } from "./generate-panel";

type View = { key: string; label: string; entity: EntityType; filter: Record<string, string> };

const VIEWS: View[] = [
  { key: "summary", label: "Summary", entity: "content", filter: { content_type: "chapter_summary" } },
  { key: "notes", label: "Notes", entity: "content", filter: { content_type: "study_notes" } },
  { key: "explanations", label: "Explanations", entity: "content", filter: { content_type: "topic_explanation" } },
  { key: "objectives", label: "Objectives", entity: "content", filter: { content_type: "learning_objectives" } },
  { key: "definitions", label: "Definitions", entity: "knowledge", filter: { kind: "definition" } },
  { key: "formulas", label: "Formulas", entity: "knowledge", filter: { kind: "formula" } },
  { key: "concepts", label: "Concepts", entity: "knowledge", filter: { kind: "concept,law,principle,key_term,example,misconception" } },
  { key: "revision", label: "Revision", entity: "content", filter: { content_type: "revision_notes" } },
  { key: "mcqs", label: "MCQs", entity: "mcq", filter: {} },
  { key: "flashcards", label: "Flashcards", entity: "flashcard", filter: {} },
];

function SectionText({ resourceId, section }: { resourceId: string; section: Section }) {
  const { data: page } = usePage(resourceId, section.start_page);
  return (
    <div className="grid gap-3">
      <div className="flex items-center justify-between text-[12.5px] text-muted-foreground">
        <span>
          {humanize(section.kind)} · {pageRange(section.start_page, section.end_page)} · detected from {humanize(section.source)}
        </span>
        <Link href={`/resources/${resourceId}?tab=text&page=${section.start_page}`} className="hover:text-foreground">
          Open text
        </Link>
      </div>
      <div className="text-layer max-h-[60vh] overflow-y-auto rounded-md border bg-surface p-4" dir="auto">
        {page ? page.best_text || "No text on this page." : "Loading…"}
      </div>
    </div>
  );
}

export function StudioWorkspace({ resourceId }: { resourceId: string }) {
  const { data, error, isLoading, refetch } = useStudio(resourceId);
  const [selected, setSelected] = useState<string[]>([]);
  const [useRange, setUseRange] = useState(false);
  const [range, setRange] = useState<{ start: number; end: number }>({ start: 1, end: 1 });
  const [view, setView] = useState<string>("overview");
  const [statusFilter, setStatusFilter] = useState("");
  const [sectionFilter, setSectionFilter] = useState<"selected" | "all">("selected");
  const current = VIEWS.find((v) => v.key === view);
  const focusSection = selected.length === 1 ? selected[0] : null;
  const itemFilter = {
    resource_id: resourceId,
    section_id: sectionFilter === "selected" && focusSection ? focusSection : undefined,
    status: statusFilter || undefined,
    page_size: 100,
    ...(current?.filter ?? {}),
  };
  const items = useItems<ReviewItem>(current?.entity ?? "mcq", itemFilter, !!current);

  const sections = useMemo(() => data?.sections ?? [], [data]);
  const pageCount = data?.resource.page_count ?? 1;
  const targets: Target[] = useRange ? [{ start_page: range.start, end_page: range.end }] : selected.map((id) => ({ section_id: id }));
  const activeJobs = (data?.jobs ?? []).filter((j) => j.status === "queued" || j.status === "running");

  if (error) return <ErrorState error={error} onRetry={() => refetch()} />;
  if (isLoading || !data) return <LoadingRows rows={10} className="p-6" />;

  const noText = data.resource.text_status !== "extracted" && data.resource.text_status !== "partial";
  const focus = sections.find((s) => s.id === focusSection) ?? null;
  const counts = data.counts;
  const countFor = (v: View) => {
    if (v.entity === "mcq")
      return Object.entries(counts.mcq ?? {})
        .filter(([k]) => !["flagged", "superseded"].includes(k))
        .reduce((a, [, n]) => a + n, 0);
    if (v.entity === "flashcard")
      return Object.entries(counts.flashcard ?? {})
        .filter(([k]) => !["flagged", "superseded"].includes(k))
        .reduce((a, [, n]) => a + n, 0);
    return null;
  };

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: "Content Studio", href: "/studio" }, { label: data.resource.title }]}
        title={data.resource.title}
        description={[data.resource.subject, data.resource.class_level, `${pageCount} pages`, `${sections.length} sections`]
          .filter(Boolean)
          .join(" · ")}
        actions={
          <>
            <Button variant="outline" asChild>
              <Link href={`/resources/${resourceId}`}>
                <FileTextIcon /> Resource
              </Link>
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline">
                  <DownloadIcon /> Export
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                <DropdownMenuLabel>Approved MCQs</DropdownMenuLabel>
                {[
                  ["csv", "CSV (Excel)"],
                  ["xlsx", "Excel workbook"],
                  ["json", "JSON"],
                  ["md", "Markdown"],
                  ["pdf", "PDF"],
                ].map(([fmt, label]) => (
                  <DropdownMenuItem
                    key={fmt}
                    onSelect={() =>
                      void downloadWithToast(apiUrl(`/resources/${resourceId}/export/mcqs`, { format: fmt, statuses: "approved" }))
                    }
                  >
                    {label}
                  </DropdownMenuItem>
                ))}
                <DropdownMenuSeparator />
                <DropdownMenuLabel>Approved learning content</DropdownMenuLabel>
                {[
                  ["md", "Markdown notes"],
                  ["json", "Structured JSON"],
                  ["pdf", "PDF"],
                ].map(([fmt, label]) => (
                  <DropdownMenuItem
                    key={fmt}
                    onSelect={() =>
                      void downloadWithToast(apiUrl(`/resources/${resourceId}/export/content`, { format: fmt, statuses: "approved" }))
                    }
                  >
                    {label}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        }
      />
      <div className="grid min-h-[calc(100vh-150px)] grid-cols-[280px_minmax(0,1fr)_320px]">
        <aside className="flex flex-col border-r">
          <div className="flex items-center justify-between border-b px-3 py-2">
            <span className="text-[12px] font-medium tracking-wide text-muted-foreground uppercase">Structure</span>
            <Link href={`/resources/${resourceId}?tab=structure`} className="text-[12px] text-muted-foreground hover:text-foreground">
              Edit
            </Link>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-1.5" style={{ maxHeight: "calc(100vh - 250px)" }}>
            {sections.length === 0 ? (
              <p className="p-3 text-[12.5px] text-muted-foreground">
                No sections detected. Use a page range below, or add sections in the resource’s Structure tab.
              </p>
            ) : (
              sections.map((section) => {
                const checked = selected.includes(section.id);
                const total =
                  (section.counts.content ?? 0) +
                  (section.counts.mcqs ?? 0) +
                  (section.counts.flashcards ?? 0) +
                  (section.counts.knowledge ?? 0);
                return (
                  <div
                    key={section.id}
                    className={cn(
                      "flex items-start gap-2 rounded-md py-1.5 pr-2 text-[12.5px] hover:bg-accent",
                      checked && !useRange && "bg-primary-soft hover:bg-primary-soft",
                    )}
                    style={{ paddingLeft: `${8 + (section.level - 1) * 14}px` }}
                  >
                    <Checkbox
                      checked={checked}
                      disabled={useRange}
                      onCheckedChange={(value) =>
                        setSelected((cur) => (value ? [...cur, section.id] : cur.filter((id) => id !== section.id)))
                      }
                      className="mt-0.5"
                      aria-label={`Select ${section.title}`}
                    />
                    <button
                      type="button"
                      className="min-w-0 flex-1 text-left"
                      onClick={() => {
                        setSelected([section.id]);
                        setUseRange(false);
                      }}
                    >
                      <div className={cn("truncate", section.level === 1 ? "font-semibold" : "font-medium")}>{section.title}</div>
                      <div className="text-[11.5px] text-muted-foreground">
                        {pageRange(section.start_page, section.end_page)}
                        {total ? ` · ${total} items` : ""}
                      </div>
                    </button>
                  </div>
                );
              })
            )}
          </div>
          <div className="grid gap-2 border-t p-3">
            <label className="flex items-center gap-2 text-[12.5px]">
              <Checkbox checked={useRange} onCheckedChange={setUseRange} />
              Use a page range instead
            </label>
            {useRange && (
              <div className="flex items-center gap-2 text-[12.5px]">
                <Input
                  type="number"
                  min={1}
                  max={pageCount}
                  value={range.start}
                  onChange={(e) => setRange({ ...range, start: Math.max(1, Number(e.target.value)) })}
                  className="h-7"
                />
                to
                <Input
                  type="number"
                  min={range.start}
                  max={pageCount}
                  value={range.end}
                  onChange={(e) => setRange({ ...range, end: Math.min(pageCount, Math.max(range.start, Number(e.target.value))) })}
                  className="h-7"
                />
              </div>
            )}
            {!useRange && sections.length > 0 && (
              <div className="flex gap-3 text-[12px]">
                <button
                  type="button"
                  className="text-muted-foreground hover:text-foreground"
                  onClick={() => setSelected(sections.filter((s) => s.level === 1).map((s) => s.id))}
                >
                  All chapters
                </button>
                <button type="button" className="text-muted-foreground hover:text-foreground" onClick={() => setSelected([])}>
                  Clear
                </button>
              </div>
            )}
          </div>
        </aside>

        <main className="min-w-0">
          <div className="grid gap-3 px-5 pt-4">
            <AiStatusBanner ai={data.ai} />
            {noText && (
              <EmptyState
                compact
                title="No extracted text yet"
                description="Content can be generated once processing has extracted text from this resource."
              />
            )}
            {activeJobs.map((job) => (
              <div key={job.id} className="flex items-center gap-3 rounded-md border bg-info-soft px-3 py-2 text-[12.5px] text-[#1d3f8f]">
                <StatusBadge status={job.status} />
                <span className="truncate font-medium">{job.title}</span>
                <Progress value={job.progress} className="max-w-48 bg-white/70" />
                <span className="truncate">{job.progress_message}</span>
              </div>
            ))}
          </div>
          <Tabs value={view} onValueChange={setView}>
            <TabsList className="overflow-x-auto px-5">
              <TabsTrigger value="overview">
                <LayersIcon /> Section
              </TabsTrigger>
              {VIEWS.map((v) => (
                <TabsTrigger key={v.key} value={v.key}>
                  {v.label}
                  {countFor(v) ? <span className="tabular text-[11px] text-faint-foreground">{countFor(v)}</span> : null}
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
          <div className="grid gap-3 px-5 py-4">
            {view === "overview" ? (
              focus ? (
                <SectionText resourceId={resourceId} section={focus} />
              ) : (
                <EmptyState
                  compact
                  icon={LayersIcon}
                  title="Select a section"
                  description="Click a section in the structure list to preview its text, or tick several to generate content for all of them."
                />
              )
            ) : (
              <>
                <div className="flex items-center gap-2">
                  <Select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="h-7 w-40 text-[12.5px]">
                    <option value="">All statuses</option>
                    <option value="needs_review,generated">Needs review</option>
                    <option value="approved,exported">Approved</option>
                    <option value="rejected">Rejected</option>
                    <option value="superseded">Superseded</option>
                  </Select>
                  {focusSection && (
                    <Select
                      value={sectionFilter}
                      onChange={(e) => setSectionFilter(e.target.value as "selected" | "all")}
                      className="h-7 w-44 text-[12.5px]"
                    >
                      <option value="selected">Selected section only</option>
                      <option value="all">Whole resource</option>
                    </Select>
                  )}
                  <span className="ml-auto text-[12px] text-muted-foreground">
                    {items.data ? `${items.data.total} item${items.data.total === 1 ? "" : "s"}` : ""}
                  </span>
                </div>
                {items.isLoading ? (
                  <LoadingRows rows={4} />
                ) : !items.data || items.data.items.length === 0 ? (
                  <EmptyState
                    compact
                    title={`No ${current?.label.toLowerCase()} yet`}
                    description="Select sections and use the Generate panel on the right."
                  />
                ) : (
                  items.data.items.map((item) => <ItemCard key={item.id} item={item} compact />)
                )}
              </>
            )}
          </div>
        </main>

        <aside className="border-l">
          <div className="border-b px-4 py-2 text-[12px] font-medium tracking-wide text-muted-foreground uppercase">Generate</div>
          <GeneratePanel
            resourceId={resourceId}
            targets={targets}
            sections={sections}
            pageCount={pageCount}
            disabled={!data.ai.configured || noText}
          />
        </aside>
      </div>
    </>
  );
}
