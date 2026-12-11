import { useEffect, useState } from "react";

const SEARCH_DELAY_MS = 400;

interface SearchProps {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  label: string;
  title?: string;
  className?: string;
}

/** Text filter that follows the input with a delay (every change reloads the images). */
export function SearchInput({ value, onChange, placeholder, label, title, className = "w-44" }: SearchProps) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  useEffect(() => {
    if (text === value) return;
    const timer = setTimeout(() => onChange(text), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [text, value, onChange]);
  return (
    <input
      value={text}
      onChange={(e) => setText(e.target.value)}
      placeholder={placeholder}
      aria-label={label}
      title={title}
      className={`${className} rounded-md border bg-neutral-950 px-2 py-1 text-xs outline-none focus:border-sky-500 ${text.trim() ? "border-sky-600" : "border-neutral-700"}`}
    />
  );
}
