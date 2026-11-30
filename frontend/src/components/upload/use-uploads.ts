"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useSyncExternalStore } from "react";

import { useSystemInfo } from "@/lib/api/queries";
import { getUploadManager, type UploadManager } from "@/lib/upload/manager";

const EMPTY: never[] = [];

export function useUploadManager(): UploadManager {
  const manager = getUploadManager();
  const client = useQueryClient();
  const { data: system } = useSystemInfo();
  useEffect(() => {
    manager.configure({
      maxBytes: system ? system.limits.max_upload_mb * 1024 * 1024 : undefined,
      onFinished: () => {
        void client.invalidateQueries({ queryKey: ["dashboard"] });
        void client.invalidateQueries({ queryKey: ["resources"] });
        void client.invalidateQueries({ queryKey: ["jobs"] });
        void client.invalidateQueries({ queryKey: ["batches"] });
      },
    });
  }, [client, manager, system]);
  return manager;
}

export function useUploadItems(manager: UploadManager) {
  return useSyncExternalStore(manager.subscribe, manager.getSnapshot, () => EMPTY);
}
