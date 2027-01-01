import { useEffect, useRef, useState } from "react";

const SEARCH_DELAY_MS = 400;

interface SearchProps {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  label: string;
  title?: string;
  className?: string;
  autoFocus?: boolean;
}

/** Text filter that follows the input with a delay (every change reloads the images). */
export function SearchInput({ value, onChange, placeholder, label, title, className = "w-44", autoFocus }: SearchProps) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  useEffect(() => {
    if (text === value) return;
    const timer = setTimeout(() => onChange(text), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [text, value, onChange]);
  /** Apply what was typed at once (Enter, or the field is left or replaced). */
  function apply() {
    if (text !== value) onChange(text);
  }
  const pending = useRef(apply);
  useEffect(() => {
    pending.current = apply;
  });
  useEffect(() => () => pending.current(), []);
  return (
    <input
      autoFocus={autoFocus}
      onBlur={apply}
      onKeyDown={(e) => e.key === "Enter" && apply()}
      value={text}
      onChange={(e) => setText(e.target.value)}
      placeholder={placeholder}
      aria-label={label}
      title={title}
      className={`rounded-md ${className} border bg-neutral-950 px-2 py-1 text-xs outline-none focus:border-sky-500 ${text.trim() ? "border-sky-600" : "border-neutral-700"}`}
    />
  );
}
