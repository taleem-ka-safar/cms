"use client";

import { api, ApiError, errorMessage } from "../api/client";
import type { CompleteResult, ResourceSummary, UploadSession } from "../api/types";

export const ACCEPTED_EXTENSIONS = ["pdf", "docx", "pptx", "png", "jpg", "jpeg", "webp"] as const;
export const ACCEPT_ATTRIBUTE = ".pdf,.docx,.pptx,.png,.jpg,.jpeg,.webp";
const CONCURRENCY = 3;
const CHUNK_RETRIES = 3;

export type UploadStatus =
  "queued" | "uploading" | "finalizing" | "done" | "duplicate" | "skipped" | "linked" | "replaced" | "error" | "cancelled";

export type DuplicatePolicy = "ask" | "skip" | "keep_both" | "link";

export interface UploadOptions {
  pdf_profile?: string;
  image_profile?: string;
  ocr_mode?: string;
  ocr_languages?: string;
  class_id?: string;
  subject_id?: string;
  chapter_id?: string;
  resource_type_id?: string;
  tag_ids?: string[];
  run_ai_analysis?: boolean;
}

export interface UploadItem {
  key: string;
  file: File;
  name: string;
  relativePath: string | null;
  size: number;
  status: UploadStatus;
  bytesSent: number;
  uploadId: string | null;
  batchId: string | null;
  resourceId: string | null;
  error: string | null;
  errorCode: string | null;
  duplicate: ResourceSummary | null;
  duplicateKind: "exact" | "same_name" | null;
  startedAt: number | null;
  finishedAt: number | null;
  bytesPerSecond: number;
  policy: DuplicatePolicy;
}

export interface QueueSummary {
  total: number;
  active: number;
  done: number;
  failed: number;
  needsDecision: number;
  bytesSent: number;
  bytesTotal: number;
}

class ChunkError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

class AbortedError extends Error {}

function extensionOf(name: string): string {
  const index = name.lastIndexOf(".");
  return index >= 0 ? name.slice(index + 1).toLowerCase() : "";
}

export function validateFile(file: File, maxBytes: number): string | null {
  const ext = extensionOf(file.name);
  if (!(ACCEPTED_EXTENSIONS as readonly string[]).includes(ext)) {
    return `.${ext || "?"} files are not supported. Use PDF, DOCX, PPTX, PNG, JPG or WebP.`;
  }
  if (file.size === 0) return "The file is empty.";
  if (file.size > maxBytes) return `The file is larger than the ${Math.round(maxBytes / 1024 / 1024)} MB limit.`;
  return null;
}

