import { formatCount } from "@yamm/ui";
import { useEffect, useRef, useState } from "react";
import { catalogThumbnailUrl, promptApi } from "../api";
import type { PromptGroup, PromptOrder, PromptQuery } from "../types";
import { LoadMore } from "./LoadMore";
import { hasVariants } from "../promptVariants";
import { CopyButton, FavoriteButton, ParamChips } from "./PromptParts";
import { PromptFamilies } from "./PromptFamilies";
import { PromptVariantsPanel } from "./PromptVariants";

const PAGE_SIZE = 50;
const SEARCH_DELAY_MS = 300;

interface Props {
  query: PromptQuery;
  onQuery: (patch: Partial<PromptQuery>) => void;
  /** Changes after an import to force a reload. */
  reloadKey: number;
  /** Switch to the catalog showing the images of one prompt text. */
  onShowImages: (hash: string, label: string) => void;
  /** Show exactly these files in the catalog (images of a variant or of a family). */
  onShowFiles: (paths: string[]) => void;
  /** The search by content is available (the variants need it). */
  variants: boolean;
}

const toggleButton = (active: boolean) =>
  `rounded-md border px-2 py-1 text-xs ${active ? "border-sky-500 bg-sky-600/30 text-white" : "border-neutral-700 text-neutral-400 hover:bg-neutral-800"}`;

