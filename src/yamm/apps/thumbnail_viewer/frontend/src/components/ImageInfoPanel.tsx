import { formatBytes, formatClock, formatDimensions } from "@yamm/ui";
import { useState, type FormEvent } from "react";
import { cameraLine } from "../camera";
import { DAMAGE_HINT, describeDamage } from "../damage";
import { windowsPath } from "../paths";
import { conversionText, needsConversion } from "../playback";
import type { CatalogImage, ImageEdit, Tag } from "../types";
import { describeOriginal } from "../upscaled";
import { LocationLine } from "./LocationLine";
import { MetaControls } from "./MetaControls";
import { PromptPanel } from "./PromptPanel";
import { CopyButton } from "./PromptParts";
import { useFeature } from "../catalog";

interface Props {
  image: CatalogImage;
  /** All tags of the catalog (suggestions for the tag input). */
  tags: Tag[];
  busy: boolean;
  onEdit: (change: ImageEdit) => void;
  onAddTag: (path: string) => void;
  onRemoveTag: (path: string) => void;
  onSimilar: (image: CatalogImage) => void;
  onEditFields: (image: CatalogImage) => void;
  onShowPromptImages: (hash: string, label: string) => void;
  /** Converted prompts of the image were added or discarded. */
  onPromptSuggestionsChanged?: () => void;
  /** Show the original again (only for images showing their upscaled file). */
  onRestoreOriginal?: (image: CatalogImage) => void;
  /** "Begleitbild lösen": the JPEG of a RAW+JPEG pair becomes an entry of its own. */
  onDetachCompanion?: (image: CatalogImage) => void;
}

const dateTimeFormat = new Intl.DateTimeFormat("de-DE", { dateStyle: "medium", timeStyle: "short" });

const heading = "text-xs font-semibold tracking-wider text-neutral-500 uppercase";

/**
 * Side panel of the lightbox: reject, rating, color labels and tags (editable), then
 * actions, image data, descriptive fields and the prompt.
 */
