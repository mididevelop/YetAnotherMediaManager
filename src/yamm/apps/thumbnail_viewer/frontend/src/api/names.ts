/** Names in paths and the tags they give (the tab "Namen"). */

import { request } from "@yamm/ui";
import type { CatalogJob, CatalogNames, NameExample, NameKind, NameLevel, NamePatch } from "../types";

const post = (body: unknown) => ({ method: "POST", body: JSON.stringify(body) });

export const namesApi = {
  list: () => request<CatalogNames>("/api/names"),
  /** Replace the rules saying what the folders are named after. */
  setRules: (rules: { dir: string; levels: NameLevel[] }[]) =>
    request<CatalogNames>("/api/names/rules", { method: "PUT", body: JSON.stringify({ rules }) }),
  /** Look for new names and give the tags of the approved ones (in the background). */
  scan: () => request<CatalogJob>("/api/names/scan", { method: "POST" }),
  add: (name: { kind: NameKind; label: string; series_id?: number; state: "proposed" | "ignored" }) =>
    request<CatalogNames>("/api/names", post(name)),
  approve: (ids: number[]) => request<CatalogNames>("/api/names/approve", post({ ids })),
  ignore: (ids: number[]) => request<{ removed: number }>("/api/names/ignore", post({ ids })),
  reset: (ids: number[]) => request<{ removed: number }>("/api/names/reset", post({ ids })),
  /** Drop proposed and ignored names; the next search proposes those it still finds. */
  forget: (ids: number[]) => request<{ forgotten: number }>("/api/names/forget", post({ ids })),
  change: (id: number, patch: NamePatch) =>
    request<CatalogNames>(`/api/names/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  merge: (id: number, into: number) => request<CatalogNames>(`/api/names/${id}/merge`, post({ into })),
  examples: (id: number) => request<NameExample[]>(`/api/names/${id}/examples`),
};
