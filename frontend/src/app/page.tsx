"use client";
// Dashboard: the feed, newest first by default. Filters and sort order live in
// the URL so a view is linkable and survives reload.
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { ApiError, PAGE_SIZE, getFeed, getProfile } from "@/lib/api";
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
  const [data, setData] = useState<{ key: string; page: Page<Posting> } | null>(null);
  const [failure, setFailure] = useState<{ key: string; message: string } | null>(null);
  const [relaxed, setRelaxed] = useState<{ key: string; list: Relaxation[] } | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);
  // The profile's feeds decide whether the Feed filter and the business
  // note appear. A failure here only hides them; the feed itself still loads.
  const [verticals, setVerticals] = useState<Vertical[] | undefined>(undefined);
  useEffect(() => {
    if (!authed) return;
    let cancelled = false;
    getProfile()
      .then((p) => !cancelled && p && setVerticals(p.verticals))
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

  // Fetch page 1 whenever the URL's filters or sort change.
  useEffect(() => {
    if (!authed) return;
    let cancelled = false;
    const asked = performance.now();
    const q = new URLSearchParams(key.split("#")[0]);
    const f = filtersFromParams(q);
    const s = sortFromParams(q);
    getFeed(f, 1, PAGE_SIZE, s)
      .then(async (page) => {
        if (cancelled) return;
        setData({ key, page: { ...page, items: withEdits(page.items, asked) } });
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

  const current = data?.key === key ? data.page : null;
  const error = failure?.key === key ? failure.message : null;
  const loading = !current && !error;
  const items = current?.items ?? [];
  const total = current?.total ?? 0;
  const hasMore = current?.has_more ?? false;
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
        return { key, page: { ...res, items: [...d.page.items, ...fresh] } };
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
  const order = SORT_OPTIONS.find((o) => o.value === sort)?.phrase ?? "";
  const summary = activeCount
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
              <p className="tnum text-sm text-muted" data-testid="feed-total">
                {offFeed ? "Not in your profile" : loading ? "Loading…" : summary}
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
          ) : loading ? (
            <CardSkeletons />
          ) : !current ? null : items.length === 0 ? (
            <EmptyState filters={filters} relaxations={relaxations} onRelax={setFilters} business={showsBusiness} />
          ) : (
            <>
              <PostingList items={items} onPatch={patch} />
              {hasMore && (
                <div className="mt-5 flex justify-center">
                  <Button onClick={loadMore} busy={loadingMore} data-testid="load-more">
                    {loadingMore ? "Loading…" : `Load more (${total - items.length} left)`}
                  </Button>
                </div>
              )}
            </>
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
