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
import { albumFilters } from "../albums.ts";
import { catalogApi, collectionsApi } from "../api";
import { ActiveCatalog } from "../catalog";
import { restore } from "../filters";
import { likeShow, loadSettings as loadVideoSettings, type ImageVideoSettings } from "../imagevideo/settings";
import { useImageVideoAvailable } from "../imagevideo/useImageVideo";
import { lazyNamed } from "../lazyNamed";
import { ANY_RATING, DEFAULT_FILTERS, type CatalogImage, type Collection, type Filters } from "../types";
import { parseSlideshowHash, SLIDESHOW_HASH } from "./address.ts";
import { Playlist } from "./playlist.ts";
import { normalizeSettings, rememberSettings, startSettings, type SlideshowSettings } from "./settings.ts";
import type { SlideshowEnd } from "./Slideshow";

// loaded on first use (keeps the main bundle small)
const Slideshow = lazyNamed(() => import("./Slideshow"), "Slideshow");
const SlideshowDialog = lazyNamed(() => import("./SlideshowDialog"), "SlideshowDialog");
const ImageVideoDialog = lazyNamed(() => import("../components/ImageVideoDialog"), "ImageVideoDialog");

/** Message when nothing is left to show. */
export const NO_IMAGES = "Keine Bilder für die Diashow";

/** What a show runs over: a name for the start dialog and the ids in the order to play. */
export interface SlideshowSource {
  label: string;
  ids: () => Promise<number[]>;
  /** The collection the show runs over: its settings come before the browser's. */
  collection?: Pick<Collection, "id" | "kind" | "slideshow">;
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
  /** The show ended (with the video made of it) or could not start. */
  onEnd?: () => void;
  /** The settings kept with the collection of the source changed. */
  onCollectionChanged?: () => void;
}

interface SlideshowControl {
  /** A show is running, or the dialog for a video of one is open. */
  active: boolean;
  /** The dialog for a video of a show is open (a lightbox behind it must not take its keys). */
  filming: boolean;
  /** A show is fetching its first images. */
  starting: boolean;
  /** A show can be started: the catalog is known and none is starting (else buttons are disabled). */
  ready: boolean;
  start: (source: SlideshowSource, options?: StartOptions) => void;
  /** Make a video of the show `source` would be (absent: the server cannot). */
  makeVideo?: (source: SlideshowSource) => void;
}

const SlideshowContext = createContext<SlideshowControl>({
  active: false,
  filming: false,
  starting: false,
  ready: false,
  start: () => undefined,
});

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

/** A show over a collection, with the settings kept with it; an album plays in its order. */
export function collectionSource(collection: Collection): SlideshowSource {
  const album = collection.kind === "album";
  const filters = album ? albumFilters(collection) : restore(collection.filter);
  return { ...filterSource(filters, `${album ? "Album" : "Sammlung"} „${collection.name}“`), collection };
}

/** Whether a show plays `image`: never rejected images, PDFs or missing files (4.2). */
function playable(image: CatalogImage, settings: SlideshowSettings): boolean {
  if (image.rejected || image.missing || image.media_type === "pdf") return false;
  return !(image.media_type === "video" && settings.video === "skip");
}

interface Show {
  playlist: Playlist<CatalogImage>;
  settings: SlideshowSettings;
  source: SlideshowSource;
  options: StartOptions;
}

/** A video being made of a show: its images and the settings the dialog starts with. */
interface Filming {
  ids: number[];
  label: string;
  preset: ImageVideoSettings;
  onEnd?: () => void;
}

interface Asking {
  source: SlideshowSource;
  options: StartOptions;
  settings: SlideshowSettings;
}

