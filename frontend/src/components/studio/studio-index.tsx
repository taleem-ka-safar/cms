"use client";

import { SearchIcon, SparklesIcon } from "lucide-react";
import Link from "next/link";
import { useDeferredValue, useState } from "react";

import { useResources, useSystemInfo } from "@/lib/api/queries";
import { formatRelative } from "@/lib/format";

import { FileKindIcon } from "../common/file-icon";
import { EmptyState, LoadingRows, PageBody, PageHeader, Pagination, Panel } from "../common/page";
import { StatusBadge } from "../common/status";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Table, TBody, TD, TH, THead, TR } from "../ui/table";
import { AiStatusBanner } from "./ai-banner";

export function StudioIndex() {
  const { data: system } = useSystemInfo();
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const deferred = useDeferredValue(q.trim());
  const { data, isLoading } = useResources({
    q: deferred || undefined,
    processing_status: "processed,partial",
    page,
    page_size: 25,
    sort: deferred ? "relevance" : "updated",
  });

  return (
    <>
      <PageHeader
        title="Content Studio"
        description="Turn processed resources into summaries, study notes, explanations, definitions, formulas, flashcards and MCQs, grounded in the source pages."
      />
      <PageBody className="grid gap-4">
        <AiStatusBanner ai={system?.ai} />
        <Panel
          title="Choose a resource"
          description="Resources with extracted text"
          actions={
            <div className="relative w-72">
              <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-faint-foreground" />
              <Input
                value={q}
                onChange={(e) => {
                  setQ(e.target.value);
                  setPage(1);
                }}
                placeholder="Search…"
                className="h-7 pl-8"
              />
            </div>
          }
        >
          {isLoading || !data ? (
            <LoadingRows />
          ) : data.items.length === 0 ? (
            <EmptyState
              icon={SparklesIcon}
              title="No processed resources yet"
              description="Upload documents and wait for processing to finish. Their chapters and pages then become available here."
              action={
                <Button asChild size="sm">
                  <Link href="/upload">Upload</Link>
                </Button>
              }
            />
          ) : (
            <>
              <Table>
                <THead>
                  <tr>
                    <TH>Resource</TH>
                    <TH className="w-48">Classification</TH>
                    <TH className="w-20">Pages</TH>
                    <TH className="w-28">Status</TH>
                    <TH className="w-28">Updated</TH>
                    <TH className="w-28" />
                  </tr>
                </THead>
                <TBody>
                  {data.items.map((resource) => (
                    <TR key={resource.id}>
                      <TD>
                        <div className="flex items-center gap-2">
                          <FileKindIcon kind={resource.file_kind} />
                          <Link href={`/studio/${resource.id}`} className="truncate font-medium hover:underline">
                            {resource.title}
                          </Link>
                        </div>
                      </TD>
                      <TD className="text-[12.5px] text-muted-foreground">
                        {[resource.subject?.name, resource.class_level?.name].filter(Boolean).join(" · ") || "Unclassified"}
                      </TD>
                      <TD className="tabular text-muted-foreground">{resource.page_count ?? "—"}</TD>
                      <TD>
                        <StatusBadge status={resource.processing_status} />
                      </TD>
                      <TD className="text-muted-foreground">{formatRelative(resource.updated_at)}</TD>
                      <TD className="text-right">
                        <Button size="sm" variant="outline" asChild>
                          <Link href={`/studio/${resource.id}`}>
                            <SparklesIcon /> Open
                          </Link>
                        </Button>
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
              <Pagination page={page} pageSize={25} total={data.total} onPage={setPage} />
            </>
          )}
        </Panel>
      </PageBody>
    </>
  );
}
