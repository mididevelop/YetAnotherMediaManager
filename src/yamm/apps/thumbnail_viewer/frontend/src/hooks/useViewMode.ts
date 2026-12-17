import { type RefObject, useLayoutEffect, useRef, useState } from "react";
import { loadValue, save } from "../storage";

export type Mode = "catalog" | "folders" | "prompts" | "duplicates" | "series" | "topics" | "artists" | "works" | "names";

const MODE_KEY = "yamm.thumbnails.mode";

/**
 * The open view (remembered per browser). Every view starts at the top of `content`,
 * only the prompt list returns to where it was left.
 */
export function useViewMode(content: RefObject<HTMLDivElement | null>) {
  const [mode, setMode] = useState<Mode>(() => loadValue<Mode>(MODE_KEY, "catalog"));
  // the prompt list stays mounted once opened, so coming back keeps its pages and position
  const [promptsOpened, setPromptsOpened] = useState(mode === "prompts");
  const scrollPositions = useRef<Partial<Record<Mode, number>>>({});

  useLayoutEffect(() => {
    if (content.current) content.current.scrollTop = mode === "prompts" ? (scrollPositions.current.prompts ?? 0) : 0;
  }, [mode, content]);

  function change(next: Mode) {
    if (next !== mode) scrollPositions.current[mode] = content.current?.scrollTop ?? 0;
    if (next === "prompts") setPromptsOpened(true);
    setMode(next);
    save(MODE_KEY, next);
  }

  return { mode, change, promptsOpened };
}
