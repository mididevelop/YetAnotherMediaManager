import { useEffect, useRef, useState, type FormEvent } from "react";

/**
 * Questions inside the page instead of `window.confirm` / `window.prompt`: browsers can
 * suppress those ("keine weiteren Dialoge anzeigen") and then answer "Abbrechen" silently.
 * `confirmDialog` / `promptDialog` work like them but return a promise; `DialogHost`,
 * mounted once in the app, shows the questions one after another.
 */

interface Options {
  title?: string;
  /** label of the confirming button (default "OK") */
  confirmLabel?: string;
  /** a red confirming button, for deleting */
  danger?: boolean;
}

interface Question extends Options {
  message: string;
  /** set for a text question: the prefilled answer */
  defaultValue?: string;
  answer: (value: string | null) => void;
}

let ask: ((question: Question) => void) | null = null;

function open(question: Omit<Question, "answer">): Promise<string | null> {
  return new Promise((resolve) => {
    const full = { ...question, answer: resolve };
    if (ask) ask(full);
    else if (question.defaultValue !== undefined) resolve(window.prompt(question.message, question.defaultValue));
    else resolve(window.confirm(question.message) ? "" : null);
  });
}

/** Ask a yes/no question; resolves `true` when confirmed. */
export async function confirmDialog(message: string, options: Options = {}): Promise<boolean> {
  return (await open({ ...options, message })) !== null;
}

/** Ask for a text; resolves the trimmed answer, `null` when cancelled or empty. */
export async function promptDialog(
  message: string,
  options: Options & { defaultValue?: string } = {},
): Promise<string | null> {
  const answer = await open({ ...options, message, defaultValue: options.defaultValue ?? "" });
  return answer?.trim() || null;
}

/** Shows the questions of `confirmDialog` / `promptDialog` (mount once). */
export function DialogHost() {
  const [queue, setQueue] = useState<Question[]>([]);
  const question = queue[0];
  const [text, setText] = useState("");
  // the question whose default is in `text`: set while rendering, so the input never
  // shows up empty first (fast typing would end up next to the default)
  const [shown, setShown] = useState<Question | undefined>(undefined);
  if (question !== shown) {
    setShown(question);
    setText(question?.defaultValue ?? "");
  }
  const confirmButton = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    ask = (q) => setQueue((current) => [...current, q]);
    return () => {
      ask = null;
    };
  }, []);

  useEffect(() => {
    if (!question) return;
    // focus after the dialog is shown: Enter confirms, Escape cancels
    requestAnimationFrame(() => {
      if (question.defaultValue !== undefined) input.current?.select();
      else confirmButton.current?.focus();
    });
  }, [question]);

  useEffect(() => {
    if (!question) return;
    function onKey(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      close(null);
    }
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  });

  if (!question) return null;

  function close(value: string | null) {
    question.answer(value);
    setQueue((current) => current.slice(1));
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    close(question.defaultValue !== undefined ? text : "");
  }

  const title = question.title ?? (question.defaultValue !== undefined ? "Eingabe" : "Bitte bestätigen");
  return (
    <div
      className="fixed inset-0 z-[90] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={() => close(null)}
      role="alertdialog"
      aria-modal="true"
      aria-label={title}
    >
      <form
        onSubmit={submit}
        onClick={(e) => e.stopPropagation()}
        className="flex w-full max-w-md flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">{title}</h2>
        <p className="whitespace-pre-line text-neutral-300">{question.message}</p>
        {question.defaultValue !== undefined && (
          <input
            ref={input}
            value={text}
            onChange={(e) => setText(e.target.value)}
            aria-label={title}
            className="rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1.5 outline-none focus:border-sky-500"
          />
        )}
        <div className="mt-1 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => close(null)}
            className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800"
          >
            Abbrechen
          </button>
          <button
            ref={confirmButton}
            type="submit"
            className={`rounded-md px-3 py-1.5 font-medium text-white ${question.danger ? "bg-red-700 hover:bg-red-600" : "bg-sky-700 hover:bg-sky-600"}`}
          >
            {question.confirmLabel ?? "OK"}
          </button>
        </div>
      </form>
    </div>
  );
}
