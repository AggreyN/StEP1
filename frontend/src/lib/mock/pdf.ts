// Mock only: a small, real PDF of a resume, so the preview has something to
// show without the API. It is a rough layout (Helvetica, US Letter, simple
// wrapping by character count), not the real renderer. What matters is that
// it is a valid file, that it changes when the resume does, and that the
// page count it reports comes from the same layout.
import type { ResumeDoc } from "../types";

const PAGE_W = 612;
const PAGE_H = 792;
const MARGIN = 50;
const BOTTOM = 50;

type Run = { font: "F1" | "F2"; size: number; x: number; text: string; gap: number };

/** Keeps the text printable in a standard PDF font: ASCII only, and no
 *  markdown stars (the real file turns **x** into bold). */
function clean(s: string): string {
  return s
    .replace(/\*\*/g, "")
    .replace(/[‘’]/g, "'")
    .replace(/[“”]/g, '"')
    .replace(/[–—]/g, "-")
    .replace(/[^\x20-\x7e]/g, "?");
}

const esc = (s: string) => s.replace(/\\/g, "\\\\").replace(/\(/g, "\\(").replace(/\)/g, "\\)");

/** Wraps at roughly `width` characters. */
function wrap(text: string, width: number): string[] {
  const out: string[] = [];
  let line = "";
  for (const word of text.split(/\s+/).filter(Boolean)) {
    if (line && line.length + 1 + word.length > width) {
      out.push(line);
      line = word;
    } else line = line ? `${line} ${word}` : word;
    while (line.length > width) {
      out.push(line.slice(0, width));
      line = line.slice(width);
    }
  }
  if (line) out.push(line);
  return out;
}

function layout(doc: ResumeDoc): Run[] {
  const runs: Run[] = [];
  const add = (font: Run["font"], size: number, text: string, x = MARGIN, gap = size + 3) =>
    runs.push({ font, size, x, text: clean(text), gap });
  add("F2", 18, doc.name || " ", MARGIN, 24);
  if (doc.contact.length) add("F1", 9.5, doc.contact.join("  |  "), MARGIN, 18);
  for (const s of doc.sections) {
    add("F2", 11, (s.title || " ").toUpperCase(), MARGIN, 17);
    for (const e of s.entries) {
      if (e.heading || e.right) add("F2", 10, [e.heading, e.right].filter(Boolean).join("    "));
      if (e.sub || e.sub_right) add("F1", 10, [e.sub, e.sub_right].filter(Boolean).join("    "));
      for (const l of e.lines ?? []) for (const w of wrap(clean(l), 100)) add("F1", 10, w);
      for (const b of e.bullets ?? []) {
        wrap(clean(b), 94).forEach((w, i) => add("F1", 10, i === 0 ? `-  ${w}` : w, i === 0 ? MARGIN + 6 : MARGIN + 18));
      }
      runs[runs.length - 1].gap += 4;
    }
  }
  return runs;
}

/** The PDF and how many pages it came to. */
export function resumePdf(doc: ResumeDoc): { bytes: Uint8Array; pages: number } {
  const pages: string[][] = [[]];
  let y = PAGE_H - MARGIN;
  for (const r of layout(doc)) {
    if (y - r.size < BOTTOM) {
      pages.push([]);
      y = PAGE_H - MARGIN;
    }
    y -= r.size;
    pages[pages.length - 1].push(`BT /${r.font} ${r.size} Tf ${r.x} ${y.toFixed(1)} Td (${esc(r.text)}) Tj ET`);
    y -= r.gap - r.size;
  }

  // objects: 1 catalog, 2 pages, 3 and 4 fonts, then a page and its content per page
  const objects: string[] = [];
  const kids = pages.map((_, i) => `${5 + i * 2} 0 R`).join(" ");
  objects.push("<< /Type /Catalog /Pages 2 0 R >>");
  objects.push(`<< /Type /Pages /Kids [${kids}] /Count ${pages.length} >>`);
  objects.push("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>");
  objects.push("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>");
  for (let i = 0; i < pages.length; i++) {
    const stream = pages[i].join("\n");
    objects.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${PAGE_W} ${PAGE_H}] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents ${6 + i * 2} 0 R >>`
    );
    objects.push(`<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`);
  }
  let out = "%PDF-1.4\n";
  const offsets: number[] = [];
  objects.forEach((o, i) => {
    offsets.push(out.length);
    out += `${i + 1} 0 obj\n${o}\nendobj\n`;
  });
  const xref = out.length;
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const o of offsets) out += `${String(o).padStart(10, "0")} 00000 n \n`;
  out += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return { bytes: new TextEncoder().encode(out), pages: pages.length };
}
