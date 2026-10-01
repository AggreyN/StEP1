"use client";
// The resume as the file will look. On very wide screens it sits beside the
// editor and follows it: about a second after typing stops, the current
// text is sent to POST /resume/preview and the PDF that comes back replaces
// the one on show. A saved resume with no unsaved changes is shown as saved,
// from GET /resumes/{id}/preview. Narrower screens get a Preview button that
// opens the same thing in a dialog.
//
// The PDF is fetched with the sign-in token, so it can't be a plain link: it
// is shown in an <iframe> pointed at a blob: URL (the one kind of frame the
// Content-Security-Policy allows).
import { useEffect, useState, useSyncExternalStore } from "react";
import { ApiError, previewResume, previewSavedResume, type ResumePreview as Rendered } from "@/lib/api";
import type { ResumeDoc } from "@/lib/types";
import { Dialog } from "../Dialog";
import { Button, ErrorNote, Spinner } from "../ui";
import { resumeProblem, tidy } from "./ResumeEditor";

/** What to show: the text on screen, or a saved resume as saved. `version`
 *  changes whenever the saved copy does. */
export type PreviewSource = { kind: "draft"; doc: ResumeDoc } | { kind: "saved"; id: number; version: number };

/** How long typing has to stop before the preview is remade. */
export const PREVIEW_DELAY_MS = 1000;
/** The least time between two preview requests. With the idle wait, and
 *  never two at once, ordinary typing stays far under the API's hourly
 *  limit on previews. */
export const PREVIEW_MIN_GAP_MS = 2000;

/** The breakpoint where the preview sits beside the editor (Tailwind xl). */
const SIDE_BY_SIDE = "(min-width: 1280px)";

export function useSideBySide(): boolean {
  return useSyncExternalStore(
    (cb) => {
      const m = window.matchMedia(SIDE_BY_SIDE);
      m.addEventListener("change", cb);
      return () => m.removeEventListener("change", cb);
    },
    () => window.matchMedia(SIDE_BY_SIDE).matches,
    () => false
  );
}

type Shown = { url: string; pages: number | null; key: string };

/** A string that changes exactly when the preview should: the cleaned-up
 *  text for a draft, the id and version for a saved one. */
function keyOf(source: PreviewSource): { key: string; problem: string | null } {
  if (source.kind === "saved") return { key: `saved:${source.id}:${source.version}`, problem: null };
  const clean = tidy(source.doc);
  const { name, contact, sections } = clean;
  return { key: `draft:${JSON.stringify({ name, contact, sections })}`, problem: resumeProblem(clean) };
}

function fetchFor(key: string): Promise<Rendered> {
  if (key.startsWith("saved:")) return previewSavedResume(key.split(":")[1]);
  return previewResume(JSON.parse(key.slice("draft:".length)) as ResumeDoc);
}

type Handlers = {
  shown: (s: Shown) => void;
  waiting: (w: boolean) => void;
  error: (e: string | null) => void;
  paused: (p: string | null) => void;
};

/** Decides when a preview is fetched: only after typing has stopped for
 *  PREVIEW_DELAY_MS, never sooner than PREVIEW_MIN_GAP_MS after the last
 *  one started, never while one is out, and not at all while paused. */
function scheduler(on: Handlers) {
  const r = {
    wanted: null as string | null, // the newest key worth showing
    done: null as string | null, // the key last fetched (or tried)
    started: false,
    inFlight: false,
    lastStart: 0,
    idleUntil: 0,
    paused: false,
    timer: undefined as ReturnType<typeof setTimeout> | undefined,
    alive: true,
  };

  function pump() {
    if (!r.alive || r.paused || r.inFlight || r.wanted === null || r.wanted === r.done) return;
    const wait = Math.max(r.idleUntil, r.lastStart + PREVIEW_MIN_GAP_MS) - Date.now();
    clearTimeout(r.timer);
    if (wait > 0) {
      r.timer = setTimeout(pump, wait);
      return;
    }
    const key = r.wanted;
    r.inFlight = true;
    r.lastStart = Date.now();
    r.done = key;
    on.waiting(true);
    fetchFor(key)
      .then((out) => {
        if (!r.alive) return;
        on.shown({ url: URL.createObjectURL(out.blob), pages: out.pages, key });
        on.error(null);
      })
      .catch((e: unknown) => {
        if (!r.alive) return;
        if (e instanceof ApiError && e.status === 429) {
          r.paused = true;
          r.done = null; // still wanted once the pause ends
          on.paused(e.message);
          // Resume on its own when the API said to, if that is soon.
          if (e.retryAfter && e.retryAfter <= 3600) setTimeout(resume, e.retryAfter * 1000);
          return;
        }
        on.error(e instanceof Error ? e.message : "Couldn't make the preview.");
      })
      .finally(() => {
        r.inFlight = false;
        if (!r.alive) return;
        on.waiting(false);
        pump(); // the text may have changed while this one was out
      });
  }

  function resume() {
    if (!r.alive) return;
    r.paused = false;
    on.paused(null);
    pump();
  }

  return {
    /** The text (or saved copy) to show changed; null when there is nothing to show. */
    want(key: string | null) {
      if (key === null) {
        r.wanted = null;
        clearTimeout(r.timer);
        return;
      }
      // The first one, and a switch to the saved copy, go straight away.
      const now = !r.started || key.startsWith("saved:");
      r.started = true;
      r.wanted = key;
      r.idleUntil = Date.now() + (now ? 0 : PREVIEW_DELAY_MS);
      pump();
    },
    retry() {
      r.done = null;
      r.idleUntil = 0;
      on.error(null);
      resume();
    },
    start() {
      r.alive = true;
    },
    stop() {
      r.alive = false;
      clearTimeout(r.timer);
    },
  };
}

