"use client";

import { CheckCircle2Icon, CircleAlertIcon, CopyIcon, LoaderCircleIcon, RotateCwIcon, XIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { formatBytes } from "@/lib/format";
import type { UploadItem, UploadManager } from "@/lib/upload/manager";
import { cn } from "@/lib/utils";

import { ConfirmDialog } from "../ui/dialog";
import { Button } from "../ui/button";
import { Progress, Tooltip } from "../ui/primitives";
import { Badge } from "../ui/badge";

const LABELS: Record<UploadItem["status"], string> = {
  queued: "Waiting",
  uploading: "Uploading",
  finalizing: "Verifying",
  done: "Uploaded",
  duplicate: "Duplicate",
  skipped: "Skipped",
  linked: "Linked",
  replaced: "Replaced",
  error: "Failed",
  cancelled: "Cancelled",
};

function StatusIcon({ status }: { status: UploadItem["status"] }) {
  if (status === "uploading" || status === "finalizing") return <LoaderCircleIcon className="size-4 animate-spin text-info" />;
  if (status === "done" || status === "linked" || status === "replaced") return <CheckCircle2Icon className="size-4 text-success" />;
  if (status === "error") return <CircleAlertIcon className="size-4 text-destructive" />;
  if (status === "duplicate") return <CopyIcon className="size-4 text-warning" />;
  return <span className="block size-4 rounded-full border-2 border-border-strong" />;
}

function DuplicateActions({ item, manager }: { item: UploadItem; manager: UploadManager }) {
  const [confirmReplace, setConfirmReplace] = useState(false);
  const existing = item.duplicate;
  return (
    <div className="mt-2 rounded-md border border-warning/30 bg-warning-soft px-3 py-2 text-[12.5px]">
      <p className="text-[#7a4304]">
        {item.duplicateKind === "exact"
          ? "An identical file is already in the library: "
          : "A different file with the same name exists in this folder: "}
        {existing && (
          <Link href={`/resources/${existing.id}`} className="font-medium underline" target="_blank">
            {existing.title}
          </Link>
        )}
        {item.duplicateKind === "same_name" && " It may be a newer version."}
      </p>
      <div className="mt-2 flex flex-wrap gap-1.5">
        <Button size="sm" variant="outline" onClick={() => manager.resolveDuplicate(item.key, "skip")}>
          Ignore this upload
        </Button>
        <Button size="sm" variant="outline" onClick={() => manager.resolveDuplicate(item.key, "keep_both")}>
          Keep both
        </Button>
        {item.duplicateKind === "exact" && (
          <Button size="sm" variant="outline" onClick={() => manager.resolveDuplicate(item.key, "link")}>
            Link to existing
          </Button>
        )}
        {item.duplicateKind === "same_name" && (
          <Button size="sm" variant="destructive-outline" onClick={() => setConfirmReplace(true)}>
            Replace existing…
          </Button>
        )}
      </div>
      {item.error && <p className="mt-1.5 text-destructive">{item.error}</p>}
      <ConfirmDialog
        open={confirmReplace}
        onOpenChange={setConfirmReplace}
        title="Replace the existing file?"
        description={
          <>
            <strong>{existing?.title}</strong> will use the new file and be processed again. The previous original stays in storage as
            version history and nothing is deleted. Generated content keeps its reference to the old version.
          </>
        }
        confirmLabel="Replace and reprocess"
        destructive
        onConfirm={() => {
          setConfirmReplace(false);
          void manager.resolveDuplicate(item.key, "replace");
        }}
      />
    </div>
  );
}

export function UploadQueue({ items, manager }: { items: UploadItem[]; manager: UploadManager }) {
  if (items.length === 0) return null;
  return (
    <ul className="divide-y" data-testid="upload-queue">
      {items.map((item) => {
        const progress = item.size ? item.bytesSent / item.size : 0;
        const active = item.status === "uploading" || item.status === "finalizing";
        return (
          <li key={item.key} className="px-4 py-2.5" data-status={item.status}>
            <div className="flex items-center gap-3">
              <StatusIcon status={item.status} />
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="truncate text-[13px] font-medium" title={item.relativePath ?? item.name}>
                    {item.name}
                  </span>
                  {item.relativePath && (
                    <span className="hidden truncate text-[11.5px] text-faint-foreground md:inline">
                      {item.relativePath.split("/").slice(0, -1).join("/")}
                    </span>
                  )}
                </div>
                <div className="mt-1 flex items-center gap-2">
                  {(active || item.status === "queued") && <Progress value={progress} className="max-w-56" />}
                  <span className={cn("text-[12px] text-muted-foreground tabular", item.status === "error" && "text-destructive")}>
                    {item.status === "error"
                      ? item.error
                      : item.status === "uploading"
                        ? `${formatBytes(item.bytesSent)} of ${formatBytes(item.size)}${item.bytesPerSecond ? ` · ${formatBytes(item.bytesPerSecond)}/s` : ""}`
                        : item.status === "finalizing"
                          ? "Checking file and duplicates…"
                          : formatBytes(item.size)}
                  </span>
                </div>
              </div>
              <Badge
                tone={
                  item.status === "error"
                    ? "danger"
                    : item.status === "duplicate"
                      ? "warning"
                      : item.status === "done"
                        ? "success"
                        : "neutral"
                }
              >
                {LABELS[item.status]}
              </Badge>
              <div className="flex w-[68px] justify-end gap-0.5">
                {item.resourceId && ["done", "linked", "replaced", "skipped"].includes(item.status) && (
                  <Button size="sm" variant="ghost" asChild>
                    <Link href={`/resources/${item.resourceId}`}>Open</Link>
                  </Button>
                )}
                {(item.status === "error" || item.status === "cancelled") && item.errorCode !== "invalid_file" && (
                  <Tooltip content="Retry (resumes from the last uploaded chunk)">
                    <Button size="icon-sm" variant="ghost" onClick={() => manager.retry(item.key)} aria-label="Retry">
                      <RotateCwIcon />
                    </Button>
                  </Tooltip>
                )}
                {["queued", "uploading", "duplicate"].includes(item.status) && (
                  <Tooltip content="Cancel">
                    <Button size="icon-sm" variant="ghost" onClick={() => manager.cancel(item.key)} aria-label="Cancel">
                      <XIcon />
                    </Button>
                  </Tooltip>
                )}
              </div>
            </div>
            {item.status === "duplicate" && <DuplicateActions item={item} manager={manager} />}
          </li>
        );
      })}
    </ul>
  );
}
