"use client";

import { ImageOffIcon } from "lucide-react";
import { useState } from "react";

import { cn } from "@/lib/utils";

/** A rendered page from the backend (cached WebP). Shows a clear state if rendering fails. */
export function PageImage({
  resourceId,
  page,
  source = "original",
  width = 1000,
  className,
  alt,
}: {
  resourceId: string;
  page: number;
  source?: "original" | "optimized";
  width?: number;
  className?: string;
  alt?: string;
}) {
  const src = `/api/resources/${resourceId}/pages/${page}/image?source=${source}&width=${width}`;
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const [loadedSrc, setLoadedSrc] = useState<string | null>(null);
  if (failedSrc === src) {
    return (
      <div
        className={cn(
          "flex aspect-[3/4] flex-col items-center justify-center gap-2 rounded border bg-surface text-[12.5px] text-muted-foreground",
          className,
        )}
      >
        <ImageOffIcon className="size-5" />
        No page image available
      </div>
    );
  }
  return (
    <div className={cn("relative overflow-hidden rounded border bg-white", className)}>
      {loadedSrc !== src && <div className="absolute inset-0 animate-pulse bg-muted" />}
      <img
        key={src}
        src={src}
        alt={alt ?? `Page ${page}`}
        className="block h-auto w-full"
        onLoad={() => setLoadedSrc(src)}
        onError={() => setFailedSrc(src)}
      />
    </div>
  );
}
