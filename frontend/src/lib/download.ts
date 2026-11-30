"use client";

import { toast } from "sonner";

import { ApiError, errorMessage } from "./api/client";

function filenameFrom(disposition: string | null, fallback: string): string {
  if (!disposition) return fallback;
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
  if (encoded) {
    try {
      return decodeURIComponent(encoded[1]);
    } catch {
      // fall through to the plain filename
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(disposition);
  return plain ? plain[1] : fallback;
}

/**
 * Downloads a generated file (exports that may not exist yet) and surfaces the server's error
 * message instead of navigating the browser to a JSON error page. Use plain links for files
 * that are known to exist, so large files stream straight to disk.
 */
export async function downloadFromApi(url: string, fallbackName = "download"): Promise<void> {
  const response = await fetch(url, { credentials: "same-origin", cache: "no-store" });
  if (!response.ok) {
    let message = `Download failed (${response.status})`;
    try {
      const body = await response.json();
      message = body?.error?.message ?? message;
    } catch {
      // non-JSON error body
    }
    throw new ApiError(response.status, "download_failed", message);
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filenameFrom(response.headers.get("Content-Disposition"), fallbackName);
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 10_000);
}

export function downloadWithToast(url: string, fallbackName?: string) {
  const pending = downloadFromApi(url, fallbackName);
  toast.promise(pending, {
    loading: "Preparing download…",
    success: "Download started",
    error: (error: unknown) => errorMessage(error),
  });
  return pending.catch(() => undefined);
}
