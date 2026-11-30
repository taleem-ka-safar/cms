"use client";

import { CheckIcon, CircleDashedIcon, LoaderCircleIcon, MinusIcon, RotateCcwIcon, XIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { api } from "@/lib/api/client";
import { useApiMutation, useJob } from "@/lib/api/queries";
import type { Job, JobStage } from "@/lib/api/types";
import { formatDate, formatDuration, humanize } from "@/lib/format";
import { cn } from "@/lib/utils";

import { KeyValue } from "../common/page";
import { StatusBadge } from "../common/status";
import { Button } from "../ui/button";
import { Sheet } from "../ui/dialog";
import { Progress } from "../ui/primitives";

function StageIcon({ status }: { status: JobStage["status"] }) {
  const base = "flex size-5 items-center justify-center rounded-full border";
  if (status === "completed")
    return (
      <span className={cn(base, "border-success bg-success text-white")}>
        <CheckIcon className="size-3" strokeWidth={3} />
      </span>
    );
  if (status === "running")
    return (
      <span className={cn(base, "border-info text-info")}>
        <LoaderCircleIcon className="size-3.5 animate-spin" />
      </span>
    );
  if (status === "failed")
    return (
      <span className={cn(base, "border-destructive bg-destructive text-white")}>
        <XIcon className="size-3" strokeWidth={3} />
      </span>
    );
  if (status === "skipped")
    return (
      <span className={cn(base, "border-border-strong text-muted-foreground")}>
        <MinusIcon className="size-3" />
      </span>
    );
  if (status === "cancelled")
    return (
      <span className={cn(base, "border-border-strong text-muted-foreground")}>
        <XIcon className="size-3" />
      </span>
    );
  return (
    <span className={cn(base, "border-dashed border-border-strong text-faint-foreground")}>
      <CircleDashedIcon className="size-3" />
    </span>
  );
}

export function StageTimeline({ stages }: { stages: JobStage[] }) {
  return (
    <ol className="relative grid gap-0">
      {stages.map((stage, index) => (
        <li key={stage.id} className="relative grid grid-cols-[20px_1fr] gap-3 pb-4">
          {index < stages.length - 1 && <span className="absolute top-5 left-[9.5px] h-[calc(100%-20px)] w-px bg-border" aria-hidden />}
          <StageIcon status={stage.status} />
          <div className="min-w-0">
            <div className="flex items-baseline justify-between gap-3">
              <span className="text-[13px] font-medium">
                {stage.label}
                {!stage.critical && <span className="ml-1.5 text-[11px] font-normal text-faint-foreground">optional</span>}
              </span>
              <span className="tabular shrink-0 text-[12px] text-muted-foreground">
                {stage.duration_ms !== null
                  ? formatDuration(stage.duration_ms)
                  : stage.status === "running"
                    ? `${Math.round(stage.progress * 100)}%`
                    : ""}
              </span>
            </div>
            {stage.status === "running" && <Progress value={stage.progress} className="mt-1.5" />}
            {stage.message && (
              <p
                className={cn("mt-0.5 text-[12.5px] break-words", stage.status === "failed" ? "text-destructive" : "text-muted-foreground")}
              >
                {stage.message}
              </p>
            )}
            {stage.attempts > 1 && <p className="text-[11.5px] text-faint-foreground">Attempt {stage.attempts}</p>}
          </div>
        </li>
      ))}
    </ol>
  );
}

export function JobDetailSheet({ jobId, onOpenChange }: { jobId: string | null; onOpenChange: (open: boolean) => void }) {
  const { data: job } = useJob(jobId);
  const [showTrace, setShowTrace] = useState(false);
  const retry = useApiMutation((mode: "failed" | "full") => api.post<Job>(`/jobs/${jobId}/retry`, { mode }), {
    onSuccess: () => toast.success("Job queued for retry"),
  });
  const cancel = useApiMutation(() => api.post<Job>(`/jobs/${jobId}/cancel`), { onSuccess: () => toast.success("Cancellation requested") });
  const finished = job && ["failed", "cancelled", "completed"].includes(job.status);
  const hasFailedStage = job?.stages?.some((s) => s.status === "failed");

  return (
    <Sheet
      open={!!jobId}
      onOpenChange={onOpenChange}
      title={job?.resource?.title ?? job?.title ?? "Job"}
      description={job ? `${humanize(job.kind)} job · created ${formatDate(job.created_at, true)}` : undefined}
      footer={
        job && (
          <>
            {(job.status === "queued" || job.status === "running") && (
              <Button
                variant="destructive-outline"
                onClick={() => cancel.mutate(undefined)}
                disabled={cancel.isPending || job.cancel_requested}
              >
                {job.cancel_requested ? "Cancelling…" : "Cancel job"}
              </Button>
            )}
            {finished && hasFailedStage && (
              <Button variant="outline" onClick={() => retry.mutate("failed")} disabled={retry.isPending}>
                <RotateCcwIcon /> Retry failed stage
              </Button>
            )}
            {finished && (
              <Button onClick={() => retry.mutate("full")} disabled={retry.isPending}>
                <RotateCcwIcon /> Retry entire pipeline
              </Button>
            )}
          </>
        )
      }
    >
      {!job ? (
        <p className="p-5 text-[13px] text-muted-foreground">Loading…</p>
      ) : (
        <div className="grid gap-5 p-5">
          <div className="flex items-center gap-3">
            <StatusBadge status={job.status} />
            {(job.status === "running" || job.status === "queued") && (
              <div className="flex flex-1 items-center gap-2">
                <Progress value={job.progress} />
                <span className="tabular text-[12px] text-muted-foreground">{Math.round(job.progress * 100)}%</span>
              </div>
            )}
          </div>
          {job.error_message && (
            <div className="rounded-md border border-destructive/25 bg-destructive-soft px-3 py-2 text-[12.5px] text-[#8f241e]">
              <div className="font-medium">{job.error_type ?? "Error"}</div>
              <div className="mt-0.5 break-words">{job.error_message}</div>
              {job.error_details && (
                <button type="button" className="mt-1.5 text-[12px] underline" onClick={() => setShowTrace((v) => !v)}>
                  {showTrace ? "Hide" : "Show"} technical details
                </button>
              )}
              {showTrace && (
                <pre className="mt-2 max-h-64 overflow-auto rounded bg-background/70 p-2 font-mono text-[11px] text-foreground">
                  {job.error_details}
                </pre>
              )}
            </div>
          )}
          <KeyValue
            items={[
              {
                label: "Resource",
                value: job.resource ? (
                  <Link className="hover:underline" href={`/resources/${job.resource.id}`}>
                    {job.resource.title}
                  </Link>
                ) : (
                  "—"
                ),
              },
              { label: "Current stage", value: job.current_stage ? humanize(job.current_stage) : "—" },
              {
                label: "Attempts",
                value: `${job.attempts} of ${job.max_attempts}${job.retry_count ? ` · retried ${job.retry_count}×` : ""}`,
              },
              { label: "Started", value: formatDate(job.started_at, true) },
              { label: "Finished", value: formatDate(job.finished_at, true) },
              { label: "Duration", value: formatDuration(job.duration_ms) },
              { label: "Warnings", value: job.warnings_count || "None" },
            ]}
          />
          <div>
            <h3 className="mb-3 text-[12px] font-medium tracking-wide text-muted-foreground uppercase">Stages</h3>
            <StageTimeline stages={job.stages ?? []} />
          </div>
        </div>
      )}
    </Sheet>
  );
}
