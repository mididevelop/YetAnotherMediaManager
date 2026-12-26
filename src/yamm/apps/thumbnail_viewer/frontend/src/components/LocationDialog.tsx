import { plural } from "@yamm/ui";
import L from "leaflet";
import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { gpsApi, type GpsStatus } from "../api";
import { describePlace, formatPosition, type Place, type Position } from "../geo";
import { loadValue, save } from "../storage";
import type { CatalogImage } from "../types";
import { GeoMap } from "./GeoMap";

interface Props {
  /** all selected ids */
  ids: number[];
  /** the selected images that are loaded (their positions are offered) */
  images: CatalogImage[];
  /** the positions changed (`removed`: taken away): reload these images */
  onDone: (ids: number[], removed: boolean) => void;
  onClose: () => void;
}

const LAST_KEY = "yamm.gps.last";

/**
 * Set or remove where the selected images were taken (spec: gps): a click into the map,
 * pasted coordinates or a map link, or the position of a selected image. Undoable; the
 * files are not touched.
 */
export function LocationDialog({ ids, images, onDone, onClose }: Props) {
  const [status, setStatus] = useState<GpsStatus | null>(null);
  const [map, setMap] = useState<L.Map | null>(null);
  const [point, setPoint] = useState<Position | null>(null);
  const [place, setPlace] = useState<Place | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const marker = useRef<L.CircleMarker | null>(null);
  // distinct positions of the selection (at most three), to take one over
  const known = useMemo(() => {
    const seen = new Map<string, Position>();
    for (const img of images) {
      if (!img.location) continue;
      const key = `${img.location.latitude.toFixed(5)},${img.location.longitude.toFixed(5)}`;
      if (!seen.has(key)) seen.set(key, img.location);
    }
    return [...seen.values()].slice(0, 3);
  }, [images]);
  const located = images.filter((img) => img.location).length;

  useEffect(() => {
    gpsApi.status().then(setStatus, (e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // start where the selection (or the last position set) is; a click sets the point
  useEffect(() => {
    if (!map) return;
    const start = known[0] ?? loadValue<Position | null>(LAST_KEY, null);
    if (start) map.setView([start.latitude, start.longitude], 13);
    const onClick = (event: L.LeafletMouseEvent) =>
      setPoint({ latitude: event.latlng.lat, longitude: L.Util.wrapNum(event.latlng.lng, [-180, 180], true) });
    map.on("click", onClick);
    return () => {
      map.off("click", onClick);
    };
    // the start only once per map
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map]);

  // the marker follows the point; the place name too (offline, when downloaded)
  useEffect(() => {
    marker.current?.remove();
    marker.current = null;
    setPlace(null);
    if (!point) return;
    if (map) {
      marker.current = L.circleMarker([point.latitude, point.longitude], {
        radius: 9,
        color: "#7c2d12",
        weight: 3,
        fillColor: "#fb923c",
        fillOpacity: 0.95,
      }).addTo(map);
    }
    let current = true;
    if (status?.geonames.available) {
      gpsApi.place(point).then((found) => current && setPlace(found), () => undefined);
    }
    return () => {
      current = false;
    };
  }, [point, map, status?.geonames.available]);

  function choose(p: Position) {
    setPoint(p);
    map?.setView([p.latitude, p.longitude], Math.max(map.getZoom(), 13));
  }

  async function parse(event: FormEvent) {
    event.preventDefault();
    if (!text.trim()) return;
    setError(null);
    try {
      choose(await gpsApi.parse(text));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function apply(position: Position | null) {
    setBusy(true);
    setError(null);
    try {
      const done = await gpsApi.setLocation(ids, position);
      if (position) save(LAST_KEY, { latitude: position.latitude, longitude: position.longitude });
      onDone(done.image_ids, position === null);
      onClose();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  async function loadNames() {
    setBusy(true);
    setError(null);
    try {
      const geonames = await gpsApi.downloadGeonames();
      setStatus((s) => (s ? { ...s, geonames } : s));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Ort setzen"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-3xl flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">Ort für {plural(ids.length, "Bild", "Bilder")}</h2>
        <p className="text-xs text-neutral-400">
          In die Karte klicken oder Koordinaten bzw. einen Karten-Link einfügen. Der Ort wird im Katalog gespeichert (rückgängig machbar), nicht in
          der Datei; der XMP-Export gibt ihn mit.
        </p>
        <form onSubmit={(e) => void parse(e)} className="flex gap-2">
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="48.137, 11.575 · 48°8'13″N 11°34'30″E · Maps-Link"
            aria-label="Koordinaten oder Karten-Link"
            className="min-w-0 flex-1 rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1"
          />
          <button type="submit" className="rounded-md border border-neutral-700 px-3 py-1 hover:bg-neutral-800">
            Übernehmen
          </button>
        </form>
        {known.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="text-neutral-500">Ort der Auswahl:</span>
            {known.map((p) => (
              <button
                key={`${p.latitude},${p.longitude}`}
                type="button"
                onClick={() => choose(p)}
                className="rounded-md border border-neutral-700 px-2 py-0.5 text-neutral-200 hover:bg-neutral-800"
              >
                {formatPosition(p)}
              </button>
            ))}
          </div>
        )}
        {status ? (
          <GeoMap status={status} onMap={setMap} label="Karte: Ort wählen" className="h-[55vh] min-h-64 rounded-lg border border-neutral-800" />
        ) : (
          <div className="h-[55vh] min-h-64 rounded-lg border border-neutral-800" />
        )}
        <p role="status" className="min-h-5 text-xs">
          {point ? (
            <span className="text-neutral-200">
              📍 {formatPosition(point)}
              {place && <span className="text-neutral-400"> · {describePlace(place)}</span>}
            </span>
          ) : (
            <span className="text-neutral-500">Noch kein Punkt gewählt.</span>
          )}
          {status && !status.geonames.available && (
            <button type="button" disabled={busy} onClick={() => void loadNames()} className="ml-3 text-sky-300 underline hover:text-sky-200 disabled:opacity-50" title="Einmal etwa 10 MB von GeoNames laden; danach werden Ortsnamen offline ermittelt">
              Ortsnamen laden
            </button>
          )}
          {error && <span className="ml-3 text-red-300">{error}</span>}
        </p>
        <div className="flex flex-wrap justify-end gap-2">
          {located > 0 && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void apply(null)}
              className="mr-auto rounded-lg border border-red-900 px-3 py-1.5 text-red-200 hover:bg-red-950/50 disabled:opacity-50"
            >
              Ort löschen
            </button>
          )}
          <button type="button" onClick={onClose} className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Abbrechen
          </button>
          <button
            type="button"
            disabled={busy || !point}
            onClick={() => point && void apply(point)}
            className="rounded-lg bg-sky-700 px-3 py-1.5 font-medium text-white hover:bg-sky-600 disabled:opacity-50"
          >
            Ort setzen
          </button>
        </div>
      </div>
    </div>
  );
}
