import type { ReactNode } from "react";

interface Props {
  sidebar: ReactNode;
  children: ReactNode;
}

/** Full-height two-column layout: fixed-width sidebar on the left, scrolling content. */
export function SidebarLayout({ sidebar, children }: Props) {
  return (
    <div className="flex h-screen bg-neutral-950 text-neutral-100">
      <aside className="flex w-72 shrink-0 flex-col border-r border-neutral-800 bg-neutral-900">
        {sidebar}
      </aside>
      <div className="min-w-0 flex-1 overflow-y-auto">{children}</div>
    </div>
  );
}
