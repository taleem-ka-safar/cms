"use client";

import { useState } from "react";

import { useHistory } from "@/lib/api/queries";
import { formatBytes, formatDate, formatDuration, humanize } from "@/lib/format";

import { EmptyState, LoadingRows, PageBody, Panel } from "../common/page";
import { StatusBadge } from "../common/status";
import { JobDetailSheet } from "../jobs/job-detail";
import { Badge } from "../ui/badge";
import { Table, TBody, TD, TH, THead, TR } from "../ui/table";

export function HistoryTab({ resourceId }: { resourceId: string }) {
  const { data, isLoading } = useHistory(resourceId);
  const [jobId, setJobId] = useState<string | null>(null);
  if (isLoading || !data) return <LoadingRows rows={8} className="p-6" />;
  return (
    <PageBody className="grid gap-5 xl:grid-cols-2">
      <Panel title="Jobs" description="Processing, OCR, generation and export jobs for this resource">
        {data.jobs.length === 0 ? (
          <EmptyState compact title="No jobs" />
        ) : (
          <Table>
            <THead>
              <tr>
                <TH>Job</TH>
                <TH>Status</TH>
                <TH>Duration</TH>
                <TH>Created</TH>
              </tr>
            </THead>
            <TBody>
              {data.jobs.map((job) => (
                <TR key={job.id} className="cursor-pointer" onClick={() => setJobId(job.id)}>
                  <TD>
                    <div className="font-medium">{job.title ?? humanize(job.kind)}</div>
                    {job.error_message && <div className="line-clamp-1 text-[12px] text-destructive">{job.error_message}</div>}
                  </TD>
                  <TD>
                    <StatusBadge status={job.status} />
                  </TD>
                  <TD className="tabular text-muted-foreground">{formatDuration(job.duration_ms)}</TD>
                  <TD className="text-muted-foreground">{formatDate(job.created_at, true)}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
      </Panel>
      <div className="grid content-start gap-5">
        <Panel title="Files and versions" description="Originals are immutable; replaced versions are retained">
          <Table>
            <THead>
              <tr>
                <TH>Role</TH>
                <TH>Name</TH>
                <TH>Size</TH>
                <TH>Created</TH>
              </tr>
            </THead>
            <TBody>
              {data.files.map((file) => (
                <TR key={file.id}>
                  <TD>
                    <div className="flex items-center gap-1.5">
                      {humanize(file.role)}
                      {file.role === "original" && (
                        <Badge tone={file.is_current ? "primary" : "neutral"}>
                          v{file.version}
                          {file.is_current ? " · current" : ""}
                        </Badge>
                      )}
                      {file.role === "optimized" && file.is_current && <Badge tone="success">current</Badge>}
                    </div>
                  </TD>
                  <TD className="max-w-[220px]">
                    <a className="block truncate hover:underline" href={`${file.url}?disposition=attachment`}>
                      {file.download_name ?? file.id}
                    </a>
                  </TD>
                  <TD className="tabular">{formatBytes(file.size_bytes)}</TD>
                  <TD className="text-muted-foreground">{formatDate(file.created_at, true)}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </Panel>
        <Panel title="Activity">
          {data.activity.length === 0 ? (
            <EmptyState compact title="No activity recorded" />
          ) : (
            <ol className="grid gap-0.5 px-4 py-3">
              {data.activity.map((event) => (
                <li key={event.id} className="grid grid-cols-[1fr_auto] gap-3 py-1 text-[12.5px]">
                  <span>{event.message}</span>
                  <span className="text-faint-foreground">{formatDate(event.created_at, true)}</span>
                </li>
              ))}
            </ol>
          )}
        </Panel>
      </div>
      <JobDetailSheet jobId={jobId} onOpenChange={(open) => !open && setJobId(null)} />
    </PageBody>
  );
}
