// Coming back to a list, waiting for one, saving, and coming back from a posting.
import { expect, test, type Page } from "@playwright/test";
import { errorNote, signInDemo } from "./helpers";

const cards = (page: Page) => page.getByTestId("posting-card");
const feedRequests = (page: Page) =>
  page.evaluate(
    () =>
      ((window as unknown as { __step1Requests?: string[] }).__step1Requests ?? []).filter((r) => r.startsWith("GET /feed?"))
        .length
  );

test.beforeEach(async ({ page }) => {
  await signInDemo(page);
});

test("Back returns to the same list at the same place, without asking again", async ({ page }) => {
  await page.getByTestId("load-more").click();
  await expect(cards(page)).toHaveCount(40);
  const target = cards(page).nth(33);
  await target.scrollIntoViewIfNeeded();
  const before = (await target.boundingBox())!.y;
  const asked = await feedRequests(page);

  await target.getByTestId("tailor-button").click();
  await expect(page).toHaveURL(/\/tailor/);
  await page.goBack();
  await expect(cards(page)).toHaveCount(40);
  await expect.poll(async () => Math.abs((await target.boundingBox())!.y - before)).toBeLessThan(40);
  expect(await feedRequests(page)).toBe(asked);
});

test("a list left for over five minutes is shown at once and refreshed whole", async ({ page }) => {
  await page.getByTestId("load-more").click();
  await expect(cards(page)).toHaveCount(40);
  const asked = await feedRequests(page);
  await cards(page).first().getByTestId("tailor-button").click();
  await expect(page).toHaveURL(/\/tailor/);
  await page.evaluate(() => {
    const now = Date.now;
    Date.now = () => now() + 6 * 60_000;
  });
  await page.goBack();
  await expect(cards(page)).toHaveCount(40);
  await expect.poll(() => feedRequests(page)).toBeGreaterThan(asked);
  await page.waitForTimeout(600);
  await expect(cards(page)).toHaveCount(40);
});

test("a change made on another screen shows in the kept list", async ({ page }) => {
  const save = cards(page).filter({ has: page.getByRole("button", { name: "Save", exact: true }) }).first();
  const id = await save.getAttribute("data-posting-id");
  const star = page.locator(`[data-posting-id="${id}"]`).getByTestId("save-toggle");
  await star.click();
  await expect(star).toHaveAttribute("aria-disabled", "false");
  await page.getByRole("link", { name: "Saved" }).click();
  await expect(page).toHaveURL(/\/saved$/);
  await star.click();
  await expect(star).toHaveCount(0);
  await page.goBack();
  await expect(star).toHaveAttribute("aria-pressed", "false");
});

test("signing out forgets the list", async ({ page }) => {
  await page.getByTestId("load-more").click();
  await expect(cards(page)).toHaveCount(40);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);
  await signInDemo(page);
  await expect(cards(page)).toHaveCount(20);
});

test("changing a filter keeps the old list up instead of flashing placeholders", async ({ page }) => {
  await page.evaluate(() => {
    const w = window as unknown as { __flash: number };
    w.__flash = 0;
    new MutationObserver(() => {
      if (document.querySelector("#content .animate-pulse")) w.__flash++;
    }).observe(document.body, { subtree: true, childList: true });
  });
  await page.getByRole("checkbox", { name: "Security" }).check();
  await expect(page.locator('[aria-busy="true"]')).toBeVisible();
  await expect(page.getByTestId("feed-total")).toHaveText("52 postings, newest first"); // still the old list's
  await expect(page.getByTestId("feed-total")).toContainText("your filters");
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0);
  expect(await page.evaluate(() => (window as unknown as { __flash: number }).__flash)).toBe(0);
});

test("the star moves when saving, and only then", async ({ page }) => {
  await expect(page.locator(".star-pop")).toHaveCount(0);
  await page.evaluate(() => {
    const w = window as unknown as { __pops: number };
    w.__pops = 0;
    document.addEventListener("animationstart", (e) => e.animationName === "star-pop" && w.__pops++);
  });
  const pops = () => page.evaluate(() => (window as unknown as { __pops: number }).__pops);
  const card = cards(page).filter({ has: page.getByRole("button", { name: "Save", exact: true }) }).first();
  const id = await card.getAttribute("data-posting-id");
  const star = page.locator(`[data-posting-id="${id}"]`).getByTestId("save-toggle");
  await star.click();
  await expect.poll(pops).toBe(1);
  await expect(star).toHaveAttribute("aria-disabled", "false");
  await star.click();
  await expect(star).toHaveAttribute("aria-pressed", "false");
  await page.waitForTimeout(300);
  expect(await pops()).toBe(1);
});

