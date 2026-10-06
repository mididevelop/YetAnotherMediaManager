import { useEffect, type Dispatch, type RefObject, type SetStateAction } from "react";
import { editForKey, gridColumns, isTyping } from "../keys";
import type { CatalogImage, ImageEdit } from "../types";

interface Options {
  /** False while an overlay (lightbox, compare view, dialog) has the keyboard. */
  enabled: boolean;
  images: CatalogImage[];
  grid: RefObject<HTMLUListElement | null>;
  cursor: number | null;
  setCursor: (index: number) => void;
  selected: Set<number>;
  setSelected: Dispatch<SetStateAction<Set<number>>>;
  canPaste: boolean;
  onCopy: (image: CatalogImage) => void;
  onPaste: (ids: number[]) => void;
  onOpen: (index: number) => void;
  onEdit: (ids: number[], change: ImageEdit) => void;
}

/**
 * Lighttable keys in the grid: arrows move the cursor (Shift extends the selection),
 * Space toggles, Ctrl+A selects all loaded, Enter opens, Esc clears the selection,
 * Ctrl+C / Ctrl+V copy and paste metadata; 0–5 / R / F1–F5 act on the selection, or on
 * the image under the cursor.
 */
export function useGridKeys({
  enabled,
  images,
  grid,
  cursor,
  setCursor,
  selected,
  setSelected,
  canPaste,
  onCopy,
  onPaste,
  onOpen,
  onEdit,
}: Options) {
  useEffect(() => {
    if (!enabled) return;
    function move(to: number, extend: boolean) {
      const index = Math.max(0, Math.min(images.length - 1, to));
      if (extend) {
        setSelected((current) => {
          const next = new Set(current);
          if (cursor !== null) next.add(images[cursor].id);
          next.add(images[index].id);
          return next;
        });
      }
      setCursor(index);
      grid.current?.children[index]?.scrollIntoView({ block: "nearest" });
    }
    function onKey(event: KeyboardEvent) {
      if (isTyping(event) || !images.length) return;
      const columns = gridColumns(grid.current);
      const at = cursor ?? -1;
      const steps: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -columns, ArrowDown: columns };
      const targets = selected.size
        ? images.filter((img) => selected.has(img.id))
        : cursor !== null
          ? [images[cursor]]
          : [];
      const ctrl = event.ctrlKey || event.metaKey;
      const key = event.key.toLowerCase();
      if (ctrl && key === "c" && targets.length === 1) {
        event.preventDefault();
        onCopy(targets[0]);
      } else if (ctrl && key === "v" && canPaste && targets.length) {
        event.preventDefault();
        onPaste(targets.map((img) => img.id));
      } else if (ctrl && key === "a") {
        event.preventDefault();
        setSelected(new Set(images.map((img) => img.id)));
      } else if (event.key in steps && !event.ctrlKey && !event.altKey) {
        event.preventDefault();
        move(at < 0 ? 0 : at + steps[event.key], event.shiftKey);
      } else if (event.key === " " && cursor !== null) {
        event.preventDefault();
        const id = images[cursor].id;
        setSelected((current) => {
          const next = new Set(current);
          if (next.has(id)) next.delete(id);
          else next.add(id);
          return next;
        });
      } else if (event.key === "Enter" && cursor !== null) {
        // a focused tile button (the last one clicked) would open its own image too
        event.preventDefault();
        onOpen(cursor);
      } else if (event.key === "Escape") {
        setSelected(new Set());
      } else {
        const edit = editForKey(event, targets);
        if (edit) {
          event.preventDefault();
          onEdit(
            targets.map((img) => img.id),
            edit,
          );
        }
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [enabled, images, grid, cursor, setCursor, selected, setSelected, canPaste, onCopy, onPaste, onOpen, onEdit]);
}
