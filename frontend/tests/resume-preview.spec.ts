// The live PDF preview of a resume: beside the editor on wide screens,
// following the text about a second after typing stops (and paced to stay
// under the API's limit), behind a Preview button on narrower ones.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { expectNoHorizontalScroll, signInDemo } from "./helpers";

const requests = (page: Page) =>
  page.evaluate(() => (window as unknown as { __step1Requests?: string[] }).__step1Requests ?? []);
const count = async (page: Page, line: string) => (await requests(page)).filter((r) => r === line).length;
const lastBody = (page: Page, line: string) =>
  page.evaluate((l) => {
    const w = window as unknown as { __step1Requests?: string[]; __step1Bodies?: Record<string, unknown>[] };
    return (w.__step1Bodies ?? [])[(w.__step1Requests ?? []).lastIndexOf(l)];
  }, line);

async function axeClean(page: Page, what: string) {
  await page.evaluate(() => document.fonts.ready);
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`), what).toEqual([]);
}

async function openBaseEditor(page: Page) {
  await signInDemo(page);
  await page.goto("/resume");
  await page.getByTestId("extract-base").click();
  await expect(page.getByTestId("resume-editor")).toBeVisible();
}

const box = (page: Page, name: string) => page.getByRole("textbox", { name, exact: true });

test.describe("the live preview, side by side", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("appears beside the editor and follows edits about a second after typing stops", async ({ page }) => {
    await openBaseEditor(page);
    const preview = page.getByTestId("resume-preview");
    const frame = preview.getByTestId("preview-frame");
    await expect(frame).toHaveAttribute("src", /^blob:/);
    await expect(preview.getByTestId("preview-pages")).toHaveText("1 page");
    await expect(page.getByTestId("open-preview")).toHaveCount(0); // no button: it is already on screen

    // beside the editor, and still in view after scrolling down the editor
    const ed = (await page.getByTestId("resume-editor").boundingBox())!;
    const pv = (await preview.boundingBox())!;
    expect(pv.x).toBeGreaterThan(ed.x + ed.width);
    await page.getByRole("button", { name: "Add section" }).scrollIntoViewIfNeeded();
    const pv2 = (await preview.boundingBox())!;
    expect(pv2.y).toBeGreaterThanOrEqual(0);
    expect(pv2.y).toBeLessThan(120);

    const before = await count(page, "POST /resume/preview");
    const firstSrc = await frame.getAttribute("src");
    const bullet = box(page, "Experience entry 1 bullet 1");
    await bullet.fill("");
    await bullet.pressSequentially("Led weekly study halls", { delay: 40 });
    await expect(page.getByTestId("preview-state")).toHaveText("Updating…");
    await expect(frame).not.toHaveAttribute("src", firstSrc!);
    await expect(page.getByTestId("preview-state")).toHaveText("Matches what you've typed.");
    // typing a phrase is one request, not one per key
    expect((await count(page, "POST /resume/preview")) - before).toBe(1);
    const sent = (await lastBody(page, "POST /resume/preview")) as { doc: { sections: { entries: { bullets: string[] }[] }[] } };
    expect(sent.doc.sections[1].entries[0].bullets[0]).toBe("Led weekly study halls");
    expect(sent.doc).not.toHaveProperty("skill_inventory");
  });

  test("warns when it runs to two pages, and clears when cut back", async ({ page }) => {
    await openBaseEditor(page);
    const pages = page.getByTestId("preview-pages");
    await expect(pages).toHaveText("1 page");
    const job = page.getByRole("region", { name: "Experience" }).getByTestId("resume-entry").first();
    const add = job.getByRole("button", { name: "Add bullet to Experience entry 1" });
    for (let n = 3; n <= 12; n++) {
      await add.click();
      await box(page, `Experience entry 1 bullet ${n}`).fill(`Bullet ${n}: ${"long detail about the work and its result ".repeat(6)}`.slice(0, 280));
    }
    await expect(pages).toHaveText("2 pages, cut something");
    await expect(pages).toHaveClass(/text-warn/);
    for (let n = 12; n >= 3; n--) await job.getByRole("button", { name: `Remove Experience entry 1 bullet ${n}` }).click();
    await expect(pages).toHaveText("1 page");
  });

  test("a saved resume previews from the saved copy; edits preview as typed", async ({ page }) => {
    await openBaseEditor(page);
    await page.getByTestId("save-base").click();
    await expect(page.getByTestId("base-status")).toHaveText("Saved.");
    await page.goto("/tailor");
    await page.getByTestId("job-text").fill("Data analyst intern. SQL, Python, Tableau.");
    await page.getByTestId("tailor-text").click();
    await expect(page.getByTestId("tailor-report")).toBeVisible({ timeout: 10_000 });
    // not saved yet: the draft is sent
    await expect(page.getByTestId("preview-frame")).toHaveAttribute("src", /^blob:/);
    expect(await count(page, "POST /resume/preview")).toBeGreaterThan(0);
    await page.getByTestId("save-tailored").click();
    await expect(page.getByTestId("tailored-status")).toContainText("Saved.");
    await expect.poll(async () => (await requests(page)).some((r) => /^GET \/resumes\/\d+\/preview$/.test(r))).toBe(true);
    await expect(page.getByTestId("preview-state")).toHaveText("As saved.");

    await page.getByTestId("tailored-status").getByRole("link", { name: "Saved resumes" }).click();
    await expect(page).toHaveURL(/\/resumes$/);
    await page.getByTestId("saved-resume").getByRole("link", { name: /^Open / }).click();
    await expect(page).toHaveURL(/\/resumes\/edit\?id=\d+$/);
    await expect(page.getByTestId("preview-frame")).toHaveAttribute("src", /^blob:/);
    await expect(page.getByTestId("preview-state")).toHaveText("As saved.");
    const reqs = await requests(page);
    expect(reqs.at(-1)).toMatch(/^GET \/resumes\/\d+\/preview$/);
    await box(page, "Experience entry 1 bullet 1").fill("Tutor 16 students a week");
    await expect(page.getByTestId("preview-state")).toHaveText("Matches what you've typed.");
    expect(await count(page, "POST /resume/preview")).toBeGreaterThan(0);
  });

  test("steady typing with short pauses sends nothing until it stops, then one request", async ({ page }) => {
    await openBaseEditor(page);
    await expect(page.getByTestId("preview-pages")).toHaveText("1 page");
    const before = await count(page, "POST /resume/preview");
    const bullet = box(page, "Experience entry 1 bullet 1");
    await bullet.click();
    await page.keyboard.press("End");
    for (let i = 0; i < 8; i++) {
      await page.keyboard.type(` w${i}`);
      await page.waitForTimeout(600); // under the one second of quiet it waits for
    }
    expect(await count(page, "POST /resume/preview")).toBe(before);
    await expect(page.getByTestId("preview-state")).toHaveText("Matches what you've typed.");
    expect(await count(page, "POST /resume/preview")).toBe(before + 1);
  });

  test("two edits close together are at least two seconds apart, never overlapping", async ({ page }) => {
    await openBaseEditor(page);
    await expect(page.getByTestId("preview-pages")).toHaveText("1 page");
    const before = await count(page, "POST /resume/preview");
    const bullet = box(page, "Experience entry 1 bullet 1");
    await bullet.fill("First edit");
    await expect.poll(() => count(page, "POST /resume/preview"), { intervals: [50] }).toBe(before + 1);
    const t1 = Date.now();
    await bullet.fill("Second edit");
    await expect.poll(() => count(page, "POST /resume/preview"), { intervals: [50], timeout: 10_000 }).toBe(before + 2);
    expect(Date.now() - t1).toBeGreaterThanOrEqual(1800);
    await expect(page.getByTestId("preview-state")).toHaveText("Matches what you've typed.");
    const sent = (await lastBody(page, "POST /resume/preview")) as { doc: { sections: { entries: { bullets: string[] }[] }[] } };
    expect(sent.doc.sections[1].entries[0].bullets[0]).toBe("Second edit");
  });

  test("over the hourly limit: previews pause, the last one stays, editing and saving carry on", async ({ page }) => {
    await openBaseEditor(page);
    await expect(page.getByTestId("preview-pages")).toHaveText("1 page");
    const src = await page.getByTestId("preview-frame").getAttribute("src");
    await page.evaluate(() => localStorage.setItem("step1.mock.fail", "429 always POST /resume/preview"));
    await box(page, "Experience entry 1 bullet 1").fill("Tutor 20 students a week");
    const paused = page.getByTestId("preview-paused");
    await expect(paused).toContainText("Previews are paused. You've used previews a lot today. Try again");
    await expect(paused).toContainText("This is the last preview. You can keep editing and saving as usual.");
    await expect(page.getByTestId("preview-frame")).toHaveAttribute("src", src!);
    // more typing sends nothing while paused
    const n = await count(page, "POST /resume/preview");
    await box(page, "Experience entry 1 bullet 1").fill("Tutor 21 students a week");
    await page.waitForTimeout(2500);
    expect(await count(page, "POST /resume/preview")).toBe(n);
    await page.getByTestId("save-base").click();
    await expect(page.getByTestId("base-status")).toHaveText("Saved.");
    await axeClean(page, "preview paused");

    await page.evaluate(() => localStorage.removeItem("step1.mock.fail"));
    await paused.getByRole("button", { name: "Try a preview now" }).click();
    await expect(paused).toHaveCount(0);
    await expect(page.getByTestId("preview-frame")).not.toHaveAttribute("src", src!);
    const sent = (await lastBody(page, "POST /resume/preview")) as { doc: { sections: { entries: { bullets: string[] }[] }[] } };
    expect(sent.doc.sections[1].entries[0].bullets[0]).toBe("Tutor 21 students a week");
  });

  test("a failed preview says so and can be tried again", async ({ page }) => {
    await signInDemo(page);
    await page.evaluate(() => localStorage.setItem("step1.mock.fail", "500 always POST /resume/preview"));
    await page.goto("/resume");
    await page.getByTestId("extract-base").click();
    await expect(page.getByTestId("resume-preview")).toContainText("The server had a problem.");
    await page.evaluate(() => localStorage.removeItem("step1.mock.fail"));
    await page.getByRole("button", { name: "Try the preview again" }).click();
    await expect(page.getByTestId("preview-pages")).toHaveText("1 page");
  });

  for (const scheme of ["light", "dark"] as const) {
    test(`editor with preview passes axe (${scheme})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await openBaseEditor(page);
      await expect(page.getByTestId("preview-pages")).toHaveText("1 page");
      await axeClean(page, `base editor with preview, ${scheme}`);
      await expectNoHorizontalScroll(page);
    });
  }
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true });

  for (const scheme of ["light", "dark"] as const) {
    test(`a Preview button opens it; it fits and passes axe (${scheme})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await openBaseEditor(page);
      await expect(page.getByTestId("resume-preview")).toHaveCount(0);
      expect(await count(page, "POST /resume/preview")).toBe(0); // nothing fetched until asked
      await expectNoHorizontalScroll(page);
      await page.getByTestId("open-preview").click();
      const dialog = page.getByRole("dialog", { name: "Preview" });
      await expect(dialog.getByTestId("preview-frame")).toHaveAttribute("src", /^blob:/);
      await expect(dialog.getByTestId("preview-pages")).toHaveText("1 page");
      await expect(dialog.getByRole("link", { name: /Open the PDF/ })).toHaveAttribute("href", /^blob:/);
      const d = (await dialog.boundingBox())!;
      expect(d.x).toBeGreaterThanOrEqual(0);
      expect(d.x + d.width).toBeLessThanOrEqual(375);
      await expectNoHorizontalScroll(page);
      await axeClean(page, `preview dialog at 375, ${scheme}`);
      await page.keyboard.press("Escape");
      await expect(dialog).toBeHidden();
      await expect(page.getByTestId("open-preview")).toBeFocused();
    });
  }
});
