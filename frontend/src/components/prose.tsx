// Shared pieces of the two public, long-form pages (About and Privacy):
// serif prose, sans for labels, hairline rules.
//
// Below lg it is one narrow column: hero, then each Section as a label over
// its content, separated by a rule. From lg up the page widens; the hero
// spans the width and each Section becomes a row with the label in a left
// column (sticky while that section scrolls past) and the content on the
// right. Prose keeps its measure either way.
import Link from "next/link";
import type { ReactNode } from "react";
import { SiteFooter } from "./SiteFooter";

export function Rule() {
  return <hr className="my-11 border-0 border-t border-[var(--line)]" />;
}

export function SectionLabel({ children }: { children: ReactNode }) {
  return (
    <h2 className="font-ui mb-[18px] text-[0.76rem] font-semibold uppercase tracking-[0.12em] text-[var(--accent)]">
      {children}
    </h2>
  );
}

/** Width of the label column at lg and up, plus the gap after it. */
const LABEL_COL = "lg:grid-cols-[240px_minmax(0,1fr)] lg:gap-x-16";
/** Left offset that lines a block up with the Section content column. */
export const CONTENT_OFFSET = "lg:ml-[304px]";

/**
 * One titled part of a prose page. The rule above it replaces the old
 * <Rule/> between sections. `className` and `labelClassName` let a section
 * restyle its own box (the About contact card does).
 */
export function Section({
  label,
  children,
  className = "",
  bodyClassName = "",
  testId,
}: {
  label: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
  testId?: string;
}) {
  return (
    <section
      data-testid={testId}
      className={`mt-11 border-t border-[var(--line)] pt-11 lg:mt-14 lg:grid lg:pt-14 ${LABEL_COL} ${className}`}
    >
      <div className="lg:sticky lg:top-10 lg:self-start">
        <SectionLabel>{label}</SectionLabel>
      </div>
      <div className={`min-w-0 ${bodyClassName}`}>{children}</div>
    </section>
  );
}

/** The h1 and intro line that open a prose page. */
export function Hero({ title, children }: { title: ReactNode; children: ReactNode }) {
  return (
    <header>
      <h1 className="mb-5 text-[clamp(2rem,6vw,2.85rem)] font-semibold leading-[1.12] tracking-[-0.02em] [text-wrap:balance] lg:mb-7 lg:max-w-[22ch] lg:text-[3.6rem] lg:leading-[1.06]">
        {title}
      </h1>
      <p className="m-0 max-w-[56ch] text-[1.1rem] text-[var(--ink-2)] lg:text-[1.3rem]">{children}</p>
    </header>
  );
}

/** Paragraph spacing and measure for a run of prose. */
export function Paragraphs({ children }: { children: ReactNode }) {
  return <div className="[&>p]:mb-[18px] [&>p]:max-w-[62ch] [&>p:last-child]:mb-0">{children}</div>;
}

export function ProsePage({ here, children }: { here: string; children: ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col">
      <main className="mx-auto w-full max-w-[660px] px-5 pb-20 pt-14 lg:max-w-[1180px] lg:px-10 lg:pb-28 font-prose text-base leading-[1.65] text-[var(--ink)]">
        <nav aria-label="Breadcrumb" className="font-ui mb-14 flex flex-wrap items-baseline gap-[14px] text-[0.78rem]">
          <Link href="/" className="font-semibold tracking-[0.02em] text-[var(--ink)] no-underline">
            StEP1
          </Link>
          <span aria-current="page" className="text-[var(--ink-3)]">
            {here}
          </span>
        </nav>
        {children}
      </main>
      <SiteFooter />
    </div>
  );
}
