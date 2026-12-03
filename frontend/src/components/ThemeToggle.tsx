"use client";
import { useSyncExternalStore } from "react";
import { MoonIcon, SunIcon } from "./icons";

const KEY = "step1.theme";
const EVENT = "step1-theme";

function getSnapshot(): "light" | "dark" {
  const set = document.documentElement.dataset.theme;
  if (set === "light" || set === "dark") return set;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function subscribe(onChange: () => void) {
  window.addEventListener(EVENT, onChange);
  return () => window.removeEventListener(EVENT, onChange);
}

/** Flips the explicit theme in localStorage and on <html data-theme>. The
 * inline script in layout.tsx reads the same key before paint, so the
 * page's own colors are never wrong. useSyncExternalStore reads the DOM
 * attribute directly instead of copying it into state, and its contract
 * allows the server snapshot and the first client read to differ, so there
 * is nothing for hydration to disagree about. */
export function ThemeToggle({ className = "" }: { className?: string }) {
  const theme = useSyncExternalStore(subscribe, getSnapshot, () => "light");

  function toggle() {
    const next = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    window.localStorage.setItem(KEY, next);
    window.dispatchEvent(new Event(EVENT));
  }

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
      className={`rounded-chip p-1.5 text-muted hover:text-fg ${className}`}
    >
      {theme === "dark" ? <SunIcon /> : <MoonIcon />}
    </button>
  );
}
