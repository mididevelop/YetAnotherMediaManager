/** Where catalog images were taken (`/api/gps`, spec: gps). */

import { request } from "@yamm/ui";
import type { Filters } from "../types";
import type { MapPoint, Place, Position } from "../geo";
import { undoable, withUndoGroup } from "../undo";
import { filterBody } from "./body.ts";

/** What the map needs to know. */
export interface GpsStatus {
  /** the catalog type offers the map and setting positions */
  offered: boolean;
  /** images of the catalog with a position */
  located: number;
  tile_url: string;
  tile_attribution: string;
  geonames: { available: boolean; places: number; attribution: string };
}

export const gpsApi = {
  status: () => request<GpsStatus>("/api/gps/status"),
  /** The images of the filter that have a position (series not stacked). */
  points: (filters: Filters) =>
    request<{ points: MapPoint[]; truncated: boolean }>("/api/gps/points", {
      method: "POST",
      body: JSON.stringify({ filter: filterBody(filters) }),
    }),
  /** The files of the images, to show them in the catalog. */
  paths: (imageIds: number[]) =>
    request<{ paths: string[] }>("/api/gps/paths", { method: "POST", body: JSON.stringify({ image_ids: imageIds }) }),
  /** Read typed or pasted coordinates (decimal, with °'", or a map link). */
  parse: (text: string) => request<Position>("/api/gps/parse", { method: "POST", body: JSON.stringify({ text }) }),
  /** Give the images a position by hand, `null`: remove it (undoable). */
  setLocation: (imageIds: number[], position: Position | null) =>
    undoable((group) =>
      request<{ image_ids: number[]; position: Position | null }>(withUndoGroup("/api/gps/location", group), {
        method: "PUT",
        body: JSON.stringify({
          image_ids: imageIds,
          latitude: position?.latitude ?? null,
          longitude: position?.longitude ?? null,
          altitude: position?.altitude ?? null,
        }),
      }),
    ),
  /** The place nearest to the position (`null`: none near, or no place names). */
  place: (p: Position) =>
    request<Place | null>(`/api/gps/place?lat=${p.latitude.toFixed(6)}&lon=${p.longitude.toFixed(6)}`),
  /** Download the place names from GeoNames (about 10 MB). */
  downloadGeonames: () => request<GpsStatus["geonames"]>("/api/gps/geonames", { method: "POST" }),
};
