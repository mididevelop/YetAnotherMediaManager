import { HttpError } from "@yamm/ui";
import { useEffect, useState, type FormEvent } from "react";
import type { Collection } from "../types";

interface Props {
  /** number of images to add */
  count: number;
  /** the albums of the catalog */
  albums: Collection[];
  onAdd: (album: Collection) => Promise<void>;
  onCreate: (name: string) => Promise<void>;
  onClose: () => void;
}

/** Choose the album the selected images go to, or make a new one of them. */
export function AlbumDialog({ count, albums, onAdd, onCreate, onClose }: Props) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  /** Run `work` and close; an error keeps the dialog open. */
  async function finish(work: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await work();
      onClose();
    } catch (e) {
      const taken = e instanceof HttpError && e.status === 409;
      setError(taken ? "Es gibt schon eine Sammlung oder ein Album mit diesem Namen." : (e as Error).message);
      setBusy(false);
    }
  }

  function create(event: FormEvent) {
    event.preventDefault();
    if (name.trim()) void finish(() => onCreate(name.trim()));
  }

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Zu Album hinzufügen"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[90vh] w-full max-w-md flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">
          {count.toLocaleString("de-DE")} {count === 1 ? "Bild" : "Bilder"} zu einem Album hinzufügen
        </h2>
        {albums.length > 0 && (
          <>
            <p className="text-xs text-neutral-400">Neues kommt ans Ende; was schon im Album ist, behält seinen Platz.</p>
            <ul className="min-h-0 overflow-y-auto" aria-label="Alben">
              {albums.map((album) => (
                <li key={album.id}>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void finish(() => onAdd(album))}
                    className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-neutral-800 disabled:opacity-50"
                  >
                    <span className="min-w-0 truncate">▦ {album.name}</span>
                    <span className="ml-auto shrink-0 text-xs text-neutral-500">{(album.images ?? 0).toLocaleString("de-DE")}</span>
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
        <form onSubmit={create} className="flex gap-2">
          <input
            autoFocus
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={200}
            placeholder="Neues Album …"
            aria-label="Name des neuen Albums"
            className="min-w-0 flex-1 rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 outline-none focus:border-sky-500"
          />
          <button
            type="submit"
            disabled={busy || !name.trim()}
            className="rounded-md border border-fuchsia-800 px-3 py-1 text-fuchsia-100 hover:bg-fuchsia-900/50 disabled:opacity-50"
          >
            Anlegen
          </button>
        </form>
        {error && (
          <p role="alert" className="rounded bg-red-950/60 p-2 text-xs text-red-200">
            {error}
          </p>
        )}
        <button
          type="button"
          onClick={onClose}
          className="self-end rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800"
        >
          Abbrechen
        </button>
      </div>
    </div>
  );
}
