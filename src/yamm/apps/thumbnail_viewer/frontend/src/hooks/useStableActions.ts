import { useMemo, useRef } from "react";

type Actions = Record<string, (...args: never[]) => unknown>;

/**
 * The same object of functions on every render, each calling the latest version passed
 * in: handed to memoised children (e.g. the tiles of a long grid), it never makes them
 * re-render.
 */
export function useStableActions<T extends Actions>(actions: T): T {
  const latest = useRef(actions);
  latest.current = actions;
  return useMemo(
    () =>
      Object.fromEntries(
        Object.keys(latest.current).map((key) => [
          key,
          (...args: never[]) => (latest.current[key] as (...a: never[]) => unknown)(...args),
        ]),
      ) as T,
    [],
  );
}
