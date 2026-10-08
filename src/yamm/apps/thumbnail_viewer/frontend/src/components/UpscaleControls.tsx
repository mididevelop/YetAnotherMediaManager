import { useState } from "react";
import { upscaleApi } from "../api";
import { loadValue, save } from "../storage";
import type { UpscaleJob, UpscaleOptions } from "../types";

interface Props {
  imageIds: number[];
  options: UpscaleOptions | null;
  onStarted: (job: UpscaleJob) => void;
}

const selectClass = "rounded-md border border-neutral-700 bg-neutral-950 px-1.5 py-1 text-xs outline-none focus:border-sky-500";

/** Model/scale choice and the button that queues the selected images for Upscayl. */
export function UpscaleControls({ imageIds, options, onStarted }: Props) {
  const [model, setModel] = useState<string | null>(() => loadValue<string | null>("yamm.upscale.model", null));
  const [scale, setScale] = useState<number | null>(() => loadValue<number | null>("yamm.upscale.scale", null));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!options) return null;
  const chosenModel = model && options.models.includes(model) ? model : options.model;
  const chosenScale = scale && options.scales.includes(scale) ? scale : options.scale;

  async function start() {
    setBusy(true);
    setError(null);
    try {
      onStarted(await upscaleApi.start(imageIds, chosenModel, chosenScale));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex items-center gap-1.5" title={
        options.reason ??
        (options.beside_source
          ? "Ziel: neben dem Original (z. B. bild_x2.jpeg); das Katalogbild zeigt danach die hochskalierte Datei"
          : `Ziel: ${options.output_dir}`)
      }>
      {options.models.length > 1 && (
        <select
          value={chosenModel}
          onChange={(e) => {
            setModel(e.target.value);
            save("yamm.upscale.model", e.target.value);
          }}
          className={`${selectClass} max-w-44`}
          aria-label="Upscale-Modell"
        >
          {options.models.map((m) => (
            <option key={m}>{m}</option>
          ))}
        </select>
      )}
      <select
        value={chosenScale}
        onChange={(e) => {
          setScale(Number(e.target.value));
          save("yamm.upscale.scale", Number(e.target.value));
        }}
        className={selectClass}
        aria-label="Faktor"
      >
        {options.scales.map((s) => (
          <option key={s} value={s}>
            {s}×
          </option>
        ))}
      </select>
      <button
        type="button"
        onClick={() => void start()}
        disabled={!options.available || busy}
        className="rounded-md border border-violet-700 px-2.5 py-1 text-xs font-medium text-violet-200 hover:bg-violet-900/50 disabled:border-neutral-700 disabled:text-neutral-500"
      >
        ⤢ Hochskalieren
      </button>
      {error && (
        <span className="max-w-60 truncate text-xs text-red-300" title={error}>
          {error}
        </span>
      )}
    </div>
  );
}
