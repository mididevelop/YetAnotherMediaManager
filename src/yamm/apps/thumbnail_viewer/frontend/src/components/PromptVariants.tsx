import { formatCount } from "@yamm/ui";
import { useEffect, useState } from "react";
import { catalogThumbnailUrl, searchApi } from "../api";
import { variantStats } from "../promptVariants";
import type { PromptVariants } from "../types";

interface Props {
  /** the prompt text's `effective_hash` */
  hash: string;
  /** Show exactly these files in the catalog. */
  onShowFiles: (paths: string[]) => void;
}


/** Which alternative of each `{a|b}` group the images of a prompt text show (on its card). */
export function PromptVariantsPanel({ hash, onShowFiles }: Props) {
  const [variants, setVariants] = useState<PromptVariants | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let current = true;
    setError(null);
    searchApi
      .promptVariants(hash)
      .then((v) => current && setVariants(v))
      .catch((e: Error) => current && setError(e.message));
    return () => {
      current = false;
    };
  }, [hash, reload]);

  if (error) return <p className="text-xs text-red-300">{error}</p>;
  if (!variants) return <p className="text-xs text-neutral-500">Varianten laden …</p>;

  function analyse() {
    searchApi
      .analyse()
      .then(() => setNote("Die Analyse läuft im Hintergrund (⟳ oben); danach neu laden."))
      .catch((e: Error) => setNote(e.message));
  }

  const stats = variantStats(variants);
  const smallButton = "rounded-md border border-neutral-700 px-2 py-0.5 text-neutral-300 hover:bg-neutral-800";
  return (
    <div className="flex flex-col gap-2 rounded-md border border-neutral-800 bg-neutral-950/50 p-2 text-xs">
      {!variants.analysed && (
        <p className="flex flex-wrap items-center gap-2 text-neutral-400">
          Die Varianten sind noch nicht analysiert.
          <button type="button" onClick={analyse} className={smallButton}>
            Fehlende analysieren
          </button>
          <button type="button" onClick={() => setReload((r) => r + 1)} className={smallButton}>
            Neu laden
          </button>
        </p>
      )}
      {note && <p className="text-neutral-400">{note}</p>}
      {stats.map((group, g) => (
        <div key={g} className="flex flex-wrap items-center gap-1.5">
          <span className="w-16 shrink-0 text-neutral-500">Variante {g + 1}</span>
          {group.alternatives.map((a) => (
            <button
              key={a.text}
              type="button"
              disabled={a.images === 0}
              onClick={() => onShowFiles(a.paths)}
              title={a.images > 0 ? "Diese Bilder im Katalog zeigen" : undefined}
              className="rounded-md border border-sky-900 px-2 py-0.5 text-left text-sky-100 hover:bg-sky-900/40 disabled:border-neutral-800 disabled:text-neutral-500"
            >
              {a.text}
              <span className="ml-1.5 text-neutral-400">
                {a.images === 1 ? "1 Bild" : `${formatCount(a.images)} Bilder`}
                {a.meanRating !== null && ` · Ø ★${a.meanRating.toFixed(1)}`}
                {a.rejected > 0 && <span className="text-red-300"> · {formatCount(a.rejected)} abgelehnt</span>}
              </span>
            </button>
          ))}
          {group.unclear > 0 && variants.analysed && (
            <span className="text-neutral-500" title="Keine Variante liegt deutlich vorn">
              {formatCount(group.unclear)} unklar
            </span>
          )}
        </div>
      ))}
      <ul className="flex flex-wrap gap-2">
        {variants.images.map((image) => (
          <li key={image.id} className="flex w-24 flex-col gap-0.5" title={image.path}>
            <button type="button" onClick={() => onShowFiles([image.path])} aria-label="Im Katalog zeigen">
              <img
                src={catalogThumbnailUrl(image.id)}
                alt=""
                loading="lazy"
                className={`size-24 rounded bg-neutral-800 object-cover ${image.rejected ? "opacity-40" : ""}`}
              />
            </button>
            {image.chosen.map((c, g) => (
              <span key={g} className="truncate text-neutral-300" title={c !== null ? variants.groups[g][c] : "unklar"}>
                {c !== null ? variants.groups[g][c] : <span className="text-neutral-600">–</span>}
              </span>
            ))}
            <span className="text-neutral-500">
              {image.rejected ? "abgelehnt" : image.rating > 0 ? "★".repeat(image.rating) : "ohne Sterne"}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
