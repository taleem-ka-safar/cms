import type { Metadata } from "next";
import { Suspense } from "react";

import { StudioWorkspace } from "@/components/studio/studio-workspace";

export const metadata: Metadata = { title: "Content Studio" };

export default async function StudioPage({ params }: { params: Promise<{ resourceId: string }> }) {
  const { resourceId } = await params;
  return (
    <Suspense>
      <StudioWorkspace resourceId={resourceId} />
    </Suspense>
  );
}
