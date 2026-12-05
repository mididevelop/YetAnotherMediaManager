import {
  createContext,
  Suspense,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { catalogApi, collectionsApi } from "../api";
import { ActiveCatalog } from "../catalog";
import { restore } from "../filters";
import { lazyNamed } from "../lazyNamed";
import { ANY_RATING, DEFAULT_FILTERS, type CatalogImage, type Filters } from "../types";
import { parseSlideshowHash, SLIDESHOW_HASH } from "./address.ts";
import { Playlist } from "./playlist.ts";
import { loadSettings, saveSettings, type SlideshowSettings } from "./settings.ts";
import type { SlideshowEnd } from "./Slideshow";

// loaded on first use (keeps the main bundle small)
const Slideshow = lazyNamed(() => import("./Slideshow"), "Slideshow");
const SlideshowDialog = lazyNamed(() => import("./SlideshowDialog"), "SlideshowDialog");

/** Message when nothing is left to show. */
export const NO_IMAGES = "Keine Bilder für die Diashow";

/** What a show runs over: a name for the start dialog and the ids in the order to play. */
export interface SlideshowSource {
  label: string;
  ids: () => Promise<number[]>;
}

export interface StartOptions {
  /** Ask for the settings first (Shift+click, Shift+S). */
  dialog?: boolean;
  /** Start at this image (from the lightbox). */
  startId?: number | null;
  /** Settings for this show only (the address `#slideshow?…`). */
  override?: Partial<SlideshowSettings>;
  /** The images the show rated, rejected or labelled (default: the provider's `onEdited`). */
  onEdited?: (ids: number[]) => void;
  /** The show ended or could not start. */
  onEnd?: () => void;
}

interface SlideshowControl {
  /** A show is running. */
  active: boolean;
  /** A show is fetching its first images. */
  starting: boolean;
  start: (source: SlideshowSource, options?: StartOptions) => void;
}

const SlideshowContext = createContext<SlideshowControl>({ active: false, starting: false, start: () => undefined });

/** Start slideshows (from the catalog view, the lightbox, collections, series). */
export function useSlideshow(): SlideshowControl {
  return useContext(SlideshowContext);
}

/** A show over every image of `filters` (rejected ones never run, 4.2). */
export function filterSource(filters: Filters, label = "alle Bilder des Filters"): SlideshowSource {
  return { label, ids: () => catalogApi.imageIds({ ...filters, rejected: false, rejectedOnly: false }) };
}

/** A show over the images of a series, in its order. */
export function seriesSource(series: { id: number; name: string }): SlideshowSource {
  return filterSource({ ...DEFAULT_FILTERS, ...ANY_RATING, missing: "show", series }, `Serie „${series.name}“`);
}

/** Whether a show plays `image`: never rejected images, PDFs or missing files (4.2). */
function playable(image: CatalogImage, settings: SlideshowSettings): boolean {
  if (image.rejected || image.missing || image.media_type === "pdf") return false;
  return !(image.media_type === "video" && settings.video === "skip");
}

interface Show {
  playlist: Playlist<CatalogImage>;
  settings: SlideshowSettings;
  options: StartOptions;
}

interface Asking {
  source: SlideshowSource;
  options: StartOptions;
  settings: SlideshowSettings;
}

interface ProviderProps {
  /** Images changed by a show that names no `onEdited` of its own. */
  onEdited: (ids: number[]) => void;
  children: ReactNode;
}

/** Drop the address `#slideshow?…` (back to the normal view). */
function clearHash() {
  if (window.location.hash.startsWith(SLIDESHOW_HASH)) {
    history.replaceState(null, "", window.location.pathname + window.location.search);
  }
}

/**
 * Hosts the slideshow of the page (`specs/diashow.md` 4.1): starts it from anywhere below,
 * with the start dialog on request, and from the address `#slideshow?collection=<id>`.
 */
export function SlideshowProvider({ onEdited, children }: ProviderProps) {
  const catalog = useContext(ActiveCatalog)?.database ?? null;
  const [show, setShow] = useState<Show | null>(null);
  const [asking, setAsking] = useState<Asking | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const onEditedRef = useRef(onEdited);
  onEditedRef.current = onEdited;
  // the address whose show was started (once, also when effects run twice)
  const handledHash = useRef<string | null>(null);

  useEffect(() => {
    if (error === null) return;
    const timer = setTimeout(() => setError(null), 10_000);
    return () => clearTimeout(timer);
  }, [error]);

  const launch = useCallback(async (source: SlideshowSource, options: StartOptions, settings: SlideshowSettings) => {
    setStarting(true);
    setError(null);
    try {
      const playlist = new Playlist<CatalogImage>(await source.ids(), {
        fetch: catalogApi.byId,
        accept: (image) => playable(image, settings),
        shuffle: settings.shuffle,
        loop: settings.loop,
        startId: options.startId,
      });
      if (!(await playlist.current())) {
        setError(NO_IMAGES);
        options.onEnd?.();
        return;
      }
      setShow({ playlist, settings, options });
    } catch (e) {
      setError(`Diashow: ${(e as Error).message}`);
      options.onEnd?.();
    } finally {
      setStarting(false);
    }
  }, []);

  const start = useCallback(
    (source: SlideshowSource, options: StartOptions = {}) => {
      if (catalog === null) return; // still loading
      const settings = { ...loadSettings(catalog), ...options.override };
      if (options.dialog) setAsking({ source, options, settings });
      else void launch(source, options, settings);
    },
    [catalog, launch],
  );

  // the address starts a show of a collection
  useEffect(() => {
    if (catalog === null) return;
    const done = () => {
      handledHash.current = null;
      clearHash();
    };
    function fromAddress() {
      const hash = window.location.hash;
      const address = parseSlideshowHash(hash);
      if (!address || handledHash.current === hash) return;
      handledHash.current = hash;
      collectionsApi
        .list()
        .then((collections) => {
          const collection = collections.find((c) => c.id === address.collection);
          if (!collection) {
            setError(`Diashow: Die Sammlung ${address.collection} gibt es nicht.`);
            done();
            return;
          }
          const override: Partial<SlideshowSettings> = {};
          if (address.shuffle !== undefined) override.shuffle = address.shuffle;
          if (address.seconds !== undefined) override.seconds = address.seconds;
          start(filterSource(restore(collection.filter), `Sammlung „${collection.name}“`), { override, onEnd: done });
        })
        .catch((e: Error) => {
          setError(`Diashow: ${e.message}`);
          done();
        });
    }
    fromAddress();
    window.addEventListener("hashchange", fromAddress);
    return () => window.removeEventListener("hashchange", fromAddress);
  }, [catalog, start]);

  const changeSettings = useCallback(
    (settings: SlideshowSettings) => {
      if (catalog !== null) saveSettings(catalog, settings);
      setShow((current) => current && { ...current, settings });
    },
    [catalog],
  );

  const close = useCallback(
    ({ error: failure, edited }: SlideshowEnd) => {
      const options = show?.options ?? {};
      setShow(null);
      if (failure) setError(failure);
      if (edited.length) (options.onEdited ?? onEditedRef.current)(edited);
      options.onEnd?.();
    },
    [show],
  );

  const control = useMemo(() => ({ active: show !== null, starting, start }), [show, starting, start]);
  return (
    <SlideshowContext.Provider value={control}>
      {children}
      <Suspense fallback={null}>
        {asking && (
          <SlideshowDialog
            source={asking.source.label}
            settings={asking.settings}
            onClose={() => {
              setAsking(null);
              asking.options.onEnd?.();
            }}
            onStart={(settings) => {
              setAsking(null);
              if (catalog !== null) saveSettings(catalog, settings);
              void launch(asking.source, asking.options, settings);
            }}
          />
        )}
        {show && <Slideshow playlist={show.playlist} settings={show.settings} onSettings={changeSettings} onClose={close} />}
      </Suspense>
      {error && (
        <p
          role="alert"
          className="fixed bottom-4 left-1/2 z-[90] flex max-w-[calc(100vw-2rem)] -translate-x-1/2 items-center gap-3 rounded-lg border border-red-900 bg-red-950/95 px-4 py-2 text-sm text-red-200 shadow-2xl"
        >
          {error}
          <button type="button" onClick={() => setError(null)} className="opacity-70 hover:opacity-100" aria-label="Meldung schließen">
            ✕
          </button>
        </p>
      )}
    </SlideshowContext.Provider>
  );
}
