import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { catalogApi, catalogThumbnailUrl, seriesApi } from "../api";
import { useImageVideoAvailable } from "../imagevideo/useImageVideo";
import { SERIES_ISSUES, SERIES_KINDS } from "../series";
import { ANY_RATING, DEFAULT_FILTERS, type SeriesIssueCounts, type SeriesQuery, type SeriesSummary } from "../types";
import { seriesSource, useSlideshow } from "../slideshow/useSlideshow";
import { confirmDialog } from "./Dialogs";
import { LoadMore } from "./LoadMore";
import { lazyNamed } from "../lazyNamed";

const PAGE_SIZE = 100;

const ImageVideoDialog = lazyNamed(() => import("./ImageVideoDialog"), "ImageVideoDialog");

interface Props {
  query: SeriesQuery;
  reloadKey: number;
  /** the loaded total changed (search, deleting) */
  onTotal: (total: number | null) => void;
  /** series per peculiarity (after every load) */
  onIssues: (counts: SeriesIssueCounts) => void;
  /** open the series in the catalog */
  onOpen: (series: { id: number; name: string }) => void;
  /** series changed: images and counts elsewhere must reload */
  onChanged: () => void;
}

const day = (iso: string) => new Date(iso).toLocaleDateString("de-DE");

/** The time span of a series, in words. */
function span(series: SeriesSummary): string | null {
  if (!series.first_taken || !series.last_taken) return null;
  const [a, b] = [day(series.first_taken), day(series.last_taken)];
  return a === b ? a : `${a} – ${b}`;
}

const buttonClass =
  "rounded-md border border-neutral-700 px-2.5 py-1 text-xs text-neutral-200 hover:bg-neutral-800 disabled:opacity-50";

