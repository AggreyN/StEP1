"use client";
// Email from the app: the weekly digest on Sunday evening, and a notice when
// an application is closed for lack of a reply. Off by default; this is the one place to turn it on, and the
// unsubscribe link in the email itself turns it back off.
import { useEffect, useState } from "react";
import { getDigestPrefs, setDigestPrefs } from "@/lib/api";
import { ErrorNote } from "./ui";

export function WeeklyDigestToggle() {
  const [optIn, setOptIn] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getDigestPrefs()
      .then((p) => setOptIn(p.optIn))
      .catch(() => setOptIn(false));
  }, []);

  async function toggle(next: boolean) {
    setOptIn(next);
    setBusy(true);
    setError(null);
    try {
      await setDigestPrefs(next);
    } catch (err) {
      setOptIn(!next);
      setError(err instanceof Error ? err.message : "Couldn't save that.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      aria-labelledby="weekly-digest-heading"
      className="rounded-card border border-line bg-surface p-3.5 sm:p-5"
    >
      <h2 id="weekly-digest-heading" className="text-base font-semibold">
        Email
      </h2>
      <p className="mt-0.5 max-w-prose text-sm text-muted">
        On Sunday evening: how many new matches there were that week, how many applications are waiting on a reply, and
        a few internships to look at. Also a note when an application closes after 30 days with no reply. Every email
        has a one-click unsubscribe link.
      </p>
      <label className="mt-3 flex cursor-pointer items-start gap-3 text-sm">
        <input
          type="checkbox"
          checked={optIn ?? false}
          disabled={optIn === null || busy}
          onChange={(e) => toggle(e.target.checked)}
          className="mt-0.5 h-5 w-5 shrink-0 accent-[var(--accent)]"
          data-testid="weekly-digest-opt-in"
        />
        <span>Send me these emails</span>
      </label>
      {error && <ErrorNote>{error}</ErrorNote>}
    </section>
  );
}
