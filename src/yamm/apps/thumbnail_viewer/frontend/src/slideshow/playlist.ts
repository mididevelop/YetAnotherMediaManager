/**
 * The images of a slideshow (`specs/diashow.md` 4.2), free of React and the DOM.
 *
 * A playlist holds only ids (up to `MAX_IDS` of a filter fit easily) and fetches the
 * images themselves in blocks of `BLOCK` while the show runs, the next block once at most
 * `LOOKAHEAD` fetched images lie ahead. Images the show must not play (rejected, PDFs,
 * removed from the catalog meanwhile) drop out as soon as their block arrives.
 */

/** Images fetched at once. */
export const BLOCK = 100;
/** The next block is fetched once fewer images than this lie ahead. */
export const LOOKAHEAD = 20;

/** Fetch images by id; ids missing in the result left the catalog. */
export type FetchItems<T> = (ids: number[]) => Promise<Record<string, T>>;

export interface PlaylistOptions<T> {
  fetch: FetchItems<T>;
  /** Whether the show plays `item` (default: every one). */
  accept?: (item: T) => boolean;
  /** Mixed order (Fisher–Yates with `seed`) instead of the given one. */
  shuffle?: boolean;
  seed?: number;
  /** Start at this image (mixed: it comes first). */
  startId?: number | null;
  /** After the last image the first follows (mixed anew). */
  loop?: boolean;
}

