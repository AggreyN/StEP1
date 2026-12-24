// What the app remembers between screens, for as long as the tab lives and
// the same person is signed in. In memory only: a reload starts clean, and
// signing out empties it (see clearSession in auth.ts), so nobody sees the
// list of whoever used the browser before them.
//
//   feeds     the dashboard's loaded pages and scroll position, so that Back
//             returns to the same place in the same list
//   previews  the posting behind an application, so its page can draw the
//             heading at once while the timeline loads
//   waiting   how many applications have no reply yet, for the nav
import type { Page, Posting, Vertical } from "./types";

// ---------- feeds ----------

export interface CachedFeed {
  page: Page<Posting>;
  /** When the API answered (Date.now()). */
  at: number;
  scrollY: number;
}

/** A cached feed older than this is still shown at once, and refreshed behind. */
export const FEED_FRESH_MS = 5 * 60_000;
const MAX_FEEDS = 8;

const feeds = new Map<string, CachedFeed>();
let verticals: Vertical[] | undefined;

export const readFeed = (query: string): CachedFeed | undefined => feeds.get(query);

export function writeFeed(query: string, page: Page<Posting>, at: number) {
  const scrollY = feeds.get(query)?.scrollY ?? window.scrollY;
  feeds.delete(query); // so the map stays in last-used order
  if (!page.items.length) return;
  feeds.set(query, { page, at, scrollY });
  const oldest = feeds.keys().next().value;
  if (feeds.size > MAX_FEEDS && oldest !== undefined) feeds.delete(oldest);
}

export function noteScroll(query: string) {
  const feed = feeds.get(query);
  if (feed) feed.scrollY = window.scrollY;
}

/** A save or an application made on any screen shows in every cached list. */
export function patchFeeds(id: string, change: Partial<Posting>) {
  for (const feed of feeds.values()) {
    feed.page = { ...feed.page, items: feed.page.items.map((p) => (p.id === id ? { ...p, ...change } : p)) };
  }
}

/** The profile changed: every score and every list with it. */
export function forgetFeeds() {
  feeds.clear();
  verticals = undefined;
}

export const readVerticals = () => verticals;
export function writeVerticals(v: Vertical[]) {
  verticals = v;
}

// ---------- previews ----------

export interface ApplicationPreview {
  posting: Posting;
  status: string;
}
const previews = new Map<string, ApplicationPreview>();

export const readPreview = (applicationId: string) => previews.get(applicationId) ?? null;
export function writePreview(applicationId: number, preview: ApplicationPreview) {
  previews.set(String(applicationId), preview);
}

// ---------- waiting on a reply ----------

/** `stale` asks whoever shows the number to fetch it again; the old number
 *  stays up meanwhile. */
interface Waiting {
  count: number | null;
  stale: boolean;
}
const UNKNOWN: Waiting = { count: null, stale: true };
let waiting = UNKNOWN;
const listeners = new Set<() => void>();

function setWaitingState(next: Waiting) {
  waiting = next;
  listeners.forEach((l) => l());
}
export const readWaiting = () => waiting;
export const serverWaiting = () => UNKNOWN;
export const setWaiting = (count: number) => setWaitingState({ count, stale: false });
export const staleWaiting = () => setWaitingState({ ...waiting, stale: true });
export function onWaiting(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

// ---------- signing out ----------

export function clearSessionCache() {
  forgetFeeds();
  previews.clear();
  setWaitingState(UNKNOWN);
}
