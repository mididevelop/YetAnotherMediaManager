import { memo, type MouseEvent } from "react";
import type { CatalogImage } from "../types";
import { CatalogTile } from "./CatalogTile";

/** What a tile of the grid can do (one stable object for all tiles). */
export interface TileActions {
  hover: (index: number) => void;
  select: (index: number, event: MouseEvent) => void;
  open: (index: number) => void;
  tag: (path: string, exclude: boolean) => void;
  rate: (image: CatalogImage, rating: number) => void;
  reject: (image: CatalogImage) => void;
  removeTag: (image: CatalogImage, path: string) => void;
  openSeries: (image: CatalogImage) => void;
  openVariants: (image: CatalogImage) => void;
  dragStart: (image: CatalogImage) => void;
  dropOn: (image: CatalogImage) => void;
  /** Right click on the tile: the context menu of the selection. */
  menu: (index: number, event: MouseEvent) => void;
}

interface Props {
  image: CatalogImage;
  index: number;
  size: number;
  selected: boolean;
  current: boolean;
  seriesView: boolean;
  stacked: boolean;
  sortable: boolean;
  albumPlace?: number;
  actions: TileActions;
}

/**
 * A tile of the grid that re-renders only when its own props change: hovering or
 * selecting one tile must not render the thousands of others loaded.
 */
export const GridTile = memo(function GridTile({ image, index, actions, ...props }: Props) {
  return (
    <CatalogTile
      image={image}
      {...props}
      onHover={() => actions.hover(index)}
      onSelect={(e) => actions.select(index, e)}
      onOpen={() => actions.open(index)}
      onTag={actions.tag}
      onRate={(rating) => actions.rate(image, rating)}
      onReject={() => actions.reject(image)}
      onRemoveTag={(path) => actions.removeTag(image, path)}
      onOpenSeries={() => actions.openSeries(image)}
      onOpenVariants={() => actions.openVariants(image)}
      onDragStart={() => actions.dragStart(image)}
      onDropOn={() => actions.dropOn(image)}
      onContextMenu={(e) => actions.menu(index, e)}
    />
  );
});
