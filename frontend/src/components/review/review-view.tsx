"use client";

import {
  CheckIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  LayoutListIcon,
  ListChecksIcon,
  RotateCcwIcon,
  ScanEyeIcon,
  SearchIcon,
  XIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { api } from "@/lib/api/client";
import { useApiMutation, useItem, useItems, useResource, useReviewSummary } from "@/lib/api/queries";
import type { EntityType, ReviewItem } from "@/lib/api/types";
import { useHotkeys } from "@/lib/hotkeys";
import { cn } from "@/lib/utils";

import { EmptyState, ErrorState, LoadingRows, PageBody, PageHeader, Pagination, Panel } from "../common/page";
import { ResourcePicker } from "../common/resource-picker";
import { Badge } from "../ui/badge";
import { Button } from "../ui/button";
import { Input, Select } from "../ui/input";
import { Checkbox, Kbd, Segmented, Tabs, TabsList, TabsTrigger } from "../ui/primitives";
import { ItemCard } from "./item-card";
import { SourcePanel } from "./source-viewer";

const PAGE_SIZE = 20;

const TYPES: { value: EntityType; label: string }[] = [
  { value: "content", label: "Learning content" },
  { value: "knowledge", label: "Definitions & formulas" },
  { value: "mcq", label: "MCQs" },
  { value: "flashcard", label: "Flashcards" },
];

const STATUSES = [
  { value: "needs_review,generated", label: "Needs review" },
  { value: "approved", label: "Approved" },
  { value: "exported", label: "Exported" },
  { value: "rejected", label: "Rejected" },
  { value: "draft", label: "Draft" },
  { value: "superseded", label: "Superseded" },
  { value: "all", label: "All current items" },
];

const CONTENT_TYPES = [
  ["chapter_summary", "Chapter summaries"],
  ["study_notes", "Study notes"],
  ["topic_explanation", "Topic explanations"],
  ["learning_objectives", "Learning objectives"],
  ["revision_notes", "Revision notes"],
];

const KNOWLEDGE_KINDS = [
  ["definition", "Definitions"],
  ["formula", "Formulas"],
  ["concept", "Concepts"],
  ["law,principle", "Laws & principles"],
  ["key_term", "Key terms"],
  ["example", "Examples"],
  ["misconception", "Misconceptions"],
];

const QUESTION_TYPES = ["conceptual", "recall", "numerical", "application", "analytical", "assertion_reason"];

function isEntityType(value: string | null): value is EntityType {
  return value === "content" || value === "knowledge" || value === "mcq" || value === "flashcard";
}

function useUrlState() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const set = (changes: Record<string, string | null>, keepPage = false) => {
    const next = new URLSearchParams(params.toString());
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    if (!keepPage) next.delete("page");
    const query = next.toString();
    router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
  };
  return { params, set };
}

function ShortcutHints() {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-muted-foreground">
      <span>
        <Kbd>A</Kbd> approve
      </span>
      <span>
        <Kbd>R</Kbd> reject
      </span>
      <span>
        <Kbd>E</Kbd> edit
      </span>
      <span>
        <Kbd>F</Kbd> flag
      </span>
      <span>
        <Kbd>S</Kbd> source
      </span>
      <span>
        <Kbd>J</Kbd>/<Kbd>K</Kbd> next / previous
      </span>
    </div>
  );
}

