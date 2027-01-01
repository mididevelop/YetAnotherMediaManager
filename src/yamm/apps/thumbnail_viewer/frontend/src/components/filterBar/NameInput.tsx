import { type KeyboardEvent, useEffect, useId, useRef, useState } from "react";
import { artistsApi, catalogThumbnailUrl } from "../../api";
import { initials, suggestArtists } from "../../artists";
import type { Artist, CardKind } from "../../types";

interface Props {
  /** the chosen artists, works and characters (tag paths) */
  chosen: string[];
  onAdd: (card: Artist) => void;
  /** takes the last chosen name out again (Backspace in the empty field) */
  onRemoveLast: () => void;
  autoFocus?: boolean;
}

/** The sign of each kind of name in the proposals and chips. */
export const KIND_SIGN: Record<CardKind, string> = { artist: "🎨", series: "📚", character: "👤" };
const KIND_NAME: Record<CardKind, string> = { artist: "Artist", series: "Werk", character: "Figur" };

/**
 * The filter bar's name field (specs: artist-filter, serien-figuren): artists, works and
 * characters proposed while typing, taken over with Enter or a click; the field then is
 * empty again for the next one. The names are loaded whenever the field gets the focus.
 */
export function NameInput({ chosen, onAdd, onRemoveLast, autoFocus }: Props) {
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
    Promise.all([artistsApi.list(), artistsApi.works(), artistsApi.characters()])
      .then((lists) => setArtists(lists.flatMap((l) => l.artists)))
      .catch(() => setArtists((known) => known ?? []));
  }

  function take(artist: Artist) {
    onAdd(artist);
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
    <span className="relative min-w-0 flex-1">
      <input
        ref={field}
        autoFocus={autoFocus}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
        }}
        onFocus={load}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
        placeholder="Artist, Werk, Figur …"
        aria-label="Name suchen"
        role="combobox"
        aria-expanded={shown}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={shown && active >= 0 ? `${listId}-${active}` : undefined}
        title="Bilder dieser Artists, Werke oder Figuren (mit Unter-Tags). Artists untereinander ODER, Werke und Figuren untereinander ODER, beide Gruppen und der übrige Filter: UND"
        className={`w-full rounded-r-md border bg-neutral-950 px-2 py-1 text-xs outline-none focus:border-violet-500 ${chosen.length ? "border-violet-600" : "border-neutral-700"}`}
      />
      {shown && (
        <ul
          id={listId}
          role="listbox"
          aria-label="Passende Namen"
          className="absolute left-0 top-full z-30 mt-1 w-72 overflow-hidden rounded-md border border-neutral-700 bg-neutral-900 py-1 text-sm shadow-xl"
        >
          {artists === null && <li className="px-3 py-1.5 text-neutral-500">Lädt …</li>}
          {artists !== null && proposals.length === 0 && (
            <li className="px-3 py-1.5 text-neutral-500">Kein Name passt</li>
          )}
          {proposals.map(({ artist, spelling }, i) => (
            <li
              key={artist.tag_id}
              title={`${KIND_NAME[artist.kind]}: ${artist.tag_path.replaceAll("|", " › ")}`}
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
                <span className="mr-1" aria-hidden="true">
                  {KIND_SIGN[artist.kind]}
                </span>
                {artist.label}
                {artist.work && <span className="ml-1 text-neutral-500">{` · ${artist.work}`}</span>}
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
