"use client";
import { useEffect, useRef } from "react";
import Link from "next/link";
import { formatSalary, postedAge } from "@/lib/format";
import { kindLabel } from "@/lib/labels";
import { applicationHref } from "@/lib/routes";
import { sourceLabel } from "@/lib/site";
import type { Posting } from "@/lib/types";
import { CheckIcon, ExternalIcon, StarIcon } from "./icons";
import { ScoreBadge } from "./ScoreBadge";
import { Chip } from "./ui";

/** "Mar 1" for a date this year, "Mar 1, 2028" otherwise. Read as a calendar
 *  date, not a moment, so no time zone can move it a day. */
function applyBy(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const [y, m, d] = iso.split("-").map(Number);
  if (!y || !m || !d) return null;
  const date = new Date(Date.UTC(y, m - 1, d));
  const sameYear = y === new Date().getFullYear();
  return date.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    ...(sameYear ? {} : { year: "numeric" }),
    timeZone: "UTC",
  });
}

export function PostingCard({
  posting,
  onToggleSave,
  onApply,
  saving = false,
  focusApplication = false,
}: {
  posting: Posting;
  onToggleSave: (p: Posting) => void;
  onApply: (p: Posting) => void;
  saving?: boolean;
  /** Move keyboard focus to the timeline link (set right after applying). */
  focusApplication?: boolean;
}) {
  const applicationLink = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    if (!focusApplication) return;
    // After the dialog has closed: closing it hands focus back to the button
    // that opened it, which no longer exists.
    const frame = requestAnimationFrame(() => applicationLink.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [focusApplication]);

  const p = posting;
  const salary = formatSalary(p.salary);
  const age = postedAge(p.date_posted);
  const both = p.verticals?.includes("tech") && p.verticals.includes("business");
  const deadline = applyBy(p.apply_deadline);
  const locs = p.locations.slice(0, 2).join(" · ") + (p.locations.length > 2 ? ` +${p.locations.length - 2}` : "");

  return (
    <article
      data-testid="posting-card"
      data-posting-id={p.id}
      data-score={p.score ?? ""}
      data-date-posted={p.date_posted ?? ""}
      className="rounded-card border border-line bg-surface p-3.5 sm:p-4"
    >
      <div className="flex items-start gap-3">
        <ScoreBadge score={p.score} />
        <div className="min-w-0 flex-1">
          <h2 className="line-clamp-2 break-words text-[15px] font-semibold leading-snug sm:text-base">
            <a href={p.url} target="_blank" rel="noreferrer" className="hover:underline">
              {p.title}
            </a>
          </h2>
          <p className="truncate text-sm text-muted">
            <span className="font-medium text-fg">{p.company.name}</span>
            {" · "}
            {locs}
            {p.is_remote && " · Remote"}
          </p>
        </div>
        <button
          type="button"
          onClick={() => !saving && onToggleSave(p)}
          // aria-disabled, not disabled, so keyboard focus stays on the star
          aria-disabled={saving}
          aria-pressed={p.saved}
          aria-label={p.saved ? "Unsave" : "Save"}
          data-testid="save-toggle"
          className={`-mr-1.5 -mt-1.5 inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-control ${
            p.saved ? "text-accent" : "text-faint hover:bg-surface-2 hover:text-fg"
          }`}
        >
          <StarIcon filled={p.saved} />
        </button>
      </div>

      {/* Below the header the content runs full width on phones and lines up
          under the title from sm up. */}
      <div className="mt-2.5 sm:mt-2 sm:pl-14">
        {p.reasons.length > 0 && (
          <ul className="flex flex-wrap gap-1.5" aria-label="Why this matches">
            {p.reasons.map((r, i) => (
              <li key={`${r.code}-${i}`} className="max-w-full">
                <Chip className="!border-transparent !bg-accent-soft !text-accent-text" title={r.detail ?? undefined}>
                  <span className="truncate font-medium">{r.label}</span>
                  {r.detail && <span className="hidden truncate sm:inline">· {r.detail}</span>}
                </Chip>
              </li>
            ))}
          </ul>
        )}

        <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1.5 text-[13px] text-muted">
          {p.kind === "new_grad" && (
            <span data-testid="new-grad-tag">
              <Chip tone="strong" className="font-medium">
                New grad
              </Chip>
            </span>
          )}
          {both && (
            <span data-testid="both-tag" title="Shown in the tech feed and the business feed">
              <Chip tone="outline" className="font-medium">
                Tech and business
              </Chip>
            </span>
          )}
          {p.early_insight && (
            <span data-testid="early-tag">
              <Chip tone="strong" className="font-medium">
                Early program
              </Chip>
            </span>
          )}
          {p.role_labels.map((l) => (
            <Chip key={l} tone="outline">
              {l}
            </Chip>
          ))}
          {p.terms.slice(0, 2).map((t) => (
            <span key={t} className="whitespace-nowrap">
              {t}
            </span>
          ))}
          {p.class_of?.length > 0 && (
            <span className="tnum whitespace-nowrap" data-testid="class-of">
              Class of {p.class_of.join(", ")}
            </span>
          )}
          {deadline && (
            <span className="tnum whitespace-nowrap" data-testid="apply-by">
              Apply by {deadline}
            </span>
          )}
          {salary && <span className="tnum whitespace-nowrap">{salary}</span>}
          {age && <span className="whitespace-nowrap text-faint">Posted {age}</span>}
          <span className="whitespace-nowrap text-faint" data-testid="posting-source">
            via {p.via && p.via !== sourceLabel(p.source) ? `${sourceLabel(p.source)} and ${p.via}` : sourceLabel(p.source)}
          </span>
        </div>

        <div className="mt-2.5 flex flex-wrap items-center gap-2">
          {p.application ? (
            <Link
              ref={applicationLink}
              href={applicationHref(p.application.id)}
              data-testid="application-link"
              className="inline-flex h-10 items-center gap-1.5 rounded-control bg-surface-2 px-3 text-sm font-medium hover:bg-line sm:h-9"
            >
              <CheckIcon className="text-positive" />
              {kindLabel(p.application.status)} · view timeline
            </Link>
          ) : (
            <button
              type="button"
              onClick={() => onApply(p)}
              data-testid="apply-button"
              className="inline-flex h-10 items-center rounded-control border border-line-strong bg-surface px-3 text-sm font-medium hover:bg-surface-2 sm:h-9"
            >
              I applied
            </button>
          )}
          <Link
            href={`/tailor?posting=${encodeURIComponent(p.id)}`}
            data-testid="tailor-button"
            aria-label={`Tailor resume for ${p.title} at ${p.company.name}`}
            className="inline-flex h-10 items-center rounded-control border border-line-strong bg-surface px-3 text-sm font-medium hover:bg-surface-2 sm:h-9"
          >
            Tailor resume
          </Link>
          <a
            href={p.url}
            target="_blank"
            rel="noreferrer"
            className="ml-auto inline-flex h-10 items-center gap-1 rounded-control px-2 text-sm text-muted hover:text-fg sm:h-9"
          >
            {/* An aggregator's page sits between the reader and the employer. Say so. */}
            {p.via ? `Open on ${p.via}` : "Open posting"}
            <ExternalIcon />
          </a>
        </div>
      </div>
    </article>
  );
}
