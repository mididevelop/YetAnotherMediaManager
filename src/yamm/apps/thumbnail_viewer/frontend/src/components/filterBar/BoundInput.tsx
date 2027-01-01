import { useEffect, useState } from "react";

/** A bound of a range: typed freely, applied on Enter or when leaving the field. */
export function BoundInput({
  value,
  shown,
  parse,
  placeholder,
  label,
  text: free = false,
  onChange,
}: {
  value: number | null;
  /** `value` as it stands in the field (empty: open) */
  shown: string;
  /** Read what was typed (`null`: not readable, the old bound stays). */
  parse: (text: string) => number | null;
  placeholder: string;
  label: string;
  /** More than a number can be typed (`1/250`, `500 KB`). */
  text?: boolean;
  onChange: (value: number | null) => void;
}) {
  const [text, setText] = useState(shown);
  useEffect(() => setText(shown), [shown]);

  function apply() {
    if (text === shown) return; // untouched: `shown` may be rounded
    const parsed = parse(text);
    if (!text.trim()) {
      if (value !== null) onChange(null);
    } else if (parsed === null || parsed === value) {
      setText(shown);
    } else {
      onChange(parsed);
    }
  }

  return (
    <input
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={apply}
      onKeyDown={(e) => e.key === "Enter" && apply()}
      placeholder={placeholder}
      aria-label={label}
      inputMode={free ? "text" : "decimal"}
      className={`w-full min-w-0 rounded-md border bg-neutral-950 px-1.5 py-0.5 text-xs text-neutral-200 ${value !== null ? "border-sky-600" : "border-neutral-700"}`}
    />
  );
}