function FocusReview({
  type,
  items,
  total,
  page,
  onPage,
  linkedId,
}: {
  type: EntityType;
  items: ReviewItem[];
  total: number;
  page: number;
  onPage: (page: number) => void;
  linkedId: string | null;
}) {
  const [currentId, setCurrentId] = useState<string | null>(linkedId);
  const linkedOutsideList = !!linkedId && !items.some((i) => i.id === linkedId);
  const linked = useItem<ReviewItem>(type, linkedOutsideList ? linkedId : null);
  const index = items.findIndex((i) => i.id === currentId);
  const current: ReviewItem | null =
    index >= 0 ? items[index] : linked.data && linked.data.id === currentId ? linked.data : (items[0] ?? null);
  const position = index >= 0 ? index : current && items[0]?.id === current.id ? 0 : -1;

  const move = (delta: number) => {
    const target = position + delta;
    if (target >= 0 && target < items.length) {
      setCurrentId(items[target].id);
    } else if (delta > 0 && page * PAGE_SIZE < total) {
      setCurrentId(null);
      onPage(page + 1);
    } else if (delta < 0 && page > 1) {
      setCurrentId(null);
      onPage(page - 1);
    }
  };

  // After approving or rejecting, continue with the next item. At the end of the page, return to
  // the first item: reviewed items leave the "Needs review" queue, so the page refills itself.
  const advance = () => {
    const next = items[position + 1];
    setCurrentId(next ? next.id : null);
  };

  useHotkeys({ j: () => move(1), arrowright: () => move(1), k: () => move(-1), arrowleft: () => move(-1) });

  if (linkedOutsideList && currentId === linkedId && linked.isLoading) return <LoadingRows rows={6} />;
  if (!current) {
    return (
      <div className="rounded-lg border bg-background">
        <EmptyState icon={CheckIcon} title="All done here" description="No more items match the current filters." />
      </div>
    );
  }
  const absolute = position >= 0 ? (page - 1) * PAGE_SIZE + position + 1 : null;

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Button
            size="icon-sm"
            variant="outline"
            onClick={() => move(-1)}
            disabled={position <= 0 && page <= 1}
            aria-label="Previous item"
          >
            <ChevronLeftIcon />
          </Button>
          <span className="tabular text-[13px] font-medium">{absolute ? `Item ${absolute} of ${total}` : "Linked item"}</span>
          <Button
            size="icon-sm"
            variant="outline"
            onClick={() => move(1)}
            disabled={position >= items.length - 1 && page * PAGE_SIZE >= total}
            aria-label="Next item"
          >
            <ChevronRightIcon />
          </Button>
        </div>
        <ShortcutHints />
      </div>
      <div className="grid items-start gap-4 xl:grid-cols-2">
        <ItemCard
          key={current.id}
          item={current}
          showResource
          shortcuts
          onStatusChange={(status) => status !== "needs_review" && advance()}
        />
        <Panel title="Source" description="Cited pages with the quoted evidence highlighted" className="xl:sticky xl:top-4">
          <SourcePanel key={current.id} resourceId={current.resource_id} pages={current.source_pages} quote={current.source_quote} />
        </Panel>
      </div>
    </div>
  );
}

