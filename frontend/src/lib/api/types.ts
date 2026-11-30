// Mirrors backend/app/api/serializers.py. Keep in sync when changing API shapes.

export type ID = string;
export type Ref = { id: ID; name: string } | null;

export type FileKind = "pdf" | "image" | "docx" | "pptx";
export type ProcessingStatus = "uploaded" | "queued" | "processing" | "processed" | "partial" | "failed" | "cancelled";
export type TextStatus = "pending" | "extracted" | "partial" | "no_text" | "failed";
export type OcrStatus = "not_needed" | "pending" | "completed" | "low_confidence" | "partial" | "failed" | "skipped";
export type AiStatus = "not_started" | "queued" | "running" | "completed" | "failed";
export type JobStatus = "queued" | "running" | "completed" | "failed" | "cancelled";
export type StageStatus = "pending" | "running" | "completed" | "skipped" | "failed" | "cancelled";
export type ReviewStatus = "draft" | "generated" | "needs_review" | "approved" | "rejected" | "exported" | "superseded";
export type EntityType = "content" | "mcq" | "flashcard" | "knowledge";
export type Difficulty = "easy" | "medium" | "hard";

export interface Page<T> {
  items: T[];
  total: number;
  page?: number;
  page_size?: number;
}

export interface StoredFileInfo {
  id: ID;
  role: string;
  mime_type: string;
  size_bytes: number;
  sha256: string | null;
  width: number | null;
  height: number | null;
  page_number: number | null;
  variant: string | null;
  profile: string | null;
  version: number;
  is_current: boolean;
  download_name: string | null;
  created_at: string;
  url: string;
}

export interface SearchMatch {
  page: number;
  snippet: string;
}

export interface ResourceSummary {
  id: ID;
  title: string;
  original_filename: string;
  relative_path: string | null;
  file_kind: FileKind;
  mime_type: string;
  size_bytes: number;
  optimized_size_bytes: number | null;
  page_count: number | null;
  language: string | null;
  word_count: number | null;
  processing_status: ProcessingStatus;
  text_status: TextStatus;
  ocr_status: OcrStatus;
  ai_status: AiStatus;
  is_archived: boolean;
  class_level: Ref;
  subject: Ref;
  chapter: Ref;
  resource_type: Ref;
  tags: { id: ID; name: string; color: string | null }[];
  topics: { id: ID; name: string }[];
  batch: Ref;
  thumbnail_url: string | null;
  has_optimized: boolean;
  created_at: string;
  updated_at: string;
  processed_at: string | null;
  last_error: string | null;
  matches?: SearchMatch[];
}

export interface OptimizationRun {
  id: ID;
  kind: string;
  profile: string;
  status: "succeeded" | "no_gain" | "failed_verification" | "failed" | "skipped";
  original_size: number;
  output_size: number | null;
  saved_bytes: number;
  saved_percent: number;
  duration_ms: number | null;
  message: string | null;
  settings: Record<string, unknown>;
  verification: Record<string, unknown> & { passed?: boolean; problems?: string[] };
  stats: Record<string, unknown>;
  output_file_id: ID | null;
  created_at: string;
}

export interface Suggestion {
  value: string;
  confidence?: number;
  evidence?: string[];
  match_id?: ID;
  match_name?: string;
}

export interface Analysis {
  result: {
    title?: string | null;
    subject?: string | null;
    subject_confidence?: number;
    class_level?: string | null;
    class_confidence?: number;
    chapter?: string | null;
    topics?: string[];
    subtopics?: string[];
    learning_objectives?: string[];
    key_concepts?: string[];
    definitions?: { term: string; definition: string; pages: number[] }[];
    formulas?: { name: string; expression_latex: string; pages: number[] }[];
    laws_and_principles?: { name: string; statement: string; pages: number[] }[];
    common_misconceptions?: string[];
    prerequisites?: string[];
    difficulty?: Difficulty | null;
    key_terms?: string[];
    uncertainties?: string[];
  };
  model: string;
  provider: string;
  prompt_version: string;
  source_pages: number[];
  created_at: string;
}

