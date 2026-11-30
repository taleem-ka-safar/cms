"use client";

import { RotateCcwIcon, WorkflowIcon, XIcon } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { api } from "@/lib/api/client";
import { useApiMutation, useBatch, useBatches, useJobs, useWorkers } from "@/lib/api/queries";
import type { JobStatus } from "@/lib/api/types";
import { formatDuration, formatRelative, humanize } from "@/lib/format";

import { FileKindIcon } from "../common/file-icon";
import { EmptyState, ErrorState, LoadingRows, Notice, PageBody, PageHeader, Pagination, Panel } from "../common/page";
import { StatusBadge } from "../common/status";
import { Button } from "../ui/button";
import { Select } from "../ui/input";
import { Progress, Tooltip } from "../ui/primitives";
import { Table, TBody, TD, TH, THead, TR } from "../ui/table";
import { JobDetailSheet } from "./job-detail";

const TABS: { value: string; label: string; statuses?: JobStatus[] }[] = [
  { value: "active", label: "Active", statuses: ["running", "queued"] },
  { value: "failed", label: "Failed", statuses: ["failed"] },
  { value: "completed", label: "Completed", statuses: ["completed"] },
  { value: "cancelled", label: "Cancelled", statuses: ["cancelled"] },
  { value: "all", label: "All" },
];

