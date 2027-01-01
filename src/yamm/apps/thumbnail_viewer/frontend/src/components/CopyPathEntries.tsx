import { useEffect, useRef, useState } from "react";
import { copyText } from "../clipboard";
import { windowsPath } from "../paths";
import { MENU_ENTRY } from "./ActionMenu";

/** How long the entry says that it copied before the menu closes. */
const DONE_MS = 700;

/** A menu entry that copies `text` and says so before it closes the menu. */
function CopyEntry({ label, text, title, disabled, onDone }: { label: string; text: string; title: string; disabled: boolean; onDone: () => void }) {
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  async function copy() {
    try {
      await copyText(text);
    } catch {
      setState("failed");
      return;
    }
    setState("done");
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      setState("idle"); // the menus of the selection bar stay mounted
      onDone();
    }, DONE_MS);
  }

  return (
    <button type="button" disabled={disabled} onClick={() => void copy()} title={title} className={MENU_ENTRY}>
      {state === "done" ? "✓ kopiert" : state === "failed" ? "✕ Kopieren nicht möglich" : label}
    </button>
  );
}

/**
 * Menu entries that copy the full paths of the selected files, one per line; files on a
 * Windows drive (`/mnt/f/…`) also as Windows paths.
 */
export function CopyPathEntries({
  paths,
  count,
  onDone,
}: {
  /** paths of the selected files that are loaded */
  paths: string[];
  /** all selected files */
  count: number;
  /** Close the menu. */
  onDone: () => void;
}) {
  const incomplete = paths.length < count;
  const windows = paths.map(windowsPath);
  const title = incomplete
    ? "Nicht alle ausgewählten Bilder sind geladen: weniger auswählen oder weiter nach unten blättern"
    : paths.length === 1
      ? paths[0]
      : "Ein Pfad je Zeile";
  const many = count > 1 ? "e" : "";
  return (
    <>
      <CopyEntry label={`⧉ Pfad${many} kopieren`} text={paths.join("\n")} title={title} disabled={incomplete} onDone={onDone} />
      {windows.length > 0 && windows.every((p) => p !== null) && (
        <CopyEntry
          label={`⧉ Windows-Pfad${many} kopieren`}
          text={windows.join("\r\n")}
          title={!incomplete && windows.length === 1 ? windows[0]! : title}
          disabled={incomplete}
          onDone={onDone}
        />
      )}
    </>
  );
}
