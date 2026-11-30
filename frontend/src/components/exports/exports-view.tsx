"use client";

import { DownloadIcon, FileJsonIcon, FileOutputIcon, PackageIcon, PlusIcon } from "lucide-react";
import { useState } from "react";

import { apiUrl } from "@/lib/api/client";
import { useExports, useJob } from "@/lib/api/queries";
import type { ExportRecord } from "@/lib/api/types";
import { formatBytes, formatDate, formatRelative, humanize } from "@/lib/format";

import { EmptyState, ErrorState, LoadingRows, PageBody, PageHeader, Panel } from "../common/page";
import { StatusBadge } from "../common/status";
import { Button } from "../ui/button";
import { Progress } from "../ui/primitives";
import { Table, TBody, TD, TH, THead, TR } from "../ui/table";
import { NewExportDialog } from "./export-dialog";

const COUNT_LABELS: Record<string, string> = {
  resources: "resources",
  files: "files",
  pages: "pages",
  ocr_pages: "OCR pages",
  learning_content: "content items",
  knowledge: "knowledge items",
  mcqs: "MCQs",
  flashcards: "flashcards",
};

function Counts({ counts }: { counts: Record<string, number> }) {
  const entries = Object.entries(counts).filter(([, value]) => value > 0);
  if (entries.length === 0) return <span className="text-faint-foreground">—</span>;
  return (
    <span className="text-[12.5px] text-muted-foreground">
      {entries.map(([key, value]) => `${value} ${COUNT_LABELS[key] ?? humanize(key).toLowerCase()}`).join(" · ")}
    </span>
  );
}

function ExportProgress({ record }: { record: ExportRecord }) {
  const { data: job } = useJob(record.job_id);
  if (!job) return <StatusBadge status={record.status} />;
  return (
    <div className="grid gap-1">
      <StatusBadge status={record.status} />
      <Progress value={job.progress} className="w-32" />
      {job.progress_message && <span className="truncate text-[11.5px] text-muted-foreground">{job.progress_message}</span>}
    </div>
  );
}

function scopeLabel(record: ExportRecord): string {
  if (record.scope === "batch") return "Batch";
  if (record.scope === "chapter") return "Chapter";
  const ids = (record.scope_ref.resource_ids as string[] | undefined) ?? [];
  return ids.length === 1 ? "1 resource" : `${ids.length} resources`;
}

export function ExportsView() {
  const { data, error, isLoading, refetch } = useExports();
  const [open, setOpen] = useState(false);

  return (
    <>
      <PageHeader
        title="Export Center"
        description="Package originals, optimized files, extracted text, structure and reviewed content for delivery to the student platform."
        actions={
          <Button onClick={() => setOpen(true)} data-testid="new-export">
            <PlusIcon /> New export
          </Button>
        }
      />
      <PageBody className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <Panel title="Exports" description="Packages are kept until you delete the data directory or the export folder.">
          {error ? (
            <ErrorState error={error} onRetry={() => refetch()} />
          ) : isLoading || !data ? (
            <LoadingRows rows={5} />
          ) : data.items.length === 0 ? (
            <EmptyState
              icon={FileOutputIcon}
              title="No exports yet"
              description="Create a package for selected resources, an upload batch or a chapter. By default only approved content is included."
              action={
                <Button size="sm" onClick={() => setOpen(true)}>
                  <PlusIcon /> New export
                </Button>
              }
            />
          ) : (
            <Table>
              <THead>
                <tr>
                  <TH>Package</TH>
                  <TH className="w-32">Scope</TH>
                  <TH className="w-44">Status</TH>
                  <TH className="w-24">Size</TH>
                  <TH className="w-28">Created</TH>
                  <TH className="w-32" />
                </tr>
              </THead>
              <TBody>
                {data.items.map((record) => (
                  <TR key={record.id} data-testid="export-row" data-status={record.status}>
                    <TD className="max-w-0">
                      <div className="truncate font-medium">{record.name}</div>
                      <Counts counts={record.item_counts ?? {}} />
                      {record.error_message && <div className="mt-0.5 text-[12px] text-destructive">{record.error_message}</div>}
                      <div className="text-[11.5px] text-faint-foreground">
                        {String(record.options.statuses ?? "approved") === "approved"
                          ? "Approved content only"
                          : String(record.options.statuses) === "reviewable"
                            ? "Approved and unreviewed content"
                            : "All content except superseded"}
                        {record.options.mark_exported ? " · marks items exported" : ""}
                      </div>
                    </TD>
                    <TD className="text-muted-foreground">{scopeLabel(record)}</TD>
                    <TD>
                      {record.status === "queued" || record.status === "running" ? (
                        <ExportProgress record={record} />
                      ) : (
                        <StatusBadge status={record.status} />
                      )}
                    </TD>
                    <TD className="tabular text-muted-foreground">{formatBytes(record.size_bytes)}</TD>
                    <TD className="text-muted-foreground" title={formatDate(record.created_at, true)}>
                      {formatRelative(record.created_at)}
                    </TD>
                    <TD className="text-right">
                      {record.download_url ? (
                        <Button size="sm" variant="outline" asChild>
                          <a href={apiUrl(`/exports/${record.id}/download`)} data-testid="download-export">
                            <DownloadIcon /> Download
                          </a>
                        </Button>
                      ) : null}
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          )}
        </Panel>
        <div className="grid content-start gap-4">
          <Panel title="Package layout" bodyClassName="px-4 py-3">
            <ul className="grid gap-1.5 font-mono text-[12px] text-muted-foreground">
              {[
                ["README.txt", "contents and rights notice"],
                ["manifest.json", "every file with size and SHA-256"],
                ["metadata.json", "classification and processing summary"],
                ["payload.json", "integration payload (schema 1.0)"],
                ["original/", "uploaded file, unchanged"],
                ["optimized/", "delivery files"],
                ["extracted/", "page text: JSON, TXT, Markdown"],
                ["ocr/", "OCR engine and confidence per page"],
                ["structure/", "chapters, sections, topics"],
                ["learning-content/", "summaries, notes, explanations"],
                ["knowledge/", "definitions, formulas, concepts"],
                ["mcqs/", "JSON, CSV, Excel, Markdown, PDF"],
                ["flashcards/", "JSON, CSV"],
                ["sources/", "source page references per item"],
              ].map(([path, note]) => (
                <li key={path} className="flex gap-2">
                  <PackageIcon className="mt-0.5 size-3.5 shrink-0" />
                  <span>
                    <span className="text-foreground">{path}</span> <span className="font-sans">{note}</span>
                  </span>
                </li>
              ))}
            </ul>
          </Panel>
          <Panel title="Student platform integration" bodyClassName="grid gap-2 px-4 py-3 text-[13px]">
            <p className="text-muted-foreground">
              Each resource folder has a <span className="font-mono text-[12px]">payload.json</span> that follows a versioned JSON Schema,
              so the student platform can import packages without depending on this tool’s database.
            </p>
            <Button size="sm" variant="outline" className="justify-self-start" asChild>
              <a href={apiUrl("/integration/payload-schema")} target="_blank" rel="noreferrer">
                <FileJsonIcon /> View payload schema
              </a>
            </Button>
          </Panel>
        </div>
      </PageBody>
      {open && <NewExportDialog open={open} onOpenChange={setOpen} />}
    </>
  );
}
