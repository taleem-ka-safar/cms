"use client";

import { useState } from "react";
import { toast } from "sonner";

import { api } from "@/lib/api/client";
import { keys, useApiMutation, useBatches } from "@/lib/api/queries";
import type { ExportRecord } from "@/lib/api/types";
import { formatDate } from "@/lib/format";

import { ResourcePicker } from "../common/resource-picker";
import { ChapterSelect, ClassSelect, SubjectSelect } from "../taxonomy/selects";
import { Button } from "../ui/button";
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from "../ui/dialog";
import { Field, Input, Select } from "../ui/input";
import { Checkbox, Segmented, Switch } from "../ui/primitives";

type Scope = "resources" | "batch" | "chapter";

const COMPONENTS: { value: string; label: string; hint: string }[] = [
  { value: "original", label: "Original files", hint: "Byte-identical uploads" },
  { value: "optimized", label: "Optimized files", hint: "Compressed PDFs and image variants" },
  { value: "text", label: "Extracted text", hint: "Per-page JSON, raw, cleaned and Markdown text" },
  { value: "ocr", label: "OCR results", hint: "Engine, confidence and text per page" },
  { value: "structure", label: "Structure", hint: "Detected chapters, sections and topics" },
  { value: "content", label: "Learning content", hint: "Summaries, notes, explanations, objectives" },
  { value: "knowledge", label: "Definitions & formulas", hint: "Definitions, formulas, concepts, laws" },
  { value: "mcqs", label: "MCQs", hint: "In the formats chosen below" },
  { value: "flashcards", label: "Flashcards", hint: "JSON and CSV" },
];

const MCQ_FORMATS = [
  ["json", "JSON"],
  ["csv", "CSV"],
  ["xlsx", "Excel"],
  ["md", "Markdown"],
  ["pdf", "PDF"],
];

function toggle(list: string[], value: string): string[] {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
}

