"use client";
// Which feed the list shows, for someone who chose both. A segmented control
// above the list, not a dropdown in the sidebar: switching feeds is the
// biggest change to the list there is, so it sits where the list is.
import { useRef, type KeyboardEvent } from "react";
import { VERTICAL_LABELS } from "@/lib/roles";
import type { FeedFilters } from "@/lib/types";

const OPTIONS: { value: FeedFilters["vertical"]; label: string }[] = [
  { value: "", label: "All" },
  { value: "tech", label: VERTICAL_LABELS.tech },
  { value: "business", label: VERTICAL_LABELS.business },
];

export function FeedSwitch({
  value,
  onChange,
}: {
  value: FeedFilters["vertical"];
  onChange: (v: FeedFilters["vertical"]) => void;
}) {
  const group = useRef<HTMLDivElement>(null);

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const at = OPTIONS.findIndex((o) => o.value === value);
    const next = OPTIONS[(at + step + OPTIONS.length) % OPTIONS.length];
    onChange(next.value);
    group.current?.querySelector<HTMLElement>(`[data-value="${next.value || "all"}"]`)?.focus();
  }

  return (
    <div
      ref={group}
      role="radiogroup"
      aria-label="Feed"
      data-testid="vertical-filter"
      onKeyDown={onKeyDown}
      className="mb-3 flex w-full rounded-control border border-line-strong bg-surface-2 p-0.5 sm:inline-flex sm:w-auto"
    >
      {OPTIONS.map((o) => {
        const on = o.value === value;
        return (
          <button
            key={o.label}
            type="button"
            role="radio"
            aria-checked={on}
            tabIndex={on ? 0 : -1}
            data-value={o.value || "all"}
            onClick={() => onChange(o.value)}
            className={`h-9 flex-1 whitespace-nowrap rounded-chip px-3 text-sm sm:flex-none sm:px-4 ${
              on
                ? "border border-line-strong bg-surface font-medium text-fg"
                : "border border-transparent text-muted hover:text-fg"
            }`}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}
