"use client";

import {
  ArchiveIcon,
  ArchiveRestoreIcon,
  ChevronDownIcon,
  DownloadIcon,
  FileTextIcon,
  HistoryIcon,
  InfoIcon,
  ListTreeIcon,
  PackageIcon,
  RefreshCwIcon,
  ScanTextIcon,
  SparklesIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { toast } from "sonner";

import { api } from "@/lib/api/client";
import { useApiMutation, useResource, useSystemInfo } from "@/lib/api/queries";
import type { ExportRecord, Job, ResourceDetail } from "@/lib/api/types";
import { formatBytes, humanize } from "@/lib/format";

import { FileKindIcon } from "../common/file-icon";
import { ErrorState, LoadingRows, Notice, PageHeader } from "../common/page";
import { StatusBadge } from "../common/status";
import { Button } from "../ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Progress,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "../ui/primitives";
import { DocumentTab } from "./document-tab";
import { HistoryTab } from "./history-tab";
import { OverviewTab } from "./overview-tab";
import { StructureTab } from "./structure-tab";
import { TextTab } from "./text-tab";

function ActiveJobBanner({ resource }: { resource: ResourceDetail }) {
  const job = resource.jobs.find((j) => j.status === "running" || j.status === "queued");
  if (!job) return null;
  const stage = job.stages?.find((s) => s.name === job.current_stage);
  return (
    <div className="flex items-center gap-4 border-b bg-info-soft px-6 py-2.5 text-[12.5px] text-[#1d3f8f]">
      <span className="font-medium">{job.status === "queued" ? "Queued" : "Processing"}</span>
      <Progress value={job.progress} className="max-w-64 bg-white/70" />
      <span className="truncate">
        {job.status === "queued"
          ? (job.progress_message ?? "Waiting for a worker")
          : (stage?.message ?? stage?.label ?? job.progress_message)}
      </span>
      <Link href={`/processing?status=active`} className="ml-auto shrink-0 underline">
        Pipeline
      </Link>
    </div>
  );
}

export function ResourceWorkspace({ id }: { id: string }) {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const tab = params.get("tab") ?? "overview";
  const { data: resource, error, isLoading, refetch } = useResource(id);
  const { data: system } = useSystemInfo();

  const setTab = (value: string) => {
    const next = new URLSearchParams(params.toString());
    next.set("tab", value);
    if (value !== "text") next.delete("page");
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  };

  const reprocess = useApiMutation((body: { mode: string; profile?: string }) => api.post<Job>(`/resources/${id}/reprocess`, body), {
    onSuccess: (_job, body) => toast.success(`${humanize(body.mode === "full" ? "reprocessing" : body.mode)} queued`),
  });
  const archive = useApiMutation((archived: boolean) => api.post(`/resources/${id}/${archived ? "archive" : "restore"}`), {
    onSuccess: (_r, archived) => toast.success(archived ? "Archived" : "Restored"),
  });
  const exportPackage = useApiMutation(
    () => api.post<ExportRecord>("/exports", { scope: "resources", resource_ids: [id], statuses: "approved" }),
    {
      onSuccess: () => {
        toast.success("Package export queued");
        router.push("/exports");
      },
    },
  );

  if (error) return <ErrorState error={error} onRetry={() => refetch()} />;
  if (isLoading || !resource) return <LoadingRows rows={10} className="p-6" />;

  const busy = resource.jobs.some((j) => j.status === "queued" || j.status === "running");
  const canOcr = resource.file_kind === "pdf" || resource.file_kind === "image";

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: "Library", href: "/library" }, { label: resource.title }]}
        title={
          <span className="flex items-center gap-2">
            <FileKindIcon kind={resource.file_kind} className="size-5" />
            <span className="truncate">{resource.title}</span>
          </span>
        }
        description={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <StatusBadge status={resource.processing_status} />
            <span>{resource.original_filename}</span>
            <span>{formatBytes(resource.size_bytes)}</span>
            {resource.page_count ? (
              <span>
                {resource.page_count} {resource.inspection.unit ? `${resource.inspection.unit}s` : "pages"}
              </span>
            ) : null}
            {resource.is_archived && <StatusBadge status="cancelled" label="Archived" />}
          </span>
        }
        actions={
          <>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline">
                  <DownloadIcon /> Download <ChevronDownIcon className="size-3.5" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                <DropdownMenuLabel>Files</DropdownMenuLabel>
                {resource.files.original && (
                  <DropdownMenuItem asChild>
                    <a href={`${resource.files.original.url}?disposition=attachment`}>
                      Original ({formatBytes(resource.files.original.size_bytes)})
                    </a>
                  </DropdownMenuItem>
                )}
                {resource.files.optimized && (
                  <DropdownMenuItem asChild>
                    <a href={`${resource.files.optimized.url}?disposition=attachment`}>
                      Optimized {resource.files.optimized.profile ? `· ${humanize(resource.files.optimized.profile)}` : ""} (
                      {formatBytes(resource.files.optimized.size_bytes)})
                    </a>
                  </DropdownMenuItem>
                )}
                {resource.files.variants.map((variant) => (
                  <DropdownMenuItem key={variant.id} asChild>
                    <a href={`${variant.url}?disposition=attachment`}>
                      {variant.variant?.toUpperCase()} variant ({formatBytes(variant.size_bytes)})
                    </a>
                  </DropdownMenuItem>
                ))}
                <DropdownMenuSeparator />
                <DropdownMenuLabel>Extracted text</DropdownMenuLabel>
                <DropdownMenuItem asChild>
                  <a href={`/api/resources/${id}/text?format=txt`}>Plain text (.txt)</a>
                </DropdownMenuItem>
                <DropdownMenuItem asChild>
                  <a href={`/api/resources/${id}/text?format=md`}>Markdown (.md)</a>
                </DropdownMenuItem>
                <DropdownMenuItem asChild>
                  <a href={`/api/resources/${id}/text?format=json`}>Per-page JSON</a>
                </DropdownMenuItem>
                <DropdownMenuItem asChild>
                  <a href={`/api/resources/${id}/text?format=txt&layer=raw`}>Raw extraction (.txt)</a>
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => exportPackage.mutate(undefined)}>
                  <PackageIcon /> Complete package (ZIP)…
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline" disabled={busy}>
                  <RefreshCwIcon /> Reprocess <ChevronDownIcon className="size-3.5" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                <DropdownMenuItem onSelect={() => reprocess.mutate({ mode: "full" })}>Run full pipeline again</DropdownMenuItem>
                {canOcr && (
                  <>
                    <DropdownMenuSeparator />
                    <DropdownMenuLabel>Optimize with profile</DropdownMenuLabel>
                    {["balanced", "web", "high_quality", "custom"].map((profile) => (
                      <DropdownMenuItem key={profile} onSelect={() => reprocess.mutate({ mode: "optimize", profile })}>
                        {humanize(profile)}
                      </DropdownMenuItem>
                    ))}
                    <DropdownMenuSeparator />
                    <DropdownMenuItem onSelect={() => reprocess.mutate({ mode: "ocr" })}>Re-run OCR on all pages</DropdownMenuItem>
                  </>
                )}
                <DropdownMenuItem onSelect={() => reprocess.mutate({ mode: "structure" })}>Detect chapters & topics again</DropdownMenuItem>
                {system?.ai.configured && (
                  <DropdownMenuItem onSelect={() => reprocess.mutate({ mode: "analyze" })}>
                    <SparklesIcon /> Run AI document analysis
                  </DropdownMenuItem>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
            <Button
              variant="ghost"
              size="icon"
              onClick={() => archive.mutate(!resource.is_archived)}
              aria-label={resource.is_archived ? "Restore" : "Archive"}
            >
              {resource.is_archived ? <ArchiveRestoreIcon /> : <ArchiveIcon />}
            </Button>
            <Button asChild>
              <Link href={`/studio/${id}`}>
                <SparklesIcon /> Content Studio
              </Link>
            </Button>
          </>
        }
      />
      <ActiveJobBanner resource={resource} />
      {resource.processing_status === "failed" && resource.last_error && (
        <div className="px-6 pt-4">
          <Notice
            tone="danger"
            title="Processing failed"
            action={
              <Button size="sm" variant="outline" onClick={() => setTab("history")}>
                Details
              </Button>
            }
          >
            {resource.last_error}
          </Notice>
        </div>
      )}
      <Tabs value={tab} onValueChange={setTab} className="mt-1">
        <TabsList className="px-6">
          <TabsTrigger value="overview">
            <InfoIcon /> Overview
          </TabsTrigger>
          <TabsTrigger value="document">
            <FileTextIcon /> Document
          </TabsTrigger>
          <TabsTrigger value="text">
            <ScanTextIcon /> Text & OCR
          </TabsTrigger>
          <TabsTrigger value="structure">
            <ListTreeIcon /> Structure
          </TabsTrigger>
          <TabsTrigger value="history">
            <HistoryIcon /> History
          </TabsTrigger>
        </TabsList>
        <TabsContent value="overview">
          <OverviewTab resource={resource} onOpenTab={setTab} />
        </TabsContent>
        <TabsContent value="document">
          <DocumentTab resource={resource} />
        </TabsContent>
        <TabsContent value="text">
          <TextTab resource={resource} />
        </TabsContent>
        <TabsContent value="structure">
          <StructureTab resource={resource} />
        </TabsContent>
        <TabsContent value="history">
          <HistoryTab resourceId={id} />
        </TabsContent>
      </Tabs>
    </>
  );
}
