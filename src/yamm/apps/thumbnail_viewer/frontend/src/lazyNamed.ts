import { type ComponentType, lazy, type LazyExoticComponent } from "react";

const RELOAD_KEY = "yamm.chunkReload";
/** A second failure within this time is a real error, not an outdated page. */
const RELOAD_GUARD_MS = 30_000;

/**
 * `React.lazy` for a named export: the component is loaded on first use, which keeps
 * rarely used views and dialogs out of the main bundle.
 *
 * After an update the server no longer has the chunks of the previous build; a page
 * still open from before then fails to load one and is reloaded (once) instead.
 */
export function lazyNamed<K extends string, M extends { [P in K]: ComponentType<any> }>(
  load: () => Promise<M>,
  name: K,
): LazyExoticComponent<M[K]> {
  return lazy(async () => {
    try {
      return { default: (await load())[name] };
    } catch (error) {
      if (reloadOnce()) return new Promise<never>(() => {});
      throw error;
    }
  });
}

/** Reload the page unless that was just tried; true when reloading. */
function reloadOnce(): boolean {
  try {
    const last = Number(sessionStorage.getItem(RELOAD_KEY) ?? 0);
    if (Date.now() - last < RELOAD_GUARD_MS) return false;
    sessionStorage.setItem(RELOAD_KEY, String(Date.now()));
  } catch {
    return false;
  }
  window.location.reload();
  return true;
}
