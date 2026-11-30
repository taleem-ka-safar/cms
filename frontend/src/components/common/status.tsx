import { LoaderCircleIcon } from "lucide-react";

import { humanize } from "@/lib/format";
import { cn } from "@/lib/utils";

import { Badge, type BadgeTone } from "../ui/badge";

const TONES: Record<string, BadgeTone> = {
  // processing
  uploaded: "neutral",
  queued: "neutral",
  processing: "info",
  running: "info",
  processed: "success",
  completed: "success",
  succeeded: "success",
  partial: "warning",
  failed: "danger",
  cancelled: "neutral",
  skipped: "neutral",
  pending: "neutral",
  // text / ocr
  extracted: "success",
  no_text: "warning",
  not_needed: "neutral",
  low_confidence: "warning",
  // optimization
  no_gain: "neutral",
  failed_verification: "warning",
  // review
  draft: "neutral",
  generated: "info",
  needs_review: "warning",
  approved: "success",
  rejected: "danger",
  exported: "primary",
  superseded: "neutral",
  // ai
  not_started: "neutral",
};

const LABELS: Record<string, string> = {
  needs_review: "Needs review",
  not_needed: "Not needed",
  low_confidence: "Low confidence",
  no_gain: "No size gain",
  failed_verification: "Failed verification",
  not_started: "Not started",
  no_text: "No text",
};

export function StatusBadge({ status, className, label }: { status: string | null | undefined; className?: string; label?: string }) {
  if (!status) return <span className="text-muted-foreground">—</span>;
  const tone = TONES[status] ?? "neutral";
  const spinning = status === "running" || status === "processing";
  return (
    <Badge tone={tone} className={className} dot={!spinning}>
      {spinning && <LoaderCircleIcon className="size-3 animate-spin" />}
      {label ?? LABELS[status] ?? humanize(status)}
    </Badge>
  );
}

export function ConfidenceBadge({ value }: { value: number | null | undefined }) {
  if (value === null || value === undefined) return <span className="text-faint-foreground">—</span>;
  const tone: BadgeTone = value >= 85 ? "success" : value >= 70 ? "neutral" : value >= 50 ? "warning" : "danger";
  return (
    <Badge tone={tone} className="tabular">
      {value.toFixed(0)}%
    </Badge>
  );
}

export function DifficultyBadge({ value }: { value: string }) {
  const tone: BadgeTone = value === "easy" ? "success" : value === "hard" ? "danger" : "info";
  return <Badge tone={tone}>{humanize(value)}</Badge>;
}

export function QualityScore({ score, className }: { score: number | null | undefined; className?: string }) {
  if (score === null || score === undefined) return <span className="text-faint-foreground">—</span>;
  const color = score >= 90 ? "bg-success" : score >= 70 ? "bg-warning" : "bg-destructive";
  return (
    <span className={cn("inline-flex items-center gap-1.5 tabular text-[12.5px]", className)}>
      <span className={cn("size-2 rounded-full", color)} />
      {score.toFixed(0)}
    </span>
  );
}

export function GroundingBadge({ status }: { status: string | undefined }) {
  if (!status || status === "unchecked") return <Badge tone="neutral">Not checked</Badge>;
  const map: Record<string, [BadgeTone, string]> = {
    grounded: ["success", "Grounded in source"],
    partial: ["warning", "Partly grounded"],
    weak: ["warning", "Weak grounding"],
    ungrounded: ["danger", "Not found in source"],
    missing: ["danger", "No evidence"],
  };
  const [tone, label] = map[status] ?? ["neutral", humanize(status)];
  return <Badge tone={tone}>{label}</Badge>;
}