export function NewExportDialog({
  open,
  onOpenChange,
  initialResourceIds = [],
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialResourceIds?: string[];
}) {
  const { data: batches } = useBatches();
  const [scope, setScope] = useState<Scope>("resources");
  const [resourceIds, setResourceIds] = useState<string[]>(initialResourceIds);
  const [batchId, setBatchId] = useState("");
  const [classId, setClassId] = useState("");
  const [subjectId, setSubjectId] = useState("");
  const [chapterId, setChapterId] = useState("");
  const [include, setInclude] = useState<string[]>(COMPONENTS.map((c) => c.value));
  const [statuses, setStatuses] = useState<"approved" | "reviewable" | "all">("approved");
  const [mcqFormats, setMcqFormats] = useState<string[]>(["json", "csv", "xlsx", "md"]);
  const [contentFormats, setContentFormats] = useState<string[]>(["md"]);
  const [markExported, setMarkExported] = useState(false);
  const [name, setName] = useState("");

  const create = useApiMutation(
    () =>
      api.post<ExportRecord>("/exports", {
        name: name.trim() || undefined,
        scope,
        resource_ids: scope === "resources" ? resourceIds : [],
        batch_id: scope === "batch" ? batchId : undefined,
        chapter_id: scope === "chapter" ? chapterId : undefined,
        include,
        statuses,
        mcq_formats: mcqFormats.length ? mcqFormats : ["json"],
        content_formats: contentFormats,
        mark_exported: markExported,
      }),
    {
      invalidate: [keys.exports, keys.dashboard],
      onSuccess: () => {
        toast.success("Export queued. It appears in the list below and can be downloaded when ready.");
        onOpenChange(false);
      },
    },
  );

  const scopeValid = scope === "resources" ? resourceIds.length > 0 : scope === "batch" ? !!batchId : !!chapterId;
  const valid = scopeValid && include.length > 0 && (!include.includes("mcqs") || mcqFormats.length > 0);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="lg">
        <DialogHeader
          title="New export package"
          description="Builds a ZIP with the selected components, a manifest with checksums and an integration payload for each resource."
        />
        <DialogBody className="grid gap-4">
          <Field label="What to export">
            <Segmented
              value={scope}
              onChange={setScope}
              options={[
                { value: "resources", label: "Selected resources" },
                { value: "batch", label: "Upload batch" },
                { value: "chapter", label: "Chapter" },
              ]}
            />
          </Field>
          {scope === "resources" && (
            <Field label="Resources">
              <ResourcePicker value={resourceIds} onChange={setResourceIds} multiple placeholder="Choose resources…" />
            </Field>
          )}
          {scope === "batch" && (
            <Field label="Batch" hint="Every resource uploaded in the batch.">
              <Select value={batchId} onChange={(e) => setBatchId(e.target.value)}>
                <option value="">Choose a batch…</option>
                {(batches?.items ?? []).map((batch) => (
                  <option key={batch.id} value={batch.id}>
                    {batch.name} ({batch.stats.resources} resources, {formatDate(batch.created_at)})
                  </option>
                ))}
              </Select>
            </Field>
          )}
          {scope === "chapter" && (
            <div className="grid gap-3">
              <div className="grid grid-cols-2 gap-3">
                <Field label="Class">
                  <ClassSelect value={classId} onChange={setClassId} />
                </Field>
                <Field label="Subject">
                  <SubjectSelect value={subjectId} onChange={setSubjectId} />
                </Field>
              </div>
              <Field
                label="Chapter"
                hint="Resources classified under this chapter, plus document sections mapped to it (only those sections' content is exported)."
              >
                <ChapterSelect
                  value={chapterId}
                  classId={classId}
                  subjectId={subjectId}
                  onChange={setChapterId}
                  placeholder="Choose a chapter…"
                />
              </Field>
            </div>
          )}

          <Field label="Include">
            <div className="grid grid-cols-2 gap-x-4 gap-y-2">
              {COMPONENTS.map((component) => (
                <label key={component.value} className="flex items-start gap-2 text-[13px]">
                  <Checkbox
                    checked={include.includes(component.value)}
                    onCheckedChange={() => setInclude((current) => toggle(current, component.value))}
                    className="mt-0.5"
                  />
                  <span>
                    {component.label}
                    <span className="block text-[11.5px] text-muted-foreground">{component.hint}</span>
                  </span>
                </label>
              ))}
            </div>
          </Field>

          <div className="grid grid-cols-2 gap-4">
            <Field
              label="Generated items to include"
              hint={
                statuses === "approved"
                  ? "Recommended for anything students will see."
                  : "Unreviewed items are marked with their status in the files."
              }
            >
              <Select value={statuses} onChange={(e) => setStatuses(e.target.value as typeof statuses)}>
                <option value="approved">Approved only</option>
                <option value="reviewable">Approved and not yet reviewed</option>
                <option value="all">Everything except superseded</option>
              </Select>
            </Field>
            <Field label="Package name" hint="Optional. Defaults to the resource, batch or chapter name.">
              <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={300} />
            </Field>
          </div>

          {include.includes("mcqs") && (
            <Field label="MCQ formats">
              <div className="flex flex-wrap gap-3">
                {MCQ_FORMATS.map(([value, label]) => (
                  <label key={value} className="flex items-center gap-2 text-[13px]">
                    <Checkbox
                      checked={mcqFormats.includes(value)}
                      onCheckedChange={() => setMcqFormats((current) => toggle(current, value))}
                    />
                    {label}
                  </label>
                ))}
              </div>
            </Field>
          )}
          {include.includes("content") && (
            <Field label="Learning content formats" hint="JSON is always included.">
              <div className="flex flex-wrap gap-3">
                {[
                  ["md", "Markdown"],
                  ["pdf", "PDF"],
                ].map(([value, label]) => (
                  <label key={value} className="flex items-center gap-2 text-[13px]">
                    <Checkbox
                      checked={contentFormats.includes(value)}
                      onCheckedChange={() => setContentFormats((current) => toggle(current, value))}
                    />
                    {label}
                  </label>
                ))}
              </div>
            </Field>
          )}
          <label className="flex items-center justify-between gap-4 rounded-md border px-3 py-2 text-[13px]">
            <span>
              Mark exported items
              <span className="block text-[12px] text-muted-foreground">
                Approved items in the package change to “Exported”. Editing an exported item sends it back to review.
              </span>
            </span>
            <Switch checked={markExported} onCheckedChange={setMarkExported} />
          </label>
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={() => create.mutate(undefined)} disabled={!valid || create.isPending} data-testid="create-export">
            Create export
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
