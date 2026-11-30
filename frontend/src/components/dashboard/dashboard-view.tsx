"use client";

import { ArrowRightIcon, ListChecksIcon, UploadIcon, WorkflowIcon } from "lucide-react";
import Link from "next/link";

import { EmptyState, ErrorState, LoadingRows, Metric, PageBody, PageHeader, Panel } from "@/components/common/page";
import { StatusBadge } from "@/components/common/status";
import { FileKindIcon } from "@/components/common/file-icon";
import { QuickUpload } from "@/components/upload/quick-upload";
import { Button } from "@/components/ui/button";
import { Progress, Skeleton } from "@/components/ui/primitives";
import type { Dashboard, Job } from "@/lib/api/types";
import { useDashboard } from "@/lib/api/queries";
import { formatBytes, formatNumber, formatPercent, formatRelative, humanize } from "@/lib/format";

function ActivityChart({ series }: { series: Dashboard["activity_series"] }) {
  const max = Math.max(1, ...series.map((d) => Math.max(d.uploaded, d.processed)));
  const totalUploaded = series.reduce((sum, d) => sum + d.uploaded, 0);
  return (
    <div className="px-4 pt-3 pb-3">
      <div className="mb-3 flex items-center gap-4 text-[12px] text-muted-foreground">
        <span className="flex items-center gap-1.5">
          <span className="size-2 rounded-sm bg-primary" /> Uploaded
        </span>
        <span className="flex items-center gap-1.5">
          <span className="size-2 rounded-sm bg-[#8fc7be]" /> Processed
        </span>
        <span className="flex items-center gap-1.5">
          <span className="size-2 rounded-sm bg-destructive" /> Failed
        </span>
      </div>
      {totalUploaded === 0 && series.every((d) => d.processed === 0) ? (
        <p className="py-8 text-center text-[12.5px] text-muted-foreground">No uploads or processing in the last 14 days.</p>
      ) : (
        <div className="flex h-32 items-end gap-1.5" role="img" aria-label="Uploads and processing per day">
          {series.map((day) => (
            <div
              key={day.date}
              className="group flex h-full flex-1 flex-col justify-end"
              title={`${day.date}: ${day.uploaded} uploaded, ${day.processed} processed, ${day.failed} failed`}
            >
              <div className="flex items-end justify-center gap-[2px]" style={{ height: "100%" }}>
                <div
                  className="w-1/3 rounded-t-[2px] bg-primary"
                  style={{ height: `${(day.uploaded / max) * 100}%`, minHeight: day.uploaded ? 2 : 0 }}
                />
                <div
                  className="w-1/3 rounded-t-[2px] bg-[#8fc7be]"
                  style={{ height: `${(day.processed / max) * 100}%`, minHeight: day.processed ? 2 : 0 }}
                />
                {day.failed > 0 && (
                  <div className="w-1/4 rounded-t-[2px] bg-destructive" style={{ height: `${(day.failed / max) * 100}%`, minHeight: 2 }} />
                )}
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="mt-1.5 flex justify-between text-[11px] text-faint-foreground">
        <span>{series[0]?.date.slice(5)}</span>
        <span>Today</span>
      </div>
    </div>
  );
}

function JobRow({ job }: { job: Job }) {
  const active = job.status === "running" || job.status === "queued";
  return (
    <li className="flex items-center gap-3 px-4 py-2.5">
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <Link
            href={job.resource ? `/resources/${job.resource.id}` : "/processing"}
            className="truncate text-[13px] font-medium hover:underline"
          >
            {job.resource?.title ?? job.title ?? humanize(job.kind)}
          </Link>
          <span className="shrink-0 text-[11.5px] text-faint-foreground">{humanize(job.kind)}</span>
        </div>
        {active ? (
          <div className="mt-1.5 flex items-center gap-2">
            <Progress value={job.progress} className="max-w-48" />
            <span className="truncate text-[12px] text-muted-foreground">{job.progress_message ?? "Waiting for a worker"}</span>
          </div>
        ) : (
          <div className="truncate text-[12px] text-muted-foreground">
            {job.error_message ?? job.progress_message ?? formatRelative(job.finished_at ?? job.created_at)}
          </div>
        )}
      </div>
      <StatusBadge status={job.status} />
    </li>
  );
}

export function DashboardView() {
  const { data, error, isLoading, refetch } = useDashboard();

  if (error) {
    return (
      <>
        <PageHeader title="Dashboard" />
        <ErrorState error={error} onRetry={() => refetch()} />
      </>
    );
  }

  const savedPct =
    data && data.storage.optimized_resources > 0 && data.storage.saved_bytes > 0
      ? (data.storage.saved_bytes / (data.storage.saved_bytes + data.storage.optimized_bytes)) * 100
      : null;

  return (
    <>
      <PageHeader
        title="Dashboard"
        description="Live state of uploads, processing and content review."
        actions={
          <>
            <Button variant="outline" asChild>
              <Link href="/processing">
                <WorkflowIcon /> Pipeline
              </Link>
            </Button>
            <Button asChild>
              <Link href="/upload">
                <UploadIcon /> Upload
              </Link>
            </Button>
          </>
        }
      />
      <PageBody className="grid gap-5">
        {isLoading || !data ? (
          <Skeleton className="h-[86px]" />
        ) : (
          <div className="grid grid-cols-2 divide-x divide-y overflow-hidden rounded-lg border md:grid-cols-3 md:divide-y-0 xl:grid-cols-6">
            <Metric
              label="Resources"
              value={formatNumber(data.resources.total)}
              hint={`${formatNumber(data.resources.processed)} processed`}
              href="/library"
            />
            <Metric
              label="Processing"
              value={formatNumber(data.jobs.running + data.jobs.queued)}
              hint={`${data.jobs.running} running · ${data.jobs.queued} queued`}
              href="/processing"
            />
            <Metric
              label="Failed jobs"
              value={formatNumber(data.jobs.failed)}
              hint={`${data.jobs.failed_last_7_days} in the last 7 days`}
              tone={data.jobs.failed > 0 ? "danger" : undefined}
              href="/processing?status=failed"
            />
            <Metric
              label="Pending review"
              value={formatNumber(data.content.pending_review)}
              hint={`${formatNumber(data.content.approved)} approved`}
              tone={data.content.pending_review > 0 ? "warning" : undefined}
              href="/content"
            />
            <Metric
              label="MCQs"
              value={formatNumber(data.content.mcqs_total)}
              hint={`${formatNumber(data.content.mcqs_approved)} approved`}
              href="/content?type=mcq"
            />
            <Metric
              label="Storage saved"
              value={formatBytes(data.storage.saved_bytes)}
              hint={
                savedPct !== null
                  ? `${formatPercent(savedPct)} across ${data.storage.optimized_resources} optimized`
                  : "No optimized files yet"
              }
              tone={data.storage.saved_bytes > 0 ? "success" : undefined}
              href="/settings/storage"
            />
          </div>
        )}

        <div className="grid gap-5 xl:grid-cols-[1fr_380px]">
          <div className="grid min-w-0 gap-5">
            <Panel title="Processing activity" description="Last 14 days">
              {data ? <ActivityChart series={data.activity_series} /> : <LoadingRows rows={3} />}
            </Panel>
            <Panel
              title="Recent resources"
              actions={
                <Button variant="ghost" size="sm" asChild>
                  <Link href="/library">
                    Library <ArrowRightIcon />
                  </Link>
                </Button>
              }
            >
              {!data ? (
                <LoadingRows rows={4} />
              ) : data.recent_resources.length === 0 ? (
                <EmptyState
                  compact
                  icon={UploadIcon}
                  title="No resources yet"
                  description="Upload textbooks, notes, slides or images to start building structured content."
                  action={
                    <Button asChild size="sm">
                      <Link href="/upload">Upload files</Link>
                    </Button>
                  }
                />
              ) : (
                <ul className="divide-y">
                  {data.recent_resources.map((resource) => (
                    <li key={resource.id} className="flex items-center gap-3 px-4 py-2.5">
                      <FileKindIcon kind={resource.file_kind} />
                      <div className="min-w-0 flex-1">
                        <Link href={`/resources/${resource.id}`} className="block truncate text-[13px] font-medium hover:underline">
                          {resource.title}
                        </Link>
                        <div className="truncate text-[12px] text-muted-foreground">
                          {[
                            resource.subject?.name,
                            resource.class_level?.name,
                            resource.page_count ? `${resource.page_count} pages` : null,
                            formatBytes(resource.size_bytes),
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </div>
                      </div>
                      <span className="hidden text-[12px] text-faint-foreground sm:block">{formatRelative(resource.created_at)}</span>
                      <StatusBadge status={resource.processing_status} />
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
            <Panel title="Batches" description="Most recent upload batches">
              {!data ? (
                <LoadingRows rows={3} />
              ) : data.batches.length === 0 ? (
                <EmptyState compact title="No batches" description="Each upload session creates a batch so you can follow it as a group." />
              ) : (
                <ul className="divide-y">
                  {data.batches.map((batch) => (
                    <li key={batch.id} className="grid grid-cols-[1fr_160px_auto] items-center gap-4 px-4 py-2.5">
                      <div className="min-w-0">
                        <Link href={`/processing?batch=${batch.id}`} className="block truncate text-[13px] font-medium hover:underline">
                          {batch.name}
                        </Link>
                        <div className="text-[12px] text-muted-foreground">
                          {batch.stats.resources} files · {formatRelative(batch.created_at)}
                        </div>
                      </div>
                      <Progress value={batch.stats.progress} tone={batch.stats.failed > 0 ? "warning" : "primary"} />
                      <span className="tabular w-24 text-right text-[12px] text-muted-foreground">
                        {batch.stats.completed}/{batch.stats.resources} done{batch.stats.failed ? ` · ${batch.stats.failed} failed` : ""}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>

          <div className="grid min-w-0 content-start gap-5">
            <QuickUpload />
            <Panel
              title="Processing jobs"
              actions={
                <Button variant="ghost" size="sm" asChild>
                  <Link href="/processing">
                    All <ArrowRightIcon />
                  </Link>
                </Button>
              }
            >
              {!data ? (
                <LoadingRows rows={4} />
              ) : data.recent_jobs.length === 0 ? (
                <EmptyState
                  compact
                  icon={WorkflowIcon}
                  title="No jobs yet"
                  description="Jobs appear when files are uploaded or content is generated."
                />
              ) : (
                <ul className="divide-y">
                  {data.recent_jobs.map((job) => (
                    <JobRow key={job.id} job={job} />
                  ))}
                </ul>
              )}
            </Panel>
            {data && data.failed_jobs.length > 0 && (
              <Panel
                title="Failed jobs"
                actions={
                  <Button variant="ghost" size="sm" asChild>
                    <Link href="/processing?status=failed">Review</Link>
                  </Button>
                }
              >
                <ul className="divide-y">
                  {data.failed_jobs.map((job) => (
                    <JobRow key={job.id} job={job} />
                  ))}
                </ul>
              </Panel>
            )}
            <Panel
              title="Pending review"
              actions={
                <Button variant="ghost" size="sm" asChild>
                  <Link href="/content">Review</Link>
                </Button>
              }
            >
              {!data ? (
                <LoadingRows rows={3} />
              ) : data.pending_review_items.length === 0 ? (
                <EmptyState
                  compact
                  icon={ListChecksIcon}
                  title="Nothing to review"
                  description="Generated summaries, notes and MCQs will wait here for approval."
                />
              ) : (
                <ul className="divide-y">
                  {data.pending_review_items.map((item) => (
                    <li key={`${item.entity_type}-${item.id}`} className="px-4 py-2.5">
                      <Link href={`/content?type=${item.entity_type}&item=${item.id}`} className="line-clamp-2 text-[13px] hover:underline">
                        {item.label}
                      </Link>
                      <div className="mt-0.5 flex items-center gap-2 text-[12px] text-muted-foreground">
                        <span>{humanize(item.entity_type === "content" ? "learning content" : item.entity_type)}</span>
                        {item.flagged && <span className="text-warning">Flagged</span>}
                        <span>{formatRelative(item.created_at)}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
            <Panel title="Recent activity">
              {!data ? (
                <LoadingRows rows={4} />
              ) : data.activity.length === 0 ? (
                <EmptyState compact title="No activity yet" />
              ) : (
                <ol className="grid gap-0.5 px-4 py-3">
                  {data.activity.map((event) => (
                    <li key={event.id} className="grid grid-cols-[1fr_auto] gap-3 py-1 text-[12.5px]">
                      {event.resource_id ? (
                        <Link href={`/resources/${event.resource_id}`} className="truncate hover:underline">
                          {event.message}
                        </Link>
                      ) : (
                        <span className="truncate">{event.message}</span>
                      )}
                      <span className="text-faint-foreground">{formatRelative(event.created_at)}</span>
                    </li>
                  ))}
                </ol>
              )}
            </Panel>
          </div>
        </div>
      </PageBody>
    </>
  );
}
