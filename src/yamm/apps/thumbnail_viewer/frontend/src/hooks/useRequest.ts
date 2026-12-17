import { useEffect, useRef } from "react";

/**
 * Run `action` whenever `request` changes to a number above 0: a menu elsewhere (the
 * context menu) presses a button of this component, which then runs its own flow with
 * its own dialogs, progress and outcome.
 *
 * The value a component is mounted with never runs: a component that comes back (the
 * selection bar after the selection was empty) must not repeat an old request.
 */
export function useRequest(request: number, action: () => void) {
  const latest = useRef(action);
  latest.current = action;
  const seen = useRef(request);
  useEffect(() => {
    if (request === seen.current) return;
    seen.current = request;
    if (request > 0) latest.current();
  }, [request]);
}
