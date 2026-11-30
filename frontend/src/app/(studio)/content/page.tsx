import type { Metadata } from "next";
import { Suspense } from "react";

import { ReviewView } from "@/components/review/review-view";

export const metadata: Metadata = { title: "Generated Content" };

export default function ContentPage() {
  return (
    <Suspense>
      <ReviewView />
    </Suspense>
  );
}
