// The card you press becomes the page it opens: the same posting drawn on
// two screens carries one name, and the browser moves one into the other.
// A browser without view transitions cuts straight across, as before.
import { ViewTransition, type ReactNode } from "react";

/** `children` must be a single element, and a posting may appear only once
 *  per screen: two elements with one name cancel the transition. */
export function PostingMorph({ postingId, children }: { postingId: string; children: ReactNode }) {
  return (
    <ViewTransition name={`posting-${postingId}`} share="posting-morph" default="none">
      {children}
    </ViewTransition>
  );
}
