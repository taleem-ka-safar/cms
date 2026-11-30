"use client";

import { WorkflowIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { useProcessingSettings, useSystemInfo } from "@/lib/api/queries";
import { formatBytes } from "@/lib/format";
import type { DuplicatePolicy, UploadOptions } from "@/lib/upload/manager";

import { Notice, PageBody, PageHeader, Panel } from "../common/page";
import { ChapterSelect, ClassSelect, ResourceTypeSelect, SubjectSelect, TagPicker } from "../taxonomy/selects";
import { Button } from "../ui/button";
import { Field, Input, Select } from "../ui/input";
import { Progress, Switch } from "../ui/primitives";
import { Dropzone } from "./dropzone";
import { UploadQueue } from "./upload-queue";
import { useUploadItems, useUploadManager } from "./use-uploads";

const PROFILE_HELP: Record<string, string> = {
  original: "Keep the file exactly as uploaded. No optimized copy.",
  balanced: "Downsample images above 225 DPI to 150 DPI, JPEG quality 80. Line art stays lossless.",
  web: "Smaller delivery files: 120 DPI images, font subsetting, tool metadata removed.",
  high_quality: "Only touch images above 450 DPI; JPEG quality 92. Best for diagrams and formulas.",
  custom: "Use the custom parameters from Processing Settings.",
};

export function UploadView() {
  const manager = useUploadManager();
  const items = useUploadItems(manager);
  const { data: system } = useSystemInfo();
  const { data: processing } = useProcessingSettings();
  const [options, setOptions] = useState<UploadOptions>({});
  const [batchName, setBatchName] = useState("");
  const [policy, setPolicy] = useState<DuplicatePolicy>("ask");
  const summary = manager.summary();
  const defaults = processing?.settings;

  const set = <K extends keyof UploadOptions>(key: K, value: UploadOptions[K]) =>
    setOptions((current) => ({ ...current, [key]: value || undefined }));

  const start = (files: { file: File; relativePath: string | null }[]) => {
    manager.duplicatePolicy = policy;
    void manager.addBatch(files, options, batchName.trim() || undefined);
    setBatchName("");
  };

  return (
    <>
      <PageHeader
        title="Upload"
        description="Add textbooks, notes, past papers, slides and images. Each file is validated, checked for duplicates and queued for processing."
        actions={
          <Button variant="outline" asChild>
            <Link href="/processing">
              <WorkflowIcon /> View pipeline
            </Link>
          </Button>
        }
      />
      <PageBody className="grid gap-5 xl:grid-cols-[1fr_340px]">
        <div className="grid min-w-0 content-start gap-5">
          {system && system.workers.online === 0 && (
            <Notice tone="warning" title="No worker is running">
              Uploads will be stored and queued, but processing starts only when a worker runs (<code>python -m app.worker</code>).
            </Notice>
          )}
          <Dropzone onFiles={start} />
          <Panel
            title="Upload queue"
            description={
              summary.total
                ? `${summary.done} of ${summary.total} uploaded · ${formatBytes(summary.bytesSent)} of ${formatBytes(summary.bytesTotal)}${summary.failed ? ` · ${summary.failed} failed` : ""}${summary.needsDecision ? ` · ${summary.needsDecision} need a decision` : ""}`
                : "Files you add appear here with live progress."
            }
            actions={
              summary.total > 0 && (
                <>
                  {summary.failed > 0 && (
                    <Button size="sm" variant="outline" onClick={() => manager.retryAllFailed()}>
                      Retry failed
                    </Button>
                  )}
                  <Button size="sm" variant="ghost" onClick={() => manager.clearFinished()} disabled={summary.active === summary.total}>
                    Clear finished
                  </Button>
                </>
              )
            }
          >
            {summary.total > 0 && summary.active > 0 && (
              <div className="border-b px-4 py-2">
                <Progress value={summary.bytesTotal ? summary.bytesSent / summary.bytesTotal : 0} />
              </div>
            )}
            {items.length === 0 ? (
              <p className="px-4 py-8 text-center text-[12.5px] text-muted-foreground">
                Nothing uploading. Maximum file size: {system?.limits.max_upload_mb ?? "…"} MB.
              </p>
            ) : (
              <UploadQueue items={[...items].reverse()} manager={manager} />
            )}
          </Panel>
        </div>

        <div className="grid content-start gap-5">
          <Panel title="Batch options" description="Applied to the next files you add">
            <div className="grid gap-4 p-4">
              <Field label="Batch name" hint="Optional. Defaults to the folder or file name." htmlFor="batch-name">
                <Input
                  id="batch-name"
                  value={batchName}
                  onChange={(e) => setBatchName(e.target.value)}
                  placeholder="e.g. Physics XI chapters 1–4"
                />
              </Field>
              <Field
                label="PDF profile"
                hint={PROFILE_HELP[options.pdf_profile ?? defaults?.default_pdf_profile ?? "balanced"]}
                htmlFor="pdf-profile"
              >
                <Select id="pdf-profile" value={options.pdf_profile ?? ""} onChange={(e) => set("pdf_profile", e.target.value)}>
                  <option value="">Default ({defaults?.default_pdf_profile ?? "balanced"})</option>
                  <option value="original">Original</option>
                  <option value="balanced">Balanced</option>
                  <option value="web">Web optimized</option>
                  <option value="high_quality">High quality</option>
                  <option value="custom">Custom</option>
                </Select>
              </Field>
              <Field label="Image profile" htmlFor="image-profile">
                <Select id="image-profile" value={options.image_profile ?? ""} onChange={(e) => set("image_profile", e.target.value)}>
                  <option value="">Default ({defaults?.default_image_profile ?? "balanced"})</option>
                  <option value="original">Original</option>
                  <option value="balanced">Balanced</option>
                  <option value="web">Web (WebP + AVIF)</option>
                  <option value="high_quality">High quality</option>
                  <option value="custom">Custom</option>
                </Select>
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="OCR" htmlFor="ocr-mode">
                  <Select id="ocr-mode" value={options.ocr_mode ?? ""} onChange={(e) => set("ocr_mode", e.target.value)}>
                    <option value="">Default ({defaults?.ocr.mode ?? "auto"})</option>
                    <option value="auto">Auto (scanned pages)</option>
                    <option value="force">Every page</option>
                    <option value="off">Off</option>
                  </Select>
                </Field>
                <Field label="OCR language" htmlFor="ocr-lang">
                  <Select id="ocr-lang" value={options.ocr_languages ?? ""} onChange={(e) => set("ocr_languages", e.target.value)}>
                    <option value="">Default ({defaults?.ocr.languages ?? "eng"})</option>
                    {(system?.ocr.languages ?? ["eng"])
                      .filter((lang) => lang !== "osd")
                      .map((lang) => (
                        <option key={lang} value={lang}>
                          {lang}
                        </option>
                      ))}
                    {system?.ocr.languages.includes("urd") && system.ocr.languages.includes("eng") && (
                      <option value="eng+urd">eng+urd (mixed)</option>
                    )}
                  </Select>
                </Field>
              </div>
              <Field label="If a duplicate is found" htmlFor="dup-policy">
                <Select id="dup-policy" value={policy} onChange={(e) => setPolicy(e.target.value as DuplicatePolicy)}>
                  <option value="ask">Ask me</option>
                  <option value="skip">Ignore the new upload</option>
                  <option value="link">Link to the existing resource (identical files)</option>
                  <option value="keep_both">Keep both</option>
                </Select>
              </Field>
              {system?.ai.configured && (
                <label className="flex items-center justify-between gap-3 text-[13px]">
                  <span>
                    Run AI analysis
                    <span className="block text-[12px] text-muted-foreground">Suggest subject, class and topics after processing.</span>
                  </span>
                  <Switch
                    checked={!!options.run_ai_analysis}
                    onCheckedChange={(checked) => setOptions((o) => ({ ...o, run_ai_analysis: checked || undefined }))}
                  />
                </label>
              )}
            </div>
          </Panel>
          <Panel title="Classification" description="Optional. Can be changed later.">
            <div className="grid gap-3 p-4">
              <Field label="Class" htmlFor="up-class">
                <ClassSelect id="up-class" value={options.class_id} onChange={(v) => set("class_id", v)} placeholder="Unclassified" />
              </Field>
              <Field label="Subject" htmlFor="up-subject">
                <SubjectSelect
                  id="up-subject"
                  value={options.subject_id}
                  onChange={(v) => set("subject_id", v)}
                  placeholder="Unclassified"
                />
              </Field>
              <Field label="Chapter" htmlFor="up-chapter">
                <ChapterSelect
                  id="up-chapter"
                  value={options.chapter_id}
                  onChange={(v) => set("chapter_id", v)}
                  classId={options.class_id}
                  subjectId={options.subject_id}
                  placeholder="None"
                />
              </Field>
              <Field label="Resource type" htmlFor="up-type">
                <ResourceTypeSelect
                  id="up-type"
                  value={options.resource_type_id}
                  onChange={(v) => set("resource_type_id", v)}
                  placeholder="Not set"
                />
              </Field>
              <Field label="Tags">
                <TagPicker
                  value={options.tag_ids ?? []}
                  onChange={(ids) => setOptions((o) => ({ ...o, tag_ids: ids.length ? ids : undefined }))}
                />
              </Field>
            </div>
          </Panel>
        </div>
      </PageBody>
    </>
  );
}
