"use client";

import {
  CheckIcon,
  FileSearchIcon,
  FlagIcon,
  FlagOffIcon,
  HistoryIcon,
  MoreHorizontalIcon,
  PencilIcon,
  RefreshCwIcon,
  TriangleAlertIcon,
  XIcon,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { api } from "@/lib/api/client";
import { useApiMutation, useRevisions } from "@/lib/api/queries";
import type { Flashcard, GeneratedContent, KnowledgeItem, MCQ, ReviewItem } from "@/lib/api/types";
import { formatDate, humanize, pagesLabel } from "@/lib/format";
import { useHotkeys } from "@/lib/hotkeys";
import { cn } from "@/lib/utils";

import { Markdown, MathText } from "../common/markdown";
import { DifficultyBadge, GroundingBadge, QualityScore, StatusBadge } from "../common/status";
import { Badge } from "../ui/badge";
import { Button } from "../ui/button";
import { Dialog, DialogBody, DialogContent, DialogHeader } from "../ui/dialog";
import { Field, Textarea } from "../ui/input";
import {
  Checkbox,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Tooltip,
} from "../ui/primitives";
import { EditItemDialog } from "./edit-dialogs";
import { SourceViewer } from "./source-viewer";

const LETTERS = "ABCDEF";

export function useReviewActions(item: ReviewItem, onStatusChange?: (status: string) => void) {
  const base = `/items/${item.entity_type}/${item.id}`;
  const status = useApiMutation((body: { status: string; note?: string }) => api.post(`${base}/status`, body), {
    onSuccess: (_r, body) => {
      toast.success(body.status === "approved" ? "Approved" : body.status === "rejected" ? "Rejected" : "Moved to review");
      onStatusChange?.(body.status);
    },
  });
  const flag = useApiMutation((body: { flagged: boolean; reason?: string }) => api.post(`${base}/flag`, body), {
    onSuccess: (_r, body) => toast.success(body.flagged ? "Flagged" : "Flag removed"),
  });
  const regenerate = useApiMutation(() => api.post(`${base}/regenerate`), {
    onSuccess: () => toast.success("Regeneration queued. The new version will appear for review; this item is kept until you approve it."),
  });
  return { status, flag, regenerate };
}

function RevisionsDialog({ item, open, onOpenChange }: { item: ReviewItem; open: boolean; onOpenChange: (open: boolean) => void }) {
  const { data } = useRevisions(item.entity_type, item.id, open);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="md">
        <DialogHeader title="Revision history" description="Every generation, edit and status change is recorded." />
        <DialogBody>
          <ol className="grid gap-3">
            {(data?.items ?? []).map((rev) => (
              <li key={rev.id} className="rounded-md border px-3 py-2 text-[12.5px]">
                <div className="flex items-center justify-between">
                  <span className="font-medium">
                    #{rev.revision} · {humanize(rev.action)}
                  </span>
                  <span className="text-faint-foreground">{formatDate(rev.created_at, true)}</span>
                </div>
                <div className="mt-0.5 text-muted-foreground">
                  Status: {humanize(rev.status ?? "")}
                  {rev.note ? ` · ${rev.note}` : ""}
                </div>
              </li>
            ))}
          </ol>
        </DialogBody>
      </DialogContent>
    </Dialog>
  );
}

function FlagDialog({ item, open, onOpenChange }: { item: ReviewItem; open: boolean; onOpenChange: (open: boolean) => void }) {
  const [reason, setReason] = useState("");
  const { flag } = useReviewActions(item);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="sm">
        <DialogHeader title="Flag an error" description="Flagged items stay in review and show the reason to other reviewers." />
        <DialogBody>
          <Field label="What is wrong?">
            <Textarea
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={3}
              placeholder="e.g. Option C is also correct; the formula has the wrong unit."
              autoFocus
            />
          </Field>
          <div className="mt-3 flex justify-end gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button
              onClick={() => {
                flag.mutate({ flagged: true, reason });
                onOpenChange(false);
              }}
              disabled={!reason.trim()}
            >
              <FlagIcon /> Flag
            </Button>
          </div>
        </DialogBody>
      </DialogContent>
    </Dialog>
  );
}

