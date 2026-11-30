import type { Metadata } from "next";
import { Suspense } from "react";

import { ResourceWorkspace } from "@/components/resource/resource-workspace";

export const metadata: Metadata = { title: "Resource" };

export default async function ResourcePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <Suspense>
      <ResourceWorkspace id={id} />
    </Suspense>
  );
}
