"use client";

import { ListTreeIcon, PencilIcon, PlusIcon, RefreshCwIcon, SparklesIcon, Trash2Icon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { api } from "@/lib/api/client";
import { useApiMutation, useSections, useTaxonomy } from "@/lib/api/queries";
import type { ResourceDetail, Section } from "@/lib/api/types";
import { humanize, pageRange } from "@/lib/format";
import { cn } from "@/lib/utils";

import { EmptyState, LoadingRows, Notice, PageBody, Panel } from "../common/page";
import { ChapterSelect, TopicSelect } from "../taxonomy/selects";
import { Badge } from "../ui/badge";
import { Button } from "../ui/button";
import { ConfirmDialog, Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from "../ui/dialog";
import { Field, Input, Select } from "../ui/input";
import { Switch, Tooltip } from "../ui/primitives";

type Draft = { title: string; kind: Section["kind"]; level: number; start_page: number; end_page: number; number: string };

const SOURCE_LABELS: Record<Section["source"], string> = {
  pdf_outline: "PDF bookmarks",
  heuristic: "Layout analysis",
  document_styles: "Document headings",
  ai: "AI",
  manual: "Edited",
};

function SectionDialog({
  resourceId,
  pageCount,
  section,
  open,
  onOpenChange,
}: {
  resourceId: string;
  pageCount: number;
  section: Section | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [draft, setDraft] = useState<Draft>(() =>
    section
      ? {
          title: section.title,
          kind: section.kind,
          level: section.level,
          start_page: section.start_page,
          end_page: section.end_page,
          number: section.number ?? "",
        }
      : { title: "", kind: "section", level: 1, start_page: 1, end_page: pageCount || 1, number: "" },
  );
  const save = useApiMutation(
    () =>
      section
        ? api.patch(`/resources/${resourceId}/sections/${section.id}`, { ...draft, number: draft.number || null })
        : api.post(`/resources/${resourceId}/sections`, { ...draft, number: draft.number || null }),
    {
      onSuccess: () => {
        toast.success(section ? "Section updated" : "Section added");
        onOpenChange(false);
      },
    },
  );
  const invalid = !draft.title.trim() || draft.end_page < draft.start_page || (pageCount > 0 && draft.end_page > pageCount);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="sm">
        <DialogHeader
          title={section ? "Edit section" : "Add section"}
          description="Edited sections are kept when structure is detected again."
        />
        <DialogBody className="grid gap-3">
          <Field label="Title">
            <Input value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} autoFocus />
          </Field>
          <div className="grid grid-cols-3 gap-3">
            <Field label="Kind">
              <Select value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value as Section["kind"] })}>
                <option value="chapter">Chapter</option>
                <option value="section">Section</option>
                <option value="subsection">Subsection</option>
                <option value="topic">Topic</option>
              </Select>
            </Field>
            <Field label="Level">
              <Select value={draft.level} onChange={(e) => setDraft({ ...draft, level: Number(e.target.value) })}>
                {[1, 2, 3, 4].map((l) => (
                  <option key={l} value={l}>
                    {l}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Number">
              <Input value={draft.number} onChange={(e) => setDraft({ ...draft, number: e.target.value })} placeholder="3.2" />
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Start page">
              <Input
                type="number"
                min={1}
                max={pageCount || undefined}
                value={draft.start_page}
                onChange={(e) => setDraft({ ...draft, start_page: Number(e.target.value) })}
              />
            </Field>
            <Field label="End page" error={draft.end_page < draft.start_page ? "Must be after the start page" : undefined}>
              <Input
                type="number"
                min={1}
                max={pageCount || undefined}
                value={draft.end_page}
                onChange={(e) => setDraft({ ...draft, end_page: Number(e.target.value) })}
              />
            </Field>
          </div>
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={() => save.mutate(undefined)} disabled={invalid || save.isPending}>
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function LinkDialog({
  resourceId,
  section,
  open,
  onOpenChange,
}: {
  resourceId: string;
  section: Section;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [chapterId, setChapterId] = useState(section.taxonomy_chapter_id ?? "");
  const [topicId, setTopicId] = useState(section.taxonomy_topic_id ?? "");
  const save = useApiMutation(
    () =>
      api.patch(`/resources/${resourceId}/sections/${section.id}`, {
        taxonomy_chapter_id: chapterId || null,
        taxonomy_topic_id: topicId || null,
      }),
    {
      onSuccess: () => {
        toast.success("Curriculum link saved");
        onOpenChange(false);
      },
    },
  );
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="sm">
        <DialogHeader
          title="Link to curriculum"
          description={`Map “${section.title}” to a chapter and topic in your taxonomy. Chapter exports include linked sections.`}
        />
        <DialogBody className="grid gap-3">
          <Field label="Chapter">
            <ChapterSelect
              value={chapterId}
              onChange={(v) => {
                setChapterId(v);
                setTopicId("");
              }}
              placeholder="Not linked"
            />
          </Field>
          <Field label="Topic">
            <TopicSelect value={topicId} chapterId={chapterId || null} onChange={setTopicId} placeholder="Not linked" />
          </Field>
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={() => save.mutate(undefined)} disabled={save.isPending}>
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function StructureTab({ resource }: { resource: ResourceDetail }) {
  const { data, isLoading } = useSections(resource.id);
  const { data: taxonomy } = useTaxonomy();
  const [editing, setEditing] = useState<Section | null>(null);
  const [adding, setAdding] = useState(false);
  const [linking, setLinking] = useState<Section | null>(null);
  const [deleting, setDeleting] = useState<Section | null>(null);
  const [redetect, setRedetect] = useState(false);
  const [replaceManual, setReplaceManual] = useState(false);
  const detect = useApiMutation(() => api.post(`/resources/${resource.id}/sections/detect`, { replace_manual: replaceManual }), {
    onSuccess: () => {
      toast.success("Structure detection queued");
      setRedetect(false);
    },
  });
  const remove = useApiMutation((id: string) => api.delete(`/resources/${resource.id}/sections/${id}`), {
    onSuccess: () => {
      toast.success("Section removed");
      setDeleting(null);
    },
  });

  const sections = data?.items ?? [];
  const pageCount = data?.page_count ?? resource.page_count ?? 0;
  const chapterName = (id: string | null) => taxonomy?.chapters.find((c) => c.id === id)?.title;
  const topicName = (id: string | null) => taxonomy?.topics.find((t) => t.id === id)?.title;
  const fallback = sections.length === 1 && sections[0].confidence !== null && sections[0].confidence < 0.3;

  return (
    <PageBody className="grid gap-4">
      <Panel
        title="Document structure"
        description="Chapters, sections and topics detected in this document, with page ranges. Content generation works on these units."
        actions={
          <>
            <Button size="sm" variant="outline" onClick={() => setRedetect(true)}>
              <RefreshCwIcon /> Detect again
            </Button>
            <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
              <PlusIcon /> Add section
            </Button>
            <Button size="sm" asChild>
              <Link href={`/studio/${resource.id}`}>
                <SparklesIcon /> Generate content
              </Link>
            </Button>
          </>
        }
      >
        {isLoading ? (
          <LoadingRows />
        ) : sections.length === 0 ? (
          <EmptyState
            icon={ListTreeIcon}
            title="No structure yet"
            description="Structure is detected after text extraction. You can also add sections manually."
          />
        ) : (
          <>
            {fallback && (
              <div className="p-3">
                <Notice tone="info" title="No headings were detected">
                  The whole document is treated as one section. Add sections manually or detect again after correcting the text.
                </Notice>
              </div>
            )}
            <ul className="divide-y">
              {sections.map((section) => {
                const counts = section.counts;
                const totalItems = (counts.content ?? 0) + (counts.mcqs ?? 0) + (counts.flashcards ?? 0) + (counts.knowledge ?? 0);
                return (
                  <li
                    key={section.id}
                    className="group flex items-center gap-3 py-2 pr-3"
                    style={{ paddingLeft: `${12 + (section.level - 1) * 22}px` }}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className={cn("truncate text-[13px]", section.level === 1 ? "font-semibold" : "font-medium")}>
                          {section.title}
                        </span>
                        <Badge tone="neutral">{humanize(section.kind)}</Badge>
                        <Tooltip
                          content={
                            section.confidence !== null ? `Detection confidence ${Math.round(section.confidence * 100)}%` : undefined
                          }
                        >
                          <span className="text-[11.5px] text-faint-foreground">{SOURCE_LABELS[section.source]}</span>
                        </Tooltip>
                      </div>
                      <div className="mt-0.5 flex flex-wrap items-center gap-x-3 text-[12px] text-muted-foreground">
                        <Link
                          href={`/resources/${resource.id}?tab=text&page=${section.start_page}`}
                          className="tabular hover:text-foreground"
                        >
                          {pageRange(section.start_page, section.end_page)}
                        </Link>
                        {section.taxonomy_chapter_id && (
                          <span>
                            Curriculum: {chapterName(section.taxonomy_chapter_id)}
                            {section.taxonomy_topic_id ? ` › ${topicName(section.taxonomy_topic_id)}` : ""}
                          </span>
                        )}
                        {totalItems > 0 && (
                          <span>
                            {counts.content ? `${counts.content} content · ` : ""}
                            {counts.mcqs ? `${counts.mcqs} MCQs · ` : ""}
                            {counts.flashcards ? `${counts.flashcards} cards · ` : ""}
                            {counts.knowledge ? `${counts.knowledge} items` : ""}
                          </span>
                        )}
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-0.5 opacity-60 group-hover:opacity-100">
                      <Button size="sm" variant="ghost" onClick={() => setLinking(section)}>
                        Link
                      </Button>
                      <Tooltip content="Edit">
                        <Button size="icon-sm" variant="ghost" onClick={() => setEditing(section)} aria-label="Edit section">
                          <PencilIcon />
                        </Button>
                      </Tooltip>
                      <Tooltip content="Remove">
                        <Button size="icon-sm" variant="ghost" onClick={() => setDeleting(section)} aria-label="Remove section">
                          <Trash2Icon />
                        </Button>
                      </Tooltip>
                    </div>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </Panel>
      {(adding || editing) && (
        <SectionDialog
          key={editing?.id ?? "new"}
          resourceId={resource.id}
          pageCount={pageCount}
          section={editing}
          open
          onOpenChange={(open) => {
            if (!open) {
              setAdding(false);
              setEditing(null);
            }
          }}
        />
      )}
      {linking && (
        <LinkDialog key={linking.id} resourceId={resource.id} section={linking} open onOpenChange={(open) => !open && setLinking(null)} />
      )}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title="Remove this section?"
        description="Generated content linked to it is kept and remains traceable to its pages."
        confirmLabel="Remove"
        destructive
        onConfirm={() => deleting && remove.mutate(deleting.id)}
        pending={remove.isPending}
      />
      <ConfirmDialog
        open={redetect}
        onOpenChange={setRedetect}
        title="Detect structure again?"
        description="Automatic sections are replaced. Existing generated content keeps its links and page references."
        confirmLabel="Detect"
        onConfirm={() => detect.mutate(undefined)}
        pending={detect.isPending}
      >
        <label className="mt-3 flex items-center justify-between gap-3 text-[13px]">
          Also replace sections you edited manually
          <Switch checked={replaceManual} onCheckedChange={setReplaceManual} />
        </label>
      </ConfirmDialog>
    </PageBody>
  );
}
