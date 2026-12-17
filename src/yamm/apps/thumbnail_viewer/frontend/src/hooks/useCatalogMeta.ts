import { useCallback, useEffect, useState } from "react";
import { catalogApi } from "../api";
import { isArtistPath } from "../artists";
import { confirmDialog } from "../components/Dialogs";
import type { CatalogFolder, CatalogStats, Cameras, Tag } from "../types";

/** Tag tree, folders, counts and cameras of the catalog; `reload` fetches them again. */
export function useCatalogMeta(onError: (message: string) => void) {
  const [tags, setTags] = useState<Tag[]>([]);
  const [folders, setFolders] = useState<CatalogFolder[]>([]);
  const [stats, setStats] = useState<CatalogStats | null>(null);
  const [cameras, setCameras] = useState<Cameras | null>(null);

  const reload = useCallback(() => {
    Promise.all([catalogApi.tags(), catalogApi.folders(), catalogApi.stats(), catalogApi.cameras()])
      .then(([t, f, s, c]) => {
        setTags(t);
        setFolders(f);
        setStats(s);
        setCameras(c);
      })
      .catch((e: Error) => onError(e.message));
  }, [onError]);

  useEffect(reload, [reload]);

  return { tags, setTags, folders, stats, cameras, reload };
}

interface TagActionsOptions {
  tags: Tag[];
  setTags: (tags: Tag[]) => void;
  /** the wanted and excluded tag paths of the catalog filter, kept consistent with renames and deletions */
  filterTags: string[];
  excludedTags: string[];
  /** the artists of the filter (spec: artist-filter): they follow too, while they stay artists */
  filterArtists: string[];
  /** the works and characters of the filter (spec: serien-figuren) */
  filterWorks: string[];
  onFilterTags: (patch: { tags: string[]; excludeTags: string[]; artists: string[]; works: string[] }) => void;
  /** tags of images changed (tile labels must be reloaded) */
  onImagesChanged: () => void;
  onError: (message: string | null) => void;
}

/** Create, rename, delete and merge tags of the tag tree and edit their synonyms. */
export function useTagActions({
  tags,
  setTags,
  filterTags,
  excludedTags,
  filterArtists,
  filterWorks,
  onFilterTags,
  onImagesChanged,
  onError,
}: TagActionsOptions) {
  /** Run a tag mutation; on success replace the tree and keep the filter consistent. */
  async function mutate(action: () => Promise<Tag[]>, fixFilter?: (paths: string[]) => string[]) {
    try {
      onError(null);
      setTags(await action());
      if (fixFilter) {
        const next = fixFilter(filterTags);
        // a tag merged into a wanted one is no longer excluded
        const nextExcluded = fixFilter(excludedTags).filter((p) => !next.includes(p));
        const nextArtists = fixFilter(filterArtists).filter(isArtistPath);
        const nextWorks = fixFilter(filterWorks).filter((p) => !isArtistPath(p));
        const same = (a: string[], b: string[]) => a.join("\n") === b.join("\n");
        if (
          !same(next, filterTags) ||
          !same(nextExcluded, excludedTags) ||
          !same(nextArtists, filterArtists) ||
          !same(nextWorks, filterWorks)
        ) {
          onFilterTags({ tags: next, excludeTags: nextExcluded, artists: nextArtists, works: nextWorks });
        }
      }
      return true;
    } catch (e) {
      onError((e as Error).message);
      return false;
    }
  }

  const create = (path: string) => mutate(() => catalogApi.createTag(path));

  async function rename(tag: Tag, name: string) {
    const parent = tag.path.includes("|") ? tag.path.slice(0, tag.path.lastIndexOf("|") + 1) : "";
    const renamed = parent + name;
    const ok = await mutate(
      () => catalogApi.renameTag(tag.id, name),
      (paths) =>
        paths.map((p) => (p === tag.path || p.startsWith(`${tag.path}|`) ? renamed + p.slice(tag.path.length) : p)),
    );
    if (ok) onImagesChanged();
    return ok;
  }

  async function remove(tag: Tag) {
    const sub = tags.filter((t) => t.path.startsWith(`${tag.path}|`)).length;
    const msg = `Tag „${tag.path}“${sub ? ` mit ${sub} Unter-Tag(s)` : ""} löschen? Er wird von ${tag.total} Bild(ern) entfernt.`;
    if (!(await confirmDialog(msg, { title: "Tag löschen", confirmLabel: "Löschen", danger: true }))) return;
    const ok = await mutate(
      () => catalogApi.deleteTag(tag.id),
      (paths) => paths.filter((p) => p !== tag.path && !p.startsWith(`${tag.path}|`)),
    );
    if (ok) onImagesChanged();
  }

  const synonyms = (tag: Tag, words: string[]) => mutate(() => catalogApi.setSynonyms(tag.id, words));

  /** Merge `tag` into the tag with the path `into` (case-insensitive), after asking. */
  async function merge(tag: Tag, into: string) {
    const target = tags.find((t) => t.path.toLocaleLowerCase("de") === into.trim().toLocaleLowerCase("de"));
    if (!target) {
      onError(`Tag „${into}“ gibt es nicht.`);
      return false;
    }
    if (target.id === tag.id || target.path.startsWith(`${tag.path}|`)) {
      onError("Ein Tag kann nicht in sich selbst oder einen seiner Unter-Tags zusammengeführt werden.");
      return false;
    }
    const sub = tags.filter((t) => t.path.startsWith(`${tag.path}|`)).length;
    const msg =
      `„${tag.path}“ in „${target.path}“ zusammenführen? Seine ${tag.total} Bild(er)` +
      `${sub ? ` und ${sub} Unter-Tag(s)` : ""} kommen zu „${target.path}“; „${tag.name}“ wird ein Synonym davon.`;
    if (!(await confirmDialog(msg, { title: "Tags zusammenführen", confirmLabel: "Zusammenführen" }))) return false;
    const ok = await mutate(
      () => catalogApi.mergeTag(tag.id, target.id),
      (paths) => [
        ...new Set(
          paths.map((p) => (p === tag.path || p.startsWith(`${tag.path}|`) ? target.path + p.slice(tag.path.length) : p)),
        ),
      ],
    );
    if (ok) onImagesChanged();
    return ok;
  }

  return { create, rename, remove, synonyms, merge };
}