export function ImageInfoPanel({
  image,
  tags,
  busy,
  onEdit,
  onAddTag,
  onRemoveTag,
  onSimilar,
  onEditFields,
  onShowPromptImages,
  onPromptSuggestionsChanged,
  onRestoreOriginal,
  onDetachCompanion,
}: Props) {
  // the catalog type may offer no prompts (they stay stored)
  const prompts = useFeature("prompts");
  // the position is shown in catalog types with the map (it stays stored in the others)
  const gps = useFeature("gps");
  const [input, setInput] = useState("");
  const winPath = windowsPath(image.path);
  const camera = cameraLine(image);
  const damage = describeDamage(image);
  const trimmed = input.trim();

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!trimmed || busy) return;
    onAddTag(trimmed);
    setInput("");
  }

  return (
    <div className="flex flex-col gap-5 text-sm">
      {damage && (
        <p role="alert" className="rounded-md border border-amber-800 bg-amber-950/40 px-3 py-2 text-xs text-amber-100">
          <span className="font-medium">⚠ Datei {damage.label}.</span> {damage.text}
          <span className="mt-1 block text-amber-200/70">{DAMAGE_HINT}</span>
        </p>
      )}
      <section aria-label="Bewertung">
        <MetaControls selected={[image]} busy={busy} onEdit={onEdit} />
      </section>

      <section aria-label="Tags" className="flex flex-col gap-2">
        <h3 className={heading}>Tags</h3>
        {image.tags.length > 0 ? (
          <div className="flex flex-wrap gap-1.5">
            {image.tags.map((tag) => {
              const own = image.user_tags.includes(tag);
              return (
                <span
                  key={tag}
                  className={`flex items-center gap-1 rounded-full px-2 py-0.5 text-xs ${own ? "bg-emerald-800/70 text-emerald-50" : "bg-neutral-800 text-neutral-200"}`}
                  title={image.name_tags.includes(tag) ? `${tag} (aus Datei- oder Ordnername)` : own ? tag : `${tag} (aus dem Darktable-Import)`}
                >
                  {tag.replaceAll("|", " › ")}
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onRemoveTag(tag)}
                    className="opacity-60 hover:opacity-100"
                    aria-label={`${tag} entfernen`}
                  >
                    ✕
                  </button>
                </span>
              );
            })}
          </div>
        ) : (
          <p className="text-xs text-neutral-500">Noch keine Tags.</p>
        )}
        <form onSubmit={submit} className="flex gap-2">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            list="yamm-lightbox-tags"
            placeholder="Tag vergeben, z. B. Urlaub|2025"
            className="min-w-0 flex-1 rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 outline-none focus:border-sky-500"
            aria-label="Tag hinzufügen"
          />
          <datalist id="yamm-lightbox-tags">
            {tags.map((t) => (
              <option key={t.id} value={t.path} />
            ))}
          </datalist>
          <button
            type="submit"
            disabled={!trimmed || busy}
            className="rounded-md bg-sky-600 px-3 py-1 font-medium text-white hover:bg-sky-500 disabled:bg-neutral-700 disabled:text-neutral-400"
          >
            Vergeben
          </button>
        </form>
      </section>

      <section aria-label="Aktionen" className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => onSimilar(image)}
          className="rounded-md border border-emerald-800 px-2 py-0.5 text-xs text-emerald-200 hover:bg-emerald-900/50"
        >
          ≈ Ähnliche Bilder
        </button>
        <button
          type="button"
          onClick={() => onEditFields(image)}
          className="rounded-md border border-neutral-700 px-2 py-0.5 text-xs text-neutral-200 hover:bg-neutral-800"
        >
          ✎ Felder bearbeiten
        </button>
        {image.original && onRestoreOriginal && (
          <button
            type="button"
            onClick={() => onRestoreOriginal(image)}
            className="rounded-md border border-violet-800 px-2 py-0.5 text-xs text-violet-200 hover:bg-violet-900/50"
          >
            ↶ Original wiederherstellen
          </button>
        )}
        {image.companion && onDetachCompanion && (
          <button
            type="button"
            onClick={() => onDetachCompanion(image)}
            title={`${image.companion.filename} wird ein eigener Eintrag mit einer Kopie von Bewertung, Tags und Feldern`}
            className="rounded-md border border-violet-800 px-2 py-0.5 text-xs text-violet-200 hover:bg-violet-900/50"
          >
            ⇹ Begleitbild lösen
          </button>
        )}
      </section>

      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
        <dt className="text-neutral-500">Größe</dt>
        <dd className="text-neutral-200">{formatDimensions(image.width, image.height)}</dd>
        {image.media_type !== "image" && (
          <>
            {image.duration != null && (
              <>
                <dt className="text-neutral-500">Laufzeit</dt>
                <dd className="text-neutral-200">{formatClock(image.duration)}</dd>
              </>
            )}
            {image.media_type === "video" && image.video_playback && (
              <>
                <dt className="text-neutral-500">Browser</dt>
                <dd
                  className={needsConversion(image) ? "text-amber-300" : "text-neutral-200"}
                  title={needsConversion(image) ? conversionText(image.video_playback) : undefined}
                >
                  {image.video_playback === "native" ? "spielt direkt ab" : image.video_playback === "remux" ? "nicht überall (umpacken)" : "nicht überall (umwandeln)"}
                </dd>
              </>
            )}
          </>
        )}
        {image.raw && image.companion ? (
          <>
            <dt className="text-neutral-500">Dateien</dt>
            <dd className="text-neutral-200" aria-label="Dateien des Paars">
              <div className="break-all">
                {image.filename}
                {image.file_size != null && <span className="text-neutral-400"> · {formatBytes(image.file_size)}</span>}
              </div>
              <div className="break-all">
                {image.companion.filename}
                {image.companion.size != null && (
                  <span className="text-neutral-400"> · {formatBytes(image.companion.size)}</span>
                )}
              </div>
            </dd>
          </>
        ) : (
          image.file_size != null && (
            <>
              <dt className="text-neutral-500">Dateigröße</dt>
              <dd className="text-neutral-200">{formatBytes(image.file_size)}</dd>
            </>
          )
        )}
        {image.old_name && (
          <>
            <dt className="text-neutral-500">Früher</dt>
            <dd className="break-all text-neutral-400" title="Dateiname vor dem Vereinheitlichen (auch im Dateinamen-Filter suchbar)">
              {image.old_name}
            </dd>
          </>
        )}
        {image.taken_at && (
          <>
            <dt className="text-neutral-500">Datum</dt>
            <dd className="text-neutral-200">{dateTimeFormat.format(new Date(image.taken_at))}</dd>
          </>
        )}
        {camera && (
          <>
            <dt className="text-neutral-500">Kamera</dt>
            <dd className="text-neutral-200" aria-label="Aufnahmedaten">
              {camera}
            </dd>
          </>
        )}
        {gps && image.location && <LocationLine location={image.location} />}
        <dt className="text-neutral-500">Ordner</dt>
        <dd className="flex flex-col items-start gap-1 text-neutral-300">
          <span className="break-all">{image.folder}</span>
          <span className="flex flex-wrap gap-1.5">
            <CopyButton text={image.path} label="Pfad kopieren" />
            {winPath && <CopyButton text={winPath} label="Windows-Pfad kopieren" />}
          </span>
        </dd>
        {image.original && (
          <>
            <dt className="text-neutral-500">Original</dt>
            <dd className="break-all text-violet-200" title={image.original.path}>
              ⤢ {describeOriginal(image.original)}
            </dd>
          </>
        )}
      </dl>

      {(image.title || image.description || image.creator || image.publisher || image.rights || image.notes) && (
        <section aria-label="Beschreibung" className="flex flex-col gap-1.5">
          {image.title && <p className="font-medium text-neutral-100">{image.title}</p>}
          {image.description && <p className="whitespace-pre-wrap text-neutral-300">{image.description}</p>}
          {(image.creator || image.publisher || image.rights || image.notes) && (
            <p className="flex flex-col gap-0.5 text-xs text-neutral-400">
              {image.creator && <span>Urheber: {image.creator}</span>}
              {image.publisher && <span>Herausgeber: {image.publisher}</span>}
              {image.rights && <span>Rechte: {image.rights}</span>}
              {image.notes && <span>Notizen: {image.notes}</span>}
            </p>
          )}
        </section>
      )}

      {image.prompt_id && prompts && <PromptPanel
          promptId={image.prompt_id}
          imageId={image.id}
          onShowImages={onShowPromptImages}
          onSuggestionsChanged={onPromptSuggestionsChanged}
        />}
    </div>
  );
}
