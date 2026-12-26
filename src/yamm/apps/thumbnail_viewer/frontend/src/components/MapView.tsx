import { formatCount, plural } from "@yamm/ui";
import L from "leaflet";
import { useCallback, useEffect, useRef, useState } from "react";
import { catalogThumbnailUrl, gpsApi, type GpsStatus } from "../api";
import { clusterPoints, clusterSize, type MapPoint, pointsInside } from "../geo";
import type { Filters } from "../types";
import { GeoMap } from "./GeoMap";

interface Props {
  filters: Filters;
  /** Show these images in the catalog. */
  onShow: (imageIds: number[]) => void;
}

/** a click on a group zooms in up to here, then shows its images */
const SHOW_FROM_ZOOM = 16;
/** at most this many images go to the catalog at once */
const SHOW_MAX = 20_000;

/**
 * The tab "Karte" (spec: gps): the images of the catalog filter that have a position, as
 * points and groups with their number. A click on a group zooms in, a click on a point
 * shows its thumbnail; "im Ausschnitt zeigen" opens the visible images in the catalog.
 */
export function MapView({ filters, onShow }: Props) {
  const [status, setStatus] = useState<GpsStatus | null>(null);
  const [points, setPoints] = useState<MapPoint[] | null>(null);
  const [truncated, setTruncated] = useState(false);
  const [visible, setVisible] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [map, setMap] = useState<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);
  const fitted = useRef(false);

  useEffect(() => {
    gpsApi.status().then(setStatus, (e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    let current = true;
    setPoints(null);
    gpsApi.points(filters).then(
      (found) => {
        if (!current) return;
        setPoints(found.points);
        setTruncated(found.truncated);
        fitted.current = false;
      },
      (e: Error) => current && setError(e.message),
    );
    return () => {
      current = false;
    };
  }, [filters]);

  const show = useCallback(
    (ids: number[]) => {
      if (ids.length > SHOW_MAX) {
        setError(`Höchstens ${formatCount(SHOW_MAX)} Bilder auf einmal – bitte näher heranzoomen.`);
        return;
      }
      onShow(ids);
    },
    [onShow],
  );

  // draw the groups of the visible area anew after every move and zoom
  useEffect(() => {
    if (!map || !points) return;
    if (!fitted.current && points.length > 0) {
      fitted.current = true;
      const bounds = L.latLngBounds(points.map(([, lat, lon]) => [lat, lon] as L.LatLngTuple));
      map.fitBounds(bounds.pad(0.1), { maxZoom: 14 });
    }
    const group = (layer.current ??= L.layerGroup().addTo(map));
    function draw() {
      if (!map || !points) return;
      group.clearLayers();
      const area = map.getBounds().pad(0.2);
      // zoomed out beyond one world: every point is in the area
      const inside =
        area.getEast() - area.getWest() >= 360
          ? points
          : pointsInside(points, {
              south: area.getSouth(),
              north: area.getNorth(),
              west: L.Util.wrapNum(area.getWest(), [-180, 180], true),
              east: L.Util.wrapNum(area.getEast(), [-180, 180], true),
            });
      const view = map.getBounds();
      setVisible(inside.filter(([, lat, lon]) => view.contains([lat, lon])).length);
      const zoom = map.getZoom();
      for (const cluster of clusterPoints(inside, (lat, lon) => map.project([lat, lon], zoom))) {
        const at: L.LatLngTuple = [cluster.latitude, cluster.longitude];
        if (cluster.ids.length === 1) {
          const marker = L.circleMarker(at, { radius: 7, color: "#0c4a6e", weight: 2, fillColor: "#38bdf8", fillOpacity: 0.9 });
          marker.bindPopup(() => popup(cluster.ids[0], show), { minWidth: 160 });
          group.addLayer(marker);
          continue;
        }
        const size = clusterSize(cluster.ids.length);
        const icon = L.divIcon({
          className: "",
          iconSize: [size, size],
          html: `<div style="width:${size}px;height:${size}px" class="flex items-center justify-center rounded-full border-2 border-sky-900 bg-sky-500/85 text-[11px] font-semibold text-white shadow">${formatCount(cluster.ids.length)}</div>`,
        });
        const marker = L.marker(at, { icon, title: plural(cluster.ids.length, "Bild", "Bilder") });
        marker.on("click", () => {
          const flat = cluster.south === cluster.north && cluster.west === cluster.east;
          if (map.getZoom() >= SHOW_FROM_ZOOM || flat) show(cluster.ids);
          else map.fitBounds(L.latLngBounds([cluster.south, cluster.west], [cluster.north, cluster.east]).pad(0.3));
        });
        group.addLayer(marker);
      }
    }
    draw();
    map.on("moveend", draw);
    return () => {
      map.off("moveend", draw);
    };
  }, [map, points, show]);

  useEffect(() => {
    if (!map) layer.current = null;
  }, [map]);

  function showVisible() {
    if (!map || !points) return;
    const view = map.getBounds();
    show(points.filter(([, lat, lon]) => view.contains([lat, lon])).map(([id]) => id));
  }

  if (error && !status) return <p className="p-6 text-sm text-red-300">{error}</p>;
  if (!status) return <p className="p-6 text-sm text-neutral-500">Lade Karte …</p>;
  return (
    <div className="flex h-[calc(100vh-9rem)] min-h-96 flex-col gap-2 p-3 sm:px-6">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="text-neutral-300" role="status">
          {points === null
            ? "Suche Bilder mit Ort …"
            : `${plural(points.length, "Bild", "Bilder")} des Filters mit Ort${truncated ? " (nicht alle)" : ""} · ${formatCount(visible)} im Ausschnitt`}
        </span>
        <button
          type="button"
          disabled={!visible}
          onClick={showVisible}
          className="rounded-md border border-sky-800 px-2.5 py-1 text-xs text-sky-100 hover:bg-sky-900/50 disabled:opacity-50"
        >
          Im Ausschnitt im Katalog zeigen
        </button>
        {error && <span className="text-xs text-red-300">{error}</span>}
        {points?.length === 0 && (
          <span className="text-xs text-neutral-500">
            Kein Bild des Filters hat einen Ort. Orte kommen aus den Dateien (GPS), aus Darktable oder über „Bearbeiten“ → „Ort setzen“.
          </span>
        )}
      </div>
      <GeoMap status={status} onMap={setMap} label="Karte der Aufnahmeorte" className="min-h-0 flex-1 rounded-lg border border-neutral-800" />
    </div>
  );
}

/** The popup of one image: its thumbnail and a button to show it in the catalog. */
function popup(id: number, show: (ids: number[]) => void): HTMLElement {
  const box = document.createElement("div");
  box.className = "flex flex-col items-center gap-2";
  const img = document.createElement("img");
  img.src = catalogThumbnailUrl(id, 256);
  img.alt = "";
  img.className = "max-h-40 max-w-40 rounded";
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "Im Katalog zeigen";
  button.className = "rounded bg-sky-700 px-2 py-1 text-xs text-white hover:bg-sky-600";
  button.addEventListener("click", () => show([id]));
  box.append(img, button);
  return box;
}
