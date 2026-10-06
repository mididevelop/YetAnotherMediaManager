import { useCallback, useState } from "react";
import { loadValue, save } from "../storage";
import { DEFAULT_PASTE, type CatalogImage, type MetadataClipboard, type PasteOptions } from "../types";

const CLIPBOARD_KEY = "yamm.thumbnails.clipboard";
const OPTIONS_KEY = "yamm.thumbnails.paste";

/** Copied metadata and the paste options; both survive filter and tab changes (per browser). */
export function useMetadataClipboard() {
  const [copied, setCopied] = useState<MetadataClipboard | null>(() =>
    loadValue<MetadataClipboard | null>(CLIPBOARD_KEY, null),
  );
  const [pasteOptions, setPasteOptions] = useState<PasteOptions>(() => ({
    ...DEFAULT_PASTE,
    ...loadValue<Partial<PasteOptions>>(OPTIONS_KEY, {}),
  }));

  /** Copy the metadata of `image`; returns the snapshot. */
  const copy = useCallback((image: CatalogImage): MetadataClipboard => {
    const snapshot: MetadataClipboard = {
      sourceId: image.id,
      filename: image.filename,
      rating: image.rating,
      rejected: image.rejected,
      color_labels: image.color_labels,
      tags: image.tags,
      texts: {
        title: image.title,
        description: image.description,
        creator: image.creator,
        publisher: image.publisher,
        rights: image.rights,
        notes: image.notes,
      },
    };
    setCopied(snapshot);
    save(CLIPBOARD_KEY, snapshot);
    return snapshot;
  }, []);

  const changePasteOptions = useCallback((options: PasteOptions) => {
    setPasteOptions(options);
    save(OPTIONS_KEY, options);
  }, []);

  return { copied, copy, pasteOptions, changePasteOptions };
}
