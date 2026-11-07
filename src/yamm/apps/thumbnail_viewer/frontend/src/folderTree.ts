import type { CatalogFolder } from "./types";

/** A folder of the catalog with its sub-folders (a node stands for a chain of single-child folders). */
export interface FolderNode {
  /** full path (the deepest folder of a collapsed chain) */
  path: string;
  /** what the row shows: the folder name, or `a/b` for a collapsed chain */
  label: string;
  /** catalog images directly in this folder */
  images: number;
  /** catalog images in this folder and below */
  total: number;
  children: FolderNode[];
}

interface Raw {
  name: string;
  path: string;
  images: number;
  children: Map<string, Raw>;
}

const newRaw = (name: string, path: string): Raw => ({ name, path, images: 0, children: new Map() });

function finish(raw: Raw): FolderNode {
  let node = raw;
  let label = raw.name;
  // a folder without images of its own and a single sub-folder is merged with it
  while (node.images === 0 && node.children.size === 1) {
    const [only] = node.children.values();
    label = `${label}/${only.name}`;
    node = only;
  }
  const children = [...node.children.values()]
    .map(finish)
    .sort((a, b) => a.label.localeCompare(b.label, "de", { numeric: true, sensitivity: "base" }));
  return {
    path: node.path,
    label,
    images: node.images,
    total: node.images + children.reduce((n, c) => n + c.total, 0),
    children,
  };
}

/**
 * The folders as Explorer shows them: the parent folders on top, their sub-folders below
 * once opened. The part all folders share is dropped, so the roots are where they differ.
 */
export function buildFolderTree(folders: CatalogFolder[]): FolderNode[] {
  const root = newRaw("", "");
  for (const { folder, images } of folders) {
    let node = root;
    let path = "";
    for (const name of folder.split("/").filter(Boolean)) {
      path += `/${name}`;
      let child = node.children.get(name);
      if (!child) {
        child = newRaw(name, path);
        node.children.set(name, child);
      }
      node = child;
    }
    node.images += images;
  }
  // descend through the shared prefix
  let top = root;
  while (top.images === 0 && top.children.size === 1) [top] = top.children.values();
  if (top.images > 0 || top.children.size === 0) return top === root ? [] : [finish(top)];
  return [...top.children.values()]
    .map(finish)
    .sort((a, b) => a.label.localeCompare(b.label, "de", { numeric: true, sensitivity: "base" }));
}

/** Paths of the nodes above `path` (they have to be open to show it). */
export function ancestorPaths(nodes: FolderNode[], path: string | null): string[] {
  if (!path) return [];
  const found: string[] = [];
  const walk = (list: FolderNode[]): boolean =>
    list.some((node) => {
      if (node.path === path) return true;
      if (!path.startsWith(`${node.path}/`)) return false;
      found.push(node.path);
      return walk(node.children);
    });
  walk(nodes);
  return found;
}
