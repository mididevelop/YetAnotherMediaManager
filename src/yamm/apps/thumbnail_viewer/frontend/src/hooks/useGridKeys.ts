import { useEffect, type Dispatch, type RefObject, type SetStateAction } from "react";
import { gridColumns, gridKeyAction, isTyping } from "../keys";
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

/** Lighttable keys in the grid (`gridKeyAction` says what each key does). */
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
    function onKey(event: KeyboardEvent) {
      if (isTyping(event)) return;
      const state = { images, cursor, selected, columns: gridColumns(grid.current), canPaste };
      const action = gridKeyAction(event, state);
      if (!action) return;
      if (action.kind !== "clear") event.preventDefault();
      switch (action.kind) {
        case "copy":
          onCopy(action.image);
          break;
        case "paste":
          onPaste(action.ids);
          break;
        case "selectAll":
          setSelected(new Set(action.ids));
          break;
        case "move":
          if (action.extend) {
            setSelected((current) => {
              const next = new Set(current);
              if (cursor !== null) next.add(images[cursor].id);
              next.add(images[action.to].id);
              return next;
            });
          }
          setCursor(action.to);
          grid.current?.children[action.to]?.scrollIntoView({ block: "nearest" });
          break;
        case "toggle":
          setSelected((current) => {
            const next = new Set(current);
            if (next.has(action.id)) next.delete(action.id);
            else next.add(action.id);
            return next;
          });
          break;
        case "open":
          // a focused tile button (the last one clicked) would open its own image too
          onOpen(action.index);
          break;
        case "clear":
          setSelected(new Set());
          break;
        case "edit":
          onEdit(action.ids, action.edit);
          break;
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [enabled, images, grid, cursor, setCursor, selected, setSelected, canPaste, onCopy, onPaste, onOpen, onEdit]);
}
