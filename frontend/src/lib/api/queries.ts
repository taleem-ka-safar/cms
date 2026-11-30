"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import type {
  AISettings,
  AiUsage,
  Batch,
  ClassLevel,
  Chapter,
  Dashboard,
  EducationLevel,
  EntityType,
  ExportRecord,
  ItemDetail,
  Job,
  JobList,
  OcrWords,
  Page,
  PageDetail,
  PageSummary,
  PipelineSettings,
  ProcessingSettings,
  ResourceDetail,
  ResourceSummary,
  ResourceType,
  ReviewItem,
  ReviewSummary,
  Revision,
  Section,
  StorageInfo,
  StudioOverview,
  Subject,
  SystemInfo,
  Tag,
  TaxonomyTree,
  Topic,
  UploadSession,
  WorkerList,
  AiStatusInfo,
} from "./types";

type Filters = Record<string, string | number | boolean | undefined | null | string[]>;

export const keys = {
  dashboard: ["dashboard"] as const,
  system: ["system"] as const,
  workers: ["workers"] as const,
  resources: (filters: Filters) => ["resources", filters] as const,
  resource: (id: string) => ["resource", id] as const,
  pages: (id: string) => ["resource", id, "pages"] as const,
  page: (id: string, n: number) => ["resource", id, "page", n] as const,
  sections: (id: string) => ["resource", id, "sections"] as const,
  history: (id: string) => ["resource", id, "history"] as const,
  jobs: (filters: Filters) => ["jobs", filters] as const,
  job: (id: string) => ["job", id] as const,
  batches: ["batches"] as const,
  batch: (id: string) => ["batch", id] as const,
  taxonomy: ["taxonomy"] as const,
  studio: (id: string) => ["studio", id] as const,
  items: (type: EntityType, filters: Filters) => ["items", type, filters] as const,
  item: (type: EntityType, id: string) => ["item", type, id] as const,
  revisions: (type: EntityType, id: string) => ["revisions", type, id] as const,
  reviewSummary: ["review-summary"] as const,
  exports: ["exports"] as const,
  settings: (name: string) => ["settings", name] as const,
  aiUsage: ["ai-usage"] as const,
  storage: ["storage"] as const,
};

const ACTIVE = new Set(["queued", "running", "processing", "uploaded"]);

export function useDashboard() {
  return useQuery({
    queryKey: keys.dashboard,
    queryFn: () => api.get<Dashboard>("/dashboard"),
    refetchInterval: (query) => {
      const data = query.state.data;
      return data && (data.jobs.running > 0 || data.jobs.queued > 0) ? 3000 : 15000;
    },
  });
}

export function useSystemInfo() {
  return useQuery({ queryKey: keys.system, queryFn: () => api.get<SystemInfo>("/system/info"), staleTime: 30_000 });
}

export function useWorkers() {
  return useQuery({ queryKey: keys.workers, queryFn: () => api.get<WorkerList>("/jobs/workers"), refetchInterval: 10_000 });
}

export function useResources(filters: Filters) {
  return useQuery({
    queryKey: keys.resources(filters),
    queryFn: () => api.get<Page<ResourceSummary>>("/resources", filters),
    placeholderData: keepPreviousData,
    refetchInterval: (query) => (query.state.data?.items.some((r) => ACTIVE.has(r.processing_status)) ? 3000 : false),
  });
}

export function useResource(id: string) {
  return useQuery({
    queryKey: keys.resource(id),
    queryFn: () => api.get<ResourceDetail>(`/resources/${id}`),
    enabled: !!id,
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data) return false;
      const busy = ACTIVE.has(data.processing_status) || data.jobs.some((j) => j.status === "queued" || j.status === "running");
      return busy ? 2500 : false;
    },
  });
}

export function usePages(id: string, enabled = true) {
  return useQuery({
    queryKey: keys.pages(id),
    queryFn: () => api.get<{ items: PageSummary[] }>(`/resources/${id}/pages`),
    enabled,
  });
}

export function usePage(id: string, page: number | null) {
  return useQuery({
    queryKey: keys.page(id, page ?? 0),
    queryFn: () => api.get<PageDetail>(`/resources/${id}/pages/${page}`),
    enabled: page !== null && page > 0,
  });
}

export function useOcrWords(id: string, page: number | null, enabled: boolean) {
  return useQuery({
    queryKey: ["resource", id, "ocr-words", page],
    queryFn: () => api.get<OcrWords>(`/resources/${id}/pages/${page}/ocr-words`),
    enabled: enabled && page !== null,
  });
}

export function useSections(id: string) {
  return useQuery({
    queryKey: keys.sections(id),
    queryFn: () => api.get<{ items: Section[]; page_count: number | null }>(`/resources/${id}/sections`),
  });
}

export function useHistory(id: string) {
  return useQuery({
    queryKey: keys.history(id),
    queryFn: () =>
      api.get<{
        jobs: Job[];
        activity: import("./types").ActivityEvent[];
        optimization_runs: import("./types").OptimizationRun[];
        files: import("./types").StoredFileInfo[];
      }>(`/resources/${id}/history`),
  });
}

