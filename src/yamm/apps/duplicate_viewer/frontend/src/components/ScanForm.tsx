import { useState, type FormEvent } from "react";

interface Props {
  roots: string[];
  busy: boolean;
  onScan: (folder: string, recursive: boolean, minSimilarity: number) => void;
}

export function ScanForm({ roots, busy, onScan }: Props) {
  const [folder, setFolder] = useState(() => localStorage.getItem("yamm.folder") ?? "");
  const [recursive, setRecursive] = useState(true);
  const [similarity, setSimilarity] = useState(0.95);

  function submit(event: FormEvent) {
    event.preventDefault();
    const trimmed = folder.trim();
    if (!trimmed) return;
    localStorage.setItem("yamm.folder", trimmed);
    onScan(trimmed, recursive, similarity);
  }

  return (
    <form
      onSubmit={submit}
      className="flex flex-wrap items-end gap-4 rounded-xl border border-neutral-800 bg-neutral-900 p-4"
    >
      <label className="flex min-w-72 flex-1 flex-col gap-1 text-sm">
        <span className="text-neutral-400">Ordner</span>
        <input
          value={folder}
          onChange={(e) => setFolder(e.target.value)}
          list="yamm-roots"
          placeholder={roots[0] ?? "/pfad/zu/bildern"}
          className="rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 font-mono text-sm outline-none focus:border-sky-500"
        />
        <datalist id="yamm-roots">
          {roots.map((root) => (
            <option key={root} value={root} />
          ))}
        </datalist>
      </label>

      <label className="flex w-56 flex-col gap-1 text-sm">
        <span className="flex justify-between text-neutral-400">
          Ähnlichkeit <span className="font-mono text-neutral-200">{(similarity * 100).toFixed(1)} %</span>
        </span>
        <input
          type="range"
          min={0.85}
          max={0.995}
          step={0.005}
          value={similarity}
          onChange={(e) => setSimilarity(Number(e.target.value))}
          className="accent-sky-500"
        />
      </label>

      <label className="flex items-center gap-2 pb-2 text-sm text-neutral-300">
        <input
          type="checkbox"
          checked={recursive}
          onChange={(e) => setRecursive(e.target.checked)}
          className="size-4 accent-sky-500"
        />
        Unterordner
      </label>

      <button
        type="submit"
        disabled={busy || !folder.trim()}
        className="rounded-lg bg-sky-600 px-5 py-2 text-sm font-medium text-white hover:bg-sky-500 disabled:cursor-not-allowed disabled:bg-neutral-700 disabled:text-neutral-400"
      >
        {busy ? "Scan läuft …" : "Scannen"}
      </button>
    </form>
  );
}
