import type { Metadata } from "next";
import { Suspense } from "react";

import { ProcessingView } from "@/components/jobs/processing-view";

export const metadata: Metadata = { title: "Processing Pipeline" };

export default function ProcessingPage() {
  return (
    <Suspense>
      <ProcessingView />
    </Suspense>
  );
}
