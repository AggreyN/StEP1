// "Did you apply?", asked when someone comes back from a posting.
//
// Remembers the last posting opened and how long the tab has been away since.
// Kept in sessionStorage because a phone often discards the tab while the
// person fills in the employer's form, and the page then reloads on return.
// Signing out removes it.

/** Long enough to have applied. Less is a look at the posting. */
export const AWAY_MS = 45_000;
const OPENED = "step1.opened";
const NOT_YET = "step1.notYet";

interface Opened {
  id: string;
  away: number;
  /** When the tab was last hidden; null while it is on screen. */
  hiddenAt: number | null;
}

function read<T>(key: string): T | null {
  try {
    return JSON.parse(window.sessionStorage.getItem(key) ?? "null") as T | null;
  } catch {
    return null;
  }
}
function write(key: string, value: unknown) {
  try {
    window.sessionStorage.setItem(key, JSON.stringify(value));
  } catch {
    // storage unavailable: the question is simply not asked
  }
}

export function noteOpened(id: string) {
  write(OPENED, { id, away: 0, hiddenAt: null } satisfies Opened);
}

export function noteHidden() {
  const o = read<Opened>(OPENED);
  // The first time counts: unloading a page that is already hidden says so again.
  if (o && o.hiddenAt === null) write(OPENED, { ...o, hiddenAt: Date.now() });
}

/** The tab is on screen again. The posting to ask about, or null. Each
 *  opening is asked about at most once. */
export function takeReturn(): string | null {
  const o = read<Opened>(OPENED);
  if (!o || o.hiddenAt === null) return null;
  const away = o.away + (Date.now() - o.hiddenAt);
  if (away < AWAY_MS) {
    write(OPENED, { ...o, away, hiddenAt: null });
    return null;
  }
  try {
    window.sessionStorage.removeItem(OPENED);
  } catch {
    // ignore
  }
  return (read<string[]>(NOT_YET) ?? []).includes(o.id) ? null : o.id;
}

/** "Not yet" is an answer: don't ask about this posting again this session. */
export function noteNotYet(id: string) {
  write(NOT_YET, [...(read<string[]>(NOT_YET) ?? []), id].slice(-200));
}

export function forgetReturning() {
  try {
    window.sessionStorage.removeItem(OPENED);
    window.sessionStorage.removeItem(NOT_YET);
  } catch {
    // ignore
  }
}