export interface ResourceDetail extends ResourceSummary {
  description: string | null;
  extension: string;
  sha256: string;
  file_version: number;
  width: number | null;
  height: number | null;
  language_confidence: number | null;
  doc_metadata: Record<string, unknown>;
  inspection: Record<string, unknown> & {
    document_type?: string;
    page_classification?: Record<string, number>;
    ocr_pages?: number[];
    fonts_total?: number;
    fonts_embedded?: number;
    fonts_not_embedded?: string[];
    pdf_version?: string | null;
    encrypted?: boolean;
    orientation?: string[];
    images_total?: number;
    unit?: string;
    notes?: string[];
    warnings?: string[];
    attribution?: string[];
    cleaning?: Record<string, number>;
  };
  outline_entries: number;
  suggestions: { heuristic?: Record<string, Suggestion>; ai?: Record<string, Suggestion> } & Record<string, unknown>;
  processing_options: Record<string, string>;
  files: {
    original: StoredFileInfo | null;
    optimized: StoredFileInfo | null;
    thumbnail: StoredFileInfo | null;
    preview_pdf: StoredFileInfo | null;
    variants: StoredFileInfo[];
  };
  optimization_runs: OptimizationRun[];
  jobs: Job[];
  content_counts: Record<string, Record<string, number>>;
  analysis: Analysis | null;
  attribution: string[];
  archived_at: string | null;
}

export interface PageSummary {
  id: ID;
  page_number: number;
  label: string | null;
  unit: "page" | "slide" | "segment" | "image";
  classification: string | null;
  extraction_method: string;
  has_text_layer: boolean;
  needs_ocr: boolean;
  ocr_status: OcrStatus;
  ocr_confidence: number | null;
  word_count: number;
  language: string | null;
  flags: string[];
  corrected: boolean;
  width: number | null;
  height: number | null;
}

export interface Extraction {
  id: ID;
  method: string;
  engine: string | null;
  engine_version: string | null;
  settings: Record<string, unknown>;
  confidence: number | null;
  word_count: number;
  low_confidence_words: number;
  duration_ms: number | null;
  is_selected: boolean;
  has_word_data: boolean;
  notes: string[];
  created_at: string;
  text: string;
}

export interface PageDetail extends PageSummary {
  raw_text: string | null;
  cleaned_text: string | null;
  corrected_text: string | null;
  corrected_at: string | null;
  best_text: string;
  cleaning_report: Record<string, unknown>;
  tables: string[];
  text_layer_quality: number | null;
  image_coverage: number | null;
  extractions: Extraction[];
}

export interface OcrWords {
  available: boolean;
  extraction_id?: ID;
  confidence?: number | null;
  image_width?: number;
  image_height?: number;
  words: [string, number, number, number, number, number, number, number, number][];
}

export interface Section {
  id: ID;
  parent_id: ID | null;
  kind: "part" | "chapter" | "section" | "subsection" | "topic";
  title: string;
  number: string | null;
  level: number;
  position: number;
  start_page: number;
  end_page: number;
  source: "pdf_outline" | "heuristic" | "document_styles" | "ai" | "manual";
  confidence: number | null;
  taxonomy_chapter_id: ID | null;
  taxonomy_topic_id: ID | null;
  counts: { content?: number; mcqs?: number; flashcards?: number; knowledge?: number };
}

export interface JobStage {
  id: ID;
  name: string;
  label: string;
  position: number;
  status: StageStatus;
  progress: number;
  message: string | null;
  critical: boolean;
  attempts: number;
  error_message: string | null;
  details: Record<string, unknown>;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
}

export interface Job {
  id: ID;
  kind: "pipeline" | "ocr" | "generation" | "analysis" | "export";
  status: JobStatus;
  title: string | null;
  resource_id: ID | null;
  resource: { id: ID; title: string; file_kind: FileKind } | null;
  batch_id: ID | null;
  current_stage: string | null;
  progress: number;
  progress_message: string | null;
  attempts: number;
  max_attempts: number;
  retry_count: number;
  warnings_count: number;
  error_type: string | null;
  error_message: string | null;
  cancel_requested: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  run_after: string | null;
  duration_ms: number | null;
  payload: Record<string, unknown>;
  stages?: JobStage[];
  error_details?: string | null;
  result?: Record<string, unknown>;
}

