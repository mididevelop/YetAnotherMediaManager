import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { artistsApi, catalogThumbnailUrl } from "../api";
import {
  charactersByWork,
  groupByLetter,
  LETTERS,
  initials,
  letterOf,
  ONLY_LABELS,
  pinnedArtists,
  selectArtists,
  SORT_LABELS,
  type ArtistOnly,
  type ArtistQuery,
  type ArtistSort,
} from "../artists";
import { loadValue, save } from "../storage";
import { GROUP_FROM } from "../treeGroups";
import type { Artist, Artists, CardKind } from "../types";
import { TileSizeSlider } from "./TileSizeSlider";

/** Which overview: the artists (tab "Artists") or the works with their characters (tab "Figuren"). */
export type CardsView = "artists" | "works";

interface Props {
  view?: CardsView;
  /** Changes when images or tags may have changed (import, names job): load anew. */
  reloadKey: number;
  /**
   * Open the catalog with the images of these tags (several: any of them); `folder` is
   * the folder of a single card, shown in the catalog's folder tree.
   */
  onOpen: (tagPaths: string[], folder?: string | null) => void;
  /** Show the names in the tab "Namen" (proposed ones of a kind, or the names of one card). */
  onShowNames: (query: { state: "proposed" | "approved"; text: string; kind: CardKind }) => void;
  /** Show a folder in the folder view. */
  onShowFolder: (path: string) => void;
  /** The cards of the first load are on the page (to scroll back where the view was left). */
  onShown?: () => void;
  /** Where the letter bar goes (the left sidebar); without it it stands right of the cards. */
  letterSlot?: HTMLElement | null;
}

const KEYS: Record<CardsView, { query: string; size: string; work: string }> = {
  artists: { query: "yamm.thumbnails.artists", size: "yamm.thumbnails.artists.size", work: "" },
  works: { query: "yamm.thumbnails.works", size: "yamm.thumbnails.works.size", work: "yamm.thumbnails.works.open" },
};

/** One and many of a kind of card. */
const NOUN: Record<CardKind, [string, string]> = {
  artist: ["Artist", "Artists"],
  series: ["Werk", "Werke"],
  character: ["Figur", "Figuren"],
};
/** cards per block outside the name order (blocks are skipped by the browser while off screen) */
const BLOCK = 60;

const fmt = (n: number) => n.toLocaleString("de-DE");
const select = "rounded-md border border-neutral-700 bg-neutral-900 px-2 py-1 text-sm text-neutral-100";

/**
 * Names of the catalog as cards (specs: artists, serien-figuren): search, letter bar,
 * sorting and the pinned ones on top; a click opens the catalog filtered by the card.
 * The view "works" shows the works; "n Figuren ›" opens the characters of one.
 */
