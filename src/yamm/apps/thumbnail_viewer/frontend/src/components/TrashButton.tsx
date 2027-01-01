import { Suspense, useCallback, useState } from "react";
import { createPortal } from "react-dom";
import { lazyNamed } from "../lazyNamed";

// loaded on first use (keeps the main bundle small)
const TrashDialog = lazyNamed(() => import("./TrashDialog"), "TrashDialog");

interface Props {
  /** The dialog was opened (the menu closes). */
  onOpened?: () => void;
}

/** Entry of the ⚙ menu: what lies in the trash folder and deleting it for good. */
export function TrashButton({ onOpened }: Props) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  return (
    <>
      <button
        type="button"
        role="menuitem"
        onClick={() => {
          setOpen(true);
          onOpened?.();
        }}
        className="flex w-full flex-col items-start gap-0.5 rounded-md px-3 py-2 text-left hover:bg-neutral-800"
      >
        <span className="text-sm text-neutral-100">🗑 Papierkorb …</span>
        <span className="text-xs text-neutral-400">Gelöschte Dateien ansehen und endgültig löschen</span>
      </button>
      {open &&
        createPortal(
          <Suspense fallback={null}>
            <TrashDialog onClose={close} />
          </Suspense>,
          document.body,
        )}
    </>
  );
}
