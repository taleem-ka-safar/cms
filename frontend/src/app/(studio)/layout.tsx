import { Suspense } from "react";

import { AppShell } from "@/components/layout/app-shell";

export default function StudioLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense>
      <AppShell>{children}</AppShell>
    </Suspense>
  );
}