/** Overview of all series: cover, name, size and time span; merge and dissolve several at once. */
export function SeriesView({ query, reloadKey, onTotal, onIssues, onOpen, onChanged }: Props) {
  const slideshow = useSlideshow();
  const imageVideo = useImageVideoAvailable();
  // a series whose images become a video, with their ids in series order
  const [videoOf, setVideoOf] = useState<{ name: string; ids: number[] } | null>(null);
  const [items, setItems] = useState<SeriesSummary[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  // answers of outdated requests (the query changed meanwhile) are dropped
  const generation = useRef(0);

  const load = useCallback(
    async (offset: number) => {
      const mine = ++generation.current;
      setLoading(true);
      setError(null);
      try {
        const [page, counts] = await Promise.all([
          seriesApi.list(query, offset, PAGE_SIZE),
          offset === 0 ? seriesApi.issues() : Promise.resolve(null),
        ]);
        if (mine !== generation.current) return;
        if (counts) onIssues(counts);
        setItems((current) => (offset === 0 ? page.items : [...current, ...page.items]));
        setTotal(page.total);
        onTotal(page.total);
      } catch (e) {
        if (mine === generation.current) setError((e as Error).message);
      } finally {
        if (mine === generation.current) setLoading(false);
      }
    },
    [query, onTotal, onIssues],
  );

  // a new query or a change elsewhere starts again at the top
  // biome-ignore lint/correctness/useExhaustiveDependencies: reloadKey only triggers
  useEffect(() => {
    setSelected(new Set());
    void load(0);
  }, [load, reloadKey]);

  function toggle(id: number) {
    setSelected((current) => {
      const next = new Set(current);
      if (!next.delete(id)) next.add(id);
      return next;
    });
  }

  async function change(action: () => Promise<string>) {
    setBusy(true);
    setError(null);
    try {
      setMessage(await action());
      onChanged();
      await load(0);
      setSelected(new Set());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function merge() {
    // the first selected series in the list stays; the others are absorbed
    const chosen = items.filter((s) => selected.has(s.id));
    const [target, ...others] = chosen;
    if (!target || others.length === 0) return;
    const images = chosen.reduce((n, s) => n + s.size, 0);
    const ok = await confirmDialog(
      `${others.length} ${others.length === 1 ? "Serie" : "Serien"} in „${target.name}“ zusammenführen?\n\n` +
        `Name und Titelbild von „${target.name}“ bleiben, die ${images} Bilder liegen danach in einer Serie.`,
      { title: "Serien zusammenführen", confirmLabel: "Zusammenführen" },
    );
    if (!ok) return;
    await change(async () => {
      await seriesApi.merge(
        target.id,
        others.map((s) => s.id),
      );
      return `${chosen.length} Serien zu „${target.name}“ zusammengeführt.`;
    });
  }

  /** Renumber and give covers to the selected series (none selected: every series that needs it). */
  async function repair() {
    const ids = selected.size > 0 ? [...selected] : null;
    await change(async () => {
      const { count } = await seriesApi.repair(ids);
      return count === 0 ? "Nichts zu reparieren." : `${count} ${count === 1 ? "Serie" : "Serien"} repariert.`;
    });
  }

  async function dissolve() {
    const chosen = items.filter((s) => selected.has(s.id));
    if (chosen.length === 0) return;
    const images = chosen.reduce((n, s) => n + s.size, 0);
    const ok = await confirmDialog(
      `${chosen.length} ${chosen.length === 1 ? "Serie" : "Serien"} auflösen?\n\nDie ${images} Bilder bleiben im Katalog.`,
      { title: "Serien auflösen", confirmLabel: "Auflösen", danger: true },
    );
    if (!ok) return;
    await change(async () => {
      const { count } = await seriesApi.dissolveMany(chosen.map((s) => s.id));
      return `${count} ${count === 1 ? "Serie" : "Serien"} aufgelöst.`;
    });
  }

  /** Open the video dialog for all images of `series`, in series order. */
  async function openVideo(series: SeriesSummary) {
    setError(null);
    try {
      const ids = await catalogApi.imageIds({ ...DEFAULT_FILTERS, ...ANY_RATING, missing: "show", series: { id: series.id, name: series.name } });
      setVideoOf({ name: series.name, ids });
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-2 text-sm text-neutral-300" role="toolbar" aria-label="Serien">
        <span>{selected.size > 0 ? `${selected.size} ausgewählt` : "Serien auswählen zum Zusammenführen oder Auflösen"}</span>
        <span className="ml-auto flex flex-wrap gap-2">
          <button type="button" className={buttonClass} disabled={items.length === 0 || busy} onClick={() => setSelected(new Set(items.map((s) => s.id)))}>
            Alle geladenen
          </button>
          <button type="button" className={buttonClass} disabled={selected.size === 0 || busy} onClick={() => setSelected(new Set())}>
            Keine
          </button>
          <button
            type="button"
            className={buttonClass}
            disabled={selected.size < 2 || busy}
            title="Die ausgewählten Serien in die erste davon zusammenführen"
            onClick={() => void merge()}
          >
            ▤ Zusammenführen
          </button>
          <button
            type="button"
            className={buttonClass}
            disabled={busy}
            title="Titelbild neu setzen und die Reihenfolge ohne Lücken nummerieren (ausgewählte Serien, sonst alle betroffenen)"
            onClick={() => void repair()}
          >
            ⚒ Reparieren
          </button>
          <button
            type="button"
            className="rounded-md border border-red-900 px-2.5 py-1 text-xs text-red-200 hover:bg-red-950/50 disabled:opacity-50"
            disabled={selected.size === 0 || busy}
            title="Die Serien auflösen; die Bilder bleiben im Katalog"
            onClick={() => void dissolve()}
          >
            Auflösen
          </button>
        </span>
      </div>
      {message && <p className="mb-3 text-sm text-emerald-300">{message}</p>}
      {error && <p className="mb-3 rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">{error}</p>}
      {total === 0 && !loading && (
        <p className="text-sm text-neutral-400">
          {query.q || query.kind ? "Keine Serie passt zur Suche." : "Noch keine Serien. „Serien erkennen“ schlägt welche vor."}
        </p>
      )}
      <ul className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(190px, 1fr))" }}>
        {items.map((series) => {
          const checked = selected.has(series.id);
          const time = span(series);
          return (
            <li
              key={series.id}
              className={`relative flex flex-col overflow-hidden rounded-lg border bg-neutral-900 ${checked ? "border-sky-500" : "border-neutral-800"}`}
            >
              <button
                type="button"
                onClick={() => onOpen({ id: series.id, name: series.name })}
                title={`„${series.name}“ im Katalog öffnen`}
                className="block aspect-square w-full bg-neutral-800"
              >
                {series.cover_id !== null && (
                  <img src={catalogThumbnailUrl(series.cover_id)} alt="" loading="lazy" className="size-full object-cover" />
                )}
              </button>
              <input
                type="checkbox"
                checked={checked}
                onChange={() => toggle(series.id)}
                aria-label={`„${series.name}“ auswählen`}
                className="absolute left-2 top-2 size-4 accent-sky-500"
              />
              <button
                type="button"
                disabled={!slideshow.ready}
                onClick={(e) => slideshow.start(seriesSource(series), { dialog: e.shiftKey })}
                aria-label={`„${series.name}“ als Diashow`}
                title="Als Diashow zeigen · Shift+Klick: Einstellungen"
                className="absolute top-2 right-2 rounded-md bg-black/60 px-2 py-0.5 text-xs text-white/90 hover:bg-black/80"
              >
                ▶
              </button>
              {imageVideo && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void openVideo(series)}
                  aria-label={`Video aus „${series.name}“`}
                  title="Aus den Bildern der Serie ein Video machen: jedes Bild ein Frame oder eine Diashow"
                  className="absolute top-2 right-10 rounded-md bg-black/60 px-2 py-0.5 text-xs text-white/90 hover:bg-black/80"
                >
                  🎞
                </button>
              )}
              <div className="flex flex-col gap-0.5 p-2 text-xs text-neutral-400">
                <strong className="truncate text-sm text-neutral-100" title={series.name}>
                  {series.name}
                </strong>
                <span>
                  {series.size} Bilder · {SERIES_KINDS[series.kind]}
                </span>
                {time && <span>{time}</span>}
                {series.issues.length > 0 && (
                  <span className="mt-0.5 flex flex-wrap gap-1">
                    {series.issues.map((issue) => (
                      <span
                        key={issue}
                        title={SERIES_ISSUES[issue].hint}
                        className="rounded bg-amber-950/60 px-1.5 py-0.5 text-[11px] text-amber-300"
                      >
                        {issue === "folders" ? `in ${series.folders} Ordnern` : SERIES_ISSUES[issue].label}
                      </span>
                    ))}
                  </span>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      <LoadMore
        remaining={(total ?? 0) - items.length}
        pageSize={PAGE_SIZE}
        loading={loading}
        paused={error !== null}
        onLoad={() => void load(items.length)}
      />
      {videoOf && (
        <Suspense fallback={null}>
          <ImageVideoDialog
            ids={videoOf.ids}
            scope={`der Serie „${videoOf.name}“`}
            onClose={(job) => {
              setVideoOf(null);
              if (!job) return;
              setMessage(`${job.filename} wurde angelegt.`);
              onChanged();
            }}
          />
        </Suspense>
      )}
    </div>
  );
}