export function ReviewView() {
  const { params, set } = useUrlState();
  const summary = useReviewSummary();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [search, setSearch] = useState(params.get("q") ?? "");

  const pendingOf = (t: EntityType) => (summary.data?.[t]?.needs_review ?? 0) + (summary.data?.[t]?.generated ?? 0);
  const typeParam = params.get("type");
  const explicitType = isEntityType(typeParam) ? typeParam : null;
  const type: EntityType = explicitType ?? TYPES.find((t) => pendingOf(t.value) > 0)?.value ?? "content";
  const status = params.get("status") ?? "needs_review,generated";
  const linkedId = params.get("item");
  const mode = params.get("mode") === "focus" || linkedId ? "focus" : "list";
  const page = Number(params.get("page") ?? "1") || 1;
  const resourceId = params.get("resource_id");
  const q = params.get("q") ?? "";

  useEffect(() => {
    const handle = setTimeout(() => {
      if (q !== search.trim()) set({ q: search.trim() || null, item: null });
    }, 300);
    return () => clearTimeout(handle);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  const filters = {
    status: status === "all" ? undefined : status,
    flagged: params.get("flagged") === "true" ? true : undefined,
    resource_id: resourceId ?? undefined,
    content_type: type === "content" ? (params.get("content_type") ?? undefined) : undefined,
    kind: type === "knowledge" ? (params.get("kind") ?? undefined) : undefined,
    difficulty: type === "mcq" || type === "flashcard" ? (params.get("difficulty") ?? undefined) : undefined,
    question_type: type === "mcq" ? (params.get("question_type") ?? undefined) : undefined,
    q: q || undefined,
    sort: params.get("sort") ?? "newest",
    page,
    page_size: PAGE_SIZE,
  };
  const ready = !!explicitType || !summary.isLoading;
  const { data, error, isLoading, isFetching, refetch } = useItems<ReviewItem>(type, filters, ready);
  const { data: resource } = useResource(resourceId ?? "");
  const items = data?.items ?? [];

  const bulk = useApiMutation(
    (body: { status: "approved" | "rejected" | "needs_review" }) =>
      api.post<{ updated: number; errors: { message: string }[] }>("/review/bulk", {
        items: [...selected].map((id) => ({ entity_type: type, id })),
        status: body.status,
      }),
    {
      onSuccess: (result) => {
        if (result.errors.length)
          toast.warning(`${result.updated} updated, ${result.errors.length} not changed: ${result.errors[0].message}`);
        else toast.success(`${result.updated} item${result.updated === 1 ? "" : "s"} updated`);
        setSelected(new Set());
      },
    },
  );

  const changeType = (value: string) => {
    setSelected(new Set());
    set({ type: value, content_type: null, kind: null, difficulty: null, question_type: null, item: null, sort: null });
  };
  const allSelected = items.length > 0 && items.every((i) => selected.has(i.id));
  const clean = items.filter((i) => !(i.quality.issues ?? []).some((issue) => issue.severity === "error") && !i.flagged);
  const reviewable = (i: ReviewItem) => i.status !== "superseded";

  return (
    <>
      <PageHeader
        title="Generated Content"
        description="Review everything the AI produced against its source pages. Approve, edit, reject or flag items; only approved items are exported by default."
        actions={
          <>
            <Segmented
              value={mode}
              onChange={(value) => set({ mode: value === "focus" ? "focus" : null, item: null }, true)}
              options={[
                {
                  value: "list",
                  label: (
                    <>
                      <LayoutListIcon /> List
                    </>
                  ),
                },
                {
                  value: "focus",
                  label: (
                    <>
                      <ScanEyeIcon /> One at a time
                    </>
                  ),
                },
              ]}
            />
            <Button variant="outline" asChild>
              <Link href="/exports">Export approved</Link>
            </Button>
          </>
        }
      />
      <Tabs value={type} onValueChange={changeType}>
        <TabsList className="px-6">
          {TYPES.map((t) => (
            <TabsTrigger key={t.value} value={t.value} data-testid={`type-${t.value}`}>
              {t.label}
              {pendingOf(t.value) > 0 && <Badge tone="warning">{pendingOf(t.value)}</Badge>}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>
      <PageBody className="grid gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[220px] flex-1">
            <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-faint-foreground" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search text…"
              className="pl-8"
              aria-label="Search"
            />
          </div>
          <Select value={status} onChange={(e) => set({ status: e.target.value, item: null })} className="w-40" aria-label="Status">
            {STATUSES.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </Select>
          {type === "content" && (
            <Select
              value={params.get("content_type") ?? ""}
              onChange={(e) => set({ content_type: e.target.value || null })}
              className="w-44"
              aria-label="Content type"
            >
              <option value="">All content types</option>
              {CONTENT_TYPES.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </Select>
          )}
          {type === "knowledge" && (
            <Select
              value={params.get("kind") ?? ""}
              onChange={(e) => set({ kind: e.target.value || null })}
              className="w-44"
              aria-label="Kind"
            >
              <option value="">All kinds</option>
              {KNOWLEDGE_KINDS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </Select>
          )}
          {(type === "mcq" || type === "flashcard") && (
            <Select
              value={params.get("difficulty") ?? ""}
              onChange={(e) => set({ difficulty: e.target.value || null })}
              className="w-36"
              aria-label="Difficulty"
            >
              <option value="">Any difficulty</option>
              <option value="easy">Easy</option>
              <option value="medium">Medium</option>
              <option value="hard">Hard</option>
            </Select>
          )}
          {type === "mcq" && (
            <Select
              value={params.get("question_type") ?? ""}
              onChange={(e) => set({ question_type: e.target.value || null })}
              className="w-40"
              aria-label="Question type"
            >
              <option value="">Any question type</option>
              {QUESTION_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t.replace("_", " / ")}
                </option>
              ))}
            </Select>
          )}
          <ResourcePicker
            value={resourceId ? [resourceId] : []}
            onChange={(ids) => set({ resource_id: ids[0] ?? null, item: null })}
            labels={resourceId && resource ? { [resourceId]: resource.title } : undefined}
            placeholder="All resources"
            className="w-56"
          />
          <label className="flex items-center gap-2 text-[13px]">
            <Checkbox
              checked={params.get("flagged") === "true"}
              onCheckedChange={(checked) => set({ flagged: checked ? "true" : null, item: null })}
            />
            Flagged only
          </label>
          <Select value={params.get("sort") ?? "newest"} onChange={(e) => set({ sort: e.target.value })} className="w-40" aria-label="Sort">
            <option value="newest">Newest first</option>
            <option value="oldest">Oldest first</option>
            {type === "mcq" && <option value="quality">Lowest quality first</option>}
          </Select>
        </div>

        {mode === "list" && selected.size > 0 && (
          <div
            className="flex flex-wrap items-center gap-2 rounded-lg border border-primary/30 bg-primary-soft px-3 py-1.5 text-[13px]"
            data-testid="review-bulk-bar"
          >
            <span className="font-medium text-primary">{selected.size} selected</span>
            <div className="mx-1 h-4 w-px bg-primary/20" />
            <Button size="sm" onClick={() => bulk.mutate({ status: "approved" })} disabled={bulk.isPending}>
              <CheckIcon /> Approve
            </Button>
            <Button size="sm" variant="outline" onClick={() => bulk.mutate({ status: "rejected" })} disabled={bulk.isPending}>
              <XIcon /> Reject
            </Button>
            <Button size="sm" variant="ghost" onClick={() => bulk.mutate({ status: "needs_review" })} disabled={bulk.isPending}>
              <RotateCcwIcon /> Back to review
            </Button>
            <Button size="icon-sm" variant="ghost" className="ml-auto" onClick={() => setSelected(new Set())} aria-label="Clear selection">
              <XIcon />
            </Button>
          </div>
        )}

        {error ? (
          <ErrorState error={error} onRetry={() => refetch()} />
        ) : isLoading || !data ? (
          <LoadingRows rows={6} />
        ) : items.length === 0 && !(mode === "focus" && linkedId) ? (
          <div className="rounded-lg border bg-background">
            {data.total > 0 && page > 1 ? (
              <EmptyState
                icon={ListChecksIcon}
                title="This page is empty now"
                description="Reviewed items left the list, so the remaining items moved to earlier pages."
                action={
                  <Button size="sm" variant="outline" onClick={() => set({ page: null })}>
                    Go to the first page
                  </Button>
                }
              />
            ) : status === "needs_review,generated" && !q && !resourceId ? (
              <EmptyState
                icon={ListChecksIcon}
                title="Nothing is waiting for review"
                description="Generate summaries, notes, definitions, formulas, flashcards or MCQs in the Content Studio. New items arrive here as Needs review."
                action={
                  <Button asChild size="sm">
                    <Link href="/studio">Open Content Studio</Link>
                  </Button>
                }
              />
            ) : (
              <EmptyState icon={SearchIcon} title="No matching items" description="Try another status, type or search." />
            )}
          </div>
        ) : mode === "focus" ? (
          <FocusReview
            key={`${type}-${linkedId ?? ""}`}
            type={type}
            items={items}
            total={data.total}
            page={page}
            onPage={(value) => set({ page: String(value) }, true)}
            linkedId={linkedId}
          />
        ) : (
          <div className={cn("grid gap-3 transition-opacity", isFetching && "opacity-80")}>
            <div className="flex items-center gap-3 text-[12.5px] text-muted-foreground">
              <label className="flex items-center gap-2">
                <Checkbox
                  checked={allSelected ? true : selected.size > 0 ? "indeterminate" : false}
                  onCheckedChange={(checked) => setSelected(checked ? new Set(items.filter(reviewable).map((i) => i.id)) : new Set())}
                  aria-label="Select all on this page"
                />
                Select page
              </label>
              {clean.length > 0 && clean.length < items.length && (
                <button
                  type="button"
                  className="hover:text-foreground"
                  onClick={() => setSelected(new Set(clean.filter(reviewable).map((i) => i.id)))}
                >
                  Select items without errors or flags ({clean.length})
                </button>
              )}
              <span className="ml-auto tabular">{data.total.toLocaleString("en")} items</span>
            </div>
            {items.map((item) => (
              <ItemCard
                key={item.id}
                item={item}
                compact
                showResource={!resourceId}
                selectable={reviewable(item)}
                selected={selected.has(item.id)}
                onSelect={(checked) =>
                  setSelected((current) => {
                    const next = new Set(current);
                    if (checked) next.add(item.id);
                    else next.delete(item.id);
                    return next;
                  })
                }
              />
            ))}
            <div className="rounded-lg border bg-background">
              <Pagination page={page} pageSize={PAGE_SIZE} total={data.total} onPage={(value) => set({ page: String(value) }, true)} />
            </div>
          </div>
        )}
      </PageBody>
    </>
  );
}
