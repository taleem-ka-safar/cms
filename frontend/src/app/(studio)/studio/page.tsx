import type { Metadata } from "next";

import { StudioIndex } from "@/components/studio/studio-index";

export const metadata: Metadata = { title: "Content Studio" };

export default function StudioIndexPage() {
  return <StudioIndex />;
}
