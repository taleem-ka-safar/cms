import type { Metadata } from "next";
import { Suspense } from "react";

import { LibraryView } from "@/components/library/library-view";

export const metadata: Metadata = { title: "Resource Library" };

export default function LibraryPage() {
  return (
    <Suspense>
      <LibraryView />
    </Suspense>
  );
}
