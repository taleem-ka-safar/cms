"use client";

import { ChevronLeftIcon, ChevronRightIcon } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

import { usePage } from "@/lib/api/queries";
import { cn } from "@/lib/utils";

import { LoadingRows } from "../common/page";
import { PageImage } from "../resource/page-image";
import { Button } from "../ui/button";
import { Sheet } from "../ui/dialog";
import { Segmented } from "../ui/primitives";

function normalize(value: string) {
  return value.toLowerCase().replace(/\s+/g, " ");
}

/** Highlights the evidence quote (or its longest matching run of words) in the page text. */
function HighlightedText({ text, quote }: { text: string; quote: string | null }) {
  const parts = useMemo(() => {
    if (!quote) return [{ text, hit: false }];
    const words = quote.split(/\s+/).filter((w) => w.length > 0);
    const lower = normalize(text);
    for (let size = words.length; size >= Math.min(4, words.length); size -= 1) {
      for (let start = 0; start + size <= words.length; start += 1) {
        const needle = normalize(words.slice(start, start + size).join(" "));
        const index = lower.indexOf(needle);
        if (index >= 0) {
          // map index in normalized text back to the original (whitespace-collapsed) text
          let original = 0;
          let normalizedPos = 0;
          while (normalizedPos < index && original < text.length) {
            if (/\s/.test(text[original])) {
              while (original < text.length && /\s/.test(text[original])) original += 1;
              normalizedPos += 1;
            } else {
              original += 1;
              normalizedPos += 1;
            }
          }
          let end = original;
          let consumed = 0;
          while (consumed < needle.length && end < text.length) {
            if (/\s/.test(text[end])) {
              while (end < text.length && /\s/.test(text[end])) end += 1;
              consumed += 1;
            } else {
              end += 1;
              consumed += 1;
            }
          }
          return [
            { text: text.slice(0, original), hit: false },
            { text: text.slice(original, end), hit: true },
            { text: text.slice(end), hit: false },
          ];
        }
      }
    }
    return [{ text, hit: false }];
  }, [text, quote]);
  return (
    <div className="text-layer" dir="auto">
      {parts.map((part, index) =>
        part.hit ? (
          <mark key={index} className="hit" data-testid="evidence-highlight">
            {part.text}
          </mark>
        ) : (
          <span key={index}>{part.text}</span>
        ),
      )}
    </div>
  );
}

/** Cited source pages with the evidence quote highlighted; used in the sheet and in focus review. */
export function SourcePanel({
  resourceId,
  pages,
  quote,
  active = true,
  className,
}: {
  resourceId: string;
  pages: number[];
  quote: string | null;
  active?: boolean;
  className?: string;
}) {
  const sorted = [...new Set(pages)].sort((a, b) => a - b);
  const [index, setIndex] = useState(0);
  const [view, setView] = useState<"text" | "image">("text");
  const current = sorted[Math.min(index, sorted.length - 1)] ?? null;
  const { data: page, isLoading } = usePage(resourceId, active ? current : null);

  if (current === null) return <p className={cn("p-5 text-[13px] text-muted-foreground", className)}>This item has no page reference.</p>;
  return (
    <div className={cn("grid gap-3 p-5", className)}>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <Button
            size="icon-sm"
            variant="outline"
            disabled={index === 0}
            onClick={() => setIndex((i) => i - 1)}
            aria-label="Previous cited page"
          >
            <ChevronLeftIcon />
          </Button>
          <span className="text-[13px] font-medium">Page {current}</span>
          <Button
            size="icon-sm"
            variant="outline"
            disabled={index >= sorted.length - 1}
            onClick={() => setIndex((i) => i + 1)}
            aria-label="Next cited page"
          >
            <ChevronRightIcon />
          </Button>
        </div>
        <div className="flex items-center gap-2">
          <Segmented
            value={view}
            onChange={setView}
            options={[
              { value: "text", label: "Text" },
              { value: "image", label: "Page image" },
            ]}
          />
          <Button size="sm" variant="ghost" asChild>
            <Link href={`/resources/${resourceId}?tab=text&page=${current}`}>Open in workspace</Link>
          </Button>
        </div>
      </div>
      {quote && (
        <div className="rounded-md border bg-surface px-3 py-2 text-[12.5px]">
          <span className="font-medium">Evidence quoted by the model: </span>
          <span className="text-muted-foreground">“{quote}”</span>
        </div>
      )}
      {view === "image" ? (
        <PageImage resourceId={resourceId} page={current} width={1000} />
      ) : isLoading || !page ? (
        <LoadingRows rows={6} />
      ) : (
        <div className="rounded-md border p-3">
          <HighlightedText text={page.best_text} quote={quote} />
        </div>
      )}
    </div>
  );
}

export function SourceViewer({
  resourceId,
  pages,
  quote,
  open,
  onOpenChange,
  title,
}: {
  resourceId: string;
  pages: number[];
  quote: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title?: string;
}) {
  const sorted = [...new Set(pages)].sort((a, b) => a - b);
  return (
    <Sheet
      open={open}
      onOpenChange={onOpenChange}
      title={title ?? "Source"}
      description={sorted.length ? `Cited page${sorted.length > 1 ? "s" : ""}: ${sorted.join(", ")}` : "No page reference"}
      width="max-w-2xl"
    >
      {open && <SourcePanel resourceId={resourceId} pages={pages} quote={quote} />}
    </Sheet>
  );
}
