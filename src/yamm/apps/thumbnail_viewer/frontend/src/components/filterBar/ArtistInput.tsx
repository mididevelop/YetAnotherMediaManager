import { type KeyboardEvent, useEffect, useId, useRef, useState } from "react";
import { artistsApi, catalogThumbnailUrl } from "../../api";
import { initials, suggestArtists } from "../../artists";
import type { Artist } from "../../types";

interface Props {
  /** the chosen artists (tag paths) */
  chosen: string[];
  onAdd: (path: string) => void;
  /** takes the last chosen artist out again (Backspace in the empty field) */
  onRemoveLast: () => void;
}

/**
 * The filter bar's artist field (spec: artist-filter): proposals while typing, taken over
 * with Enter or a click; the field then is empty again for the next artist. The artists
 * are loaded whenever the field gets the focus (about 100 KB with 800 artists).
 */
export function ArtistInput({ chosen, onAdd, onRemoveLast }: Props) {
  const [artists, setArtists] = useState<Artist[] | null>(null);
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const listId = useId();
  const field = useRef<HTMLInputElement>(null);
  const proposals = artists ? suggestArtists(artists, text, chosen) : [];
  const shown = open && text.trim() !== "";

  useEffect(() => setActive(-1), [text]);

  function load() {
    artistsApi
      .list()
      .then((data) => setArtists(data.artists))
      .catch(() => setArtists((known) => known ?? []));
  }

  function take(artist: Artist) {
    onAdd(artist.tag_path);
    setText("");
    setOpen(false);
    field.current?.focus();
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setOpen(true);
      if (proposals.length === 0) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive((i) => (i + step + proposals.length) % proposals.length);
    } else if (event.key === "Enter") {
      const pick = proposals[active] ?? proposals[0];
      if (shown && pick) {
        event.preventDefault();
        take(pick.artist);
      }
    } else if (event.key === "Escape") {
      if (shown) setOpen(false);
      else setText("");
    } else if (event.key === "Backspace" && text === "" && chosen.length > 0) {
      onRemoveLast();
    }
  }

  return (
    <span className="relative w-full sm:w-44">
      <input
        ref={field}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
        }}
        onFocus={load}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
        placeholder="Artist …"
        aria-label="Artist suchen"
        role="combobox"
        aria-expanded={shown}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={shown && active >= 0 ? `${listId}-${active}` : undefined}
        title="Bilder dieser Artists (mit Unter-Tags); mehrere: ODER, zum übrigen Filter: UND"
        className={`w-full rounded-md border bg-neutral-950 px-2 py-1 text-xs outline-none focus:border-violet-500 ${chosen.length ? "border-violet-600" : "border-neutral-700"}`}
      />
      {shown && (
        <ul
          id={listId}
          role="listbox"
          aria-label="Passende Artists"
          className="absolute left-0 top-full z-30 mt-1 w-72 overflow-hidden rounded-md border border-neutral-700 bg-neutral-900 py-1 text-sm shadow-xl"
        >
          {artists === null && <li className="px-3 py-1.5 text-neutral-500">Lädt …</li>}
          {artists !== null && proposals.length === 0 && (
            <li className="px-3 py-1.5 text-neutral-500">Kein Artist passt</li>
          )}
          {proposals.map(({ artist, spelling }, i) => (
            <li
              key={artist.tag_id}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              // keeps the focus in the field (blur would close the list before the click)
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => take(artist)}
              onMouseEnter={() => setActive(i)}
              className={`flex cursor-pointer items-center gap-2 px-2 py-1 ${i === active ? "bg-violet-700/40 text-white" : "text-neutral-200"}`}
            >
              {artist.cover_id ? (
                <img
                  src={catalogThumbnailUrl(artist.cover_id, 512)}
                  alt=""
                  className="size-8 shrink-0 rounded object-cover"
                />
              ) : (
                <span className="flex size-8 shrink-0 items-center justify-center rounded bg-neutral-800 text-[10px] text-neutral-400">
                  {initials(artist.label)}
                </span>
              )}
              <span className="min-w-0 flex-1 truncate">
                {artist.label}
                {spelling && <span className="ml-1.5 text-neutral-500">≈ {spelling}</span>}
              </span>
              <span className="shrink-0 font-mono text-xs text-neutral-500">{artist.images}</span>
            </li>
          ))}
        </ul>
      )}
    </span>
  );
}
