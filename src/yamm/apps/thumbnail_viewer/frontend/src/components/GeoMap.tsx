import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useRef } from "react";
import type { GpsStatus } from "../api/gps";

interface Props {
  status: Pick<GpsStatus, "tile_url" | "tile_attribution">;
  /** called once with the map (and again with `null` when it goes) */
  onMap: (map: L.Map | null) => void;
  className?: string;
  label: string;
}

/** Europe, when there is nothing to show yet. */
export const START_VIEW: { center: L.LatLngTuple; zoom: number } = { center: [50, 10], zoom: 4 };

/**
 * A Leaflet map with the tiles of `<Gps> TileUrl` (spec: gps). The browser loads the
 * tiles from that server; no image and no position of the catalog goes there.
 */
export function GeoMap({ status, onMap, className, label }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const report = useRef(onMap);
  report.current = onMap;

  useEffect(() => {
    if (!box.current) return;
    const map = L.map(box.current, { worldCopyJump: true, zoomControl: true }).setView(START_VIEW.center, START_VIEW.zoom);
    L.tileLayer(status.tile_url, { attribution: status.tile_attribution, maxZoom: 19 }).addTo(map);
    // the box may get its size only after the first paint (dialogs, tabs)
    const resize = new ResizeObserver(() => map.invalidateSize());
    resize.observe(box.current);
    report.current(map);
    return () => {
      resize.disconnect();
      report.current(null);
      map.remove();
    };
  }, [status.tile_url, status.tile_attribution]);

  return <div ref={box} role="application" aria-label={label} className={`isolate ${className ?? ""}`} />;
}