export interface JobList extends Page<Job> {
  counts: Record<JobStatus, number>;
}

export interface WorkerList {
  items: {
    id: string;
    hostname: string;
    pid: number;
    status: string;
    current_job_id: string | null;
    heartbeat_at: string;
    started_at: string;
  }[];
  online: number;
  busy: number;
}

export interface BatchStats {
  resources: number;
  resources_by_status: Record<string, number>;
  uploads_by_status: Record<string, number>;
  jobs_by_status: Record<string, number>;
  completed: number;
  failed: number;
  active: number;
  progress: number;
}

export interface Batch {
  id: ID;
  name: string;
  source: string;
  expected_files: number;
  options: Record<string, unknown>;
  created_at: string;
  stats: BatchStats;
}

export interface UploadSession {
  id: ID;
  batch_id: ID | null;
  filename: string;
  relative_path: string | null;
  size_bytes: number;
  chunk_size: number;
  total_chunks: number;
  received_chunks: number[];
  bytes_received: number;
  status: string;
  resource_id: ID | null;
  duplicate_of_id: ID | null;
  duplicate_kind: "exact" | "same_name" | null;
  error_code: string | null;
  error_message: string | null;
  expires_at: string;
}

export interface CompleteResult {
  outcome: "created" | "duplicate" | "skipped" | "linked" | "replaced";
  upload: UploadSession;
  resource_id: ID | null;
  resource?: ResourceSummary;
  duplicate?: ResourceSummary;
}

// ---------------------------------------------------------------- taxonomy

export interface EducationLevel {
  id: ID;
  name: string;
  slug: string;
  description: string | null;
  sort_order: number;
  class_count?: number;
}

export interface ClassLevel {
  id: ID;
  name: string;
  slug: string;
  grade_number: number | null;
  description: string | null;
  sort_order: number;
  is_active: boolean;
  education_level_id: ID | null;
  education_level: Ref;
  resource_count?: number;
  chapter_count?: number;
}

export interface Subject {
  id: ID;
  name: string;
  slug: string;
  code: string | null;
  description: string | null;
  sort_order: number;
  is_active: boolean;
  resource_count?: number;
  chapter_count?: number;
}

export interface Chapter {
  id: ID;
  class_id: ID;
  subject_id: ID;
  class_level: Ref;
  subject: Ref;
  number: string | null;
  title: string;
  slug: string;
  description: string | null;
  sort_order: number;
  topic_count: number | null;
  resource_count?: number;
}

export interface Topic {
  id: ID;
  chapter_id: ID;
  parent_id: ID | null;
  title: string;
  slug: string;
  description: string | null;
  sort_order: number;
  resource_count?: number;
}

export interface ResourceType {
  id: ID;
  name: string;
  slug: string;
  description: string | null;
  sort_order: number;
  resource_count?: number;
}

export interface Tag {
  id: ID;
  name: string;
  slug: string;
  color: string | null;
  resource_count?: number;
}

export interface TaxonomyTree {
  levels: EducationLevel[];
  classes: ClassLevel[];
  subjects: Subject[];
  chapters: Chapter[];
  topics: Topic[];
  resource_types: ResourceType[];
  tags: Tag[];
}

// ----------------------------------------------------------------- content

export interface QualityIssue {
  code: string;
  severity: "error" | "warning" | "info";
  message: string;
}

export interface Grounding {
  score?: number;
  status?: "grounded" | "partial" | "ungrounded" | "missing" | "weak" | "unchecked";
  pages?: number[];
  matched_text?: string | null;
  items?: number;
  grounded?: number;
  partial?: number;
  ungrounded?: number;
}

