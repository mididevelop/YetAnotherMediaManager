import { formatCount } from "@yamm/ui";
import { useEffect, useRef, useState } from "react";
import { catalogThumbnailUrl, promptApi } from "../api";
import type { FamilyMember, PromptChange, PromptFamily } from "../types";
import { LoadMore } from "./LoadMore";

const PAGE_SIZE = 20;

interface Props {
  /** Changes after an import to force a reload. */
  reloadKey: number;
  /** Switch to the catalog showing the images of one prompt text. */
  onShowImages: (hash: string, label: string) => void;
  /** Show exactly these files in the catalog. */
  onShowFiles: (paths: string[]) => void;
}

/** One change against the reference as a small mark: `18 → late 20s`, `+ slavic`, `− has`. */
function ChangeMark({ change }: { change: PromptChange }) {
  const text = !change.before
    ? `+ ${change.after}`
    : !change.after
      ? `− ${change.before}`
      : `${change.before} → ${change.after}`;
  const tone = !change.before ? "border-emerald-900 text-emerald-200" : !change.after ? "border-red-900 text-red-200" : "border-sky-900 text-sky-100";
  return (
    <span className={`max-w-full truncate rounded border px-1.5 py-0.5 ${tone}`} title={text}>
      {text}
    </span>
  );
}

function Ratings({ member }: { member: FamilyMember }) {
  return (
    <span className="whitespace-nowrap text-neutral-400">
      {member.images === 1 ? "1 Bild" : `${formatCount(member.images)} Bilder`}
      {member.mean_rating !== null && ` · Ø ★${member.mean_rating.toFixed(1)}`}
      {member.rejected > 0 && <span className="text-red-300"> · {formatCount(member.rejected)} abgelehnt</span>}
    </span>
  );
}

function Thumbs({ ids }: { ids: number[] }) {
  return (
    <span className="flex shrink-0 gap-1">
      {ids.slice(0, 2).map((id) => (
        <img key={id} src={catalogThumbnailUrl(id)} alt="" loading="lazy" className="size-12 rounded bg-neutral-800 object-cover" />
      ))}
    </span>
  );
}

function FamilyCard({ family, onShowImages, onShowFiles }: { family: PromptFamily } & Omit<Props, "reloadKey">) {
  const [reference, ...others] = family.members;
  const [error, setError] = useState<string | null>(null);
  const showAll = () => {
    setError(null);
    promptApi
      .files(family.members.map((m) => m.effective_hash))
      .then((r) => onShowFiles(r.paths))
      .catch((e: Error) => setError(e.message));
  };
  const showButton = "rounded-md border border-sky-800 px-2 py-0.5 text-xs text-sky-200 hover:bg-sky-900/50";
  return (
    <li className="flex flex-col gap-2 rounded-lg border border-neutral-800 bg-neutral-900/60 p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="font-medium text-neutral-200">
          {formatCount(family.members.length)} Prompts · {formatCount(family.images)} Bilder
        </span>
        <button type="button" onClick={showAll} className={showButton}>
          Alle Bilder
        </button>
        {error && <span className="text-red-300">{error}</span>}
      </div>
      <div className="flex gap-3">
        <Thumbs ids={reference.sample_image_ids} />
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <p className="line-clamp-3 text-neutral-100" title={reference.text}>
            <span className="mr-1.5 text-xs uppercase tracking-wide text-neutral-500">Bezug</span>
            {reference.text}
          </p>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <Ratings member={reference} />
            <button type="button" onClick={() => onShowImages(reference.effective_hash, reference.text.slice(0, 40))} className={showButton}>
              Bilder zeigen
            </button>
          </div>
        </div>
      </div>
      <ul className="flex flex-col gap-1.5 border-t border-neutral-800 pt-2">
        {others.map((m) => (
          <li key={m.effective_hash} className="flex items-start gap-3 text-xs">
            <Thumbs ids={m.sample_image_ids} />
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <div className="flex flex-wrap gap-1" title={m.text}>
                {m.changes.length === 0 ? (
                  <span className="text-neutral-500">gleicher Text (nur Schreibweise oder Satzzeichen anders)</span>
                ) : (
                  m.changes.map((c, i) => <ChangeMark key={i} change={c} />)
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Ratings member={m} />
                <button type="button" onClick={() => onShowImages(m.effective_hash, m.text.slice(0, 40))} className={showButton}>
                  Bilder zeigen
                </button>
              </div>
            </div>
          </li>
        ))}
      </ul>
    </li>
  );
}

/** Prompt texts that differ in a few places, as families: a reference and what each other text changes. */
export function PromptFamilies({ reloadKey, onShowImages, onShowFiles }: Props) {
  const [families, setFamilies] = useState<PromptFamily[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [texts, setTexts] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestId = useRef(0);

  async function load(offset: number) {
    const id = ++requestId.current;
    setLoading(true);
    setError(null);
    try {
      const page = await promptApi.families(offset, PAGE_SIZE);
      if (id !== requestId.current) return;
      setTotal(page.total);
      setTexts(page.texts);
      setFamilies((current) => (offset === 0 ? page.families : [...current, ...page.families]));
    } catch (e) {
      if (id === requestId.current) setError((e as Error).message);
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }

  useEffect(() => {
    void load(0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reloadKey]);

  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-neutral-400">
        {total === null
          ? "vergleicht …"
          : `${formatCount(total)} Familien aus ${formatCount(texts)} Prompts mit Bildern – Prompts, die sich nur an wenigen Stellen unterscheiden. Die Marken zeigen, was eine Fassung gegenüber dem Bezug ändert.`}
      </p>
      {error && <p className="text-sm text-red-300">{error}</p>}
      {total === 0 && <p className="text-sm text-neutral-500">Keine Prompts ähneln einander genug.</p>}
      <ul className="flex flex-col gap-3">
        {families.map((f) => (
          <FamilyCard key={f.members[0].effective_hash} family={f} onShowImages={onShowImages} onShowFiles={onShowFiles} />
        ))}
      </ul>
      {total !== null && (
        <LoadMore
          remaining={total - families.length}
          pageSize={PAGE_SIZE}
          loading={loading}
          paused={error !== null}
          onLoad={() => void load(families.length)}
        />
      )}
    </div>
  );
}
