/** The last part of a path: the folder or file name. */
export const baseName = (path: string) => path.split("/").filter(Boolean).pop() ?? path;

/** The Windows form of a path on a drive mounted into WSL (`/mnt/f/a` → `F:\a`), otherwise `null`. */
export function windowsPath(path: string): string | null {
  const match = /^\/mnt\/([a-z])(\/.*)?$/.exec(path);
  return match ? `${match[1].toUpperCase()}:${(match[2] ?? "/").replaceAll("/", "\\")}` : null;
}
