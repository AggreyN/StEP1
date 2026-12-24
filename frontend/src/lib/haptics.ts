/** A short tick on phones that can do it: Android, outside Firefox. Safari
 *  has never had the Vibration API, so on an iPhone this does nothing, and
 *  nothing may depend on it: the press states and the star are the feedback. */
export function tap(ms = 10) {
  if (typeof navigator === "undefined" || !("vibrate" in navigator)) return;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  try {
    navigator.vibrate(ms);
  } catch {
    // blocked by the browser
  }
}
