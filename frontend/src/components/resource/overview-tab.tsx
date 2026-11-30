"use client";

import { CheckIcon, PencilIcon, SparklesIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { api } from "@/lib/api/client";
import { useApiMutation } from "@/lib/api/queries";
import type { ResourceDetail, Suggestion } from "@/lib/api/types";
import { formatBytes, formatDate, formatPercent, humanize } from "@/lib/format";

import { KeyValue, Notice, PageBody, Panel } from "../common/page";
import { StatusBadge } from "../common/status";
import { StageTimeline } from "../jobs/job-detail";
import { ChapterSelect, ClassSelect, ResourceTypeSelect, SubjectSelect, TagPicker, TopicSelect } from "../taxonomy/selects";
import { Badge } from "../ui/badge";
import { Button } from "../ui/button";
import { Field, Input, Textarea } from "../ui/input";

type Edit = {
  title: string;
  description: string;
  class_id: string;
  subject_id: string;
  chapter_id: string;
  resource_type_id: string;
  tag_ids: string[];
  topic_ids: string[];
};

function SuggestionRow({
  label,
  field,
  suggestion,
  source,
  resourceId,
}: {
  label: string;
  field: string;
  suggestion?: Suggestion;
  source: "heuristic" | "ai";
  resourceId: string;
}) {
  const apply = useApiMutation(() => api.post(`/resources/${resourceId}/apply-suggestion`, { field, source }), {
    onSuccess: () => toast.success(`${label} applied`),
  });
  if (!suggestion) return null;
  return (
    <div className="flex items-center justify-between gap-3 py-1.5 text-[13px]">
      <div className="min-w-0">
        <span className="text-muted-foreground">{label}: </span>
        <span className="font-medium">{suggestion.value}</span>
        {suggestion.confidence !== undefined && (
          <span className="ml-1.5 text-[12px] text-faint-foreground">{formatPercent(suggestion.confidence * 100)} confidence</span>
        )}
        {suggestion.evidence && suggestion.evidence.length > 0 && (
          <div className="truncate text-[12px] text-muted-foreground">Evidence: {suggestion.evidence.slice(0, 5).join(", ")}</div>
        )}
      </div>
      {field === "title" || suggestion.match_id ? (
        <Button size="sm" variant="outline" onClick={() => apply.mutate(undefined)} disabled={apply.isPending}>
          <CheckIcon /> Apply
        </Button>
      ) : (
        <span className="shrink-0 text-[12px] text-faint-foreground">Not in taxonomy</span>
      )}
    </div>
  );
}

export function OverviewTab({ resource, onOpenTab }: { resource: ResourceDetail; onOpenTab: (tab: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Edit | null>(null);
  const save = useApiMutation((changes: Partial<Edit>) => api.patch(`/resources/${resource.id}`, changes), {
    onSuccess: () => {
      toast.success("Saved");
      setEditing(false);
    },
  });
  const startEdit = () => {
    setDraft({
      title: resource.title,
      description: resource.description ?? "",
      class_id: resource.class_level?.id ?? "",
      subject_id: resource.subject?.id ?? "",
      chapter_id: resource.chapter?.id ?? "",
      resource_type_id: resource.resource_type?.id ?? "",
      tag_ids: resource.tags.map((t) => t.id),
      topic_ids: resource.topics.map((t) => t.id),
    });
    setEditing(true);
  };

  const inspection = resource.inspection;
  const pdfMeta = (resource.doc_metadata.pdf ?? {}) as Record<string, string>;
  const office = (resource.doc_metadata.office ?? {}) as { core?: Record<string, string>; app?: Record<string, string | number> };
  const image = (resource.doc_metadata.image ?? {}) as Record<string, unknown>;
  const latestRun = resource.optimization_runs[0];
  const latestJob = resource.jobs.find((j) => j.kind === "pipeline");
  const heuristic = resource.suggestions.heuristic ?? {};
  const ai = resource.suggestions.ai ?? {};
  const counts = resource.content_counts;
  const total = (name: string) =>
    Object.entries(counts[name] ?? {})
      .filter(([k]) => k !== "superseded")
      .reduce((sum, [, v]) => sum + v, 0);
  const classification = inspection.page_classification ?? {};

  return (
    <PageBody className="grid gap-5 xl:grid-cols-[1fr_400px]">
      <div className="grid min-w-0 content-start gap-5">
        <Panel
          title="Classification"
          description="Where this resource sits in the curriculum"
          actions={
            !editing && (
              <Button size="sm" variant="outline" onClick={startEdit}>
                <PencilIcon /> Edit
              </Button>
            )
          }
        >
          {editing && draft ? (
            <form
              className="grid gap-3 p-4"
              onSubmit={(event) => {
                event.preventDefault();
                save.mutate({
                  ...draft,
                  class_id: draft.class_id || undefined,
                  subject_id: draft.subject_id,
                  chapter_id: draft.chapter_id,
                  resource_type_id: draft.resource_type_id,
                });
              }}
            >
              <Field label="Title" htmlFor="r-title">
                <Input id="r-title" value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} required />
              </Field>
              <Field label="Description" htmlFor="r-desc">
                <Textarea
                  id="r-desc"
                  value={draft.description}
                  onChange={(e) => setDraft({ ...draft, description: e.target.value })}
                  rows={3}
                />
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="Class">
                  <ClassSelect value={draft.class_id} onChange={(v) => setDraft({ ...draft, class_id: v })} placeholder="Unclassified" />
                </Field>
                <Field label="Subject">
                  <SubjectSelect
                    value={draft.subject_id}
                    onChange={(v) => setDraft({ ...draft, subject_id: v })}
                    placeholder="Unclassified"
                  />
                </Field>
                <Field label="Chapter">
                  <ChapterSelect
                    value={draft.chapter_id}
                    classId={draft.class_id}
                    subjectId={draft.subject_id}
                    onChange={(v) => setDraft({ ...draft, chapter_id: v })}
                    placeholder="None"
                  />
                </Field>
                <Field label="Resource category">
                  <ResourceTypeSelect
                    value={draft.resource_type_id}
                    onChange={(v) => setDraft({ ...draft, resource_type_id: v })}
                    placeholder="Not set"
                  />
                </Field>
              </div>
              {draft.chapter_id && (
                <Field label="Topics" hint="Choose a topic to add it. Click an added topic to remove it.">
                  <TopicSelect
                    value=""
                    chapterId={draft.chapter_id}
                    onChange={(v) => v && !draft.topic_ids.includes(v) && setDraft({ ...draft, topic_ids: [...draft.topic_ids, v] })}
                    placeholder="Add a topic…"
                  />
                </Field>
              )}
              {draft.topic_ids.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {draft.topic_ids.map((tid) => (
                    <button
                      key={tid}
                      type="button"
                      onClick={() => setDraft({ ...draft, topic_ids: draft.topic_ids.filter((t) => t !== tid) })}
                      className="rounded border px-2 py-0.5 text-[12px] hover:bg-accent"
                    >
                      {resource.topics.find((t) => t.id === tid)?.name ?? "Topic"} ×
                    </button>
                  ))}
                </div>
              )}
              <Field label="Tags">
                <TagPicker value={draft.tag_ids} onChange={(ids) => setDraft({ ...draft, tag_ids: ids })} />
              </Field>
              <div className="flex justify-end gap-2">
                <Button variant="outline" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
                <Button type="submit" disabled={save.isPending}>
                  Save
                </Button>
              </div>
            </form>
          ) : (
            <div className="p-4">
              <KeyValue
                items={[
                  { label: "Class", value: resource.class_level?.name ?? <span className="text-faint-foreground">Not set</span> },
                  { label: "Subject", value: resource.subject?.name ?? <span className="text-faint-foreground">Not set</span> },
                  { label: "Chapter", value: resource.chapter?.name ?? <span className="text-faint-foreground">Not set</span> },
                  {
                    label: "Topics",
                    value: resource.topics.length ? (
                      resource.topics.map((t) => t.name).join(", ")
                    ) : (
                      <span className="text-faint-foreground">None</span>
                    ),
                  },
                  { label: "Category", value: resource.resource_type?.name ?? <span className="text-faint-foreground">Not set</span> },
                  {
                    label: "Tags",
                    value: resource.tags.length ? (
                      <div className="flex flex-wrap gap-1">
                        {resource.tags.map((t) => (
                          <Badge key={t.id} tone="outline">
                            {t.name}
                          </Badge>
                        ))}
                      </div>
                    ) : (
                      <span className="text-faint-foreground">None</span>
                    ),
                  },
                  { label: "Description", value: resource.description ?? <span className="text-faint-foreground">None</span> },
                ]}
              />
              {(Object.keys(heuristic).length > 0 || Object.keys(ai).length > 0) && (
                <div className="mt-4 rounded-md border bg-surface px-3 py-2">
                  <div className="mb-1 flex items-center gap-1.5 text-[12px] font-medium text-muted-foreground">
                    <SparklesIcon className="size-3.5" /> Suggestions (not applied until you confirm)
                  </div>
                  <div className="divide-y">
                    <SuggestionRow
                      label="Subject (keywords)"
                      field="subject"
                      suggestion={heuristic.subject}
                      source="heuristic"
                      resourceId={resource.id}
                    />
                    <SuggestionRow
                      label="Class (text patterns)"
                      field="class"
                      suggestion={heuristic.class}
                      source="heuristic"
                      resourceId={resource.id}
                    />
                    <SuggestionRow
                      label="Category (text patterns)"
                      field="resource_type"
                      suggestion={heuristic.resource_type}
                      source="heuristic"
                      resourceId={resource.id}
                    />
                    <SuggestionRow label="Subject (AI)" field="subject" suggestion={ai.subject} source="ai" resourceId={resource.id} />
                    <SuggestionRow label="Class (AI)" field="class" suggestion={ai.class} source="ai" resourceId={resource.id} />
                    <SuggestionRow label="Title (AI)" field="title" suggestion={ai.title} source="ai" resourceId={resource.id} />
                  </div>
                </div>
              )}
            </div>
          )}
        </Panel>

        {resource.analysis && (
          <Panel
            title="AI document analysis"
            description={`${resource.analysis.model} · ${resource.analysis.prompt_version} · pages ${resource.analysis.source_pages.join(", ")}`}
          >
            <div className="grid gap-3 p-4 text-[13px]">
              <KeyValue
                items={[
                  { label: "Subject", value: resource.analysis.result.subject ?? "Unknown" },
                  { label: "Class", value: resource.analysis.result.class_level ?? "Unknown" },
                  { label: "Chapter", value: resource.analysis.result.chapter ?? "Unknown" },
                  { label: "Difficulty", value: resource.analysis.result.difficulty ?? "Unknown" },
                  { label: "Topics", value: resource.analysis.result.topics?.join(", ") || "—" },
                  { label: "Key concepts", value: resource.analysis.result.key_concepts?.join(", ") || "—" },
                  { label: "Prerequisites", value: resource.analysis.result.prerequisites?.join(", ") || "—" },
                  { label: "Key terms", value: resource.analysis.result.key_terms?.join(", ") || "—" },
                ]}
              />
              {resource.analysis.result.uncertainties && resource.analysis.result.uncertainties.length > 0 && (
                <Notice tone="warning" title="The model was uncertain about">
                  {resource.analysis.result.uncertainties.join("; ")}
                </Notice>
              )}
            </div>
          </Panel>
        )}

        <Panel
          title="Generated content"
          description="Content created from this resource"
          actions={
            <Button size="sm" asChild>
              <Link href={`/studio/${resource.id}`}>Open Studio</Link>
            </Button>
          }
        >
          <div className="grid grid-cols-4 divide-x">
            {[
              ["Learning content", "content"],
              ["MCQs", "mcqs"],
              ["Flashcards", "flashcards"],
              ["Definitions & formulas", "knowledge"],
            ].map(([label, key]) => (
              <div key={key} className="px-4 py-3">
                <div className="text-[12px] text-muted-foreground">{label}</div>
                <div className="tabular text-[20px] font-semibold">{total(key)}</div>
                <div className="text-[12px] text-muted-foreground">
                  {(counts[key]?.approved ?? 0) + (counts[key]?.exported ?? 0)} approved · {counts[key]?.needs_review ?? 0} to review
                </div>
              </div>
            ))}
          </div>
        </Panel>

        {latestJob?.stages && (
          <Panel
            title="Latest processing run"
            description={`${humanize(latestJob.status)} · ${formatDate(latestJob.created_at, true)}`}
            actions={
              <Button size="sm" variant="ghost" onClick={() => onOpenTab("history")}>
                History
              </Button>
            }
          >
            <div className="p-4">
              <StageTimeline stages={latestJob.stages} />
            </div>
          </Panel>
        )}
      </div>

      <div className="grid content-start gap-5">
        <Panel title="File">
          <div className="p-4">
            <KeyValue
              items={[
                { label: "Original name", value: resource.original_filename },
                { label: "Folder", value: resource.relative_path ?? "—" },
                { label: "Type", value: `${resource.file_kind.toUpperCase()} · ${resource.mime_type}` },
                { label: "Size", value: formatBytes(resource.size_bytes) },
                { label: "SHA-256", value: <span className="font-mono text-[11.5px] break-all">{resource.sha256}</span> },
                { label: "Version", value: resource.file_version > 1 ? `${resource.file_version} (replaced)` : "1" },
                { label: "Uploaded", value: formatDate(resource.created_at, true) },
                { label: "Processed", value: formatDate(resource.processed_at, true) },
                {
                  label: "Batch",
                  value: resource.batch ? (
                    <Link className="hover:underline" href={`/processing?batch=${resource.batch.id}&status=all`}>
                      {resource.batch.name}
                    </Link>
                  ) : (
                    "—"
                  ),
                },
              ]}
            />
          </div>
        </Panel>
        <Panel title="Document properties">
          <div className="grid gap-3 p-4">
            <KeyValue
              items={[
                { label: "Pages", value: resource.page_count ?? "—" },
                { label: "Document type", value: inspection.document_type ? humanize(inspection.document_type) : "—" },
                {
                  label: "Page analysis",
                  value: Object.keys(classification).length
                    ? Object.entries(classification)
                        .map(([k, v]) => `${v} ${humanize(k).toLowerCase()}`)
                        .join(", ")
                    : "—",
                },
                { label: "OCR", value: <StatusBadge status={resource.ocr_status} /> },
                { label: "Text", value: <StatusBadge status={resource.text_status} /> },
                {
                  label: "Language",
                  value: resource.language
                    ? `${resource.language}${resource.language_confidence ? ` (${formatPercent(resource.language_confidence * 100)})` : ""}`
                    : "—",
                },
                { label: "Words", value: resource.word_count?.toLocaleString("en") ?? "—" },
                ...(resource.file_kind === "pdf"
                  ? [
                      { label: "PDF version", value: inspection.pdf_version ?? "—" },
                      {
                        label: "Page size",
                        value:
                          resource.width && resource.height ? `${Math.round(resource.width)} × ${Math.round(resource.height)} pt` : "—",
                      },
                      { label: "Orientation", value: inspection.orientation?.join(", ") ?? "—" },
                      {
                        label: "Fonts",
                        value:
                          inspection.fonts_total !== undefined ? `${inspection.fonts_embedded} of ${inspection.fonts_total} embedded` : "—",
                      },
                      { label: "Images", value: inspection.images_total ?? "—" },
                      { label: "Encrypted", value: inspection.encrypted ? "Yes (opened without password)" : "No" },
                      { label: "Title", value: pdfMeta.title || "—" },
                      { label: "Author", value: pdfMeta.author || "—" },
                      { label: "Producer", value: pdfMeta.producer || "—" },
                    ]
                  : []),
                ...(resource.file_kind === "image"
                  ? [
                      { label: "Dimensions", value: resource.width && resource.height ? `${resource.width} × ${resource.height} px` : "—" },
                      { label: "Colour mode", value: String(image.mode ?? "—") },
                      { label: "Orientation tag", value: String(image.exif_orientation ?? "none") },
                      { label: "ICC profile", value: image.has_icc ? "Yes" : "No" },
                    ]
                  : []),
                ...(office.core
                  ? [
                      { label: "Title", value: office.core.title || "—" },
                      { label: "Author", value: office.core.author || "—" },
                      { label: "Reported pages", value: String(office.app?.pages ?? office.app?.slides ?? "—") },
                    ]
                  : []),
              ]}
            />
            {inspection.fonts_not_embedded && inspection.fonts_not_embedded.length > 0 && (
              <p className="text-[12px] text-warning">Fonts not embedded: {inspection.fonts_not_embedded.slice(0, 6).join(", ")}</p>
            )}
            {inspection.notes?.map((note) => (
              <p key={note} className="text-[12px] text-muted-foreground">
                {note}
              </p>
            ))}
          </div>
        </Panel>
        {latestRun && (
          <Panel
            title="Optimization"
            actions={
              <Button size="sm" variant="ghost" onClick={() => onOpenTab("document")}>
                Compare
              </Button>
            }
          >
            <div className="p-4">
              <KeyValue
                items={[
                  { label: "Result", value: <StatusBadge status={latestRun.status} /> },
                  { label: "Profile", value: humanize(latestRun.profile) },
                  { label: "Original", value: formatBytes(latestRun.original_size) },
                  { label: "Optimized", value: latestRun.status === "succeeded" ? formatBytes(latestRun.output_size) : "—" },
                  {
                    label: "Saved",
                    value:
                      latestRun.status === "succeeded"
                        ? `${formatBytes(latestRun.saved_bytes)} (${formatPercent(latestRun.saved_percent, 1)})`
                        : "—",
                  },
                ]}
              />
              {latestRun.message && <p className="mt-2 text-[12px] text-muted-foreground">{latestRun.message}</p>}
            </div>
          </Panel>
        )}
        {resource.attribution.length > 0 && (
          <Notice tone="info" title="Attribution found in the document">
            {resource.attribution.join(" · ")}
            <div className="mt-1 text-[12px]">
              Keep this attribution with any published derivative. Uploading does not grant redistribution rights.
            </div>
          </Notice>
        )}
      </div>
    </PageBody>
  );
}
