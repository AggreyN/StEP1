// About and Privacy on a computer screen: from lg (1024px) each section is a
// row, label on the left and content on the right, with the label sticky
// while its section scrolls. Below lg it is the single column it always was.
// Checked at 1280, 1440 and 1920 wide and at 375, in both themes, with axe.
// SCREENSHOT_DIR=/some/dir also writes full-page screenshots.
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { expectNoHorizontalScroll } from "./helpers";

const DIR = process.env.SCREENSHOT_DIR;

async function boxes(page: Page, n: number) {
  const section = page.locator("main section").nth(n);
  const label = (await section.locator("h2").boundingBox())!;
  const body = (await section.locator(":scope > div").nth(1).boundingBox())!;
  return { section, label, body };
}

async function axeClean(page: Page, what: string) {
  await page.evaluate(() => document.fonts.ready);
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`), what).toEqual([]);
}

for (const width of [1280, 1440, 1920]) {
  test(`About and Privacy use two columns at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      for (const route of ["/about", "/privacy"]) {
        await page.goto(route, { waitUntil: "networkidle" });
        if (route === "/about") await expect(page.getByTestId("stat-active_postings")).toHaveText("4,769");

        const main = (await page.locator("main").boundingBox())!;
        expect(main.width, "wide page").toBeGreaterThan(1050);
        expect(main.width).toBeLessThanOrEqual(1180);

        // every section: label left, content right, top aligned
        const count = await page.locator("main section").count();
        for (let i = 0; i < count; i++) {
          const { label, body } = await boxes(page, i);
          expect(label.x + label.width, `${route} section ${i}`).toBeLessThan(body.x);
          expect(body.x - main.x, `${route} section ${i}`).toBeGreaterThan(220);
          expect(Math.abs(label.y - body.y), `${route} section ${i}`).toBeLessThan(12);
        }

        // prose keeps its measure even with all that width
        const para = (await page.locator("main section p").first().boundingBox())!;
        expect(para.width).toBeLessThan(760);

        // the label stays in view while its section scrolls
        const { section } = await boxes(page, 0);
        const sec = (await section.boundingBox())!;
        if (sec.height > 300) {
          await page.evaluate((y) => window.scrollTo(0, y), sec.y + 200);
          const h2 = (await section.locator("h2").boundingBox())!;
          expect(h2.y, `${route}: label sticks`).toBeGreaterThanOrEqual(0);
          expect(h2.y).toBeLessThan(80);
          await page.evaluate(() => window.scrollTo(0, 0));
        }

        await expectNoHorizontalScroll(page);
        await axeClean(page, `${route} at ${width}, ${scheme}`);
        if (DIR) await page.screenshot({ path: path.join(DIR, `wide-${width}${route.replace("/", "-")}-${scheme}.png`), fullPage: true });
      }
    }
  });
}

test("About roadmap and contact use the width at 1440", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/about");
  const items = page.getByTestId("about-roadmap").getByRole("listitem");
  const a = (await items.nth(0).boundingBox())!;
  const b = (await items.nth(1).boundingBox())!;
  expect(Math.abs(a.y - b.y), "roadmap reads across in two columns").toBeLessThan(2);
  expect(b.x).toBeGreaterThan(a.x + a.width);

  const contact = page.getByTestId("about-contact");
  const note = (await contact.getByText("Found a bug").boundingBox())!;
  const button = (await contact.getByRole("link", { name: "Contact me" }).boundingBox())!;
  expect(button.x, "the card sits beside its note").toBeGreaterThan(note.x + note.width);

  const stats = (await page.getByTestId("about-stats").boundingBox())!;
  const body = (await (await boxes(page, 1)).section.locator(":scope > div").nth(1).boundingBox())!;
  expect(Math.abs(stats.width - body.width), "stats span the content column").toBeLessThan(2);
});

test("below lg the pages stay one column", async ({ page }) => {
  for (const width of [375, 900]) {
    await page.setViewportSize({ width, height: 812 });
    for (const route of ["/about", "/privacy"]) {
      await page.goto(route);
      const count = await page.locator("main section").count();
      for (let i = 0; i < count; i++) {
        const { label, body } = await boxes(page, i);
        expect(body.y, `${route} ${width} section ${i}`).toBeGreaterThan(label.y + label.height - 1);
      }
      expect((await page.locator("main").boundingBox())!.width).toBeLessThanOrEqual(660);
      await expectNoHorizontalScroll(page);
      if (DIR && width === 375) await page.screenshot({ path: path.join(DIR, `narrow-375${route.replace("/", "-")}.png`), fullPage: true });
    }
  }
});
