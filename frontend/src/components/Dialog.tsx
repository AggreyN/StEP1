"use client";
// Native <dialog>, opened with showModal(). The browser then does the
// keyboard work: focus stays inside while it is open, Esc closes it, and
// focus returns to whatever opened it when it closes. Focus starts on the
// element marked data-autofocus, or on the first control if there is none.
// `sheet` renders as a bottom sheet, used for the mobile filter panel. Its
// top edge can be dragged: it follows the thumb, and closes past a quarter of
// its height or on a flick.
import { useEffect, useRef, type ReactNode, type TouchEvent } from "react";
import { XIcon } from "./icons";

const CLOSE_FRACTION = 0.25;
const FLICK_PX_PER_MS = 0.5;
const SETTLE_MS = 180;

export function Dialog({
  open,
  onClose,
  title,
  children,
  sheet = false,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
  sheet?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) {
      d.style.transition = d.style.translate = ""; // where the last drag left it
      d.showModal();
      d.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    }
    if (!open && d.open) d.close();
  }, [open]);

  // Moved through the element's style object, not React's `style`, which the
  // Content-Security-Policy would block in the exported HTML.
  const drag = useRef<{ from: number; y: number; at: number; speed: number } | null>(null);
  const settle = (d: HTMLDialogElement, y: string) => {
    d.style.transition = `translate ${SETTLE_MS}ms ease-out`;
    d.style.translate = `0 ${y}`;
  };
  const handle = {
    onTouchStart(e: TouchEvent) {
      const y = e.touches[0].clientY;
      drag.current = { from: y, y, at: e.timeStamp, speed: 0 };
      if (ref.current) ref.current.style.transition = "none";
    },
    onTouchMove(e: TouchEvent) {
      const g = drag.current;
      if (!g || !ref.current) return;
      const y = e.touches[0].clientY;
      drag.current = { from: g.from, y, at: e.timeStamp, speed: (y - g.y) / Math.max(1, e.timeStamp - g.at) };
      ref.current.style.translate = `0 ${Math.max(0, y - g.from)}px`;
    },
    onTouchEnd(e: TouchEvent) {
      const g = drag.current;
      const d = ref.current;
      drag.current = null;
      if (!g || !d) return;
      const moved = g.y - g.from;
      // A finger that stopped before lifting isn't flicking.
      const speed = e.timeStamp - g.at < 80 ? g.speed : 0;
      if (moved > d.offsetHeight * CLOSE_FRACTION || (moved > 0 && speed > FLICK_PX_PER_MS)) {
        settle(d, "100%");
        setTimeout(onClose, SETTLE_MS);
      } else {
        settle(d, "0px");
      }
    },
    onTouchCancel() {
      drag.current = null;
      if (ref.current) settle(ref.current, "0px");
    },
  };

  const pos = sheet
    ? "mt-auto mb-0 w-full max-w-none rounded-t-card max-h-[85vh]"
    : "m-auto w-[calc(100%-2rem)] max-w-md rounded-card max-h-[90vh]";

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => {
        if (e.target === ref.current) onClose(); // backdrop click
      }}
      aria-label={title}
      className={`${pos} overflow-hidden border border-line bg-surface p-0 text-fg`}
    >
      {open && (
        <div className="flex max-h-[inherit] flex-col">
          <div
            {...(sheet ? handle : {})}
            data-testid={sheet ? "sheet-handle" : undefined}
            className={`relative flex items-center justify-between border-b border-line px-4 ${sheet ? "touch-none pb-2 pt-4" : "py-3"}`}
          >
            {sheet && (
              <span aria-hidden className="absolute left-1/2 top-1.5 h-1 w-9 -translate-x-1/2 rounded-chip bg-line-strong" />
            )}
            <h2 className="text-base font-semibold">{title}</h2>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close"
              className="press -mr-2 inline-flex h-9 w-9 items-center justify-center rounded-control text-muted hover:bg-surface-2 hover:text-fg"
            >
              <XIcon />
            </button>
          </div>
          <div className={`overflow-y-auto overscroll-contain p-4 ${sheet ? "pb-[calc(1rem+env(safe-area-inset-bottom))]" : ""}`}>{children}</div>
        </div>
      )}
    </dialog>
  );
}
