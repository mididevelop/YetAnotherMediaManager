import { useEffect, useState } from "react";
import { gpsApi } from "../api";
import { describePlace, formatAltitude, formatPosition, osmLink, type Place, plainPosition, sourceLabel } from "../geo";
import type { ImageLocation } from "../types";

/**
 * Where the image was taken (spec: gps): coordinates, altitude, the nearest place (offline,
 * once the GeoNames data is there) and a link to OpenStreetMap; for the info panel.
 */
export function LocationLine({ location }: { location: ImageLocation }) {
  const [place, setPlace] = useState<Place | null>(null);
  const { latitude, longitude } = location;

  useEffect(() => {
    let current = true;
    setPlace(null);
    gpsApi.place({ latitude, longitude }).then((found) => current && setPlace(found), () => undefined);
    return () => {
      current = false;
    };
  }, [latitude, longitude]);

  const altitude = formatAltitude(location.altitude);
  const source = sourceLabel(location.source);
  return (
    <>
      <dt className="text-neutral-500">Ort</dt>
      <dd className="flex flex-col text-neutral-200" aria-label="Aufnahmeort">
        {place && <span>{describePlace(place)}</span>}
        <span className={place ? "text-xs text-neutral-400" : undefined} title={plainPosition(location)}>
          {formatPosition(location)}
          {altitude && ` · ${altitude}`}
          {source && <span className="text-neutral-500"> · {source}</span>}
        </span>
        <a
          href={osmLink(location)}
          target="_blank"
          rel="noopener noreferrer"
          className="text-xs text-sky-300 hover:text-sky-200"
          title="Öffnet openstreetmap.org in einem neuen Tab (die Seite sieht dann den Ort)"
        >
          Auf OpenStreetMap ↗
        </a>
      </dd>
    </>
  );
}
