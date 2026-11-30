"use client";

import Link from "next/link";

import { Panel } from "../common/page";
import { Button } from "../ui/button";
import { Dropzone } from "./dropzone";
import { UploadQueue } from "./upload-queue";
import { useUploadItems, useUploadManager } from "./use-uploads";

export function QuickUpload() {
  const manager = useUploadManager();
  const items = useUploadItems(manager);
  const recent = items.slice(-4).reverse();
  return (
    <Panel
      title="Quick upload"
      description="Uses default processing settings"
      actions={
        <Button variant="ghost" size="sm" asChild>
          <Link href="/upload">Options</Link>
        </Button>
      }
    >
      <div className="p-3">
        <Dropzone compact onFiles={(files) => void manager.addBatch(files, {})} />
      </div>
      {recent.length > 0 && (
        <div className="border-t">
          <UploadQueue items={recent} manager={manager} />
        </div>
      )}
    </Panel>
  );
}
