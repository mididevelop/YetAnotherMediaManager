import { formatCount } from "@yamm/ui";
import { useCallback, useEffect, useState } from "react";
import { catalogThumbnailUrl, searchApi } from "../api";
import { describe } from "../filters";
import { useTopicNames } from "../hooks/useTopicNames";
import { needsName, TOPIC_BASES, topicFilter, usableAsBasis, type TopicBasis } from "../topics.ts";
import type { Filters, Topic, Topics } from "../types";
import { promptDialog } from "./Dialogs";
import { TopicNamesBanner, TopicSuggestions } from "./TopicNames";

interface Props {
  /** The catalog filter (a possible basis of the topics). */
  filters: Filters;
  /** Open the topic in the catalog. */
  onOpen: (topic: { id: number; name: string }) => void;
  /** Images got a tag (the tag tree changed). */
  onTagged: () => void;
}


/** Overview of the topics: clusters of images with alike content, found from their vectors. */
export function TopicsView({ filters, onOpen, onTagged }: Props) {
  const [topics, setTopics] = useState<Topics | null>(null);
  const [count, setCount] = useState("");
  const [basis, setBasis] = useState<TopicBasis>("all");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(() => {
    searchApi
      .topics()
      .then(setTopics)
      .catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  const naming = useTopicNames(load, setError);

  async function rebuild() {
    setBusy(true);
    setError(null);
    try {
      setTopics(await searchApi.rebuildTopics(count.trim() ? Number(count) : null, topicFilter(basis, filters)));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** Put a changed topic into the list. */
  function replace(changed: Topic) {
    setTopics((current) =>
      current && { ...current, clusters: current.clusters.map((t) => (t.id === changed.id ? changed : t)) },
    );
  }

  async function adopt(topic: Topic, name: string) {
    setError(null);
    try {
      replace(await searchApi.renameTopic(topic.id, name));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function discard(topic: Topic) {
    setError(null);
    try {
      await searchApi.discardTopicNames(topic.id);
      replace({ ...topic, suggestions: [] });
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function adoptAll() {
    setError(null);
    try {
      setTopics(await searchApi.adoptTopicNames());
    } catch (e) {
      setError((e as Error).message);
    }
  }

  /** Rename `topic`; `automatic`: name it from the tags of its images again. */
  async function rename(topic: Topic, automatic = false) {
    let name = "";
    if (!automatic) {
      const answer = await promptDialog(
        "Neuer Name des Themas. Eine Neuberechnung behält ihn für das Thema mit größtenteils denselben Bildern.",
        { title: "Thema umbenennen", defaultValue: topic.name, confirmLabel: "Umbenennen" },
      );
      if (answer === null || answer === topic.name) return;
      name = answer;
    }
    setError(null);
    try {
      replace(await searchApi.renameTopic(topic.id, name));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function tag(topic: Topic) {
    const path = await promptDialog(
      `Allen ${formatCount(topic.size)} Bildern des Themas ein Stichwort geben (Ebenen mit „|“ trennen, wird bei Bedarf angelegt). Anders als das Thema bleibt es bei einer Neuberechnung erhalten.`,
      { title: "Thema als Stichwort", defaultValue: `Thema|${topic.name.replaceAll("|", "/")}`, confirmLabel: "Stichwort vergeben" },
    );
    if (path === null) return;
    setError(null);
    setNotice(null);
    try {
      const result = await searchApi.tagTopic(topic.id, path);
      setNotice(`„${result.path}“ an ${formatCount(result.added)} Bild(er) vergeben (${formatCount(topic.size - result.added)} hatten es schon).`);
      onTagged();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const items: Topic[] = topics?.clusters ?? [];
  const grouped = items.reduce((sum, topic) => sum + topic.size, 0);
  const unnamed = items.filter(needsName).length;
  const suggested = items.filter((t) => t.suggestions.length > 0).length;
  const filterUsable = usableAsBasis(filters);
  const built = items[0]?.created_at ? new Date(items[0].created_at).toLocaleString("de-DE") : null;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <h2 className="text-base font-semibold text-neutral-100">Themen</h2>
        <span className="text-neutral-400">
          {topics ? `${formatCount(items.length)} Themen mit ${formatCount(grouped)} von ${formatCount(topics.analysed)} analysierten Bildern` : "Lädt …"}
          {built && ` · berechnet am ${built}`}
        </span>
        <label className="ml-auto flex items-center gap-2 text-xs text-neutral-400">
          Grundlage
          <select
            value={basis}
            onChange={(e) => setBasis(e.target.value as TopicBasis)}
            title={
              basis === "filter"
                ? `Nur die Bilder des Katalogfilters: ${describe(filters)}`
                : "Aus welchen Bildern die Themen gebildet werden (abgelehnte bleiben draußen)"
            }
            className="rounded-md border border-neutral-700 bg-neutral-900 px-2 py-1 text-neutral-100"
          >
            {TOPIC_BASES.map((b) => (
              <option key={b.value} value={b.value} disabled={b.value === "filter" && !filterUsable}>
                {b.label}
                {b.value === "filter" && !filterUsable && " (nicht bei Ähnlichkeitssuche)"}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-xs text-neutral-400">
          Anzahl
          <input
            type="number"
            min={2}
            max={200}
            value={count}
            onChange={(e) => setCount(e.target.value)}
            placeholder="automatisch"
            className="w-28 rounded-md border border-neutral-700 bg-neutral-900 px-2 py-1 text-neutral-100"
          />
        </label>
        <button
          type="button"
          disabled={busy || naming.active || (basis === "filter" && !filterUsable)}
          onClick={() => void rebuild()}
          title={
            naming.active
              ? "Gerade werden Namen vorgeschlagen; eine Neuberechnung würde die Themen ersetzen"
              : "Die analysierten Bilder nach ihrem Inhalt gruppieren; ersetzt die bisherigen Themen"
          }
          className="rounded-md border border-indigo-700 px-3 py-1.5 text-indigo-100 hover:bg-indigo-900/50 disabled:opacity-50"
        >
          {busy ? "Berechnet …" : items.length ? "Neu berechnen" : "Themen berechnen"}
        </button>
      </div>
      {((naming.available && unnamed > 0 && !naming.active) || suggested > 0) && (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          {naming.available && unnamed > 0 && !naming.active && (
            <button
              type="button"
              disabled={busy}
              onClick={() => naming.start(null)}
              title="Das Bildmodell sieht typische Bilder jedes Themas ohne Namen und schlägt Titel vor (im Hintergrund, auf dem Prozessor etwa eine Minute je Thema). Übernommen wird nur, was du anklickst."
              className="rounded-md border border-violet-700 px-3 py-1.5 text-violet-100 hover:bg-violet-900/50 disabled:opacity-50"
            >
              ✨ Namen vorschlagen ({formatCount(unnamed)})
            </button>
          )}
          {suggested > 0 && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void adoptAll()}
              title="Jedem Thema mit Vorschlägen den ersten als Namen geben"
              className="rounded-md border border-emerald-700 px-3 py-1.5 text-emerald-100 hover:bg-emerald-900/50 disabled:opacity-50"
            >
              ✓ Alle Vorschläge übernehmen ({formatCount(suggested)})
            </button>
          )}
        </div>
      )}
      {naming.job && (
        <TopicNamesBanner job={naming.job} onCancel={() => naming.job && naming.cancel(naming.job.id)} onDismiss={naming.dismiss} />
      )}
      {basis === "filter" && <p className="text-xs text-neutral-400">Katalogfilter: {describe(filters)}</p>}
      {notice && (
        <p className="rounded-lg border border-emerald-900 bg-emerald-950/60 px-4 py-2 text-sm text-emerald-200">{notice}</p>
      )}
      {error && <p className="rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">{error}</p>}
      {topics && items.length === 0 && !busy && (
        <p className="text-sm text-neutral-400">
          Noch keine Themen. „Themen berechnen“ gruppiert die für die Inhaltssuche analysierten Bilder; neue Bilder kommen
          erst bei der nächsten Berechnung dazu.
        </p>
      )}
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] gap-3">
        {items.map((topic) => (
          <li key={topic.id} className="group/topic relative">
            <button
              type="button"
              onClick={() => onOpen({ id: topic.id, name: topic.name })}
              className="group flex w-full flex-col overflow-hidden rounded-lg border border-neutral-800 bg-neutral-900 text-left hover:border-indigo-600"
              title="Die Bilder dieses Themas im Katalog zeigen"
            >
              {topic.cover_id !== null ? (
                <img src={catalogThumbnailUrl(topic.cover_id)} alt="" loading="lazy" className="aspect-square w-full bg-neutral-800 object-cover" />
              ) : (
                <span className="aspect-square w-full bg-neutral-800" />
              )}
              <span className="flex flex-col gap-0.5 p-2">
                <strong className="truncate text-sm text-neutral-100">{topic.name}</strong>
                <span className="text-xs text-neutral-400">{formatCount(topic.size)} Bilder</span>
              </span>
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void rename(topic)}
              title="Thema umbenennen"
              aria-label={`Thema „${topic.name}“ umbenennen`}
              className="absolute right-1.5 top-1.5 rounded-md bg-neutral-950/80 px-2 py-0.5 text-sm text-neutral-200 opacity-0 hover:text-white focus:opacity-100 group-hover/topic:opacity-100 disabled:opacity-0"
            >
              ✎
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void tag(topic)}
              title="Allen Bildern des Themas ein Stichwort geben"
              aria-label={`Bildern des Themas „${topic.name}“ ein Stichwort geben`}
              className="absolute left-1.5 top-1.5 rounded-md bg-neutral-950/80 px-2 py-0.5 text-sm text-neutral-200 opacity-0 hover:text-white focus:opacity-100 group-hover/topic:opacity-100 disabled:opacity-0"
            >
              🏷
            </button>
            <TopicSuggestions
              topic={topic}
              disabled={busy}
              onAdopt={(name) => void adopt(topic, name)}
              onDiscard={() => void discard(topic)}
            />
            {topic.renamed && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void rename(topic, true)}
                title="Wieder automatisch benennen (nach den Stichwörtern seiner Bilder)"
                aria-label={`Thema „${topic.name}“ wieder automatisch benennen`}
                className="absolute right-9 top-1.5 rounded-md bg-neutral-950/80 px-2 py-0.5 text-sm text-neutral-200 opacity-0 hover:text-white focus:opacity-100 group-hover/topic:opacity-100 disabled:opacity-0"
              >
                ↺
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
