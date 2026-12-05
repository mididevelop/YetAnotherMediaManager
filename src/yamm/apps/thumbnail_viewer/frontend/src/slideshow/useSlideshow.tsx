import { Suspense, useCallback, useContext, useState, type ReactNode } from "react";
import { catalogApi } from "../api";
import { ActiveCatalog } from "../catalog";
import { lazyNamed } from "../lazyNamed";
import type { CatalogImage } from "../types";
import { Playlist } from "./playlist.ts";
import { loadSettings, saveSettings, type SlideshowSettings } from "./settings.ts";
import type { SlideshowEnd } from "./Slideshow";

// loaded on first use (keeps the main bundle small)
const Slideshow = lazyNamed(() => import("./Slideshow"), "Slideshow");

/** Message when nothing is left to show. */
export const NO_IMAGES = "Keine Bilder für die Diashow";

/** Whether a show plays `image`: never rejected images, PDFs or missing files (4.2). */
function playable(image: CatalogImage, settings: SlideshowSettings): boolean {
  if (image.rejected || image.missing || image.media_type === "pdf") return false;
  return !(image.media_type === "video" && settings.video === "skip");
}

interface Show {
  playlist: Playlist<CatalogImage>;
  settings: SlideshowSettings;
}

/**
 * Start and host a slideshow. `start` gets the ids of the show (filter or selection, in
 * the order to play), fetches the first image and opens the player; `view` renders it.
 * Errors (nothing to show, too many images) go to `onError`; once the show ends,
 * `onEdited` gets the images it rated, rejected or labelled (to refresh their tiles).
 */
export function useSlideshow(
  onError: (message: string) => void,
  onEdited: (ids: number[]) => void,
): {
  active: boolean;
  starting: boolean;
  start: (ids: () => Promise<number[]>, startId?: number | null) => Promise<void>;
  view: ReactNode;
} {
  const catalog = useContext(ActiveCatalog)?.database ?? "";
  const [show, setShow] = useState<Show | null>(null);
  const [starting, setStarting] = useState(false);

  const start = useCallback(
    async (ids: () => Promise<number[]>, startId: number | null = null) => {
      setStarting(true);
      try {
        const settings = loadSettings(catalog);
        const playlist = new Playlist<CatalogImage>(await ids(), {
          fetch: catalogApi.byId,
          accept: (image) => playable(image, settings),
          shuffle: settings.shuffle,
          loop: settings.loop,
          startId,
        });
        if (!(await playlist.current())) {
          onError(NO_IMAGES);
          return;
        }
        setShow({ playlist, settings });
      } catch (e) {
        onError(`Diashow: ${(e as Error).message}`);
      } finally {
        setStarting(false);
      }
    },
    [catalog, onError],
  );

  const changeSettings = useCallback(
    (settings: SlideshowSettings) => {
      saveSettings(catalog, settings);
      setShow((current) => current && { ...current, settings });
    },
    [catalog],
  );

  const close = useCallback(
    ({ error, edited }: SlideshowEnd) => {
      setShow(null);
      if (error) onError(error);
      if (edited.length) onEdited(edited);
    },
    [onError, onEdited],
  );

  const view = show && (
    <Suspense fallback={null}>
      <Slideshow playlist={show.playlist} settings={show.settings} onSettings={changeSettings} onClose={close} />
    </Suspense>
  );
  return { active: show !== null, starting, start, view };
}