/** A small seeded random generator (mulberry32): the same seed, the same numbers. */
export function seededRandom(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** `ids` mixed by Fisher–Yates with a fixed seed (a new array). */
export function shuffled<T>(ids: readonly T[], seed: number): T[] {
  const random = seededRandom(seed);
  const result = [...ids];
  for (let i = result.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    [result[i], result[j]] = [result[j], result[i]];
  }
  return result;
}

/**
 * The selected ids in the order of the grid: loaded ones by their place in `grid`, the
 * others (selected with "alle gefilterten") after them in the order given.
 */
export function inGridOrder(selected: Iterable<number>, grid: readonly number[]): number[] {
  const place = new Map(grid.map((id, i) => [id, i]));
  const ids = [...new Set(selected)];
  const loaded = ids.filter((id) => place.has(id)).sort((a, b) => place.get(a)! - place.get(b)!);
  return [...loaded, ...ids.filter((id) => !place.has(id))];
}

export class Playlist<T> {
  /** The given order without the dropped images (back to it when mixing ends). */
  private source: number[];
  /** The order played. */
  private order: number[];
  private readonly items = new Map<number, T>();
  private readonly requested = new Set<number>();
  /** The block an id is being fetched with. */
  private readonly inflight = new Map<number, Promise<void>>();
  private readonly fetchItems: FetchItems<T>;
  private readonly accept: (item: T) => boolean;
  private seed: number;
  private position = 0;
  /** Images dropped because they could not be shown (see `skip`). */
  failed = 0;
  mixed: boolean;
  loop: boolean;

  constructor(ids: readonly number[], options: PlaylistOptions<T>) {
    this.source = [...new Set(ids)];
    this.fetchItems = options.fetch;
    this.accept = options.accept ?? (() => true);
    this.seed = options.seed ?? Math.floor(Math.random() * 2 ** 32);
    this.mixed = options.shuffle ?? false;
    this.loop = options.loop ?? true;
    const start = options.startId ?? null;
    if (this.mixed) {
      this.order = this.mix(start);
    } else {
      this.order = [...this.source];
      this.position = Math.max(0, start === null ? 0 : this.order.indexOf(start));
    }
  }

  /** Number of images still in the show. */
  get length(): number {
    return this.order.length;
  }

  /** Place of the shown image (0-based). */
  get index(): number {
    return this.position;
  }

  /** Id of the shown image. */
  get currentId(): number | undefined {
    return this.order[this.position];
  }

  /** The ids in the order played (for tests and the overlay). */
  get ids(): readonly number[] {
    return this.order;
  }

  /** The shown image once fetched; `undefined` when the playlist ran empty. */
  async current(): Promise<T | undefined> {
    for (;;) {
      const id = this.order[this.position];
      if (id === undefined) return undefined;
      if (!this.requested.has(id)) this.request(this.position);
      this.prefetch();
      const item = this.items.get(id);
      if (item !== undefined) return item;
      // the block arrives: the image is there or dropped (then the next one is current)
      await this.inflight.get(id);
    }
  }

  /** The image `offset` places ahead if fetched already (to load it in advance). */
  peek(offset: number): T | undefined {
    const id = this.idAt(this.position + offset);
    return id === undefined ? undefined : this.items.get(id);
  }

  /** Wait until the images up to `offset` places ahead are fetched or dropped. */
  async fetchAhead(offset: number): Promise<void> {
    for (let i = 1; i <= offset; i++) {
      const id = this.idAt(this.position + i);
      if (id === undefined) return;
      if (!this.requested.has(id)) this.request(this.position + i);
      await this.inflight.get(id);
    }
  }

  /** Go to the next image; false at the end of a show without loop. */
  next(): boolean {
    if (!this.order.length) return false;
    if (this.position + 1 < this.order.length) {
      this.position++;
      return true;
    }
    if (!this.loop) return false;
    if (this.mixed) {
      this.seed = (this.seed + 1) >>> 0; // a new round in a new order
      this.order = shuffled(this.source, this.seed);
    }
    this.position = 0;
    return true;
  }

  /** Go to the previous image; false at the start of a show without loop. */
  previous(): boolean {
    if (!this.order.length) return false;
    if (this.position > 0) this.position--;
    else if (this.loop) this.position = this.order.length - 1;
    else return false;
    return true;
  }

  first(): void {
    this.position = 0;
  }

  last(): void {
    this.position = Math.max(0, this.order.length - 1);
  }

  /** Mix from the shown image on (it stays, the others follow mixed), or back to the given order. */
  setMixed(on: boolean): void {
    if (on === this.mixed) return;
    const current = this.currentId ?? null;
    this.mixed = on;
    if (on) {
      this.seed = (this.seed + 1) >>> 0;
      this.order = this.mix(current);
      this.position = 0;
    } else {
      this.order = [...this.source];
      this.position = Math.max(0, current === null ? 0 : this.order.indexOf(current));
    }
  }

  /** Take an image out of the show (e.g. rejected while shown); the next one becomes current. */
  remove(id: number): void {
    this.source = this.source.filter((i) => i !== id);
    const place = this.order.indexOf(id);
    if (place < 0) return;
    this.order.splice(place, 1);
    this.items.delete(id);
    if (place < this.position) this.position--;
    if (this.position >= this.order.length) this.position = this.loop ? 0 : Math.max(0, this.order.length - 1);
  }

  /** Drop an image that could not be shown (not loaded, not playable) and count it. */
  skip(id: number): void {
    this.failed++;
    this.remove(id);
  }

  /** Replace a fetched image by a newer state (e.g. after rating it). */
  update(id: number, item: T): void {
    if (this.items.has(id)) this.items.set(id, item);
  }

  private mix(first: number | null): number[] {
    const rest = shuffled(
      this.source.filter((id) => id !== first),
      this.seed,
    );
    return first !== null && this.source.includes(first) ? [first, ...rest] : rest;
  }

  /** The id `place` places from the start, around the end when looping. */
  private idAt(place: number): number | undefined {
    const n = this.order.length;
    if (!n || (!this.loop && place >= n)) return undefined;
    return this.order[((place % n) + n) % n];
  }

  /** Fetch the next block once an image of the next `LOOKAHEAD` is not requested. */
  private prefetch(): void {
    for (let i = 1; i <= Math.min(LOOKAHEAD, this.order.length - 1); i++) {
      const id = this.idAt(this.position + i);
      if (id === undefined) return;
      if (!this.requested.has(id)) {
        this.request(this.position + i);
        return;
      }
    }
  }

  /** Fetch up to `BLOCK` images not requested yet, from `from` on. */
  private request(from: number): void {
    const ids: number[] = [];
    for (let i = 0; i < this.order.length && ids.length < BLOCK; i++) {
      const id = this.idAt(from + i);
      if (id === undefined) break;
      if (!this.requested.has(id)) ids.push(id);
    }
    if (!ids.length) return;
    for (const id of ids) this.requested.add(id);
    const block = this.fetchItems(ids).then(
      (found) => {
        for (const id of ids) {
          const item = found[String(id)];
          if (item === undefined || !this.accept(item)) this.remove(id);
          else this.items.set(id, item);
        }
      },
      (error: unknown) => {
        for (const id of ids) this.requested.delete(id); // try again on the next call
        throw error;
      },
    );
    const done = () => {
      for (const id of ids) if (this.inflight.get(id) === block) this.inflight.delete(id);
    };
    block.then(done, done);
    for (const id of ids) this.inflight.set(id, block);
  }
}
