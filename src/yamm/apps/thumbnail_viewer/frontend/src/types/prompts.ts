/** Prompts, captions and converted prompts. */

/** Whether and how the server writes titles and descriptions (captioner). */
export interface CaptionStatus {
  /** the model can run (the server has the clip extra) */
  available: boolean;
  /** the catalog type offers the model (not digital art and photo catalogs) */
  offered?: boolean;
  /** an upscale agent is set up that runs the model on its GPU when it can */
  agent?: boolean;
  /** longest image side handed to the model in pixels */
  image_size: number;
  /** the model's Hugging Face id */
  model: string;
  language: "de" | "en";
}

/** Generators a prompt can be converted for. */
export type PromptTarget = "sdxl" | "midjourney" | "flux";

/** A prompt converted for another generator, saved beside the image. */
export interface PromptSuggestion {
  id: number;
  image_id: number;
  target: PromptTarget;
  text: string;
  negative: string | null;
  /** what the target cannot express and was dropped */
  notes: string | null;
  model: string | null;
  /** how it was made; for SDXL also CLIP tokens and proposed size and generator values */
  details?: PromptSuggestionDetails | null;
  created_at: string;
}

/** What goes with a converted prompt (none for proposals made before the column existed). */
export interface PromptSuggestionDetails {
  /** "model": rewritten by the model; "mechanical": only tidied (keywords for SDXL) */
  path: "model" | "mechanical";
  style?: "keywords" | "sentences";
  tokens?: number;
  generator?: { width?: number; height?: number; cfg: number; steps: number; sampler: string };
  /** model answers written (repeated ones once) and style examples of the catalog shown */
  candidates?: number;
  examples?: number;
  /** SigLIP similarity of the text to the image, if judged */
  similarity?: number;
  /** share of the original's content words the text keeps, and the ones it lost */
  kept?: number;
  missing?: string[];
  /** words of passages the original repeated, dropped before converting */
  repeated?: number;
  /** what is still wrong with the text (German), and whether the model was asked again */
  flaws?: string[];
  retried?: boolean;
}

/** State of a prompt conversion job. */
export interface ConversionJob {
  id: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  error: string | null;
  phase: "queued" | "loading" | "converting" | "done";
  saved: PromptTarget[];
  targets: PromptTarget[];
}

export type CaptionField = "title" | "description";

export interface CaptionOptions {
  fields: CaptionField[];
  /** replace texts the images have already */
  overwrite: boolean;
  /** hand the linked prompt to the model as a hint */
  use_prompt: boolean;
}

export interface CaptionJob {
  id: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  params: { images?: number; topics?: number; fields?: CaptionField[]; overwrite?: boolean; use_prompt?: boolean };
  progress: {
    /** queued, loading (model), describing, done */
    phase: string;
    total: number;
    processed: number;
    written: number;
    skipped: number;
    failed: number;
    eta_seconds: number | null;
    last_image_id: number | null;
    last_title: string | null;
  } | null;
  result: { images: number; written: number; skipped: number; failed: number } | null;
  cancellable: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
}

export interface PromptParams {
  model: string | null;
  sampler: string | null;
  seed: number | null;
  steps: number | null;
  cfg_scale: number | null;
  width: number | null;
  height: number | null;
  generated_at: string | null;
}

/** A prompt text with the numbers of its sidecars and images. */
export interface PromptGroup extends PromptParams {
  id: number;
  effective_hash: string;
  effective: string;
  negative: string | null;
  files: number;
  images: number;
  favorite: boolean;
  sample_image_ids: number[];
}

export interface PromptPage {
  total: number;
  offset: number;
  items: PromptGroup[];
}

export interface PromptDetail extends PromptParams {
  id: number;
  effective_hash: string;
  effective: string;
  core: string;
  starter: string | null;
  ending: string | null;
  negative: string | null;
  source_path: string;
  format: string;
  favorite: boolean;
  files: number;
  images: number;
}

/** The images made with one value of a generator setting. */
export interface SettingStats {
  value: string | number;
  images: number;
  /** rated and not rejected */
  rated: number;
  mean_rating: number | null;
  /** from 4 stars, not rejected */
  good: number;
  rejected: number;
}

/** Per generator setting its values, most images first. */
export interface GeneratorStats {
  images: number;
  model: SettingStats[];
  sampler: SettingStats[];
  steps: SettingStats[];
  cfg: SettingStats[];
}

export interface PromptPhrase {
  phrase: string;
  good: number;
  rejected: number;
  /** above 0 it leans to the good images */
  lean: number;
}

/** Prompt phrases leaning to good or to rejected images. */
export interface PromptPhrases {
  good: number;
  rejected: number;
  ready: boolean;
  needed: number;
  favoured: PromptPhrase[];
  avoided: PromptPhrase[];
}

export interface PromptStats {
  files: number;
  texts: number;
  images: number;
  /** sidecars no catalog image is linked to */
  unlinked: number;
}

/** A sidecar without catalog image and why. */
export interface UnlinkedPrompt {
  id: number;
  source_path: string;
  key: string;
  reason: "not_in_catalog" | "no_image" | "folder_missing";
  /** the image file found next to it (`not_in_catalog`) */
  image: string | null;
}

export interface UnlinkedPage {
  total: number;
  offset: number;
  items: UnlinkedPrompt[];
}

/** Sidecars without image found (dry run) or moved into the trash. */
export interface OrphanTrashResult {
  orphans: number;
  moved: number;
  /** already gone from disk (their prompts were dropped) */
  vanished: number;
  failed: Record<string, string>;
  /** unlinked prompts kept: image not in the catalog or folder not readable */
  kept: number;
  trash_dir: string;
}

export type PromptOrder = "newest" | "images";

export interface PromptQuery {
  q: string;
  favorites: boolean;
  linkedOnly: boolean;
  order: PromptOrder;
  /** show the prompt families instead of the list (absent in older stored queries) */
  families?: boolean;
}

/** Where a prompt text differs from its family's reference (empty side: added/removed). */
export interface PromptChange {
  before: string;
  after: string;
}

/** A prompt text of a family. */
export interface FamilyMember {
  effective_hash: string;
  text: string;
  images: number;
  rated: number;
  mean_rating: number | null;
  rejected: number;
  /** empty for the reference */
  changes: PromptChange[];
  sample_image_ids: number[];
}

/** Prompt texts differing in a few places; the first member is the reference. */
export interface PromptFamily {
  images: number;
  members: FamilyMember[];
}

export interface FamilyPage {
  total: number;
  /** prompt texts with images compared */
  texts: number;
  offset: number;
  families: PromptFamily[];
}