export function ProcessingView() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const tab = params.get("status") ?? "active";
  const kind = params.get("kind") ?? "";
  const batchId = params.get("batch");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<string | null>(null);
  const statuses = TABS.find((t) => t.value === tab)?.statuses;
  const { data, error, isLoading, refetch } = useJobs({
    status: statuses,
    kind: kind || undefined,
    batch_id: batchId ?? undefined,
    page,
    page_size: 50,
  });
  const { data: workers } = useWorkers();
  const { data: batches } = useBatches();
  const { data: batch } = useBatch(batchId);
  const counts = data?.counts;

  const setParam = (key: string, value: string | null) => {
    const next = new URLSearchParams(params.toString());
    if (value) next.set(key, value);
    else next.delete(key);
    setPage(1);
    router.replace(`${pathname}?${next.toString()}`);
  };

  const retry = useApiMutation(({ id, mode }: { id: string; mode: "failed" | "full" }) => api.post(`/jobs/${id}/retry`, { mode }), {
    onSuccess: () => toast.success("Job queued for retry"),
  });
  const cancel = useApiMutation((id: string) => api.post(`/jobs/${id}/cancel`), {
    onSuccess: () => toast.success("Cancellation requested"),
  });

  const tabCount = (value: string) => {
    if (!counts) return null;
    if (value === "active") return counts.running + counts.queued;
    if (value === "all") return Object.values(counts).reduce((a, b) => a + b, 0);
    return counts[value as JobStatus] ?? 0;
  };

  return (
    <>
      <PageHeader
        title="Processing Pipeline"
        description="Every upload and generation request runs as a persistent background job. Progress below is reported by the worker as it works."
        actions={
          workers && (
            <div className="flex items-center gap-2 text-[12.5px] text-muted-foreground">
              <span className={workers.online ? "size-2 rounded-full bg-success" : "size-2 rounded-full bg-destructive"} />
              {workers.online
                ? `${workers.online} worker${workers.online > 1 ? "s" : ""} online · ${workers.busy} busy`
                : "No worker running"}
            </div>
          )
        }
      />
      <PageBody className="grid gap-5">
        {workers && workers.online === 0 && (counts?.queued ?? 0) > 0 && (
          <Notice tone="warning" title={`${counts?.queued} job(s) waiting for a worker`}>
            Start one with <code>python -m app.worker</code> (or <code>docker compose up worker</code>). Jobs are stored and will start
            automatically.
          </Notice>
        )}
        {batch && (
          <Notice
            tone="info"
            title={`Batch: ${batch.name}`}
            action={
              <Button size="sm" variant="ghost" onClick={() => setParam("batch", null)}>
                <XIcon /> Clear filter
              </Button>
            }
          >
            {batch.stats.resources} files · {batch.stats.completed} processed · {batch.stats.failed} failed · {batch.stats.active} active
            <Progress value={batch.stats.progress} className="mt-2 max-w-md" />
          </Notice>
        )}
        <Panel
          title={
            <div className="flex items-center gap-1">
              {TABS.map((t) => (
                <button
                  key={t.value}
                  type="button"
                  onClick={() => setParam("status", t.value === "active" ? null : t.value)}
                  className={
                    tab === t.value
                      ? "rounded-md bg-accent px-2.5 py-1 text-[13px] font-medium"
                      : "rounded-md px-2.5 py-1 text-[13px] font-normal text-muted-foreground hover:text-foreground"
                  }
                >
                  {t.label}
                  {tabCount(t.value) !== null && (
                    <span className="tabular ml-1.5 text-[12px] text-faint-foreground">{tabCount(t.value)}</span>
                  )}
                </button>
              ))}
            </div>
          }
          actions={
            <div className="flex items-center gap-2">
              <Select value={kind} onChange={(e) => setParam("kind", e.target.value || null)} className="h-7 w-40 text-[12.5px]">
                <option value="">All job types</option>
                <option value="pipeline">Processing</option>
                <option value="ocr">OCR / structure</option>
                <option value="generation">AI generation</option>
                <option value="analysis">AI analysis</option>
                <option value="export">Export</option>
              </Select>
              <Select value={batchId ?? ""} onChange={(e) => setParam("batch", e.target.value || null)} className="h-7 w-44 text-[12.5px]">
                <option value="">All batches</option>
                {batches?.items.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </Select>
            </div>
          }
        >
          {error ? (
            <ErrorState error={error} onRetry={() => refetch()} />
          ) : isLoading || !data ? (
            <LoadingRows />
          ) : data.items.length === 0 ? (
            <EmptyState
              icon={WorkflowIcon}
              title={tab === "active" ? "No active jobs" : `No ${tab === "all" ? "" : tab} jobs`}
              description={tab === "active" ? "Upload files or request content generation to start jobs." : undefined}
              action={
                tab === "active" && (
                  <Button size="sm" asChild>
                    <Link href="/upload">Upload files</Link>
                  </Button>
                )
              }
            />
          ) : (
            <>
              <Table>
                <THead>
                  <tr>
                    <TH>Resource</TH>
                    <TH className="w-28">Type</TH>
                    <TH className="w-[280px]">Stage</TH>
                    <TH className="w-28">Status</TH>
                    <TH className="w-24">Attempts</TH>
                    <TH className="w-24">Duration</TH>
                    <TH className="w-28">Created</TH>
                    <TH className="w-20" />
                  </tr>
                </THead>
                <TBody>
                  {data.items.map((job) => {
                    const active = job.status === "running" || job.status === "queued";
                    const stage = job.stages?.find((s) => s.name === job.current_stage);
                    return (
                      <TR key={job.id} className="cursor-pointer" onClick={() => setSelected(job.id)}>
                        <TD>
                          <div className="flex min-w-0 items-center gap-2">
                            {job.resource && <FileKindIcon kind={job.resource.file_kind} />}
                            <span className="truncate font-medium">{job.resource?.title ?? job.title ?? humanize(job.kind)}</span>
                          </div>
                          {job.error_message && <div className="mt-0.5 line-clamp-1 text-[12px] text-destructive">{job.error_message}</div>}
                        </TD>
                        <TD className="text-muted-foreground">{humanize(job.kind === "pipeline" ? "processing" : job.kind)}</TD>
                        <TD>
                          {active ? (
                            <div className="grid gap-1">
                              <div className="flex items-center justify-between gap-2 text-[12px]">
                                <span className="truncate">
                                  {job.status === "queued"
                                    ? (job.progress_message ?? "Waiting for a worker")
                                    : (stage?.label ?? job.progress_message)}
                                </span>
                                <span className="tabular text-muted-foreground">{Math.round(job.progress * 100)}%</span>
                              </div>
                              <Progress value={job.progress} />
                            </div>
                          ) : (
                            <span className="text-[12.5px] text-muted-foreground">
                              {job.stages
                                ? `${job.stages.filter((s) => s.status === "completed").length}/${job.stages.length} stages`
                                : "—"}
                              {job.warnings_count ? ` · ${job.warnings_count} warning${job.warnings_count > 1 ? "s" : ""}` : ""}
                            </span>
                          )}
                        </TD>
                        <TD>
                          <StatusBadge status={job.status} />
                        </TD>
                        <TD className="tabular text-muted-foreground">
                          {job.attempts}/{job.max_attempts}
                        </TD>
                        <TD className="tabular text-muted-foreground">{formatDuration(job.duration_ms)}</TD>
                        <TD className="text-muted-foreground">{formatRelative(job.created_at)}</TD>
                        <TD onClick={(e) => e.stopPropagation()}>
                          <div className="flex justify-end">
                            {job.status === "failed" && (
                              <Tooltip content="Retry from the failed stage">
                                <Button
                                  size="icon-sm"
                                  variant="ghost"
                                  onClick={() => retry.mutate({ id: job.id, mode: "failed" })}
                                  aria-label="Retry"
                                >
                                  <RotateCcwIcon />
                                </Button>
                              </Tooltip>
                            )}
                            {active && (
                              <Tooltip content="Cancel">
                                <Button
                                  size="icon-sm"
                                  variant="ghost"
                                  onClick={() => cancel.mutate(job.id)}
                                  aria-label="Cancel"
                                  disabled={job.cancel_requested}
                                >
                                  <XIcon />
                                </Button>
                              </Tooltip>
                            )}
                          </div>
                        </TD>
                      </TR>
                    );
                  })}
                </TBody>
              </Table>
              <Pagination page={page} pageSize={50} total={data.total} onPage={setPage} />
            </>
          )}
        </Panel>
      </PageBody>
      <JobDetailSheet jobId={selected} onOpenChange={(open) => !open && setSelected(null)} />
    </>
  );
}
