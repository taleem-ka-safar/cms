"use client";

import { ChevronLeftIcon, ChevronRightIcon, Columns2Icon, ExternalLinkIcon, FileIcon } from "lucide-react";
import { useState } from "react";

import type { ResourceDetail } from "@/lib/api/types";
import { formatBytes, formatDuration, formatPercent, humanize } from "@/lib/format";

import { EmptyState, KeyValue, Notice, PageBody, Panel } from "../common/page";
import { StatusBadge } from "../common/status";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Segmented } from "../ui/primitives";
import { Table, TBody, TD, TH, THead, TR } from "../ui/table";
import { PageImage } from "./page-image";

export function DocumentTab({ resource }: { resource: ResourceDetail }) {
  const [page, setPage] = useState(1);
  const [mode, setMode] = useState<"original" | "optimized" | "compare">("original");
  const total = resource.page_count ?? 1;
  const hasOptimized = !!resource.files.optimized;
  const office = resource.file_kind === "docx" || resource.file_kind === "pptx";
  const canRender = !office || !!resource.files.preview_pdf;
  const run = resource.optimization_runs.find((r) => r.status === "succeeded") ?? resource.optimization_runs[0];
  const verification = run?.verification as
    | { passed?: boolean; pages_checked?: number[]; text_similarity_min?: number; visual_mean_diff_max?: number; problems?: string[] }
    | undefined;
  const pdfUrl = resource.file_kind === "pdf" ? resource.files.original?.url : resource.files.preview_pdf?.url;
  const viewPage = Math.min(page, office && resource.files.preview_pdf ? 999 : total);

  return (
    <PageBody className="grid gap-5 xl:grid-cols-[1fr_360px]">
      <Panel
        title={
          <div className="flex items-center gap-2">
            <Button
              size="icon-sm"
              variant="outline"
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={page <= 1}
              aria-label="Previous page"
            >
              <ChevronLeftIcon />
            </Button>
            <div className="flex items-center gap-1.5 text-[13px] font-normal">
              Page
              <Input
                type="number"
                min={1}
                max={total}
                value={page}
                onChange={(e) => setPage(Math.max(1, Math.min(total, Number(e.target.value) || 1)))}
                className="h-7 w-16 text-center"
                aria-label="Page number"
              />
              of {total}
            </div>
            <Button
              size="icon-sm"
              variant="outline"
              onClick={() => setPage((p) => Math.min(total, p + 1))}
              disabled={page >= total}
              aria-label="Next page"
            >
              <ChevronRightIcon />
            </Button>
          </div>
        }
        actions={
          <>
            <Segmented
              value={mode}
              onChange={setMode}
              options={[
                { value: "original", label: "Original" },
                ...(hasOptimized
                  ? [
                      { value: "optimized" as const, label: "Optimized" },
                      {
                        value: "compare" as const,
                        label: (
                          <>
                            <Columns2Icon /> Compare
                          </>
                        ),
                      },
                    ]
                  : []),
              ]}
            />
            {pdfUrl && (
              <Button size="sm" variant="outline" asChild>
                <a href={pdfUrl} target="_blank" rel="noreferrer">
                  <ExternalLinkIcon /> Open PDF
                </a>
              </Button>
            )}
          </>
        }
      >
        <div className="bg-surface p-4">
          {!canRender ? (
            <EmptyState
              icon={FileIcon}
              title="No visual preview for Office files"
              description="Set LIBREOFFICE_CMD on the server to render DOCX/PPTX pages. The extracted text is available in Text & OCR."
            />
          ) : mode === "compare" ? (
            <div className="grid grid-cols-2 gap-4">
              <figure>
                <figcaption className="mb-1.5 flex justify-between text-[12px] text-muted-foreground">
                  <span className="font-medium text-foreground">Original</span>
                  {formatBytes(resource.files.original?.size_bytes)}
                </figcaption>
                <PageImage resourceId={resource.id} page={viewPage} source="original" width={1000} />
              </figure>
              <figure>
                <figcaption className="mb-1.5 flex justify-between text-[12px] text-muted-foreground">
                  <span className="font-medium text-foreground">Optimized · {humanize(resource.files.optimized?.profile ?? "")}</span>
                  {formatBytes(resource.files.optimized?.size_bytes)}
                </figcaption>
                <PageImage resourceId={resource.id} page={viewPage} source="optimized" width={1000} />
              </figure>
            </div>
          ) : (
            <PageImage
              resourceId={resource.id}
              page={viewPage}
              source={mode === "optimized" ? "optimized" : "original"}
              width={1400}
              className="mx-auto max-w-3xl"
            />
          )}
        </div>
      </Panel>

      <div className="grid content-start gap-5">
        <Panel title="Size comparison">
          <div className="p-4">
            {hasOptimized && run ? (
              <>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <div className="text-[12px] text-muted-foreground">Original</div>
                    <div className="tabular text-[18px] font-semibold">{formatBytes(run.original_size)}</div>
                  </div>
                  <div>
                    <div className="text-[12px] text-muted-foreground">Optimized</div>
                    <div className="tabular text-[18px] font-semibold text-success">{formatBytes(run.output_size)}</div>
                  </div>
                </div>
                <div className="mt-3 h-2 overflow-hidden rounded-full bg-muted">
                  <div
                    className="h-full rounded-full bg-success"
                    style={{ width: `${Math.min(100, ((run.output_size ?? 0) / run.original_size) * 100)}%` }}
                  />
                </div>
                <p className="mt-2 text-[12.5px] text-muted-foreground">
                  {formatBytes(run.saved_bytes)} smaller ({formatPercent(run.saved_percent, 1)}) with the{" "}
                  {humanize(run.profile).toLowerCase()} profile.
                </p>
              </>
            ) : run ? (
              <Notice tone={run.status === "no_gain" ? "info" : "warning"} title={humanize(run.status)}>
                {run.message}
              </Notice>
            ) : (
              <p className="text-[12.5px] text-muted-foreground">
                {office ? "Office documents are not optimized; they are processed for text and structure." : "No optimization has run yet."}
              </p>
            )}
          </div>
        </Panel>
        {run && verification && (
          <Panel title="Verification" description="Checks run before an optimized file is accepted">
            <div className="p-4">
              <KeyValue
                items={[
                  {
                    label: "Result",
                    value: (
                      <StatusBadge
                        status={verification.passed ? "succeeded" : "failed"}
                        label={verification.passed ? "Passed" : "Failed"}
                      />
                    ),
                  },
                  { label: "Pages checked", value: verification.pages_checked?.length ? verification.pages_checked.join(", ") : "—" },
                  {
                    label: "Text match",
                    value: verification.text_similarity_min !== undefined ? formatPercent(verification.text_similarity_min * 100, 1) : "—",
                  },
                  {
                    label: "Visual difference",
                    value: verification.visual_mean_diff_max !== undefined ? `${verification.visual_mean_diff_max} / 255 mean` : "—",
                  },
                  { label: "Duration", value: formatDuration(run.duration_ms) },
                ]}
              />
              {verification.problems && verification.problems.length > 0 && (
                <p className="mt-2 text-[12px] text-warning">{verification.problems.join("; ")}</p>
              )}
            </div>
          </Panel>
        )}
        {resource.optimization_runs.length > 0 && (
          <Panel title="Optimization runs">
            <Table>
              <THead>
                <tr>
                  <TH>Profile</TH>
                  <TH>Result</TH>
                  <TH className="text-right">Saved</TH>
                </tr>
              </THead>
              <TBody>
                {resource.optimization_runs.map((r) => (
                  <TR key={r.id}>
                    <TD>{humanize(r.profile)}</TD>
                    <TD>
                      <StatusBadge status={r.status} />
                    </TD>
                    <TD className="tabular text-right">{r.status === "succeeded" ? formatPercent(r.saved_percent, 1) : "—"}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </Panel>
        )}
      </div>
    </PageBody>
  );
}
