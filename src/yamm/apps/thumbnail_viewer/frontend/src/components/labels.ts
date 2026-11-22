import type { PromptTarget } from "../types";

/** Darktable color labels (index = `color_labels.color`). */
export const COLOR_LABELS = [
  { id: 0, name: "Rot", className: "bg-red-500" },
  { id: 1, name: "Gelb", className: "bg-yellow-400" },
  { id: 2, name: "Grün", className: "bg-green-500" },
  { id: 3, name: "Blau", className: "bg-blue-500" },
  { id: 4, name: "Lila", className: "bg-purple-500" },
] as const;

/** Names of the generators a prompt is converted for. */
export const PROMPT_LABELS: Record<PromptTarget, string> = { sdxl: "SDXL", midjourney: "Midjourney", flux: "Flux" };
