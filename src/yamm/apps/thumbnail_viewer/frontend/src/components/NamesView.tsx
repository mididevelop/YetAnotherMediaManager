import { formatCount } from "@yamm/ui";
import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { namesApi } from "../api";
import { useJob } from "../hooks/useJob";
import { doubt, KIND_LABELS, selectNames, STATE_LABELS, type NameQuery } from "../names";
import type { CatalogJob, CatalogName, CatalogNames, NameKind, NameState } from "../types";
import { confirmDialog, promptDialog } from "./Dialogs";
import { NameDetails } from "./NameDetails";
import { NameRules } from "./NameRules";

interface Props {
  /** Images got or lost tags (the tag tree and the images changed). */
  onTagged: () => void;
  /** Show the images of a tag in the catalog. */
  onShowTag: (tag: string) => void;
  /** the list shown first (e.g. from the tab "Artists") */
  initialQuery?: Partial<NameQuery>;
}

const button = "rounded-md border px-3 py-1.5 text-sm disabled:opacity-50";

/** Names of artists, series and characters in paths: approve them to give their tags. */
export function NamesView({ onTagged, onShowTag, initialQuery }: Props) {
  const [data, setData] = useState<CatalogNames | null>(null);
  const [query, setQuery] = useState<NameQuery>(() => ({ state: "proposed", kind: "", text: "", check: false, ...initialQuery }));
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set());
  const [open, setOpen] = useState<number | null>(null);
  const [rulesOpen, setRulesOpen] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    () =>
      namesApi
        .list()
        .then(setData)
        .catch((e: Error) => setError(e.message)),
    [],
  );
  useEffect(() => void load(), [load]);

  const done = useCallback(
    (_: CatalogJob) => {
      void load();
      onTagged();
    },
    [load, onTagged],
  );
  const scan = useJob("names", done);

  const names = useMemo(() => data?.names ?? [], [data]);
  const shown = useMemo(() => selectNames(names, query), [names, query]);
  const chosen = shown.filter((n) => selected.has(n.id));
  const clear = shown.filter((n) => doubt(n) === null);
  const count = (state: NameState) => names.filter((n) => n.state === state).length;
  const showRules = rulesOpen ?? (data !== null && data.rules.length === 0);

  function ask(patch: Partial<NameQuery>) {
    setQuery({ ...query, ...patch });
    setSelected(new Set());
    setOpen(null);
  }

  /** Run a change, then count and tag anew in the background. */
  async function run(work: () => Promise<CatalogNames | { removed: number } | { forgotten: number }>) {
    setBusy(true);
    setError(null);
    try {
      const result = await work();
      if ("names" in result) setData(result);
      else await load();
      setSelected(new Set());
      scan.start(() => namesApi.scan());
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function approve() {
    const ids = chosen.map((n) => n.id);
    const over = chosen.filter((n) => n.takes_over);
    if (
      over.length > 0 &&
      !(await confirmDialog(
        `Vorhandene Tags gehen in den Artist-Tags auf: ${over.map((n) => `„${n.takes_over}“ → „${n.tag}“`).join(", ")}. ` +
          "Die Bilder behalten den Tag unter seinem neuen Namen. Das lässt sich nicht automatisch zurücknehmen.",
        { title: "Tags zusammenführen", confirmLabel: "Freigeben" },
      ))
    )
      return;
    await run(() => namesApi.approve(ids));
  }

  async function setAside(action: "ignore" | "reset") {
    const ids = chosen.map((n) => n.id);
    const images = chosen.filter((n) => n.state === "approved").reduce((sum, n) => sum + n.images, 0);
    if (
      images > 0 &&
      !(await confirmDialog(
        `Die automatisch vergebenen Tags von ${formatCount(ids.length)} Namen werden von den Bildern entfernt (bis zu ${formatCount(images)}). ` +
          "Von Hand vergebene Tags bleiben.",
        { title: "Automatische Tags entfernen", confirmLabel: "Entfernen" },
      ))
    )
      return;
    await run(() => namesApi[action](ids));
  }

  async function addIgnored() {
    const label = await promptDialog(
      "Ein ignorierter Name hält kürzere Namen fern: Mit „autodesk maya“ zählt „maya“ darin nicht mehr.",
      { title: "Namen ignorieren", confirmLabel: "Ignorieren" },
    );
    if (label?.trim()) await run(() => namesApi.add({ kind: "other", label: label.trim(), state: "ignored" }));
  }

  function toggle(id: number) {
    const next = new Set(selected);
    if (!next.delete(id)) next.add(id);
    setSelected(next);
  }

  const result = scan.job?.result;
  const finished = scan.job?.status === "done" && result;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <h2 className="text-base font-semibold text-neutral-100">Namen</h2>
        <span className="text-neutral-400">
          {data ? "Artists, Serien und Personen aus Datei- und Ordnernamen werden zu Tags" : "Lädt …"}
        </span>
        <button
          type="button"
          onClick={() => setRulesOpen(!showRules)}
          aria-expanded={showRules}
          className={`${button} ml-auto border-neutral-700 text-neutral-200 hover:bg-neutral-800`}
        >
          Ordnerregeln ({formatCount(data?.rules.length ?? 0)})
        </button>
        <button
          type="button"
          disabled={busy || scan.running}
          onClick={() => scan.start(() => namesApi.scan())}
          title="Neue Namen suchen, alle zählen und die Tags der freigegebenen vergeben"
          className={`${button} border-indigo-700 text-indigo-100 hover:bg-indigo-900/50`}
        >
          {scan.running ? "Sucht …" : "Namen suchen"}
        </button>
      </div>
      {data && showRules && (
        <NameRules
          key={JSON.stringify([data.rules, data.suggested_rules])}
          rules={data.rules}
          suggested={data.suggested_rules}
          busy={busy || scan.running}
          onSave={(rules) => void run(() => namesApi.setRules(rules)).then((ok) => ok && setRulesOpen(false))}
        />
      )}
      {(error ?? scan.error) && (
        <p role="alert" className="rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">
          {error ?? scan.error}
        </p>
      )}
      {scan.running ? (
        <p role="status" className="rounded-lg border border-indigo-900 bg-indigo-950/40 px-4 py-2 text-sm text-indigo-100">
          Sucht Namen und vergibt Tags …
        </p>
      ) : (
        finished && (
          <p role="status" className="text-xs text-neutral-400">
            Letzter Lauf: {formatCount(Number(result.images ?? 0))} Bilder, {formatCount(Number(result.proposed ?? 0))} neue Namen,{" "}
            {formatCount(Number(result.assigned ?? 0))} Tags an {formatCount(Number(result.tagged ?? 0))} Bilder vergeben
          </p>
        )
      )}
      {names.length > 0 && (
        <>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            {(Object.keys(STATE_LABELS) as NameState[]).map((state) => (
              <button
                key={state}
                type="button"
                aria-pressed={query.state === state}
                onClick={() => ask({ state, check: false })}
                className={`rounded-md px-3 py-1 ${query.state === state ? "bg-sky-600/30 text-white ring-1 ring-sky-500/60" : "text-neutral-400 hover:bg-neutral-800"}`}
              >
                {STATE_LABELS[state]} ({formatCount(count(state))})
              </button>
            ))}
            <select
              value={query.kind}
              onChange={(e) => ask({ kind: e.target.value as NameKind | "" })}
              aria-label="Art"
              className="rounded-md border border-neutral-700 bg-neutral-900 px-2 py-1 text-neutral-100"
            >
              <option value="">Alle Arten</option>
              {Object.entries(KIND_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
            <input
              type="search"
              value={query.text}
              onChange={(e) => ask({ text: e.target.value })}
              placeholder="Name oder Tag"
              aria-label="Namen filtern"
              className="rounded-md border border-neutral-700 bg-neutral-900 px-2 py-1 text-neutral-100"
            />
            {query.state === "proposed" && (
              <label className="flex items-center gap-1.5 text-neutral-300" title="Namen, die man sich vor dem Freigeben ansehen sollte">
                <input type="checkbox" checked={query.check} onChange={(e) => ask({ check: e.target.checked })} />
                nur zu prüfen ({formatCount(names.filter((n) => doubt(n) !== null).length)})
              </label>
            )}
            {query.state === "ignored" && (
              <button type="button" disabled={busy} onClick={() => void addIgnored()} className="px-2 text-neutral-300 hover:text-white">
                + Namen ignorieren …
              </button>
            )}
          </div>
          <div className="sticky top-0 z-10 flex flex-wrap items-center gap-2 bg-neutral-950/90 py-1 text-sm">
            {query.state === "proposed" && clear.length > 0 && (
              <button
                type="button"
                onClick={() => setSelected(new Set(clear.map((n) => n.id)))}
                className={`${button} border-neutral-700 text-neutral-200 hover:bg-neutral-800`}
                title="Alle angezeigten Namen auswählen, die keine Prüfung brauchen"
              >
                Eindeutige auswählen ({formatCount(clear.length)})
              </button>
            )}
            <button
              type="button"
              disabled={shown.length === 0}
              onClick={() => setSelected(chosen.length === shown.length ? new Set() : new Set(shown.map((n) => n.id)))}
              className={`${button} border-neutral-700 text-neutral-200 hover:bg-neutral-800`}
            >
              {chosen.length > 0 && chosen.length === shown.length ? "Keine" : `Alle (${formatCount(shown.length)})`}
            </button>
            {query.state !== "approved" && (
              <button
                type="button"
                disabled={busy || chosen.length === 0}
                onClick={() => void approve()}
                className={`${button} border-emerald-700 text-emerald-100 hover:bg-emerald-900/50`}
              >
                ✓ Freigeben ({formatCount(chosen.length)})
              </button>
            )}
            {query.state !== "proposed" && (
              <button
                type="button"
                disabled={busy || chosen.length === 0}
                onClick={() => void setAside("reset")}
                title="Wieder nur vorschlagen; automatisch vergebene Tags werden entfernt"
                className={`${button} border-amber-700 text-amber-100 hover:bg-amber-900/50`}
              >
                ↶ Zurücknehmen ({formatCount(chosen.length)})
              </button>
            )}
            {query.state !== "ignored" && (
              <button
                type="button"
                disabled={busy || chosen.length === 0}
                onClick={() => void setAside("ignore")}
                title="Nie wieder vorschlagen; automatisch vergebene Tags werden entfernt"
                className={`${button} border-neutral-700 text-neutral-200 hover:bg-neutral-800`}
              >
                Ignorieren ({formatCount(chosen.length)})
              </button>
            )}
            {query.state !== "approved" && (
              <button
                type="button"
                disabled={busy || chosen.length === 0}
                onClick={() => void run(() => namesApi.forget(chosen.map((n) => n.id)))}
                title="Aus der Liste nehmen, z. B. nach einer falschen Ordnerregel. Was die Regeln und Tags noch ergeben, wird neu vorgeschlagen."
                className={`${button} border-neutral-700 text-neutral-200 hover:bg-neutral-800`}
              >
                Vergessen ({formatCount(chosen.length)})
              </button>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm" aria-label="Namen">
              <thead className="text-xs text-neutral-500">
                <tr>
                  <th className="w-8 p-2" />
                  <th className="p-2">Name</th>
                  <th className="p-2">Art</th>
                  <th className="p-2">Tag</th>
                  <th className="p-2 text-right" title="Bilder, für die der Name zählt">Bilder</th>
                  <th className="p-2 text-right" title="davon außerhalb des eigenen Ordners">anderswo</th>
                  <th className="p-2 text-right" title="Bilder, in deren Pfad er vorkommt, aber nicht zählt">unsicher</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((name) => (
                  <Row
                    key={name.id}
                    name={name}
                    selected={selected.has(name.id)}
                    open={open === name.id}
                    onToggle={() => toggle(name.id)}
                    onOpen={() => setOpen(open === name.id ? null : name.id)}
                    onShowTag={onShowTag}
                  >
                    <NameDetails
                      key={JSON.stringify(name)}
                      name={name}
                      names={names}
                      busy={busy}
                      onChange={(patch) => void run(() => namesApi.change(name.id, patch))}
                      onMerge={(into) => void run(() => namesApi.merge(name.id, into.id))}
                    />
                  </Row>
                ))}
              </tbody>
            </table>
            {shown.length === 0 && <p className="p-2 text-sm text-neutral-500">Keine Namen.</p>}
          </div>
        </>
      )}
    </div>
  );
}

function Row({
  name,
  selected,
  open,
  onToggle,
  onOpen,
  onShowTag,
  children,
}: {
  name: CatalogName;
  selected: boolean;
  open: boolean;
  onToggle: () => void;
  onOpen: () => void;
  onShowTag: (tag: string) => void;
  children: React.ReactNode;
}) {
  const reason = doubt(name);
  const path = name.tag.replaceAll("|", " › ");
  return (
    <Fragment>
      <tr className={`border-t border-neutral-800 ${selected ? "bg-sky-950/40" : "hover:bg-neutral-900"}`}>
        <td className="p-2">
          <input type="checkbox" checked={selected} onChange={onToggle} aria-label={`${name.label} auswählen`} />
        </td>
        <td className="p-2">
          <button type="button" onClick={onOpen} aria-expanded={open} className="text-left text-neutral-100 hover:text-sky-300" title="Bearbeiten und Beispiele zeigen">
            {open ? "▾" : "▸"} {name.label}
          </button>
          {name.spellings.length > 0 && <span className="ml-2 text-xs text-neutral-500">{name.spellings.join(", ")}</span>}
          {reason && <span className="ml-2 text-xs text-amber-300">⚠ {reason}</span>}
        </td>
        <td className="p-2 text-neutral-400">{KIND_LABELS[name.kind]}</td>
        <td className="p-2 text-neutral-300">
          {name.state === "approved" ? (
            <button type="button" onClick={() => onShowTag(name.tag)} className="text-left hover:text-sky-300" title="Bilder im Katalog zeigen">
              {path}
            </button>
          ) : (
            path
          )}
          {!name.tag_exists && <span className="ml-2 text-xs text-sky-400">neu</span>}
        </td>
        <td className="p-2 text-right tabular-nums">{formatCount(name.images)}</td>
        <td className="p-2 text-right tabular-nums text-neutral-400">{formatCount(name.elsewhere)}</td>
        <td className="p-2 text-right tabular-nums text-neutral-400">{formatCount(name.unsure)}</td>
      </tr>
      {open && (
        <tr>
          <td colSpan={7} className="p-0">
            {children}
          </td>
        </tr>
      )}
    </Fragment>
  );
}
