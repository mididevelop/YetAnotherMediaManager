const sizeFormat = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 1 });
const countFormat = new Intl.NumberFormat("de-DE");

/** A number with German digit grouping; a missing value (job progress, API field) counts as 0. */
export function formatCount(value: unknown): string {
  return countFormat.format(Number(value ?? 0));
}

/** A count with its noun, e.g. `1 Bild`, `1.204 Bilder`. */
export function plural(n: number, one: string, many: string): string {
  return `${formatCount(n)} ${n === 1 ? one : many}`;
}

/** Bytes as megabytes with one decimal place (`12,5 MB`). */
export function formatMegabytes(bytes: unknown): string {
  return `${sizeFormat.format(Number(bytes ?? 0) / 2 ** 20)} MB`;
}

export function formatBytes(bytes: number): string {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${sizeFormat.format(value)} ${units[unit]}`;
}

export function formatDimensions(width: number | null, height: number | null): string {
  return width && height ? `${width} × ${height}` : "unbekannt";
}

export function parentDir(path: string): string {
  const index = path.lastIndexOf("/");
  return index > 0 ? path.slice(0, index) : "/";
}

export function formatDuration(ms: number): string {
  const seconds = Math.max(0, Math.round(ms / 1000));
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return m > 0 ? `${m} min ${s.toString().padStart(2, "0")} s` : `${s} s`;
}

/** Video file suffixes the catalog knows (as the server's `VIDEO_SUFFIXES`). */
const VIDEO_SUFFIX = /\.(mp4|m4v|mov|avi|mkv|webm|flv|wmv|mpg|mpeg)$/i;

export function isVideoName(name: string): boolean {
  return VIDEO_SUFFIX.test(name);
}

/** A PDF document: the thumbnail is its first page, the browser shows the file itself. */
export function isPdfName(name: string): boolean {
  return /\.pdf$/i.test(name);
}

/** Camera RAW files (as the server's `RAW_SUFFIXES`). */
const RAW_SUFFIX = /\.(cr2|cr3|crw|nef|nrw|arw|srf|sr2|raf|orf|rw2|rwl|pef|srw|dng|3fr|fff|iiq)$/i;

export function isRawName(name: string): boolean {
  return RAW_SUFFIX.test(name);
}

/** Images browsers cannot show (as the server's `RENDERED_SUFFIXES`): the lightbox gets a rendered copy. */
export function needsRendering(name: string): boolean {
  return /\.(psd|tiff?)$/i.test(name) || isRawName(name);
}

/** A video's length as `m:ss` (or `h:mm:ss`). */
export function formatClock(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = (total % 60).toString().padStart(2, "0");
  return h > 0 ? `${h}:${m.toString().padStart(2, "0")}:${s}` : `${m}:${s}`;
}