export function useJobs(filters: Filters, poll = true) {
  return useQuery({
    queryKey: keys.jobs(filters),
    queryFn: () => api.get<JobList>("/jobs", filters),
    placeholderData: keepPreviousData,
    refetchInterval: (query) => {
      if (!poll) return false;
      const counts = query.state.data?.counts;
      return counts && (counts.running > 0 || counts.queued > 0) ? 2000 : 8000;
    },
  });
}

export function useJob(id: string | null) {
  return useQuery({
    queryKey: keys.job(id ?? ""),
    queryFn: () => api.get<Job>(`/jobs/${id}`),
    enabled: !!id,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "queued" || status === "running" ? 1500 : false;
    },
  });
}

export function useBatches() {
  return useQuery({ queryKey: keys.batches, queryFn: () => api.get<Page<Batch>>("/batches", { limit: 20 }), refetchInterval: 5000 });
}

export function useBatch(id: string | null) {
  return useQuery({
    queryKey: keys.batch(id ?? ""),
    queryFn: () => api.get<Batch & { resources: ResourceSummary[]; uploads: UploadSession[] }>(`/batches/${id}`),
    enabled: !!id,
    refetchInterval: (query) => ((query.state.data?.stats.active ?? 0) > 0 ? 2500 : false),
  });
}

export function useTaxonomy() {
  return useQuery({ queryKey: keys.taxonomy, queryFn: () => api.get<TaxonomyTree>("/taxonomy/tree"), staleTime: 60_000 });
}

export function useTaxonomyList<T>(kind: string, params?: Filters) {
  return useQuery({
    queryKey: ["taxonomy-list", kind, params ?? {}],
    queryFn: () => api.get<{ items: T[] }>(`/taxonomy/${kind}`, params),
  });
}

export type TaxonomyKinds = {
  levels: EducationLevel;
  classes: ClassLevel;
  subjects: Subject;
  chapters: Chapter;
  topics: Topic;
  "resource-types": ResourceType;
  tags: Tag;
};

export function useStudio(resourceId: string) {
  return useQuery({
    queryKey: keys.studio(resourceId),
    queryFn: () => api.get<StudioOverview>(`/studio/${resourceId}`),
    refetchInterval: (query) => (query.state.data?.jobs.some((j) => j.status === "queued" || j.status === "running") ? 2500 : false),
  });
}

export function useItems<T extends ReviewItem>(type: EntityType, filters: Filters, enabled = true) {
  return useQuery({
    queryKey: keys.items(type, filters),
    queryFn: () => api.get<Page<T>>(`/items/${type}`, filters),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useItem<T extends ReviewItem>(type: EntityType, id: string | null) {
  return useQuery({
    queryKey: keys.item(type, id ?? ""),
    queryFn: () => api.get<T & ItemDetail<T>>(`/items/${type}/${id}`),
    enabled: !!id,
  });
}

export function useRevisions(type: EntityType, id: string | null, enabled: boolean) {
  return useQuery({
    queryKey: keys.revisions(type, id ?? ""),
    queryFn: () => api.get<{ items: Revision[] }>(`/items/${type}/${id}/revisions`),
    enabled: enabled && !!id,
  });
}

export function useReviewSummary() {
  return useQuery({ queryKey: keys.reviewSummary, queryFn: () => api.get<ReviewSummary>("/review/summary"), refetchInterval: 15000 });
}

export function useExports() {
  return useQuery({
    queryKey: keys.exports,
    queryFn: () => api.get<Page<ExportRecord>>("/exports", { page_size: 50 }),
    refetchInterval: (query) => (query.state.data?.items.some((e) => e.status === "queued" || e.status === "running") ? 2000 : false),
  });
}

export function useProcessingSettings() {
  return useQuery({
    queryKey: keys.settings("processing"),
    queryFn: () =>
      api.get<{
        settings: ProcessingSettings;
        pdf_profiles: Record<string, Record<string, unknown>>;
        image_profiles: Record<string, Record<string, unknown>>;
        avif_supported: boolean;
      }>("/settings/processing"),
  });
}

export function usePipelineSettings() {
  return useQuery({ queryKey: keys.settings("pipeline"), queryFn: () => api.get<{ settings: PipelineSettings }>("/settings/pipeline") });
}

export function useAiSettings() {
  return useQuery({
    queryKey: keys.settings("ai"),
    queryFn: () => api.get<{ settings: AISettings; status: AiStatusInfo; tasks: Record<string, string> }>("/settings/ai"),
  });
}

export function useAiUsage() {
  return useQuery({ queryKey: keys.aiUsage, queryFn: () => api.get<AiUsage>("/ai/usage", { days: 30 }) });
}

export function useStorageInfo() {
  return useQuery({ queryKey: keys.storage, queryFn: () => api.get<StorageInfo>("/settings/storage") });
}

/** Invalidate everything that may change after a job or review action. */
export function useRefreshAll() {
  const client = useQueryClient();
  return () => client.invalidateQueries();
}

export function useApiMutation<TVariables, TResult = unknown>(
  fn: (variables: TVariables) => Promise<TResult>,
  options: { invalidate?: readonly (readonly unknown[])[]; onSuccess?: (result: TResult, variables: TVariables) => void } = {},
) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: async (result, variables) => {
      if (options.invalidate) {
        await Promise.all(options.invalidate.map((key) => client.invalidateQueries({ queryKey: key as unknown[] })));
      } else {
        await client.invalidateQueries();
      }
      options.onSuccess?.(result, variables);
    },
  });
}