interface ReviewFields {
  id: ID;
  status: ReviewStatus;
  flagged: boolean;
  flag_reason: string | null;
  review_note: string | null;
  reviewed_at: string | null;
  edited: boolean;
  version: number;
  parent_id: ID | null;
  superseded_by_id: ID | null;
  quality: { score?: number; has_errors?: boolean; issues?: QualityIssue[]; checks?: Record<string, unknown>; grounding?: unknown };
  resource_id: ID;
  section_id: ID | null;
  generation_job_id: ID | null;
  source_pages: number[];
  source_quote: string | null;
  grounding: Grounding;
  provider: string | null;
  model: string | null;
  prompt_version: string | null;
  origin: "ai" | "manual";
  created_at: string;
  updated_at: string;
  resource_title?: string | null;
}

export interface MCQ extends ReviewFields {
  entity_type: "mcq";
  question: string;
  options: string[];
  correct_index: number;
  explanation: string;
  difficulty: Difficulty;
  question_type: string;
  cognitive_level: string | null;
  subject_name: string | null;
  chapter_name: string | null;
  topic_name: string | null;
  subtopic_name: string | null;
  language: string;
  solution: { calculation?: string | null; answer_value?: number | null; answer_unit?: string | null };
  quality_score: number | null;
}

export interface Flashcard extends ReviewFields {
  entity_type: "flashcard";
  front: string;
  back: string;
  topic_name: string | null;
  difficulty: Difficulty;
  language: string;
}

export interface GeneratedContent extends ReviewFields {
  entity_type: "content";
  content_type: "chapter_summary" | "study_notes" | "topic_explanation" | "learning_objectives" | "revision_notes";
  title: string;
  body: Record<string, unknown>;
  body_markdown: string;
  language: string;
}

export interface KnowledgeItem extends ReviewFields {
  entity_type: "knowledge";
  kind: "definition" | "formula" | "concept" | "law" | "principle" | "key_term" | "example" | "misconception";
  term: string;
  content: string;
  data: Record<string, unknown> & {
    expression_latex?: string;
    expression_plain?: string;
    variables?: { symbol: string; meaning: string; unit?: string | null }[];
    units?: string | null;
    conditions?: string | null;
    example_application?: string | null;
  };
  subject_name: string | null;
  topic_name: string | null;
  language: string;
}

export type ReviewItem = MCQ | Flashcard | GeneratedContent | KnowledgeItem;

export interface ItemDetail<T extends ReviewItem = ReviewItem> {
  replacements: T[];
  parent: T | null;
  resource_title: string | null;
  section: Section | null;
}

export interface Revision {
  id: ID;
  revision: number;
  action: string;
  status: string | null;
  note: string | null;
  snapshot: Record<string, unknown>;
  created_at: string;
}

export type ReviewSummary = Record<EntityType, Record<string, number>>;

export interface AiStatusInfo {
  provider: string;
  model: string | null;
  base_url: string | null;
  api_key_configured: boolean;
  configured: boolean;
  problems: string[];
  temperature: number;
  max_output_tokens: number;
  requests_per_minute: number;
  structured_output: string;
  pricing_configured: boolean;
}

export interface StudioOverview {
  resource: {
    id: ID;
    title: string;
    file_kind: FileKind;
    page_count: number | null;
    processing_status: ProcessingStatus;
    text_status: TextStatus;
    subject: string | null;
    class_level: string | null;
    language: string | null;
  };
  sections: Section[];
  unassigned_counts: Section["counts"];
  counts: ReviewSummary;
  ai: AiStatusInfo;
  tasks: { value: string; label: string }[];
  jobs: Job[];
}

// ------------------------------------------------------------------ exports

export interface ExportRecord {
  id: ID;
  name: string;
  scope: "resources" | "batch" | "chapter";
  scope_ref: Record<string, unknown>;
  options: Record<string, unknown>;
  destination: string;
  status: "queued" | "running" | "completed" | "failed";
  job_id: ID | null;
  file_id: ID | null;
  download_url: string | null;
  size_bytes: number | null;
  item_counts: Record<string, number>;
  error_message: string | null;
  created_at: string;
  completed_at: string | null;
}

// --------------------------------------------------------------- dashboard

export interface ActivityEvent {
  id: ID;
  event_type: string;
  message: string;
  resource_id: ID | null;
  entity_type: string | null;
  entity_id: ID | null;
  data: Record<string, unknown>;
  created_at: string;
}

