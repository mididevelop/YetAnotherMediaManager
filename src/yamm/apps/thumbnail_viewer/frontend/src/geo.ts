/**
 * Positions in the UI (`specs/gps.md`): readable coordinates, country names, a link to
 * OpenStreetMap and the grouping of map points. No map library, so it is testable.
 */

/** A position in degrees (WGS84) and metres. */
export interface Position {
  latitude: number;
  longitude: number;
  altitude?: number | null;
}

/** `48,13712° N · 11,57549° O`, the German way (five decimals: about a metre). */
export function formatPosition(p: Position): string {
  const lat = `${Math.abs(p.latitude).toFixed(5).replace(".", ",")}° ${p.latitude < 0 ? "S" : "N"}`;
  const lon = `${Math.abs(p.longitude).toFixed(5).replace(".", ",")}° ${p.longitude < 0 ? "W" : "O"}`;
  return `${lat} · ${lon}`;
}

/** `48.13712, 11.57549`: to paste into a map or another dialog. */
export function plainPosition(p: Position): string {
  return `${p.latitude.toFixed(6)}, ${p.longitude.toFixed(6)}`;
}

/** `520 m` (`null`: unknown). */
export function formatAltitude(altitude: number | null | undefined): string | null {
  return altitude == null ? null : `${Math.round(altitude).toLocaleString("de-DE")} m`;
}

/** The position on openstreetmap.org (opened only on a click, in a new tab). */
export function osmLink(p: Position, zoom = 15): string {
  const lat = p.latitude.toFixed(6);
  const lon = p.longitude.toFixed(6);
  return `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=${zoom}/${lat}/${lon}`;
}

let countries: Intl.DisplayNames | null | undefined;

/** The German name of a country code (`DE` → `Deutschland`); the code if unknown. */
export function countryName(code: string): string {
  if (countries === undefined) {
    try {
      countries = new Intl.DisplayNames(["de"], { type: "region", fallback: "code" });
    } catch {
      countries = null;
    }
  }
  try {
    return countries?.of(code.toUpperCase()) ?? code;
  } catch {
    return code;
  }
}

/** A place as GeoNames names it (`/api/gps/place`). */
export interface Place {
  name: string;
  country_code: string;
  region: string | null;
  distance_km: number;
}

/** `München, Bavaria, Deutschland` (`~3 km`: farther than 2 km from the place). */
export function describePlace(place: Place): string {
  const parts = [place.name, place.region, countryName(place.country_code)].filter(Boolean);
  const near = place.distance_km > 2 ? ` (~${Math.round(place.distance_km)} km)` : "";
  return `${parts.join(", ")}${near}`;
}

/** Where a position came from, for the info panel. */
export function sourceLabel(source: string | null | undefined): string | null {
  switch (source) {
    case "user":
      return "von Hand";
    case "darktable":
      return "aus Darktable";
    case "exchange":
      return "aus einem Austausch";
    case "exif":
      return "aus der Datei";
    default:
      return null;
  }
}

/** A catalog image on the map: `[id, latitude, longitude]`. */
export type MapPoint = [number, number, number];

/** Points close together on the screen, drawn as one marker with their number. */
export interface Cluster {
  /** mean position of the points */
  latitude: number;
  longitude: number;
  /** the image ids */
  ids: number[];
  /** the area the points span */
  south: number;
  west: number;
  north: number;
  east: number;
}

/**
 * Group points that fall into one square of `cellPx` screen pixels (`project` gives a
 * point's pixel position at the current zoom). Each group lies at the mean of its
 * points; the biggest groups come first.
 */
export function clusterPoints(
  points: readonly MapPoint[],
  project: (latitude: number, longitude: number) => { x: number; y: number },
  cellPx = 60,
): Cluster[] {
  const cells = new Map<string, Cluster & { latSum: number; lonSum: number }>();
  for (const [id, lat, lon] of points) {
    const { x, y } = project(lat, lon);
    const key = `${Math.floor(x / cellPx)}:${Math.floor(y / cellPx)}`;
    const cell = cells.get(key);
    if (cell) {
      cell.ids.push(id);
      cell.latSum += lat;
      cell.lonSum += lon;
      cell.south = Math.min(cell.south, lat);
      cell.north = Math.max(cell.north, lat);
      cell.west = Math.min(cell.west, lon);
      cell.east = Math.max(cell.east, lon);
    } else {
      cells.set(key, { latitude: lat, longitude: lon, ids: [id], south: lat, north: lat, west: lon, east: lon, latSum: lat, lonSum: lon });
    }
  }
  return [...cells.values()]
    .map(({ latSum, lonSum, ...cluster }) => ({
      ...cluster,
      latitude: latSum / cluster.ids.length,
      longitude: lonSum / cluster.ids.length,
    }))
    .sort((a, b) => b.ids.length - a.ids.length);
}

/** The points inside the area (`west` > `east`: across the date line). */
export function pointsInside(
  points: readonly MapPoint[],
  bounds: { south: number; west: number; north: number; east: number },
): MapPoint[] {
  const { south, west, north, east } = bounds;
  return points.filter(([, lat, lon]) => {
    if (lat < south || lat > north) return false;
    return west <= east ? lon >= west && lon <= east : lon >= west || lon <= east;
  });
}

/** Marker size in px for a group of `count` images (24 … 56, by the logarithm). */
export function clusterSize(count: number): number {
  return Math.round(Math.min(56, 24 + 8 * Math.log10(Math.max(1, count))));
}