function usePreview(source: PreviewSource) {
  const { key, problem } = keyOf(source);
  const [shown, setShown] = useState<Shown | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** Over the API's limit: previews stop until the time it gave, or a retry.
   *  Editing and saving carry on as normal. */
  const [paused, setPaused] = useState<string | null>(null);
  const [sched] = useState(() =>
    scheduler({ shown: setShown, waiting: setWaiting, error: setError, paused: setPaused })
  );

  useEffect(() => {
    sched.start();
    return () => sched.stop();
  }, [sched]);

  useEffect(() => {
    sched.want(problem ? null : key);
  }, [key, problem, sched]);

  // Each file is let go of once a newer one replaces it, or the preview goes away.
  useEffect(() => {
    const url = shown?.url;
    return () => {
      if (url) URL.revokeObjectURL(url);
    };
  }, [shown]);

  // "Updating" from the moment the text differs from what is shown.
  const busy = !problem && !paused && (waiting || (shown !== null && shown.key !== key && !error));

  return { shown, busy, error, paused, problem, retry: sched.retry };
}

function Pages({ pages }: { pages: number | null }) {
  if (pages === null) return null;
  const over = pages > 1;
  return (
    <span className={over ? "font-medium text-warn" : "text-muted"} data-testid="preview-pages" data-pages={pages}>
      {over ? `${pages} pages, cut something` : "1 page"}
    </span>
  );
}

/** The preview itself: page count, the PDF, and a link to open it full size. */
export function ResumePreview({ source, heading = true }: { source: PreviewSource; heading?: boolean }) {
  const { shown, busy, error, paused, problem, retry } = usePreview(source);
  return (
    <section
      aria-labelledby={heading ? "preview-heading" : undefined}
      aria-label={heading ? undefined : "Preview"}
      className="space-y-2"
      data-testid="resume-preview"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        {/* In the dialog its title already says Preview. */}
        {heading && (
          <h2 id="preview-heading" className="text-base font-semibold">
            Preview
          </h2>
        )}
        {/* Announced when the page count changes, not on every keystroke. */}
        <p role="status" className="text-sm">
          {shown && !problem ? <Pages pages={shown.pages} /> : null}
        </p>
      </div>
      <p className="h-5 text-[12px] text-faint" aria-hidden data-testid="preview-state">
        {problem || error || paused ? "" : busy ? "Updating…" : shown ? (source.kind === "saved" ? "As saved." : "Matches what you've typed.") : ""}
      </p>
      {paused && (
        <div className="rounded-control bg-accent-soft px-3 py-2 text-sm text-accent-text" role="status" data-testid="preview-paused">
          <p>
            <span className="font-semibold">Previews are paused.</span> {paused}
          </p>
          <p className="mt-0.5">
            {shown ? "This is the last preview. " : ""}You can keep editing and saving as usual.
          </p>
          <Button size="sm" className="mt-2" onClick={retry}>
            Try a preview now
          </Button>
        </div>
      )}
      {problem ? (
        <p className="rounded-control border border-dashed border-line-strong p-4 text-sm text-muted" data-testid="preview-problem">
          {problem} Then the preview will show here.
        </p>
      ) : paused && !shown ? null : error && !shown ? (
        <div className="space-y-2">
          <ErrorNote>{error}</ErrorNote>
          <Button size="sm" onClick={retry}>
            Try the preview again
          </Button>
        </div>
      ) : !shown ? (
        <div className="flex aspect-[8.5/11] w-full items-center justify-center rounded-control border border-line bg-surface">
          <Spinner label="Making the preview" />
        </div>
      ) : (
        <>
          {error && (
            <div className="flex flex-wrap items-center gap-2">
              <ErrorNote>{error} This is the last preview that worked.</ErrorNote>
              <Button size="sm" onClick={retry}>
                Try again
              </Button>
            </div>
          )}
          <iframe
            key={shown.url}
            src={`${shown.url}#toolbar=0&view=FitH`}
            title="Your resume as a PDF"
            data-testid="preview-frame"
            className={`aspect-[8.5/11] max-h-[calc(100vh-210px)] w-full rounded-control border border-line bg-white transition-opacity ${busy ? "opacity-70" : ""}`}
          />
          <a
            href={shown.url}
            target="_blank"
            rel="noopener"
            className="inline-block text-sm font-medium text-accent-text underline underline-offset-2"
          >
            Open the PDF<span className="sr-only"> (opens in a new tab)</span>
          </a>
        </>
      )}
    </section>
  );
}

/** Below the side-by-side width: a button that opens the preview in a dialog.
 *  Hidden where the preview is already beside the editor. */
export function PreviewButton({ source }: { source: PreviewSource }) {
  const [open, setOpen] = useState(false);
  const side = useSideBySide();
  if (side) return null;
  return (
    <>
      <Button size="sm" onClick={() => setOpen(true)} data-testid="open-preview">
        Preview
      </Button>
      <Dialog open={open} onClose={() => setOpen(false)} title="Preview" wide>
        {open && <ResumePreview source={source} heading={false} />}
      </Dialog>
    </>
  );
}

/** The editor with the preview beside it on wide screens. */
export function WithPreview({ source, children }: { source: PreviewSource; children: React.ReactNode }) {
  const side = useSideBySide();
  if (!side) return <>{children}</>;
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_minmax(400px,520px)] items-start gap-6" data-testid="editor-with-preview">
      <div className="min-w-0">{children}</div>
      <aside aria-label="Preview" className="sticky top-[72px]">
        <ResumePreview source={source} />
      </aside>
    </div>
  );
}
