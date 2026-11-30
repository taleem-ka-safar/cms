import type { Metadata } from "next";

import { ExportsView } from "@/components/exports/exports-view";

export const metadata: Metadata = { title: "Export Center" };

export default function ExportsPage() {
  return <ExportsView />;
}
