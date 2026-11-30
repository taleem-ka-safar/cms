"use client";

import { FolderUpIcon, UploadCloudIcon } from "lucide-react";
import { useRef, useState } from "react";

import { ACCEPT_ATTRIBUTE, filesFromDataTransfer } from "@/lib/upload/manager";
import { cn } from "@/lib/utils";

import { Button } from "../ui/button";

export type PickedFile = { file: File; relativePath: string | null };

export function Dropzone({
  onFiles,
  compact,
  disabled,
}: {
  onFiles: (files: PickedFile[]) => void;
  compact?: boolean;
  disabled?: boolean;
}) {
  const fileInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [reading, setReading] = useState(false);

  const handleInput = (input: HTMLInputElement | null) => {
    if (!input?.files) return;
    const picked = Array.from(input.files).map((file) => {
      const relative = (file as File & { webkitRelativePath?: string }).webkitRelativePath;
      return { file, relativePath: relative && relative.includes("/") ? relative : null };
    });
    input.value = "";
    if (picked.length) onFiles(picked);
  };

  return (
    <div
      onDragOver={(event) => {
        event.preventDefault();
        if (!disabled) setDragging(true);
      }}
      onDragLeave={(event) => {
        if (event.currentTarget.contains(event.relatedTarget as Node)) return;
        setDragging(false);
      }}
      onDrop={async (event) => {
        event.preventDefault();
        setDragging(false);
        if (disabled) return;
        setReading(true);
        try {
          const files = await filesFromDataTransfer(event.dataTransfer);
          if (files.length) onFiles(files);
        } finally {
          setReading(false);
        }
      }}
      className={cn(
        "flex flex-col items-center justify-center rounded-lg border border-dashed border-border-strong bg-surface text-center transition-colors",
        compact ? "px-4 py-6" : "px-6 py-12",
        dragging && "border-primary bg-primary-soft",
        disabled && "opacity-60",
      )}
      data-testid="dropzone"
    >
      <UploadCloudIcon className={cn("text-muted-foreground", compact ? "size-5" : "size-7")} />
      <p className={cn("mt-2 font-medium", compact ? "text-[13px]" : "text-[14px]")}>
        {reading ? "Reading folder…" : dragging ? "Drop to upload" : "Drag files or folders here"}
      </p>
      <p className="mt-1 text-[12px] text-muted-foreground">PDF, DOCX, PPTX, PNG, JPG and WebP. Folder structure is preserved.</p>
      <div className="mt-3 flex gap-2">
        <Button size="sm" onClick={() => fileInput.current?.click()} disabled={disabled}>
          Choose files
        </Button>
        {!compact && (
          <Button size="sm" variant="outline" onClick={() => folderInput.current?.click()} disabled={disabled}>
            <FolderUpIcon /> Choose folder
          </Button>
        )}
      </div>
      <input
        ref={fileInput}
        type="file"
        multiple
        accept={ACCEPT_ATTRIBUTE}
        className="hidden"
        onChange={(e) => handleInput(e.currentTarget)}
        data-testid="file-input"
      />
      <input
        ref={folderInput}
        type="file"
        multiple
        className="hidden"
        onChange={(e) => handleInput(e.currentTarget)}
        {...({ webkitdirectory: "", directory: "" } as Record<string, string>)}
      />
    </div>
  );
}
