import type { CatalogImage } from "./types";

/** Whether the import found that a browser cannot play this video as it is. */
export function needsConversion(image: CatalogImage): boolean {
  return (
    image.media_type === "video" &&
    (image.video_playback === "remux" || image.video_playback === "transcode")
  );
}

/** What converting a video does, by the import's verdict (`remux`/`transcode`). */
export function conversionText(plan: string | null | undefined): string {
  return plan === "remux"
    ? "Codecs passen, nur der Container nicht: wird ohne Qualitätsverlust in MP4 umgepackt."
    : "Codec nicht browsertauglich: wird als H.264/AAC neu kodiert.";
}