function putChunk(
  url: string,
  blob: Blob,
  onProgress: (loaded: number) => void,
  register: (xhr: XMLHttpRequest | null) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    register(xhr);
    xhr.open("PUT", url);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.setRequestHeader("X-Studio-Request", "1");
    xhr.upload.onprogress = (event) => onProgress(event.loaded);
    xhr.onload = () => {
      register(null);
      if (xhr.status >= 200 && xhr.status < 300) return resolve();
      let code = "upload_failed";
      let message = `Upload failed (${xhr.status})`;
      try {
        const body = JSON.parse(xhr.responseText);
        code = body?.error?.code ?? code;
        message = body?.error?.message ?? message;
      } catch {
        // ignore
      }
      reject(new ChunkError(xhr.status, code, message));
    };
    xhr.onerror = () => {
      register(null);
      reject(new ChunkError(0, "network_error", "Network error while uploading."));
    };
    xhr.onabort = () => {
      register(null);
      reject(new AbortedError("aborted"));
    };
    xhr.send(blob);
  });
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export class UploadManager {
  private items: UploadItem[] = [];
  private listeners = new Set<() => void>();
  private xhrs = new Map<string, XMLHttpRequest>();
  private cancelled = new Set<string>();
  private running = 0;
  private counter = 0;
  private maxBytes = 500 * 1024 * 1024;
  private onFinished?: (item: UploadItem) => void;

  configure(options: { maxBytes?: number; onFinished?: (item: UploadItem) => void }) {
    if (options.maxBytes) this.maxBytes = options.maxBytes;
    if (options.onFinished) this.onFinished = options.onFinished;
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  getSnapshot = () => this.items;

  private emit() {
    this.items = [...this.items];
    for (const listener of this.listeners) listener();
  }

  private patch(key: string, changes: Partial<UploadItem>) {
    this.items = this.items.map((item) => (item.key === key ? { ...item, ...changes } : item));
    for (const listener of this.listeners) listener();
  }

  private get(key: string) {
    return this.items.find((item) => item.key === key);
  }

  summary(): QueueSummary {
    const items = this.items;
    return {
      total: items.length,
      active: items.filter((i) => i.status === "queued" || i.status === "uploading" || i.status === "finalizing").length,
      done: items.filter((i) => ["done", "skipped", "linked", "replaced"].includes(i.status)).length,
      failed: items.filter((i) => i.status === "error").length,
      needsDecision: items.filter((i) => i.status === "duplicate").length,
      bytesSent: items.reduce((sum, i) => sum + (i.status === "cancelled" ? 0 : i.bytesSent), 0),
      bytesTotal: items.reduce((sum, i) => sum + (i.status === "cancelled" ? 0 : i.size), 0),
    };
  }

  /** Queue files for one batch. Returns the number of accepted files. */
  async addBatch(
    files: { file: File; relativePath: string | null }[],
    options: UploadOptions,
    batchName?: string,
    policy: DuplicatePolicy = "ask",
  ): Promise<number> {
    if (files.length === 0) return 0;
    const accepted = files.filter(({ file }) => !validateFile(file, this.maxBytes));
    let batchId: string | null = null;
    if (accepted.length > 0) {
      const folder = files.find((f) => f.relativePath)?.relativePath?.split("/")[0];
      const name = batchName || (folder ? `Folder: ${folder}` : accepted.length === 1 ? accepted[0].file.name : `${accepted.length} files`);
      try {
        const batch = await api.post<{ id: string }>("/batches", { name, expected_files: accepted.length, options });
        batchId = batch.id;
      } catch (error) {
        batchId = null;
        files = files.map((f) => ({ ...f }));
        for (const { file, relativePath } of files) {
          this.items.push(this.newItem(file, relativePath, null, "error", errorMessage(error), policy));
        }
        this.emit();
        return 0;
      }
    }
    for (const { file, relativePath } of files) {
      const problem = validateFile(file, this.maxBytes);
      this.items.push(this.newItem(file, relativePath, batchId, problem ? "error" : "queued", problem, policy));
    }
    this.emit();
    this.pump();
    return accepted.length;
  }

  private newItem(
    file: File,
    relativePath: string | null,
    batchId: string | null,
    status: UploadStatus,
    error: string | null,
    policy: DuplicatePolicy,
  ): UploadItem {
    this.counter += 1;
    return {
      key: `u${Date.now()}-${this.counter}`,
      file,
      name: file.name,
      relativePath,
      size: file.size,
      status,
      bytesSent: 0,
      uploadId: null,
      batchId,
      resourceId: null,
      error,
      errorCode: error ? "invalid_file" : null,
      duplicate: null,
      duplicateKind: null,
      startedAt: null,
      finishedAt: null,
      bytesPerSecond: 0,
      policy,
    };
  }

  private pump() {
    while (this.running < CONCURRENCY) {
      const next = this.items.find((item) => item.status === "queued");
      if (!next) return;
      this.running += 1;
      this.patch(next.key, { status: "uploading", startedAt: Date.now(), error: null, errorCode: null });
      void this.run(next.key).finally(() => {
        this.running -= 1;
        this.pump();
      });
    }
  }

  private async run(key: string) {
    this.cancelled.delete(key);
    try {
      const item = this.get(key);
      if (!item) return;
      let session: UploadSession;
      if (item.uploadId) {
        session = await api.get<UploadSession>(`/uploads/${item.uploadId}`);
      } else {
        session = await api.post<UploadSession>("/uploads", {
          filename: item.name,
          size_bytes: item.size,
          relative_path: item.relativePath,
          batch_id: item.batchId,
          mime_type: item.file.type || null,
        });
        this.patch(key, { uploadId: session.id });
      }
      const received = new Set(session.received_chunks);
      let confirmed = session.received_chunks.reduce((sum, index) => sum + this.chunkLength(session, index), 0);
      this.patch(key, { bytesSent: confirmed });
      const started = Date.now();
      let sentThisRun = 0;
      for (let index = 0; index < session.total_chunks; index += 1) {
        if (received.has(index)) continue;
        if (this.cancelled.has(key)) throw new AbortedError("cancelled");
        const start = index * session.chunk_size;
        const blob = this.get(key)!.file.slice(start, Math.min(start + session.chunk_size, session.size_bytes));
        let attempt = 0;
        for (;;) {
          try {
            await putChunk(
              `/api/uploads/${session.id}/chunks/${index}`,
              blob,
              (loaded) => {
                const elapsed = (Date.now() - started) / 1000;
                const speed = elapsed > 0.3 ? (sentThisRun + loaded) / elapsed : 0;
                this.patch(key, { bytesSent: confirmed + loaded, bytesPerSecond: speed });
              },
              (xhr) => (xhr ? this.xhrs.set(key, xhr) : this.xhrs.delete(key)),
            );
            break;
          } catch (error) {
            if (error instanceof AbortedError) throw error;
            const chunkError = error as ChunkError;
            const retryable = chunkError.status === 0 || chunkError.status >= 500 || chunkError.status === 429;
            attempt += 1;
            if (!retryable || attempt > CHUNK_RETRIES) throw chunkError;
            await sleep(800 * 2 ** (attempt - 1));
          }
        }
        confirmed += blob.size;
        sentThisRun += blob.size;
        this.patch(key, { bytesSent: confirmed });
      }
      this.patch(key, { status: "finalizing", bytesSent: session.size_bytes });
      const result = await api.post<CompleteResult>(`/uploads/${session.id}/complete`, {
        duplicate_action: this.get(key)?.policy ?? "ask",
      });
      this.applyResult(key, result);
    } catch (error) {
      if (error instanceof AbortedError || this.cancelled.has(key)) {
        this.patch(key, { status: "cancelled", finishedAt: Date.now() });
        return;
      }
      const code = error instanceof ApiError || error instanceof ChunkError ? error.code : "upload_failed";
      this.patch(key, { status: "error", error: errorMessage(error), errorCode: code, finishedAt: Date.now() });
    }
  }

  private chunkLength(session: UploadSession, index: number) {
    const start = index * session.chunk_size;
    return Math.min(session.chunk_size, session.size_bytes - start);
  }

  private applyResult(key: string, result: CompleteResult) {
    const statusMap: Record<CompleteResult["outcome"], UploadStatus> = {
      created: "done",
      duplicate: "duplicate",
      skipped: "skipped",
      linked: "linked",
      replaced: "replaced",
    };
    this.patch(key, {
      status: statusMap[result.outcome],
      resourceId: result.resource_id,
      duplicate: result.duplicate ?? null,
      duplicateKind: result.upload.duplicate_kind,
      finishedAt: result.outcome === "duplicate" ? null : Date.now(),
    });
    const item = this.get(key);
    if (item && result.outcome !== "duplicate") this.onFinished?.(item);
  }

  async resolveDuplicate(key: string, action: "skip" | "keep_both" | "link" | "replace") {
    const item = this.get(key);
    if (!item?.uploadId) return;
    this.patch(key, { status: "finalizing", error: null });
    try {
      const result = await api.post<CompleteResult>(`/uploads/${item.uploadId}/resolve`, {
        duplicate_action: action,
        replace_resource_id: action === "replace" ? item.duplicate?.id : undefined,
        confirm_replace: action === "replace",
      });
      this.applyResult(key, result);
    } catch (error) {
      this.patch(key, { status: "duplicate", error: errorMessage(error) });
    }
  }

  cancel(key: string) {
    const item = this.get(key);
    if (!item) return;
    this.cancelled.add(key);
    this.xhrs.get(key)?.abort();
    if (item.status === "queued") this.patch(key, { status: "cancelled" });
    if (item.uploadId && item.status !== "done") {
      void api.delete(`/uploads/${item.uploadId}`).catch(() => undefined);
      if (item.status === "duplicate") this.patch(key, { status: "cancelled" });
    }
  }

  retry(key: string) {
    const item = this.get(key);
    if (!item || (item.status !== "error" && item.status !== "cancelled")) return;
    if (item.errorCode === "invalid_file") return;
    const restartSession = item.status === "cancelled" || item.errorCode === "size_mismatch";
    this.patch(key, { status: "queued", error: null, errorCode: null, ...(restartSession ? { uploadId: null, bytesSent: 0 } : {}) });
    this.pump();
  }

  retryAllFailed() {
    for (const item of this.items) if (item.status === "error") this.retry(item.key);
  }

  clearFinished() {
    this.items = this.items.filter((item) => ["queued", "uploading", "finalizing", "duplicate"].includes(item.status));
    this.emit();
  }
}

let manager: UploadManager | null = null;

export function getUploadManager(): UploadManager {
  if (!manager) manager = new UploadManager();
  return manager;
}

/** Recursively collect files from a drag-and-drop, keeping folder paths. */
export async function filesFromDataTransfer(dataTransfer: DataTransfer): Promise<{ file: File; relativePath: string | null }[]> {
  const entries = Array.from(dataTransfer.items)
    .map((item) => (item.kind === "file" ? item.webkitGetAsEntry?.() : null))
    .filter((entry): entry is FileSystemEntry => !!entry);
  if (entries.length === 0) {
    return Array.from(dataTransfer.files).map((file) => ({ file, relativePath: null }));
  }
  const out: { file: File; relativePath: string | null }[] = [];
  const walk = async (entry: FileSystemEntry): Promise<void> => {
    if (entry.isFile) {
      const file = await new Promise<File>((resolve, reject) => (entry as FileSystemFileEntry).file(resolve, reject));
      const path = entry.fullPath.replace(/^\//, "");
      out.push({ file, relativePath: path.includes("/") ? path : null });
      return;
    }
    if (entry.isDirectory) {
      const reader = (entry as FileSystemDirectoryEntry).createReader();
      for (;;) {
        const batch = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject));
        if (batch.length === 0) break;
        for (const child of batch) {
          if (!child.name.startsWith(".")) await walk(child);
        }
      }
    }
  };
  for (const entry of entries) await walk(entry);
  return out;
}
