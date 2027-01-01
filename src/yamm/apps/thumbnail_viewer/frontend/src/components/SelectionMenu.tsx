import { formatCount } from "@yamm/ui";
import { ID_CHUNK } from "../api";
import { useFeature } from "../catalog";
import type { CatalogImage, UpscaleJob, UpscaleOptions } from "../types";
import { MENU_ENTRY, MenuLine } from "./ActionMenu";
import { type ArrangeActions, ArrangeEntries, type SeriesJoin } from "./ArrangeEntries";
import { ContextMenu } from "./ContextMenu";
import { CopyPathEntries } from "./CopyPathEntries";
import { UpscaleControls } from "./UpscaleControls";
import { upscalesAsVideo } from "../videoTarget";

interface Props {
  /** the point of the right click */
  x: number;
  y: number;
  /** the selected images that are loaded */
  selected: CatalogImage[];
  /** all selected ids */
  ids: number[];
  busy: boolean;
  arrange: ArrangeActions;
  join?: SeriesJoin;
  upscaleOptions: UpscaleOptions | null;
  onUpscaleStarted: (job: UpscaleJob) => void;
  /** Open the menu "Dateien" of the selection bar (videos are upscaled there, with their progress). */
  onVideoUpscale: () => void;
  onRemove: () => void;
  /** Set or remove where the selected images were taken (absent: the catalog type has no map). */
  onSetLocation?: () => void;
  onClose: () => void;
}

const HEADING = "px-3 pt-1.5 pb-0.5 text-[11px] font-medium tracking-wide text-neutral-500 uppercase";

/**
 * The context menu of the selected catalog images (spec: kontextmenue): "Ordnen",
 * upscaling, the position (spec: gps) and removing from the catalog, the same actions as
 * in the selection bar.
 */
export function SelectionMenu({
  x,
  y,
  selected,
  ids,
  busy,
  arrange,
  join,
  upscaleOptions,
  onUpscaleStarted,
  onVideoUpscale,
  onRemove,
  onSetLocation,
  onClose,
}: Props) {
  const videoUpscale = useFeature("video_upscale");
  const count = ids.length;
  const inSeries = selected.filter((img) => img.series).length;
  const onlyVideos = selected.length > 0 && selected.length === count && selected.every(upscalesAsVideo);
  const upscale = onlyVideos ? videoUpscale : count <= ID_CHUNK && upscaleOptions !== null;
  return (
    <ContextMenu x={x} y={y} label="Aktionen für die Auswahl" onClose={onClose}>
      <p className="truncate px-3 py-1 text-xs text-neutral-400">
        {count === 1 && selected.length === 1 ? selected[0].filename : `${formatCount(count)} Bilder`}
      </p>
      <p className={HEADING}>Ordnen</p>
      <ArrangeEntries actions={arrange} count={count} inSeries={inSeries} busy={busy} join={join} />
      {upscale && (
        <>
          <hr className="my-1 border-neutral-800" />
          {onlyVideos ? (
            <button
              type="button"
              data-closes
              onClick={onVideoUpscale}
              title="Öffnet „Dateien“ in der Auswahlleiste: Vorschau, Start und Fortschritt"
              className={MENU_ENTRY}
            >
              ⤢ {selected.some((img) => img.media_type === "video") ? "Videos" : "GIFs"} hochskalieren …
            </button>
          ) : (
            <MenuLine label="Hochskalieren">
              <UpscaleControls
                imageIds={ids}
                options={upscaleOptions}
                onStarted={(job) => {
                  onUpscaleStarted(job);
                  onClose();
                }}
              />
            </MenuLine>
          )}
        </>
      )}
      {onSetLocation && (
        <>
          <hr className="my-1 border-neutral-800" />
          <button
            type="button"
            data-closes
            disabled={busy}
            onClick={onSetLocation}
            title="Aufnahmeort setzen oder löschen (rückgängig machbar)"
            className={MENU_ENTRY}
          >
            📍 Ort …
          </button>
        </>
      )}
      <hr className="my-1 border-neutral-800" />
      <CopyPathEntries paths={selected.map((img) => img.path)} count={count} onDone={onClose} />
      <hr className="my-1 border-neutral-800" />
      <button
        type="button"
        data-closes
        disabled={busy}
        onClick={onRemove}
        title="Aus dem Katalog entfernen, Dateien bleiben"
        className={MENU_ENTRY}
      >
        Aus Katalog entfernen
      </button>
    </ContextMenu>
  );
}
