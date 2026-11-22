import { useState } from "react";

/** Runs work against the server: `busy` while it runs, its error shown in `error`. */
export interface Busy {
  busy: boolean;
  error: string | null;
  setError: (error: string | null) => void;
  /** Run `work` (clearing the error first); true when it succeeded. */
  run: (work: () => Promise<void>) => Promise<boolean>;
}

export function useBusy(): Busy {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(work: () => Promise<void>): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      await work();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  return { busy, error, setError, run };
}
