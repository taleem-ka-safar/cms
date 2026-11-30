"use client";

import { ArrowRightIcon, DownloadIcon, SparklesIcon } from "lucide-react";
import Link from "next/link";

import type { ResourceSummary } from "@/lib/api/types";
import { formatBytes, formatDate, humanize } from "@/lib/format";

import { Thumbnail } from "../common/file-icon";
import { KeyValue } from "../common/page";
import { StatusBadge } from "../common/status";
import { Button } from "../ui/button";
import { Sheet } from "../ui/dialog";

export function ResourcePreview({ resource, onOpenChange }: { resource: ResourceSummary | null; onOpenChange: (open: boolean) => void }) {
  return (
    <Sheet
      open={!!resource}
      onOpenChange={onOpenChange}
      title={resource?.title ?? ""}
      description={resource?.original_filename}
      width="max-w-md"
      footer={
        resource && (
          <>
            <Button variant="outline" asChild>
              <Link href={`/studio/${resource.id}`}>
                <SparklesIcon /> Content Studio
              </Link>
            </Button>
            <Button asChild>
              <Link href={`/resources/${resource.id}`}>
                Open workspace <ArrowRightIcon />
              </Link>
            </Button>
          </>
        )
      }
    >
      {resource && (
        <div className="grid gap-4 p-5">
          <Thumbnail url={resource.thumbnail_url} kind={resource.file_kind} className="mx-auto aspect-[3/4] w-56" />
          <div className="flex flex-wrap gap-1.5">
            <StatusBadge status={resource.processing_status} />
            <StatusBadge status={resource.text_status} label={`Text: ${humanize(resource.text_status)}`} />
            {resource.ocr_status !== "not_needed" && (
              <StatusBadge status={resource.ocr_status} label={`OCR: ${humanize(resource.ocr_status)}`} />
            )}
          </div>
          <KeyValue
            items={[
              { label: "Type", value: resource.file_kind.toUpperCase() },
              { label: "Pages", value: resource.page_count ?? "—" },
              { label: "Size", value: formatBytes(resource.size_bytes) },
              { label: "Optimized", value: resource.optimized_size_bytes ? formatBytes(resource.optimized_size_bytes) : "—" },
              { label: "Language", value: resource.language ?? "—" },
              { label: "Class", value: resource.class_level?.name ?? "—" },
              { label: "Subject", value: resource.subject?.name ?? "—" },
              { label: "Chapter", value: resource.chapter?.name ?? "—" },
              { label: "Category", value: resource.resource_type?.name ?? "—" },
              { label: "Uploaded", value: formatDate(resource.created_at, true) },
            ]}
          />
          <Button variant="outline" size="sm" asChild className="justify-self-start">
            <a href={`/api/resources/${resource.id}/text?format=txt`} download>
              <DownloadIcon /> Download text
            </a>
          </Button>
        </div>
      )}
    </Sheet>
  );
}
