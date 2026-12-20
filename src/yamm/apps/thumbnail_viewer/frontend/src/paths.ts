/** The last part of a path: the folder or file name. */
export const baseName = (path: string) => path.split("/").filter(Boolean).pop() ?? path;