/** Search the prompts (grouped by text), mark favorites, copy, jump to the images. */
export function PromptView({ query, onQuery, reloadKey, onShowImages, onShowFiles, variants }: Props) {
  const [text, setText] = useState(query.q);
  const [items, setItems] = useState<PromptGroup[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestId = useRef(0);
  // prompt texts whose variants are open
  const [openVariants, setOpenVariants] = useState<Set<string>>(() => new Set());

  // type-ahead: the query (and the stored preference) follows the input with a delay
  useEffect(() => {
    if (text === query.q) return;
    const timer = setTimeout(() => onQuery({ q: text }), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [text, query.q, onQuery]);

  async function load(offset: number) {
    const id = ++requestId.current;
    setLoading(true);
    setError(null);
    try {
      const page = await promptApi.list(query, offset, PAGE_SIZE);
      if (id !== requestId.current) return;
      setTotal(page.total);
      setItems((current) => (offset === 0 ? page.items : [...current, ...page.items]));
    } catch (e) {
      if (id === requestId.current) setError((e as Error).message);
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }

  useEffect(() => {
    void load(0);
    // `load` reads the current query
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, reloadKey]);

  function toggleVariants(hash: string) {
    setOpenVariants((open) => {
      const next = new Set(open);
      if (!next.delete(hash)) next.add(hash);
      return next;
    });
  }

  function setFavorite(hash: string, favorite: boolean) {
    setItems((current) => current.map((g) => (g.effective_hash === hash ? { ...g, favorite } : g)));
  }

  const viewToggle = (
    <div role="tablist" aria-label="Ansicht der Prompts" className="flex gap-1">
      <button type="button" role="tab" aria-selected={!query.families} className={toggleButton(!query.families)} onClick={() => onQuery({ families: false })}>
        Liste
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={query.families === true}
        className={toggleButton(query.families === true)}
        onClick={() => onQuery({ families: true })}
        title="Prompts, die sich nur an wenigen Stellen unterscheiden"
      >
        Familien
      </button>
    </div>
  );

  if (query.families) {
    return (
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-3 text-sm">{viewToggle}</div>
        <PromptFamilies reloadKey={reloadKey} onShowImages={onShowImages} onShowFiles={onShowFiles} />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        {viewToggle}
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder='Prompts durchsuchen, z. B. fox snow, "golden hour", -cartoon'
          aria-label="Prompts durchsuchen"
          title='Volltextsuche: Wörter, "Phrase", or, -ausschließen; ein Tag-Name oder Synonym findet auch die anderen Wörter des Tags (Terrasse → veranda)'
          className="w-96 max-w-full rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1.5 outline-none focus:border-sky-500"
        />
        <button
          type="button"
          className={toggleButton(query.favorites)}
          aria-pressed={query.favorites}
          onClick={() => onQuery({ favorites: !query.favorites })}
        >
          ★ nur Favoriten
        </button>
        <button
          type="button"
          className={toggleButton(query.linkedOnly)}
          aria-pressed={query.linkedOnly}
          onClick={() => onQuery({ linkedOnly: !query.linkedOnly })}
        >
          nur mit Bildern
        </button>
        <select
          value={query.order}
          onChange={(e) => onQuery({ order: e.target.value as PromptOrder })}
          className="ml-auto rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-xs"
          aria-label="Sortierung der Prompts"
        >
          <option value="newest">Neueste zuerst</option>
          <option value="images">Meiste Bilder</option>
        </select>
      </div>

      <p className="text-sm text-neutral-400">
        {total === null ? "lädt …" : `${formatCount(total)} Prompts`}
        {total !== null && items.length < total && ` · ${items.length} geladen`}
      </p>
      {error && <p className="text-sm text-red-300">{error}</p>}
      {total === 0 && !query.q && !query.favorites && (
        <p className="text-sm text-neutral-500">
          Noch keine Prompts. „Prompts einlesen“ in der Seitenleiste liest die JSON-Dateien neben den Bildern.
        </p>
      )}

      <ul className="flex flex-col gap-3">
        {items.map((g) => (
          <li key={g.effective_hash} className="flex gap-4 rounded-lg border border-neutral-800 bg-neutral-900/60 p-3">
            {g.sample_image_ids.length > 0 && (
              <div className="grid shrink-0 grid-cols-2 gap-1 self-start">
                {g.sample_image_ids.map((id) => (
                  <img
                    key={id}
                    src={catalogThumbnailUrl(id)}
                    alt=""
                    loading="lazy"
                    className="size-16 rounded bg-neutral-800 object-cover"
                  />
                ))}
              </div>
            )}
            <div className="flex min-w-0 flex-1 flex-col gap-2 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <FavoriteButton
                  hash={g.effective_hash}
                  favorite={g.favorite}
                  onChange={(favorite) => setFavorite(g.effective_hash, favorite)}
                />
                <CopyButton text={g.effective} />
                <button
                  type="button"
                  disabled={g.images === 0}
                  onClick={() => onShowImages(g.effective_hash, g.effective.slice(0, 40))}
                  className="rounded-md border border-sky-800 px-2 py-0.5 text-xs text-sky-200 hover:bg-sky-900/50 disabled:border-neutral-800 disabled:text-neutral-500"
                >
                  {g.images === 1 ? "1 Bild zeigen" : `${g.images} Bilder zeigen`}
                </button>
                {variants && g.images > 0 && hasVariants(g.effective) && (
                  <button
                    type="button"
                    aria-expanded={openVariants.has(g.effective_hash)}
                    onClick={() => toggleVariants(g.effective_hash)}
                    title="Welche Variante {a|b} jedes Bild zeigt (Inhaltssuche)"
                    className="rounded-md border border-neutral-700 px-2 py-0.5 text-xs text-neutral-300 hover:bg-neutral-800"
                  >
                    Varianten {openVariants.has(g.effective_hash) ? "▴" : "▾"}
                  </button>
                )}
                {g.files > 1 && <span className="text-xs text-neutral-500">{g.files} JSON-Dateien</span>}
              </div>
              <p className="line-clamp-4 text-neutral-100" title={g.effective}>
                {g.effective}
              </p>
              {g.negative && (
                <p className="line-clamp-2 text-xs text-neutral-400">
                  <span className="text-neutral-500">Negativ </span>
                  {g.negative}
                </p>
              )}
              <ParamChips params={g} />
              {variants && openVariants.has(g.effective_hash) && (
                <PromptVariantsPanel hash={g.effective_hash} onShowFiles={onShowFiles} />
              )}
            </div>
          </li>
        ))}
      </ul>

      {total !== null && (
        <LoadMore
          remaining={total - items.length}
          pageSize={PAGE_SIZE}
          loading={loading}
          paused={error !== null}
          onLoad={() => void load(items.length)}
        />
      )}
    </div>
  );
}
