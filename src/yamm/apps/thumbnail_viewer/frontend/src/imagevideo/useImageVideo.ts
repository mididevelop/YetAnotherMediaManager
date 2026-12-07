import { useEffect, useState } from "react";
import { imageVideoApi } from "../api";

let available: Promise<boolean> | null = null;

/** Whether the server can make videos from images (`video` extra); asked once per page. */
export function useImageVideoAvailable(): boolean {
  const [value, setValue] = useState(false);
  useEffect(() => {
    let current = true;
    available ??= imageVideoApi
      .status()
      .then((s) => s.available)
      .catch(() => {
        available = null; // ask again next time
        return false;
      });
    void available.then((v) => current && setValue(v));
    return () => {
      current = false;
    };
  }, []);
  return value;
}
