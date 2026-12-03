"use client";
// A weekly email: internships applied, saved, a couple of suggested matches,
// and a quote. Off by default; this is the one place to turn it on, and the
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
        Weekly email
      </h2>
      <p className="mt-0.5 max-w-prose text-sm text-muted">
        What you applied to and saved this week, a couple of suggested internships, and a quote.
        Every email has a one-click unsubscribe link.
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
        <span>Send me the weekly email</span>
      </label>
      {error && <ErrorNote>{error}</ErrorNote>}
    </section>
  );
}
