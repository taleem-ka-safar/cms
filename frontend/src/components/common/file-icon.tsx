import { FileIcon, FileImageIcon, FileTextIcon, PresentationIcon } from "lucide-react";

import { cn } from "@/lib/utils";

const STYLES: Record<string, { icon: typeof FileIcon; color: string; label: string }> = {
  pdf: { icon: FileTextIcon, color: "text-[#c0352d]", label: "PDF" },
  image: { icon: FileImageIcon, color: "text-[#2457c5]", label: "Image" },
  docx: { icon: FileTextIcon, color: "text-[#2b5797]", label: "DOCX" },
  pptx: { icon: PresentationIcon, color: "text-[#c55a11]", label: "PPTX" },
};

export function FileKindIcon({ kind, className }: { kind: string; className?: string }) {
  const style = STYLES[kind] ?? { icon: FileIcon, color: "text-muted-foreground", label: kind };
  const Icon = style.icon;
  return <Icon className={cn("size-4 shrink-0", style.color, className)} aria-label={style.label} />;
}

export function fileKindLabel(kind: string): string {
  return STYLES[kind]?.label ?? kind.toUpperCase();
}

export function Thumbnail({ url, kind, className }: { url: string | null; kind: string; className?: string }) {
  return (
    <div className={cn("flex items-center justify-center overflow-hidden rounded border bg-surface", className)}>
      {url ? (
        <img src={url} alt="" className="h-full w-full object-cover object-top" loading="lazy" />
      ) : (
        <FileKindIcon kind={kind} className="size-5 opacity-70" />
      )}
    </div>
  );
}
