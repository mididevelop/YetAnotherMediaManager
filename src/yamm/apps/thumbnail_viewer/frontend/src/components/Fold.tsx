import { useState, type ReactNode } from "react";
import { loadValue, save } from "../storage";

/** Whether the sidebar section `id` is folded (remembered per browser), and its toggle. */
export function useFolded(id: string): [boolean, () => void] {
  const key = `yamm.thumbnails.folded.${id}`;
  const [folded, setFolded] = useState(() => loadValue(key, false));
  return [
    folded,
    () => {
      setFolded(!folded);
      save(key, !folded);
    },
  ];
}

/** Heading of a sidebar section that folds it away (more room for the other sections). */
export function FoldHeading({ folded, onToggle, children }: { folded: boolean; onToggle: () => void; children: ReactNode }) {
  return (
    <h3>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={!folded}
        title={folded ? "Aufklappen" : "Zuklappen"}
        className="flex items-center gap-1 text-xs font-semibold tracking-wider text-neutral-500 uppercase hover:text-neutral-300"
      >
        <span aria-hidden="true" className="inline-block w-2.5 text-[0.6rem]">{folded ? "▶" : "▼"}</span>
        {children}
      </button>
    </h3>
  );
}