export function ArtistsView({ view = "artists", reloadKey, onOpen, onShowNames, onShowFolder, onShown, letterSlot }: Props) {
  const keys = KEYS[view];
  const QUERY_KEY = keys.query;
  const SIZE_KEY = keys.size;
  const [data, setData] = useState<Artists | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** the work whose characters are shown (view "works"), by tag id */
  const [workId, setWorkId] = useState<number | null>(() => (keys.work ? loadValue<number | null>(keys.work, null) : null));
  const [head, setHead] = useState<Artist | null>(null);
  /** every character, for the works' search */
  const [characters, setCharacters] = useState<Artist[]>([]);
  const [stored, setStored] = useState(() =>
    loadValue<Omit<ArtistQuery, "text">>(QUERY_KEY, { sort: "name", descending: false, only: "" }),
  );
  const listKind: CardKind = view === "artists" ? "artist" : workId !== null ? "character" : "series";
  const [one, many] = NOUN[listKind];
  const [text, setText] = useState("");
  const [needle, setNeedle] = useState("");
  const [size, setSize] = useState(() => loadValue(SIZE_KEY, 180));
  const [marked, setMarked] = useState<ReadonlySet<number>>(new Set());
  const [menu, setMenu] = useState<number | null>(null);
  const [choosing, setChoosing] = useState<Artist | null>(null);
  const [current, setCurrent] = useState<string | null>(null);
  const search = useRef<HTMLInputElement>(null);
  const sections = useRef(new Map<string, HTMLElement>());
  const pinnedSection = useRef<HTMLElement>(null);

  const load = useCallback(async () => {
    try {
      if (view === "artists") {
        setData(await artistsApi.list());
      } else if (workId !== null) {
        const found = await artistsApi.work(workId).catch(() => null);
        if (found === null) {
          // the work is gone (renamed into another, deleted): back to the works
          openWork(null);
          return;
        }
        setHead(found.work);
        setData({ artists: found.characters, proposed: 0 });
      } else {
        const [works, all] = await Promise.all([artistsApi.works(), artistsApi.characters()]);
        setData(works);
        setCharacters(all.artists);
      }
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
    // biome-ignore lint/correctness/useExhaustiveDependencies: openWork only sets state
  }, [view, workId]);

  /** Show the characters of a work (`null`: back to the works). */
  function openWork(id: number | null) {
    setData(null);
    setHead(null);
    setMarked(new Set());
    setText("");
    setWorkId(id);
    if (keys.work) save(keys.work, id);
  }
  const back = useRef(() => {});
  /** marks or an open menu: Esc closes them before it goes back */
  const busyRef = useRef(false);
  back.current = () => {
    if (workId !== null) openWork(null);
  };
  useEffect(() => void load(), [load, reloadKey]);
  // the first cards are laid out: the app may scroll back to where the view was left
  const shownOnce = useRef(false);
  useLayoutEffect(() => {
    if (data === null || shownOnce.current) return;
    shownOnce.current = true;
    onShown?.();
  }, [data, onShown]);
  useEffect(() => {
    const onFocus = () => void load();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [load]);

  // the search waits for a pause in typing
  useEffect(() => {
    const timer = setTimeout(() => setNeedle(text), 100);
    return () => clearTimeout(timer);
  }, [text]);

  // "/" goes to the search, Esc clears the marks
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const typing = event.target instanceof HTMLElement && event.target.closest("input, textarea, select");
      if (event.key === "/" && !typing) {
        event.preventDefault();
        search.current?.focus();
      } else if (event.key === "Escape" && !typing) {
        if (!busyRef.current) back.current();
        setMarked(new Set());
        setMenu(null);
      } else if (event.key === "ArrowLeft" && event.altKey) {
        back.current();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const query: ArtistQuery = { ...stored, text: needle };
  const artists = useMemo(() => data?.artists ?? [], [data]);
  // works found by one of their characters (view "works")
  const viaCharacters = useMemo(
    () => (listKind === "series" ? charactersByWork(characters, needle) : new Map<string, string[]>()),
    [listKind, characters, needle],
  );
  const loose = useMemo(
    () => (listKind === "series" ? selectArtists(data?.loose ?? [], { ...stored, text: needle }) : []),
    // biome-ignore lint/correctness/useExhaustiveDependencies: the query's parts are the deps
    [listKind, data, needle, stored],
  );
  // biome-ignore lint/correctness/useExhaustiveDependencies: the query's parts are the deps
  const shown = useMemo(
    () => selectArtists(artists, query, (a) => viaCharacters.has(a.tag_path.toLowerCase())),
    [artists, needle, stored, viaCharacters],
  );
  const pinned = useMemo(() => pinnedArtists(shown), [shown]);
  // a few characters need no letters
  const byName = stored.sort === "name" && (listKind !== "character" || artists.length >= GROUP_FROM);
  const groups = useMemo<[string, Artist[]][]>(() => {
    if (byName) return groupByLetter(shown);
    const blocks: [string, Artist[]][] = [];
    for (let i = 0; i < shown.length; i += BLOCK) blocks.push([String(i), shown.slice(i, i + BLOCK)]);
    return blocks;
  }, [shown, byName]);
  const counts = useMemo(() => {
    const found = new Map<string, number>();
    for (const a of shown) found.set(letterOf(a.label), (found.get(letterOf(a.label)) ?? 0) + 1);
    return found;
  }, [shown]);
  const images = artists.reduce((sum, a) => sum + a.images, 0);

  // the letter of the topmost group on screen is marked in the bar
  useEffect(() => {
    if (!byName) return;
    const visible = new Set<string>();
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        const letter = (entry.target as HTMLElement).dataset.letter ?? "";
        if (entry.isIntersecting) visible.add(letter);
        else visible.delete(letter);
      }
      setCurrent(groups.find(([letter]) => visible.has(letter))?.[0] ?? null);
    });
    for (const element of sections.current.values()) observer.observe(element);
    return () => observer.disconnect();
  }, [groups, byName]);

  function ask(patch: Partial<Omit<ArtistQuery, "text">>) {
    const next = { ...stored, ...patch };
    setStored(next);
    save(QUERY_KEY, next);
  }

  function jump(letter: string) {
    sections.current.get(letter)?.scrollIntoView({ block: "start" });
  }

  /** Put changed artists into the list. */
  function replace(changed: Artist[]) {
    const byId = new Map(changed.map((a) => [a.tag_id, a]));
    setData(
      (now) =>
        now && {
          ...now,
          artists: now.artists.map((a) => byId.get(a.tag_id) ?? a),
          loose: now.loose?.map((a) => byId.get(a.tag_id) ?? a),
        },
    );
    setHead((now) => (now && byId.get(now.tag_id)) ?? now);
  }

  async function change(targets: Artist[], patch: { cover_id?: number | null; pinned?: boolean }) {
    setError(null);
    try {
      replace(await Promise.all(targets.map((a) => artistsApi.change(a.tag_id, patch))));
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  }

  function click(artist: Artist, event: React.MouseEvent) {
    if (event.ctrlKey || event.metaKey) {
      const next = new Set(marked);
      if (next.has(artist.tag_id)) next.delete(artist.tag_id);
      else next.add(artist.tag_id);
      setMarked(next);
    } else onOpen([artist.tag_path], artist.folder);
  }

  busyRef.current = marked.size > 0 || menu !== null;
  const chosen = [...artists, ...loose].filter((a) => marked.has(a.tag_id));
  const allPinned = chosen.length > 0 && chosen.every((a) => a.pinned_at !== null);

  function card(artist: Artist) {
    const share = artist.images > 0 ? Math.round((100 * artist.rated) / artist.images) : 0;
    const isMarked = marked.has(artist.tag_id);
    return (
      <li key={artist.tag_id} className="group/artist relative">
        <button
          type="button"
          onClick={(e) => click(artist, e)}
          title={[
            artist.label,
            artist.spellings.length > 0 ? `auch: ${artist.spellings.join(", ")}` : "",
            artist.folder ?? "",
            "Klick: im Katalog öffnen · Strg+Klick: markieren",
          ]
            .filter(Boolean)
            .join("\n")}
          className={`flex w-full flex-col overflow-hidden rounded-lg border bg-neutral-900 text-left ${
            isMarked ? "border-sky-500 ring-2 ring-sky-500/60" : "border-neutral-800 hover:border-sky-700"
          } ${artist.images === 0 ? "opacity-50" : ""}`}
        >
          <span className="relative block">
            {artist.cover_id !== null ? (
              <img
                src={catalogThumbnailUrl(artist.cover_id, 512)}
                alt=""
                loading="lazy"
                className="aspect-[4/5] w-full bg-neutral-800 object-cover"
              />
            ) : (
              <span className="flex aspect-[4/5] w-full items-center justify-center bg-neutral-800 text-3xl font-semibold text-neutral-600">
                {initials(artist.label)}
              </span>
            )}
            {artist.videos > 0 && (
              <span className="absolute right-1.5 bottom-1.5 rounded bg-neutral-950/80 px-1.5 text-xs text-neutral-200" title={`${fmt(artist.videos)} Videos`}>
                ▶ {fmt(artist.videos)}
              </span>
            )}
          </span>
          <span className="flex flex-col gap-1 p-2">
            <span className="flex items-baseline gap-2">
              <strong className="min-w-0 flex-1 truncate text-sm text-neutral-100">{artist.label}</strong>
              <span className="font-mono text-xs text-neutral-400">{fmt(artist.images)}</span>
            </span>
            <span className="flex items-center gap-2 text-xs text-neutral-500">
              <span
                className="h-1 flex-1 overflow-hidden rounded bg-neutral-800"
                title={`${fmt(artist.rated)} von ${fmt(artist.images)} bewertet${artist.rejected ? ` · ${fmt(artist.rejected)} verworfen` : ""}`}
              >
                <span className="block h-full bg-amber-500/70" style={{ width: `${share}%` }} />
              </span>
              {artist.avg_rating !== null && <span className="text-amber-300/80">★ {artist.avg_rating.toLocaleString("de-DE", { maximumFractionDigits: 1 })}</span>}
            </span>
          </span>
        </button>
        {listKind === "series" && artist.kind === "series" && (artist.characters > 0 || viaCharacters.has(artist.tag_path.toLowerCase())) && (
          <button
            type="button"
            onClick={() => openWork(artist.tag_id)}
            className="mt-1 flex w-full items-center gap-1 rounded-md border border-neutral-800 px-2 py-1 text-left text-xs text-teal-200 hover:border-teal-700 hover:bg-neutral-800"
            title={`Die Figuren von ${artist.label} zeigen`}
          >
            <span className="min-w-0 flex-1 truncate">
              {viaCharacters.has(artist.tag_path.toLowerCase())
                ? `Figur: ${viaCharacters.get(artist.tag_path.toLowerCase())?.join(", ")}`
                : `${fmt(artist.characters)} ${artist.characters === 1 ? "Figur" : "Figuren"}`}
            </span>
            <span aria-hidden="true">›</span>
          </button>
        )}
        <button
          type="button"
          onClick={() => void change([artist], { pinned: artist.pinned_at === null })}
          title={artist.pinned_at ? "Lösen" : "Anheften (steht dann oben)"}
          aria-label={artist.pinned_at ? `${artist.label} lösen` : `${artist.label} anheften`}
          className={`absolute left-1.5 top-1.5 rounded-md bg-neutral-950/80 px-1.5 py-0.5 text-sm ${
            artist.pinned_at ? "text-amber-300" : "text-neutral-300 opacity-0 focus:opacity-100 group-hover/artist:opacity-100"
          }`}
        >
          {artist.pinned_at ? "★" : "☆"}
        </button>
        <button
          type="button"
          onClick={() => setMenu(menu === artist.tag_id ? null : artist.tag_id)}
          aria-label={`Menü zu ${artist.label}`}
          aria-expanded={menu === artist.tag_id}
          className="absolute right-1.5 top-1.5 rounded-md bg-neutral-950/80 px-2 py-0.5 text-sm text-neutral-200 opacity-0 hover:text-white focus:opacity-100 group-hover/artist:opacity-100 aria-expanded:opacity-100"
        >
          ⋯
        </button>
        {menu === artist.tag_id && cardMenu(artist)}
      </li>
    );
  }

  function cardMenu(artist: Artist) {
    const item = "block w-full px-3 py-1.5 text-left hover:bg-neutral-800 disabled:opacity-40 disabled:hover:bg-transparent";
    const close = (then: () => void) => () => {
      setMenu(null);
      then();
    };
    return (
      <>
        <div className="fixed inset-0 z-30" onClick={() => setMenu(null)} aria-hidden="true" />
        <div role="menu" className="absolute right-1.5 top-9 z-40 w-56 overflow-hidden rounded-md border border-neutral-700 bg-neutral-900 py-1 text-sm text-neutral-200 shadow-xl">
          <button type="button" role="menuitem" className={item} onClick={close(() => void change([artist], { pinned: artist.pinned_at === null }))}>
            {artist.pinned_at ? "Lösen" : "Anheften"}
          </button>
          <button type="button" role="menuitem" className={item} disabled={artist.images === 0} onClick={close(() => setChoosing(artist))}>
            Titelbild wählen …
          </button>
          <button type="button" role="menuitem" className={item} disabled={!artist.cover_chosen} onClick={close(() => void change([artist], { cover_id: null }))}>
            Titelbild zurücksetzen
          </button>
          <button type="button" role="menuitem" className={item} disabled={!artist.named} onClick={close(() => onShowNames({ state: "approved", text: artist.label, kind: artist.kind }))}>
            Im Tab „Namen“ zeigen
          </button>
          <button type="button" role="menuitem" className={item} disabled={artist.folder === null} title={artist.folder ?? undefined} onClick={close(() => artist.folder && onShowFolder(artist.folder))}>
            Ordner zeigen
          </button>
        </div>
      </>
    );
  }

  const grid = (list: Artist[]) => (
    <ul className="grid gap-3" style={{ gridTemplateColumns: `repeat(auto-fill, minmax(${size}px, 1fr))` }}>
      {list.map(card)}
    </ul>
  );

  /** `★ # A … Z`: beside the cards, or as a list with counts in the sidebar (`side`). */
  function letterBar(side: boolean) {
    const entry = (active: boolean) =>
      side
        ? `flex items-center justify-between rounded-md px-2 py-0.5 disabled:text-neutral-700 ${
            active ? "bg-sky-600/30 text-white" : "text-neutral-300 enabled:hover:bg-neutral-800"
          }`
        : `rounded px-1.5 py-0.5 font-mono disabled:text-neutral-700 ${
            active ? "bg-sky-600/30 text-white" : "text-neutral-400 enabled:hover:bg-neutral-800 enabled:hover:text-neutral-100"
          }`;
    return (
      <nav
        aria-label="Buchstaben"
        className={
          side
            ? "flex flex-col gap-0.5 p-2 text-sm"
            : "sticky top-2 flex max-h-[calc(100vh-6rem)] shrink-0 flex-col self-start overflow-y-auto text-xs"
        }
      >
        {side && <h3 className="px-2 pb-1 text-xs font-semibold tracking-wide text-neutral-500 uppercase">Springen zu</h3>}
        {pinned.length > 0 && (
          <button
            type="button"
            onClick={() => pinnedSection.current?.scrollIntoView({ block: "start" })}
            aria-label="★"
            title={`Angeheftet · ${pinned.length}`}
            className={side ? `${entry(false)} text-amber-300` : "rounded px-1.5 py-0.5 text-amber-300 hover:bg-neutral-800"}
          >
            {side ? (
              <>
                <span>★ Angeheftet</span>
                <span className="font-mono text-xs text-neutral-500">{pinned.length}</span>
              </>
            ) : (
              "★"
            )}
          </button>
        )}
        {LETTERS.map((letter) => {
          const count = counts.get(letter) ?? 0;
          return (
            <button
              key={letter}
              type="button"
              disabled={count === 0}
              onClick={() => jump(letter)}
              aria-label={letter}
              title={count ? `${letter} · ${count} ${count === 1 ? one : many}` : undefined}
              className={entry(current === letter)}
            >
              {side ? (
                <>
                  <span className="font-mono">{letter}</span>
                  {count > 0 && <span className="font-mono text-xs text-neutral-500">{count}</span>}
                </>
              ) : (
                letter
              )}
            </button>
          );
        })}
      </nav>
    );
  }

  const sideLetters =
    letterSlot &&
    createPortal(
      byName && shown.length > 0 ? (
        letterBar(true)
      ) : (
        <p className="p-3 text-xs text-neutral-500">
          {shown.length > 0 ? "Die Buchstaben gibt es bei der Sortierung nach Name." : ""}
        </p>
      ),
      letterSlot,
    );

  return (
    <div className="flex flex-col gap-4 pb-16">
      {sideLetters}
      <div className="flex flex-wrap items-center gap-3 text-sm">
        {listKind === "character" ? (
          <nav aria-label="Brotkrumen" className="flex items-center gap-1.5 text-base font-semibold">
            <button type="button" onClick={() => openWork(null)} className="text-sky-300 hover:underline" title="Zurück zu den Werken (Esc, Alt+←)">
              Werke
            </button>
            <span className="text-neutral-500">›</span>
            <span className="text-neutral-100">{head?.label ?? "…"}</span>
          </nav>
        ) : (
          <h2 className="text-base font-semibold text-neutral-100">{many}</h2>
        )}
        {data && (
          <span className="text-neutral-400">
            {needle || stored.only ? `${fmt(shown.length)} von ${fmt(artists.length)}` : fmt(artists.length)} {many} · {fmt(images)} Bilder
          </span>
        )}
        <input
          ref={search}
          type="search"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === "Escape" && setText("")}
          placeholder={`${one} suchen … ( / )`}
          aria-label={`${one} suchen`}
          className="w-56 rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 outline-none focus:border-sky-500"
        />
        <label className="flex items-center gap-2 text-xs text-neutral-400">
          Sortierung
          <select value={stored.sort} onChange={(e) => ask({ sort: e.target.value as ArtistSort })} className={select}>
            {Object.entries(SORT_LABELS)
              .filter(([value]) => value !== "characters" || listKind === "series")
              .map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          onClick={() => ask({ descending: !stored.descending })}
          title={stored.descending ? "absteigend" : "aufsteigend"}
          aria-label={stored.descending ? "absteigend sortiert" : "aufsteigend sortiert"}
          className="rounded-md border border-neutral-700 px-2 py-1 text-neutral-200 hover:bg-neutral-800"
        >
          {stored.descending ? "↓" : "↑"}
        </button>
        <label className="flex items-center gap-2 text-xs text-neutral-400">
          Nur
          <select value={stored.only} onChange={(e) => ask({ only: e.target.value as ArtistOnly })} className={select}>
            {Object.entries(ONLY_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <span className="ml-auto">
          <TileSizeSlider
            value={size}
            onChange={(next) => {
              setSize(next);
              save(SIZE_KEY, next);
            }}
          />
        </span>
      </div>

      {data !== null && data.proposed > 0 && (
        <p className="text-sm text-neutral-400">
          <button type="button" onClick={() => onShowNames({ state: "proposed", text: "", kind: listKind })} className="text-sky-300 hover:underline">
            {fmt(data.proposed)} {data.proposed === 1 ? `${one} wartet` : `${many} warten`} auf Freigabe
          </button>{" "}
          im Tab „Namen“.
        </p>
      )}
      {error && <p className="rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">{error}</p>}
      {data === null && !error && <p className="text-sm text-neutral-500">Lädt …</p>}
      {data !== null && artists.length === 0 && (
        <p className="text-sm text-neutral-400">
          {listKind === "artist"
            ? "Noch keine Artists. Artists entstehen aus Ordnerregeln und Namen im Tab „Namen“."
            : listKind === "series"
              ? "Noch keine Werke. Werke entstehen aus freigegebenen Serien im Tab „Namen“."
              : "Dieses Werk hat noch keine Figuren."}{" "}
          <button type="button" onClick={() => onShowNames({ state: "proposed", text: "", kind: listKind })} className="text-sky-300 hover:underline">
            Zum Tab „Namen“
          </button>
        </p>
      )}
      {artists.length > 0 && shown.length === 0 && (
        <p className="text-sm text-neutral-400">
          {needle ? `Kein${listKind === "artist" ? "" : listKind === "series" ? "" : "e"} ${one} passt zu „${needle.trim()}“.` : `Kein${listKind === "character" ? "e" : ""} ${one} passt zur Auswahl.`}
        </p>
      )}

      <div className="flex gap-3">
        <div className="flex min-w-0 flex-1 flex-col gap-4">
          {listKind === "character" && head && (
            <section aria-label="Werk" className="flex flex-col gap-2">
              <h3 className="text-xs font-semibold tracking-wide text-neutral-400 uppercase">Alle Bilder von {head.label}</h3>
              {grid([head])}
            </section>
          )}
          {pinned.length > 0 && (
            <section ref={pinnedSection} aria-label="Angeheftet" className="flex scroll-mt-4 flex-col gap-2">
              <h3 className="text-xs font-semibold tracking-wide text-amber-300/90 uppercase">★ Angeheftet</h3>
              {grid(pinned)}
            </section>
          )}
          {groups.map(([key, list]) => (
            <section
              key={key}
              data-letter={key}
              ref={(element) => {
                if (element) sections.current.set(key, element);
                else sections.current.delete(key);
              }}
              aria-label={byName ? `Buchstabe ${key}` : undefined}
              className="flex scroll-mt-4 flex-col gap-2"
              style={{ contentVisibility: "auto", containIntrinsicSize: `auto ${Math.ceil(list.length / 5) * (size * 1.25 + 60)}px` }}
            >
              {byName && <h3 className="border-b border-neutral-800 pb-1 text-sm font-semibold text-neutral-300">{key}</h3>}
              {grid(list)}
            </section>
          ))}
          {loose.length > 0 && (
            <section aria-label="Ohne Werk" className="flex flex-col gap-2">
              <h3 className="border-b border-neutral-800 pb-1 text-sm font-semibold text-neutral-300">Figuren ohne Werk</h3>
              {grid(loose)}
            </section>
          )}
        </div>
        {!letterSlot && byName && shown.length > 0 && letterBar(false)}
      </div>

      {chosen.length > 0 && (
        <div className="fixed inset-x-0 bottom-0 z-40 flex flex-wrap items-center justify-center gap-3 border-t border-neutral-700 bg-neutral-900/95 px-4 py-3 text-sm shadow-2xl">
          <span className="text-neutral-300">
            {chosen.length} markiert
          </span>
          <button
            type="button"
            onClick={() => onOpen(chosen.map((a) => a.tag_path))}
            className="rounded-md border border-sky-700 px-3 py-1.5 text-sky-100 hover:bg-sky-900/50"
          >
            Im Katalog öffnen (ODER)
          </button>
          <button
            type="button"
            onClick={() => void change(chosen, { pinned: !allPinned })}
            className="rounded-md border border-amber-700 px-3 py-1.5 text-amber-100 hover:bg-amber-900/40"
          >
            {allPinned ? "Lösen" : "Anheften"}
          </button>
          <button type="button" onClick={() => setMarked(new Set())} className="rounded-md px-3 py-1.5 text-neutral-400 hover:text-neutral-100">
            Markierung aufheben (Esc)
          </button>
        </div>
      )}

      {choosing && (
        <CoverDialog
          artist={choosing}
          onClose={() => setChoosing(null)}
          onChoose={async (imageId) => {
            if (await change([choosing], { cover_id: imageId })) setChoosing(null);
          }}
        />
      )}
    </div>
  );
}

/** The images of an artist to choose its cover from (best rated and newest first). */
function CoverDialog({
  artist,
  onClose,
  onChoose,
}: {
  artist: Artist;
  onClose: () => void;
  onChoose: (imageId: number) => Promise<void>;
}) {
  const [ids, setIds] = useState<number[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    artistsApi
      .covers(artist.tag_id)
      .then(setIds)
      .catch((e: Error) => setError(e.message));
  }, [artist.tag_id]);

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      onKeyDown={(e) => e.key === "Escape" && onClose()}
      role="dialog"
      aria-modal="true"
      aria-label={`Titelbild von ${artist.label} wählen`}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[90vh] w-full max-w-4xl flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">Titelbild von „{artist.label}“ wählen</h2>
        <p className="text-xs text-neutral-400">Bestbewertete und neueste zuerst; verworfene Bilder können kein Titelbild sein.</p>
        {error && <p className="text-red-300">{error}</p>}
        {ids === null && !error && <p className="text-neutral-500">Lädt …</p>}
        {ids !== null && (
          <ul className="grid min-h-0 grid-cols-[repeat(auto-fill,minmax(7.5rem,1fr))] gap-2 overflow-y-auto">
            {ids.map((id) => (
              <li key={id}>
                <button
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    await onChoose(id);
                    setBusy(false);
                  }}
                  className={`block w-full overflow-hidden rounded-md border ${
                    id === artist.cover_id ? "border-amber-400 ring-2 ring-amber-400/60" : "border-neutral-800 hover:border-sky-600"
                  }`}
                >
                  <img src={catalogThumbnailUrl(id)} alt="" loading="lazy" className="aspect-[4/5] w-full bg-neutral-800 object-cover" />
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="flex justify-end">
          <button type="button" onClick={onClose} className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Schließen
          </button>
        </div>
      </div>
    </div>
  );
}
