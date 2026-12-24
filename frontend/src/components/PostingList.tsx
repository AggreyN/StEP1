"use client";
// Owns the mutations shared by the dashboard and the saved list: optimistic
// save/unsave with rollback, "I applied", and asking about it when someone
// comes back from a posting. Fetching stays in the page.
import { useEffect, useState } from "react";
import { createApplication, savePosting, unsavePosting } from "@/lib/api";
import { tap } from "@/lib/haptics";
import { noteHidden, noteNotYet, noteOpened, takeReturn } from "@/lib/returning";
import type { ApplicationDetail, Posting } from "@/lib/types";
import { ApplyDialog } from "./ApplyDialog";
import { PostingCard } from "./PostingCard";
import { PostingMorph } from "./PostingMorph";
import { ErrorNote } from "./ui";

export function PostingList({
  items,
  onPatch,
  onUnsaved,
}: {
  items: Posting[];
  /** Apply a change to one posting in the page's list state. */
  onPatch: (id: string, fn: (p: Posting) => Posting) => void;
  /** Saved page: remove the card once the unsave is confirmed. */
  onUnsaved?: (id: string) => void;
}) {
  const [pending, setPending] = useState<Set<string>>(new Set());
  const [applying, setApplying] = useState<Posting | null>(null);
  const [error, setError] = useState<string | null>(null);
  // The "I applied" button that opened the dialog is replaced by a link to
  // the timeline; focus goes there instead of nowhere.
  const [justApplied, setJustApplied] = useState<string | null>(null);

  const patch = onPatch;

  // The posting the reader has just come back from, if they were gone long
  // enough to have applied.
  const [returned, setReturned] = useState<{ id: string; busy: boolean; error: string | null } | null>(null);
  useEffect(() => {
    const look = () => {
      if (document.visibilityState !== "visible") return noteHidden();
      const id = takeReturn();
      if (id) setReturned({ id, busy: false, error: null });
    };
    document.addEventListener("visibilitychange", look);
    // Phones discard a hidden tab; coming back is then a page load, not an event.
    const first = setTimeout(() => document.visibilityState === "visible" && look(), 0);
    return () => {
      document.removeEventListener("visibilitychange", look);
      clearTimeout(first);
    };
  }, []);

  async function logReturned(p: Posting) {
    setReturned({ id: p.id, busy: true, error: null });
    try {
      created(await createApplication(p.id));
    } catch (e) {
      setReturned({ id: p.id, busy: false, error: e instanceof Error ? e.message : "Couldn't record that." });
    }
  }

  async function toggleSave(p: Posting) {
    const was = p.saved;
    setError(null);
    if (!was) tap();
    setPending((s) => new Set(s).add(p.id));
    patch(p.id, (x) => ({ ...x, saved: !was }));
    try {
      if (was) await unsavePosting(p.id);
      else await savePosting(p.id);
      if (was) onUnsaved?.(p.id);
    } catch (e) {
      patch(p.id, (x) => ({ ...x, saved: was })); // rollback
      setError(e instanceof Error ? e.message : "Couldn't update your saved list.");
    } finally {
      setPending((s) => {
        const n = new Set(s);
        n.delete(p.id);
        return n;
      });
    }
  }

  function created(app: ApplicationDetail) {
    patch(app.posting.id, (x) => ({ ...x, application: { id: app.id, status: app.status } }));
    tap();
    setJustApplied(app.posting.id);
    setReturned((r) => (r?.id === app.posting.id ? null : r));
    setApplying(null);
  }

  return (
    <>
      {error && (
        <div className="mb-3">
          <ErrorNote>{error}</ErrorNote>
        </div>
      )}
      <ul className="space-y-3">
        {items.map((p) => (
          <li key={p.id}>
            <PostingMorph postingId={p.id}>
              <PostingCard
                posting={p}
                onToggleSave={toggleSave}
                onApply={setApplying}
                saving={pending.has(p.id)}
                focusApplication={justApplied === p.id}
                onOpen={(x) => !x.application && noteOpened(x.id)}
                returned={
                  returned?.id === p.id
                    ? {
                        busy: returned.busy,
                        error: returned.error,
                        onYes: () => logReturned(p),
                        onNotYet: () => {
                          noteNotYet(p.id);
                          setReturned(null);
                        },
                      }
                    : undefined
                }
              />
            </PostingMorph>
          </li>
        ))}
      </ul>
      <ApplyDialog posting={applying} onClose={() => setApplying(null)} onCreated={created} />
    </>
  );
}