interface ProviderProps {
  /** Images changed by a show that names no `onEdited` of its own. */
  onEdited: (ids: number[]) => void;
  /** A video of a show was made and is in the catalog. */
  onVideo: () => void;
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
 * A show, a filter or a collection can also become a video (`specs/bildvideo.md` 8).
 */
export function SlideshowProvider({ onEdited, onVideo, children }: ProviderProps) {
  const catalog = useContext(ActiveCatalog)?.database ?? null;
  const [show, setShow] = useState<Show | null>(null);
  const [asking, setAsking] = useState<Asking | null>(null);
  const [filming, setFilming] = useState<Filming | null>(null);
  const canVideo = useImageVideoAvailable();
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
      setShow({ playlist, settings, source, options });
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
      const settings = { ...startSettings(catalog, source.collection), ...options.override };
      if (options.dialog) setAsking({ source, options, settings });
      else void launch(source, options, settings);
    },
    [catalog, launch],
  );

  const makeVideo = useCallback(
    async (source: SlideshowSource) => {
      if (catalog === null) return;
      setStarting(true);
      setError(null);
      try {
        const ids = await source.ids();
        if (!ids.length) {
          setError(NO_IMAGES);
          return;
        }
        // like the show of the collection, else like the last slideshow video
        const last = loadVideoSettings(catalog, undefined, "slideshow");
        const own = source.collection?.slideshow;
        const preset = own ? likeShow(last, normalizeSettings(own)) : { ...last, order: "grid" as const, reverse: false };
        setFilming({ ids, label: source.label, preset });
      } catch (e) {
        setError(`Video: ${(e as Error).message}`);
      } finally {
        setStarting(false);
      }
    },
    [catalog],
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
          start(collectionSource(collection), { override, onEnd: done });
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
      // changes during a show with settings of its collection are for this show only
      if (catalog !== null && !show?.source.collection?.slideshow) {
        rememberSettings(catalog, settings, show?.source.collection);
      }
      setShow((current) => current && { ...current, settings });
    },
    [catalog, show?.source],
  );

  /** Keep the settings with the collection (`null`: those of the browser apply again). */
  const saveWithCollection = useCallback(async (asked: Asking, slideshow: SlideshowSettings | null) => {
    const { collection } = asked.source;
    if (!collection) return;
    try {
      await collectionsApi.update(collection.id, { slideshow });
      asked.options.onCollectionChanged?.();
    } catch (e) {
      setError(`Einstellungen nicht bei der Sammlung gespeichert: ${(e as Error).message}`);
    }
  }, []);

  const close = useCallback(
    ({ error: failure, edited, video }: SlideshowEnd) => {
      const options = show?.options ?? {};
      setShow(null);
      if (failure) setError(failure);
      if (edited.length) (options.onEdited ?? onEditedRef.current)(edited);
      if (video && show && catalog !== null) {
        const preset = likeShow(loadVideoSettings(catalog, undefined, "slideshow"), show.settings);
        setFilming({ ids: video, label: show.source.label, preset, onEnd: options.onEnd });
      } else options.onEnd?.();
    },
    [show, catalog],
  );

  const dialogOpen = filming !== null;
  const active = show !== null || dialogOpen;
  const control = useMemo(
    () => ({
      active,
      filming: dialogOpen,
      starting,
      ready: catalog !== null && !starting,
      start,
      makeVideo: canVideo ? (source: SlideshowSource) => void makeVideo(source) : undefined,
    }),
    [active, dialogOpen, starting, catalog, start, canVideo, makeVideo],
  );
  return (
    <SlideshowContext.Provider value={control}>
      {children}
      <Suspense fallback={null}>
        {asking && (
          <SlideshowDialog
            source={asking.source.label}
            settings={asking.settings}
            ownSettings={asking.source.collection && asking.source.collection.slideshow !== null}
            onClose={() => {
              setAsking(null);
              asking.options.onEnd?.();
            }}
            onStart={(settings, own) => {
              setAsking(null);
              const { collection } = asking.source;
              if (own || collection?.slideshow) void saveWithCollection(asking, own ? settings : null);
              if (!own && catalog !== null) rememberSettings(catalog, settings, collection);
              const source = collection
                ? { ...asking.source, collection: { id: collection.id, kind: collection.kind, slideshow: own ? { ...settings } : null } }
                : asking.source;
              void launch(source, asking.options, settings);
            }}
          />
        )}
        {show && (
          <Slideshow
            playlist={show.playlist}
            settings={show.settings}
            onSettings={changeSettings}
            canVideo={canVideo}
            onClose={close}
          />
        )}
        {filming && (
          <ImageVideoDialog
            ids={filming.ids}
            scope={`der Diashow: ${filming.label}`}
            preset={filming.preset}
            onClose={(job) => {
              setFilming(null);
              filming.onEnd?.();
              if (job) onVideo();
            }}
          />
        )}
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
