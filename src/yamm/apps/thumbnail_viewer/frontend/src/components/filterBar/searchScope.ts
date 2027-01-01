/** What the text field of the filter bar searches, free of React and the DOM. */

import type { Filters } from "../../types";
import type { Chip } from "./chips.ts";

export type SearchScope = "text" | "content" | "prompt" | "name";

export const SEARCH_SCOPES: { value: SearchScope; label: string }[] = [
  { value: "text", label: "Name / Text" },
  { value: "content", label: "Bildinhalt" },
  { value: "prompt", label: "Prompt" },
  { value: "name", label: "Artist, Werk, Figur" },
];

/** The searched texts the field does not show (it shows those of `scope`), as chips. */
export function searchChips(filters: Filters, scope: SearchScope): Chip[] {
  const chips: Chip[] = [];
  const add = (of: SearchScope, label: string, text: string, clear: Partial<Filters>) => {
    if (of !== scope && text.trim()) chips.push({ key: `search-${of}`, label: `${label} „${text.trim()}“`, clear });
  };
  add("text", "Text", filters.filename, { filename: "" });
  add("content", "Inhalt", filters.content, { content: "" });
  add("prompt", "Prompt enthält", filters.prompt, { prompt: "" });
  return chips;
}