function McqBody({ item }: { item: MCQ }) {
  const numeric = item.quality.checks?.numeric as { status?: string; computed?: number; message?: string } | undefined;
  return (
    <div className="grid gap-3">
      <div className="text-[14px] leading-6 font-medium">
        <MathText>{item.question}</MathText>
      </div>
      <ol className="grid gap-1.5">
        {item.options.map((option, index) => {
          const correct = index === item.correct_index;
          return (
            <li
              key={index}
              className={cn(
                "flex items-start gap-2.5 rounded-md border px-3 py-2 text-[13px]",
                correct ? "border-success/40 bg-success-soft" : "bg-background",
              )}
              data-correct={correct}
            >
              <span
                className={cn(
                  "flex size-5 shrink-0 items-center justify-center rounded text-[11.5px] font-semibold",
                  correct ? "bg-success text-white" : "bg-muted text-muted-foreground",
                )}
              >
                {LETTERS[index]}
              </span>
              <MathText className="min-w-0 flex-1">{option}</MathText>
              {correct && <CheckIcon className="size-4 shrink-0 text-success" aria-label="Correct answer" />}
            </li>
          );
        })}
      </ol>
      <div className="rounded-md bg-surface px-3 py-2 text-[13px]">
        <span className="font-medium">Explanation. </span>
        <MathText className="text-muted-foreground">{item.explanation}</MathText>
      </div>
      {item.question_type === "numerical" && numeric && (
        <p
          className={cn(
            "text-[12.5px]",
            numeric.status === "verified" ? "text-success" : numeric.status === "mismatch" ? "text-destructive" : "text-warning",
          )}
        >
          Calculation check: {numeric.message}
          {item.solution.calculation ? <span className="ml-1 font-mono text-muted-foreground">({item.solution.calculation})</span> : null}
        </p>
      )}
    </div>
  );
}

