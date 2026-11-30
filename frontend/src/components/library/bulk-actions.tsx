"use client";

import { ArchiveIcon, ArchiveRestoreIcon, DownloadIcon, FolderInputIcon, RefreshCwIcon, SparklesIcon, TagIcon, XIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { api } from "@/lib/api/client";
import { useApiMutation, useSystemInfo } from "@/lib/api/queries";
import type { ExportRecord } from "@/lib/api/types";

import { ChapterSelect, ClassSelect, ResourceTypeSelect, SubjectSelect, TagPicker } from "../taxonomy/selects";
import { Button } from "../ui/button";
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from "../ui/dialog";
import { Field, Select } from "../ui/input";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "../ui/primitives";

type BulkResult = { updated: number; errors: { resource_id: string; message: string }[] };

export function BulkActions({ ids, onClear, archivedView }: { ids: string[]; onClear: () => void; archivedView: boolean }) {
  const router = useRouter();
  const { data: system } = useSystemInfo();
  const [dialog, setDialog] = useState<null | "tags" | "classify" | "reprocess">(null);
  const [tagIds, setTagIds] = useState<string[]>([]);
  const [tagMode, setTagMode] = useState<"add_tags" | "remove_tags">("add_tags");
  const [classification, setClassification] = useState<{
    class_id?: string;
    subject_id?: string;
    chapter_id?: string;
    resource_type_id?: string;
  }>({});
  const [profile, setProfile] = useState("");

  const run = useApiMutation((body: Record<string, unknown>) => api.post<BulkResult>("/resources/bulk", { resource_ids: ids, ...body }), {
    onSuccess: (result) => {
      if (result.errors.length) toast.warning(`${result.updated} updated, ${result.errors.length} skipped: ${result.errors[0].message}`);
      else toast.success(`${result.updated} resource${result.updated === 1 ? "" : "s"} updated`);
      setDialog(null);
      onClear();
    },
  });
  const exportSelected = useApiMutation(
    () => api.post<ExportRecord>("/exports", { scope: "resources", resource_ids: ids, statuses: "approved" }),
    {
      onSuccess: () => {
        toast.success("Export queued. Download it from the Export Center when ready.");
        router.push("/exports");
      },
    },
  );

  return (
    <div
      className="flex items-center gap-2 rounded-lg border border-primary/30 bg-primary-soft px-3 py-1.5 text-[13px]"
      data-testid="bulk-bar"
    >
      <span className="font-medium text-primary">{ids.length} selected</span>
      <div className="mx-1 h-4 w-px bg-primary/20" />
      <Button size="sm" variant="ghost" onClick={() => setDialog("tags")}>
        <TagIcon /> Tags
      </Button>
      <Button size="sm" variant="ghost" onClick={() => setDialog("classify")}>
        <FolderInputIcon /> Classify
      </Button>
      <Button size="sm" variant="ghost" onClick={() => setDialog("reprocess")}>
        <RefreshCwIcon /> Process
      </Button>
      <Button size="sm" variant="ghost" onClick={() => exportSelected.mutate(undefined)} disabled={exportSelected.isPending}>
        <DownloadIcon /> Export
      </Button>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button size="sm" variant="ghost">
            More
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          {system?.ai.configured && (
            <DropdownMenuItem onSelect={() => run.mutate({ action: "analyze" })}>
              <SparklesIcon /> Run AI analysis
            </DropdownMenuItem>
          )}
          {archivedView ? (
            <DropdownMenuItem onSelect={() => run.mutate({ action: "restore" })}>
              <ArchiveRestoreIcon /> Restore from archive
            </DropdownMenuItem>
          ) : (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => run.mutate({ action: "archive" })}>
                <ArchiveIcon /> Archive
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      <Button size="icon-sm" variant="ghost" className="ml-auto" onClick={onClear} aria-label="Clear selection">
        <XIcon />
      </Button>

      <Dialog open={dialog === "tags"} onOpenChange={(open) => !open && setDialog(null)}>
        <DialogContent size="sm">
          <DialogHeader title={`Tags for ${ids.length} resource${ids.length === 1 ? "" : "s"}`} />
          <DialogBody className="grid gap-3">
            <Field label="Action">
              <Select value={tagMode} onChange={(e) => setTagMode(e.target.value as typeof tagMode)}>
                <option value="add_tags">Add tags</option>
                <option value="remove_tags">Remove tags</option>
              </Select>
            </Field>
            <Field label="Tags">
              <TagPicker value={tagIds} onChange={setTagIds} />
            </Field>
          </DialogBody>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDialog(null)}>
              Cancel
            </Button>
            <Button disabled={!tagIds.length || run.isPending} onClick={() => run.mutate({ action: tagMode, tag_ids: tagIds })}>
              Apply
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={dialog === "classify"} onOpenChange={(open) => !open && setDialog(null)}>
        <DialogContent size="sm">
          <DialogHeader title="Classify resources" description="Only the fields you set are changed." />
          <DialogBody className="grid gap-3">
            <Field label="Class">
              <ClassSelect
                value={classification.class_id}
                onChange={(v) => setClassification((c) => ({ ...c, class_id: v || undefined }))}
                placeholder="Keep current"
              />
            </Field>
            <Field label="Subject">
              <SubjectSelect
                value={classification.subject_id}
                onChange={(v) => setClassification((c) => ({ ...c, subject_id: v || undefined }))}
                placeholder="Keep current"
              />
            </Field>
            <Field label="Chapter">
              <ChapterSelect
                value={classification.chapter_id}
                classId={classification.class_id}
                subjectId={classification.subject_id}
                onChange={(v) => setClassification((c) => ({ ...c, chapter_id: v || undefined }))}
                placeholder="Keep current"
              />
            </Field>
            <Field label="Resource type">
              <ResourceTypeSelect
                value={classification.resource_type_id}
                onChange={(v) => setClassification((c) => ({ ...c, resource_type_id: v || undefined }))}
                placeholder="Keep current"
              />
            </Field>
          </DialogBody>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDialog(null)}>
              Cancel
            </Button>
            <Button
              disabled={!Object.values(classification).some(Boolean) || run.isPending}
              onClick={() => run.mutate({ action: "classify", ...classification })}
            >
              Apply
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={dialog === "reprocess"} onOpenChange={(open) => !open && setDialog(null)}>
        <DialogContent size="sm">
          <DialogHeader title="Process selected resources" description="Originals are never modified. Corrected page text is kept." />
          <DialogBody className="grid gap-3">
            <Field label="Optimization profile" hint="Leave as is to use each resource's own setting.">
              <Select value={profile} onChange={(e) => setProfile(e.target.value)}>
                <option value="">Resource setting</option>
                <option value="balanced">Balanced</option>
                <option value="web">Web optimized</option>
                <option value="high_quality">High quality</option>
                <option value="custom">Custom</option>
                <option value="original">Original (no optimization)</option>
              </Select>
            </Field>
          </DialogBody>
          <DialogFooter>
            <Button variant="outline" onClick={() => run.mutate({ action: "optimize", profile: profile || null })} disabled={run.isPending}>
              Optimize only
            </Button>
            <Button onClick={() => run.mutate({ action: "reprocess", profile: profile || null })} disabled={run.isPending}>
              Reprocess fully
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
