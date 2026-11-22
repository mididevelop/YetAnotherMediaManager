import { useEffect, useState } from "react";
import { captionApi } from "../api";
import type { CaptionJob, CaptionStatus } from "../types";

/** Whether images can be described (null: not asked yet) and the latest captioning run. */
export function useCaptioner() {
  const [captions, setCaptions] = useState<CaptionStatus | null>(null);
  const [captionJob, setCaptionJob] = useState<CaptionJob | null>(null);

  // a run still going (e.g. after a reload) is followed again
  useEffect(() => {
    captionApi
      .status()
      .then(setCaptions)
      .catch(() => undefined);
    captionApi
      .jobs()
      .then((jobs) => {
        const running = jobs.find((j) => j.status === "queued" || j.status === "running");
        if (running) setCaptionJob((current) => current ?? running);
      })
      .catch(() => undefined);
  }, []);

  return { captions, captionJob, setCaptionJob };
}