export interface Dashboard {
  resources: {
    total: number;
    processed: number;
    processing: number;
    failed: number;
    partial: number;
    archived: number;
    by_status: Record<string, number>;
  };
  storage: { original_bytes: number; optimized_bytes: number; saved_bytes: number; optimized_resources: number; derived_bytes: number };
  jobs: { queued: number; running: number; failed: number; failed_last_7_days: number; completed: number };
  content: {
    counts: ReviewSummary;
    pending_review: number;
    approved: number;
    mcqs_total: number;
    mcqs_approved: number;
    learning_content_total: number;
  };
  ai_usage_30d: { calls: number; input_tokens: number; output_tokens: number; cost_usd: number | null };
  recent_resources: ResourceSummary[];
  recent_jobs: Job[];
  failed_jobs: Job[];
  pending_review_items: { entity_type: EntityType; id: ID; label: string; flagged: boolean; resource_id: ID; created_at: string }[];
  activity: ActivityEvent[];
  batches: Batch[];
  activity_series: { date: string; uploaded: number; processed: number; failed: number }[];
}

// ---------------------------------------------------------------- settings

export interface OcrSettings {
  mode: "auto" | "force" | "off";
  languages: string;
  dpi: number;
  page_segmentation_mode: number;
  detect_orientation: boolean;
  deskew: boolean;
  adaptive_retry: boolean;
  low_confidence_threshold: number;
  ocr_images: boolean;
  min_text_chars_for_text_layer: number;
}

export interface ProcessingSettings {
  default_pdf_profile: string;
  default_image_profile: string;
  pdf_custom: {
    dpi_threshold: number;
    dpi_target: number;
    jpeg_quality: number;
    recompress_lossless_images: boolean;
    subset_fonts: boolean;
    strip_metadata: boolean;
    convert_to_grayscale: boolean;
  };
  image_custom: {
    max_dimension: number;
    format: "webp" | "jpeg" | "png" | "avif";
    quality: number;
    lossless: boolean;
    strip_metadata: boolean;
    generate_avif: boolean;
  };
  ocr: OcrSettings;
  thumbnail_width: number;
  detect_tables: boolean;
  verify_optimized_output: boolean;
}

export interface PipelineSettings {
  auto_process_uploads: boolean;
  run_optimization: boolean;
  run_ocr: boolean;
  run_structure_detection: boolean;
  auto_ai_analysis: boolean;
  max_job_attempts: number;
}

export interface AISettings {
  default_temperature: number | null;
  default_max_output_tokens: number | null;
  max_chunk_tokens: number;
  mcq_batch_size: number;
  ai_cross_check: boolean;
  content_language: "en" | "ur";
  tasks: Record<string, { model?: string | null; temperature?: number | null; max_output_tokens?: number | null }>;
}

export interface SystemInfo {
  version: string;
  python: string;
  platform: string;
  environment: string;
  pdf_engine: string | null;
  pillow: string;
  avif_supported: boolean;
  ocr: { engine: string; available: boolean; version: string | null; languages: string[]; configured_languages: string };
  libreoffice: { configured: boolean; available: boolean };
  ai: AiStatusInfo;
  workers: { online: number; busy: number; concurrency: number };
  network: { backend_host: string; network_access: boolean; allowed_origins: string[] };
  limits: { max_upload_mb: number; chunk_mb: number };
}

export interface StorageInfo {
  backend: string;
  root: string | null;
  by_role: Record<string, { files: number; bytes: number }>;
  unique_originals: number;
  on_disk: { originals: number; derived: number; exports: number };
  disk: { total: number; used: number; free: number } | null;
  database: { dialect: string; path: string | null; size_bytes: number | null };
}

export interface AiUsage {
  days: number;
  by_task: {
    task: string;
    model: string;
    calls: number;
    input_tokens: number;
    output_tokens: number;
    cost_usd: number | null;
    succeeded: number;
  }[];
  recent: {
    id: ID;
    task: string;
    provider: string;
    model: string;
    input_tokens: number | null;
    output_tokens: number | null;
    cost_usd: number | null;
    latency_ms: number | null;
    success: boolean;
    error_message: string | null;
    attempts: number;
    created_at: string;
  }[];
}