/** Open a posting, then come back to the tab after `seconds`. */
async function visitPosting(page: Page, id: string, seconds: number) {
  await page.evaluate(
    ([postingId, s]) => {
      const link = document.querySelector<HTMLAnchorElement>(`[data-posting-id="${postingId}"] h2 a`)!;
      link.addEventListener("click", (e) => e.preventDefault(), { once: true });
      link.click();
      const show = (state: string) => {
        Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
        document.dispatchEvent(new Event("visibilitychange"));
      };
      show("hidden");
      const now = Date.now;
      Date.now = () => now() + Number(s) * 1000;
      show("visible");
    },
    [id, seconds] as const
  );
}

test("back from a posting: asks once, and Yes logs it", async ({ page }) => {
  const card = cards(page).filter({ has: page.getByTestId("apply-button") }).first();
  const id = (await card.getAttribute("data-posting-id"))!;
  const mine = page.locator(`[data-posting-id="${id}"]`);
  const waiting = page.getByTestId("waiting-count").first();
  await expect(waiting).toContainText("1");

  await visitPosting(page, id, 10); // a look, not an application
  await expect(page.getByTestId("did-you-apply")).toHaveCount(0);

  await visitPosting(page, id, 60);
  await expect(mine.getByTestId("did-you-apply")).toContainText("Did you apply?");
  await page.evaluate(() => localStorage.setItem("step1.mock.fail", "POST /applications"));
  await mine.getByRole("button", { name: "Yes, log it" }).click();
  await expect(errorNote(page)).toContainText("The server had a problem");
  await mine.getByRole("button", { name: "Yes, log it" }).click();
  await expect(mine.getByTestId("application-link")).toContainText("Applied");
  await expect(page.getByTestId("did-you-apply")).toHaveCount(0);
  await expect(waiting).toContainText("2");
});

test("back from a posting: still asks when the phone dropped the tab meanwhile", async ({ page }) => {
  const id = await cards(page).filter({ has: page.getByTestId("apply-button") }).first().getAttribute("data-posting-id");
  await page.evaluate(
    (postingId) =>
      sessionStorage.setItem("step1.opened", JSON.stringify({ id: postingId, away: 0, hiddenAt: Date.now() - 60_000 })),
    id
  );
  await page.reload();
  await expect(page.locator(`[data-posting-id="${id}"]`).getByTestId("did-you-apply")).toBeVisible();
});

test("back from a posting: Not yet is remembered", async ({ page }) => {
  const id = (await cards(page).filter({ has: page.getByTestId("apply-button") }).first().getAttribute("data-posting-id"))!;
  await visitPosting(page, id, 60);
  await page.getByRole("button", { name: "Not yet" }).click();
  await expect(page.getByTestId("did-you-apply")).toHaveCount(0);
  await visitPosting(page, id, 60);
  await page.waitForTimeout(200);
  await expect(page.getByTestId("did-you-apply")).toHaveCount(0);
});

test("one event already reads as a timeline, and an interview gets its moment once", async ({ page }) => {
  await page.goto("/application?id=15");
  await expect(page.getByTestId("timeline-event")).toHaveCount(1);
  await expect(page.getByTestId("timeline-waiting")).toContainText("Waiting on a reply");
  await page.locator('[data-testid="transition-button"][data-kind="interview_scheduled"]').click();
  await page.getByTestId("save-event").click();
  await expect(page.getByTestId("peak")).toContainText("with ");
  await expect(page.getByTestId("timeline-waiting")).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("timeline-event")).toHaveCount(2);
  await expect(page.getByTestId("peak")).toHaveCount(0);
});

test("a card becomes the page it opens", async ({ page }) => {
  await page.getByRole("link", { name: "Applications" }).click();
  await expect(page.getByTestId("application-row").first()).toBeVisible();
  await page.evaluate(() => {
    const w = window as unknown as { __morphs: string[] };
    w.__morphs = [];
    const look = () => {
      for (const a of document.getAnimations()) {
        const el = (a.effect as KeyframeEffect | null)?.pseudoElement;
        if (el?.startsWith("::view-transition-group")) w.__morphs.push(el);
      }
      requestAnimationFrame(look);
    };
    look();
  });
  await page.getByTestId("application-row").first().click();
  await expect(page.getByTestId("timeline")).toBeVisible();
  const morphs = await page.evaluate(() => (window as unknown as { __morphs: string[] }).__morphs);
  expect(morphs.some((m) => !/root|site-/.test(m))).toBe(true);
});
