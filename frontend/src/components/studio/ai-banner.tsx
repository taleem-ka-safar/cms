"use client";

import Link from "next/link";

import type { AiStatusInfo } from "@/lib/api/types";

import { Notice } from "../common/page";
import { Button } from "../ui/button";

export function AiStatusBanner({ ai }: { ai: AiStatusInfo | undefined }) {
  if (!ai || ai.configured) return null;
  return (
    <Notice
      tone="info"
      title="AI generation is not configured"
      action={
        <Button size="sm" variant="outline" asChild>
          <Link href="/settings/ai">AI settings</Link>
        </Button>
      }
    >
      Uploads, optimization, OCR, text review, organization and exports work without AI. To generate summaries, notes and MCQs, set
      AI_PROVIDER, AI_MODEL and AI_API_KEY in the backend environment and restart it. {ai.problems.join(" ")}
    </Notice>
  );
}