function ContentBody({ item, expanded }: { item: GeneratedContent; expanded: boolean }) {
  return (
    <div className={cn("relative", !expanded && "max-h-80 overflow-hidden")}>
      <Markdown>{item.body_markdown}</Markdown>
      {!expanded && <div className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-background" />}
    </div>
  );
}

function KnowledgeBody({ item }: { item: KnowledgeItem }) {
  if (item.kind === "formula") {
    const variables = item.data.variables ?? [];
    return (
      <div className="grid gap-2">
        {item.data.expression_latex && (
          <div className="rounded-md border bg-surface px-3 py-2">
            <Markdown>{`$$${item.data.expression_latex}$$`}</Markdown>
          </div>
        )}
        <p className="font-mono text-[12.5px] text-muted-foreground">{item.data.expression_plain ?? item.content}</p>
        {variables.length > 0 && (
          <table className="w-full text-[12.5px]">
            <tbody>
              {variables.map((v) => (
                <tr key={v.symbol} className="border-b last:border-0">
                  <td className="w-24 py-1 font-mono">
                    <MathText>{`$${v.symbol}$`}</MathText>
                  </td>
                  <td className="py-1">{v.meaning}</td>
                  <td className="py-1 text-right text-muted-foreground">{v.unit ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {item.data.conditions && (
          <p className="text-[12.5px]">
            <span className="font-medium">Conditions: </span>
            {item.data.conditions}
          </p>
        )}
        {item.data.example_application && (
          <p className="text-[12.5px]">
            <span className="font-medium">Example: </span>
            {item.data.example_application}
          </p>
        )}
      </div>
    );
  }
  return (
    <p className="text-[13.5px] leading-6" dir="auto">
      <MathText>{item.content}</MathText>
    </p>
  );
}

function FlashcardBody({ item }: { item: Flashcard }) {
  return (
    <div className="grid grid-cols-2 gap-3">
      <div className="rounded-md border bg-surface p-3">
        <div className="mb-1 text-[11px] font-medium tracking-wide text-faint-foreground uppercase">Front</div>
        <MathText className="text-[13.5px]">{item.front}</MathText>
      </div>
      <div className="rounded-md border p-3">
        <div className="mb-1 text-[11px] font-medium tracking-wide text-faint-foreground uppercase">Back</div>
        <MathText className="text-[13.5px]">{item.back}</MathText>
      </div>
    </div>
  );
}

function itemTitle(item: ReviewItem): string | null {
  if (item.entity_type === "content") return item.title;
  if (item.entity_type === "knowledge") return item.term;
  return null;
}

export function ItemCard({
  item,
  selectable,
  selected,
  onSelect,
  compact,
  focused,
  showResource,
  shortcuts,
  onStatusChange,
}: {
  item: ReviewItem;
  selectable?: boolean;
  selected?: boolean;
  onSelect?: (checked: boolean) => void;
  compact?: boolean;
  focused?: boolean;
  /** Show which resource the item came from (lists that span resources). */
  showResource?: boolean;
  /** Enable single-key review shortcuts (A approve, R reject, E edit, F flag, S source). */
  shortcuts?: boolean;
  onStatusChange?: (status: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [history, setHistory] = useState(false);
  const [flagging, setFlagging] = useState(false);
  const [source, setSource] = useState(false);
  const [expanded, setExpanded] = useState(!compact);
  const { status, flag, regenerate } = useReviewActions(item, onStatusChange);
  const issues = item.quality.issues ?? [];
  const errors = issues.filter((i) => i.severity === "error");
  const warnings = issues.filter((i) => i.severity === "warning");
  const pending = status.isPending || flag.isPending || regenerate.isPending;
  const superseded = item.status === "superseded";
  const canApprove = !superseded && item.status !== "approved" && item.status !== "exported";
  const title = itemTitle(item);

  useHotkeys(
    {
      a: () => canApprove && !pending && status.mutate({ status: "approved" }),
      r: () => !superseded && item.status !== "rejected" && !pending && status.mutate({ status: "rejected" }),
      e: () => !superseded && setEditing(true),
      f: () => (item.flagged ? flag.mutate({ flagged: false }) : setFlagging(true)),
      s: () => setSource(true),
    },
    !!shortcuts,
  );

  return (
    <article
      className={cn(
        "rounded-lg border bg-background transition-shadow",
        focused && "ring-2 ring-primary/50",
        item.flagged && "border-warning/50",
        superseded && "opacity-60",
      )}
      data-testid={`item-${item.entity_type}`}
      data-status={item.status}
    >
      <header className="flex items-center gap-2 border-b px-4 py-2">
        {selectable && <Checkbox checked={!!selected} onCheckedChange={(checked) => onSelect?.(checked)} aria-label="Select item" />}
        <StatusBadge status={item.status} />
        {item.entity_type === "mcq" && <DifficultyBadge value={item.difficulty} />}
        {item.entity_type === "mcq" && <Badge tone="outline">{humanize(item.question_type)}</Badge>}
        {item.entity_type === "content" && <Badge tone="outline">{humanize(item.content_type)}</Badge>}
        {item.entity_type === "knowledge" && <Badge tone="outline">{humanize(item.kind)}</Badge>}
        {item.entity_type === "flashcard" && <DifficultyBadge value={item.difficulty} />}
        <GroundingBadge status={item.grounding?.status} />
        {item.entity_type === "mcq" && (
          <Tooltip content="Automated quality score (100 = no issues found)">
            <span>
              <QualityScore score={item.quality_score} />
            </span>
          </Tooltip>
        )}
        {item.edited && <Badge tone="info">Edited</Badge>}
        {item.origin === "manual" && <Badge tone="neutral">Manual</Badge>}
        {item.version > 1 && <Badge tone="neutral">v{item.version}</Badge>}
        <div className="ml-auto flex items-center gap-1">
          <button
            type="button"
            onClick={() => setSource(true)}
            className="flex items-center gap-1 rounded px-1.5 py-0.5 text-[12px] text-muted-foreground hover:bg-accent hover:text-foreground"
          >
            <FileSearchIcon className="size-3.5" />
            {pagesLabel(item.source_pages)}
          </button>
        </div>
      </header>
      <div className="grid gap-3 px-4 py-3">
        {showResource && (
          <Link href={`/studio/${item.resource_id}`} className="-mb-1 truncate text-[12px] text-muted-foreground hover:text-foreground">
            {item.resource_title ?? "Resource"}
          </Link>
        )}
        {title && <h3 className="text-[14px] font-semibold">{title}</h3>}
        {item.flagged && (
          <div className="flex items-start gap-2 rounded-md bg-warning-soft px-3 py-2 text-[12.5px] text-[#7a4304]">
            <FlagIcon className="mt-0.5 size-3.5 shrink-0" />
            <span>{item.flag_reason ?? "Flagged for attention"}</span>
          </div>
        )}
        {item.entity_type === "mcq" && <McqBody item={item} />}
        {item.entity_type === "content" && <ContentBody item={item} expanded={expanded} />}
        {item.entity_type === "content" && compact && (
          <button
            type="button"
            className="justify-self-start text-[12.5px] text-primary hover:underline"
            onClick={() => setExpanded((v) => !v)}
          >
            {expanded ? "Show less" : "Show all"}
          </button>
        )}
        {item.entity_type === "knowledge" && <KnowledgeBody item={item} />}
        {item.entity_type === "flashcard" && <FlashcardBody item={item} />}
        {(errors.length > 0 || warnings.length > 0) && (
          <ul className="grid gap-1">
            {[...errors, ...warnings].map((issue) => (
              <li
                key={issue.code + issue.message}
                className={cn("flex items-start gap-1.5 text-[12.5px]", issue.severity === "error" ? "text-destructive" : "text-warning")}
              >
                <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                {issue.message}
              </li>
            ))}
          </ul>
        )}
        {item.source_quote && (
          <p className="border-l-2 pl-2.5 text-[12px] text-muted-foreground" dir="auto">
            Evidence: “{item.source_quote}”
          </p>
        )}
      </div>
      <footer className="flex flex-wrap items-center gap-1.5 border-t bg-surface px-4 py-2">
        {!superseded && (
          <>
            <Button
              size="sm"
              variant={item.status === "approved" ? "secondary" : "default"}
              onClick={() => status.mutate({ status: "approved" })}
              disabled={pending || !canApprove}
              data-testid="approve"
            >
              <CheckIcon /> {item.parent_id && item.status !== "approved" ? "Approve replacement" : "Approve"}
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => status.mutate({ status: "rejected" })}
              disabled={pending || item.status === "rejected"}
            >
              <XIcon /> Reject
            </Button>
            <Button size="sm" variant="outline" onClick={() => setEditing(true)} disabled={pending}>
              <PencilIcon /> Edit
            </Button>
          </>
        )}
        <span className="ml-auto truncate text-[11.5px] text-faint-foreground">
          {item.model ? `${item.model} · ${item.prompt_version}` : humanize(item.origin)} · {formatDate(item.created_at, true)}
        </span>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button size="icon-sm" variant="ghost" aria-label="More actions">
              <MoreHorizontalIcon />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent>
            {!superseded && item.origin === "ai" && (
              <DropdownMenuItem onSelect={() => regenerate.mutate(undefined)}>
                <RefreshCwIcon /> Regenerate
              </DropdownMenuItem>
            )}
            {item.flagged ? (
              <DropdownMenuItem onSelect={() => flag.mutate({ flagged: false })}>
                <FlagOffIcon /> Remove flag
              </DropdownMenuItem>
            ) : (
              <DropdownMenuItem onSelect={() => setFlagging(true)}>
                <FlagIcon /> Flag an error
              </DropdownMenuItem>
            )}
            {item.status !== "needs_review" && !superseded && (
              <DropdownMenuItem onSelect={() => status.mutate({ status: "needs_review" })}>Move back to review</DropdownMenuItem>
            )}
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => setSource(true)}>
              <FileSearchIcon /> Compare with source
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => setHistory(true)}>
              <HistoryIcon /> Revision history
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </footer>
      <EditItemDialog item={item} open={editing} onOpenChange={setEditing} />
      <RevisionsDialog item={item} open={history} onOpenChange={setHistory} />
      <FlagDialog item={item} open={flagging} onOpenChange={setFlagging} />
      <SourceViewer
        resourceId={item.resource_id}
        pages={item.source_pages}
        quote={item.source_quote}
        open={source}
        onOpenChange={setSource}
        title={title ?? (item.entity_type === "mcq" ? "MCQ source" : "Source")}
      />
    </article>
  );
}
