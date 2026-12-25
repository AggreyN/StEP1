"use client";
// Dashboard: the feed, newest first by default. Filters and sort order live in
// the URL so a view is linkable and survives reload.
import { Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { ApiError, PAGE_SIZE, getFeed, getFeedPages, getProfile } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import {
  EMPTY_FILTERS,
  FILTER_NAMES,
  SORT_OPTIONS,
  activeFilterKeys,
  describe,
  diagnoseEmpty,
  filtersFromParams,
  queryToParams,
  sortFromParams,
  withoutFilter,
  type Relaxation,
} from "@/lib/filters";
import { FEED_FRESH_MS, noteScroll, readFeed, readVerticals, writeFeed, writeVerticals } from "@/lib/sessionCache";
import type { FeedFilters, FeedSort, Page, Posting, Vertical } from "@/lib/types";
import { AppShell } from "@/components/AppShell";
import { Dialog } from "@/components/Dialog";
import { FeedSwitch } from "@/components/FeedSwitch";
import { VERTICAL_LABELS } from "@/lib/roles";
import { FilterPanel } from "@/components/FilterPanel";
import { FreshnessLine } from "@/components/FreshnessLine";
import { PostingList } from "@/components/PostingList";
import { SortControl } from "@/components/SortControl";
import { FilterIcon } from "@/components/icons";
import { Button, CardSkeletons, ErrorNote, Spinner } from "@/components/ui";

const SKELETON_AFTER_MS = 1000;

interface Loaded {
  key: string;
  page: Page<Posting>;
  /** When the API answered. */
  at: number;
}

const queryOf = (key: string) => key.split("#")[0];

/** `fresh` replaces the first pages of the list; anything loaded past it stays. */
function refreshed(held: Loaded | null, key: string, fresh: Page<Posting>): Page<Posting> {
  if (held?.key !== key || held.page.page <= fresh.page) return fresh;
  const ids = new Set(fresh.items.map((p) => p.id));
  return {
    ...held.page,
    total: fresh.total,
    items: [...fresh.items, ...held.page.items.filter((p) => !ids.has(p.id))],
  };
}

function Dashboard() {
  const authed = useRequireAuth();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const filters = filtersFromParams(params);
  const sort = sortFromParams(params);
  const queryKey = queryToParams(filters, sort).toString();

  // Results are stored with the query they answer, so "loading" is derived
  // (the stored key doesn't match the current one) rather than set by hand.
  // The key covers filters and sort, so changing either starts again at page 1.
  const [reload, setReload] = useState(0);
  const key = `${queryKey}#${reload}`;
  // Coming back to this screen starts from the list it was left with.
  const [seed] = useState(() => readFeed(queryKey));
  const [data, setData] = useState<Loaded | null>(() => (seed ? { key, page: seed.page, at: seed.at } : null));
  const [failure, setFailure] = useState<{ key: string; message: string } | null>(null);
  const [relaxed, setRelaxed] = useState<{ key: string; list: Relaxation[] } | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);
  // The profile's feeds decide whether the Feed filter and the business
  // note appear. A failure here only hides them; the feed itself still loads.
  const [verticals, setVerticals] = useState<Vertical[] | undefined>(readVerticals);
  useEffect(() => {
    if (!authed) return;
    let cancelled = false;
    getProfile()
      .then((p) => {
        if (cancelled || !p) return;
        writeVerticals(p.verticals);
        setVerticals(p.verticals);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [authed]);

  // A change shows in the controls immediately and is written to the URL
  // (replaceState: no server round trip, and Next keeps useSearchParams in
  // sync). `pending` only bridges the moment before the URL catches up.
  const [pending, setPending] = useState<{ from: string; filters: FeedFilters; sort: FeedSort } | null>(null);
  if (
    pending &&
    (pending.from !== queryKey || queryToParams(pending.filters, pending.sort).toString() === queryKey)
  ) {
    setPending(null);
  }
  const shown = pending ? pending.filters : filters;
  const shownSort = pending ? pending.sort : sort;

  const setQuery = useCallback(
    (f: FeedFilters, s: FeedSort) => {
      const qs = queryToParams(f, s).toString();
      if (qs === queryKey) return;
      setPending({ from: queryKey, filters: f, sort: s });
      window.history.replaceState(null, "", qs ? `${pathname}?${qs}` : pathname);
    },
    [queryKey, pathname]
  );
  const setFilters = useCallback((f: FeedFilters) => setQuery(f, shownSort), [setQuery, shownSort]);
  const setSort = useCallback((s: FeedSort) => setQuery(shown, s), [setQuery, shown]);

  // Changes made on this screen (a save, an application), with when they were
  // made. A feed response that was requested before a change can arrive
  // after it; those changes are laid back over it so they are not undone.
  const edits = useRef<{ id: string; at: number; fn: (p: Posting) => Posting }[]>([]);
  const withEdits = (items: Posting[], since: number) =>
    items.map((p) => edits.current.filter((e) => e.id === p.id && e.at >= since).reduce((acc, e) => e.fn(acc), p));

  // Keep what is on screen for the next visit, and where it was scrolled to.
  const held = useRef(data);
  useEffect(() => {
    held.current = data;
    if (data) writeFeed(queryOf(data.key), data.page, data.at);
  }, [data]);
  useLayoutEffect(() => {
    if (!authed || !seed) return;
    const { scrollY } = seed;
    window.scrollTo(0, scrollY);
    // Again after the first paint: the router scrolls a new page to its top.
    const frame = requestAnimationFrame(() => window.scrollTo(0, scrollY));
    return () => cancelAnimationFrame(frame);
  }, [authed, seed]);
  useLayoutEffect(() => {
    const note = () => noteScroll(queryKey);
    window.addEventListener("scroll", note, { passive: true });
    return () => window.removeEventListener("scroll", note);
  }, [queryKey]);

  // Fetch page 1 whenever the URL's filters or sort change. A list brought
  // back from the last visit is left alone while it is fresh; after that it
  // stays up while all of its pages are fetched again behind it.
  useEffect(() => {
    if (!authed) return;
    const back = held.current?.key === key ? held.current : null;
    if (back?.page.items.length && Date.now() - back.at < FEED_FRESH_MS) return;
    let cancelled = false;
    const asked = performance.now();
    const q = new URLSearchParams(queryOf(key));
    const f = filtersFromParams(q);
    const s = sortFromParams(q);
    getFeedPages(f, back?.page.page ?? 1, s)
      .then(async (page) => {
        if (cancelled) return;
        const fresh = { ...page, items: withEdits(page.items, asked) };
        setData((d) => ({ key, page: refreshed(d, key, fresh), at: Date.now() }));
        if (page.total === 0 && activeFilterKeys(f).length) {
          const list = await diagnoseEmpty(f, s);
          if (!cancelled) setRelaxed({ key, list });
        }
      })
      .catch((e: unknown) => {
        if (cancelled) return;
        if (e instanceof ApiError && e.status === 409) {
          router.replace("/onboarding");
          return;
        }
        setFailure({ key, message: e instanceof Error ? e.message : "Couldn't load your matches." });
      });
    return () => {
      cancelled = true;
    };
  }, [authed, key, router]);

  // The feed's theme (globals.css), for as long as that feed is on screen.
  // Before paint, so a link straight to a feed doesn't flash the other colours.
  useLayoutEffect(() => {
    const root = document.documentElement;
    if (shown.vertical) root.dataset.vertical = shown.vertical;
    else delete root.dataset.vertical;
    return () => {
      delete root.dataset.vertical;
    };
  }, [shown.vertical]);

  const current = data?.key === key ? data.page : null;
  const error = failure?.key === key ? failure.message : null;
  const loading = !current && !error;
  // While a changed query loads, the old list stays where it is, dimmed.
  // Placeholders are for a cold start, or a wait of over a second.
  const [slowKey, setSlowKey] = useState<string | null>(null);
  useEffect(() => {
    if (!loading) return;
    const timer = setTimeout(() => setSlowKey(key), SKELETON_AFTER_MS);
    return () => clearTimeout(timer);
  }, [loading, key]);
  const stale = loading && slowKey !== key && data?.page.items.length ? data : null;
  const listed = current ?? stale?.page ?? null;
  const items = listed?.items ?? [];
  const total = listed?.total ?? 0;
  const hasMore = listed?.has_more ?? false;
  const relaxations = relaxed?.key === key ? relaxed.list : null;

  const patch = useCallback((id: string, fn: (p: Posting) => Posting) => {
    edits.current = [...edits.current.slice(-49), { id, at: performance.now(), fn }];
    setData((d) => d && { ...d, page: { ...d.page, items: d.page.items.map((p) => (p.id === id ? fn(p) : p)) } });
  }, []);

  async function loadMore() {
    if (!current) return;
    setLoadingMore(true);
    const asked = performance.now();
    try {
      const res = await getFeed(filters, current.page + 1, PAGE_SIZE, sort);
      setData((d) => {
        if (!d || d.key !== key) return d;
        const seen = new Set(d.page.items.map((p) => p.id));
        const fresh = withEdits(res.items.filter((p) => !seen.has(p.id)), asked);
        return { ...d, page: { ...res, items: [...d.page.items, ...fresh] } };
      });
    } catch (e) {
      setFailure({ key, message: e instanceof Error ? e.message : "Couldn't load more." });
    } finally {
      setLoadingMore(false);
    }
  }

  if (!authed) return null;

  const activeCount = activeFilterKeys(shown).length;
  // A feed the profile leaves out has nothing to list: the API only returns
  // the profile's own feeds. Say how to turn it on instead of showing 0.
  const offFeed = shown.vertical && verticals && !verticals.includes(shown.vertical) ? shown.vertical : null;
  const heading =
    shown.vertical === "business" ? "Business and finance matches" : shown.vertical === "tech" ? "Tech matches" : "Your matches";
  const showsBusiness = shown.vertical ? shown.vertical === "business" : !!verticals?.includes("business");
  const countLabel = `${total} posting${total === 1 ? "" : "s"}`;
  // The sentence describes the list on screen, so while an old list is up it
  // is still the old sentence, dimmed along with it.
  const described = new URLSearchParams(stale ? queryOf(stale.key) : queryKey);
  const order = SORT_OPTIONS.find((o) => o.value === sortFromParams(described))?.phrase ?? "";
  const summary = activeFilterKeys(filtersFromParams(described)).length
    ? `${countLabel} match${total === 1 ? "es" : ""} your filters, ${order}`
    : `${countLabel}, ${order}`;

  return (
    <AppShell wide>
      <div className="lg:grid lg:grid-cols-[15rem_minmax(0,1fr)] lg:gap-8">
        <aside className="hidden lg:block">
          <div className="sticky top-20">
            <FilterPanel value={shown} onChange={setFilters} verticals={verticals} />
          </div>
        </aside>

        <section className="min-w-0">
          {/* Heading on the left; sort (and, below lg, the Filters button) on
              the right. On a phone the controls wrap onto their own row. */}
          <div className="mb-3 flex flex-wrap items-end justify-between gap-x-4 gap-y-2.5">
            <div className="min-w-0">
              <h1 className="text-xl font-semibold tracking-tight">{heading}</h1>
              <p className={`tnum text-sm text-muted ${stale ? "feed-stale" : ""}`} data-testid="feed-total">
                {offFeed ? "Not in your profile" : listed ? summary : loading ? "Loading…" : ""}
              </p>
              <FreshnessLine />
            </div>
            <div className="flex w-full items-center justify-between gap-2 sm:w-auto sm:justify-end">
              <SortControl value={shownSort} onChange={setSort} />
              <Button size="sm" className="lg:hidden" onClick={() => setSheetOpen(true)} data-testid="open-filters">
                <FilterIcon />
                Filters{activeCount ? ` · ${activeCount}` : ""}
              </Button>
            </div>
          </div>

          {(verticals || shown.vertical) && (
            <FeedSwitch value={shown.vertical} onChange={(v) => setFilters({ ...shown, vertical: v })} />
          )}

          {error && (
            <div className="mb-3">
              <ErrorNote onRetry={() => setReload((n) => n + 1)}>{error}</ErrorNote>
            </div>
          )}

          {showsBusiness && !offFeed && <BusinessLimits />}

          {offFeed ? (
            <OffFeed vertical={offFeed} />
          ) : loading && !stale ? (
            <CardSkeletons />
          ) : !listed ? null : items.length === 0 ? (
            <EmptyState filters={filters} relaxations={relaxations} onRelax={setFilters} business={showsBusiness} />
          ) : (
            <div className={stale ? "feed-stale" : ""} aria-busy={!!stale}>
              <PostingList items={items} onPatch={patch} />
              {hasMore && (
                <div className="mt-5 flex justify-center">
                  <Button onClick={loadMore} busy={loadingMore || !!stale} data-testid="load-more">
                    {loadingMore ? "Loading…" : `Load more (${total - items.length} left)`}
                  </Button>
                </div>
              )}
            </div>
          )}
        </section>
      </div>

      <Dialog open={sheetOpen} onClose={() => setSheetOpen(false)} title="Filters" sheet>
        <FilterPanel value={shown} onChange={setFilters} heading={false} verticals={verticals} />
        <Button variant="primary" className="mt-5 w-full" onClick={() => setSheetOpen(false)} data-testid="close-filters">
          {loading ? "Show results" : `Show ${countLabel}`}
        </Button>
      </Dialog>
    </AppShell>
  );
}

function OffFeed({ vertical }: { vertical: Vertical }) {
  return (
    <div data-testid="off-feed" className="rounded-card border border-dashed border-line-strong p-6 text-center">
      <p className="font-medium">Your profile doesn&apos;t include {VERTICAL_LABELS[vertical].toLowerCase()} listings.</p>
      <p className="mt-1 text-sm text-muted">
        Turn on {VERTICAL_LABELS[vertical]} under &quot;Which listings&quot; on your profile, and rank at least one of its
        fields so those postings score well.{" "}
        <Link href="/onboarding" className="font-medium text-accent-text underline underline-offset-2">
          Open your profile
        </Link>
      </p>
    </div>
  );
}

/** What the business feed cannot show. Said where the listings are, not only
 *  in the docs, so nobody reads an empty search as "there is nothing". */
function BusinessLimits() {
  return (
    <details className="mb-3 rounded-card border border-line bg-surface px-3.5 py-2.5 text-sm" data-testid="business-limits">
      <summary className="cursor-pointer font-medium">What the business listings can&apos;t show</summary>
      <ul className="mt-2 list-disc space-y-1.5 pl-5 text-muted">
        <li>
          McKinsey, Bain, BCG and the Big Four are mostly missing. They hire through campus recruiting and their own
          sites, not the public lists these listings come from.
        </li>
        <li>
          In banking, conversations with people at the firm often decide who gets an interview. This app tracks
          applications. It can&apos;t stand in for that.
        </li>
        <li>
          &quot;Open&quot; is often out of date. Classes can fill months before the listed deadline, and most postings
          say rolling. Apply early.
        </li>
      </ul>
    </details>
  );
}

function EmptyState({
  filters,
  relaxations,
  onRelax,
  business,
}: {
  filters: FeedFilters;
  relaxations: Relaxation[] | null;
  onRelax: (f: FeedFilters) => void;
  business: boolean;
}) {
  const active = activeFilterKeys(filters);
  if (!active.length) {
    return (
      <div data-testid="empty-state" className="rounded-card border border-dashed border-line-strong p-6 text-center">
        <p className="font-medium">No matches yet.</p>
        <p className="mt-1 text-sm text-muted">
          {business && "The business listings are thinner than tech, for the reasons above. "}
          Postings are matched against your fields, terms and degree.{" "}
          <Link href="/onboarding" className="font-medium text-accent-text underline underline-offset-2">
            Check your profile
          </Link>
          .
        </p>
      </div>
    );
  }
  return (
    <div data-testid="empty-state" className="rounded-card border border-dashed border-line-strong p-5">
      <p className="font-medium">No {describe(filters)}.</p>
      {relaxations === null ? (
        <div className="mt-3">
          <Spinner label="Checking which filter is responsible…" />
        </div>
      ) : relaxations.length ? (
        <ul className="mt-3 space-y-2" data-testid="relaxations">
          {relaxations.map((r) => (
            <li key={r.key} className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <span className="tnum min-w-0 text-muted">{r.sentence}</span>
              <Button size="sm" onClick={() => onRelax(withoutFilter(filters, r.key))} data-testid={`relax-${r.key}`}>
                Remove {FILTER_NAMES[r.key]}
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-sm">
          <span className="min-w-0 text-muted" data-testid="no-single-filter">
            No single filter is responsible. Removing any one of the{" "}
            {active.map((k) => FILTER_NAMES[k]).join(", ")} still finds nothing. They&apos;re too narrow together.
          </span>
          <Button size="sm" onClick={() => onRelax(EMPTY_FILTERS)}>
            Clear all filters
          </Button>
        </div>
      )}
    </div>
  );
}

export default function DashboardPage() {
  return (
    <Suspense>
      <Dashboard />
    </Suspense>
  );
}
