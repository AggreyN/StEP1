// Each resume entry has two lists: plain lines (a skills row, coursework)
// and bullets. Edited separately, saved as separate fields, reordered from
// the keyboard, with the API's limits on bullets.
import { expect, test, type Page } from "@playwright/test";
import { signInDemo } from "./helpers";

const lastBody = (page: Page, line: string) =>
  page.evaluate((l) => {
    const w = window as unknown as { __step1Requests?: string[]; __step1Bodies?: Record<string, unknown>[] };
    return (w.__step1Bodies ?? [])[(w.__step1Requests ?? []).lastIndexOf(l)];
  }, line);

async function openBaseEditor(page: Page) {
  await signInDemo(page);
  await page.goto("/resume");
  await page.getByTestId("extract-base").click();
  await expect(page.getByTestId("resume-editor")).toBeVisible();
}

const box = (page: Page, name: string) => page.getByRole("textbox", { name, exact: true });

test("lines and bullets are separate lists, saved as separate fields", async ({ page }) => {
  await openBaseEditor(page);
  const education = page.getByRole("region", { name: "Education" }).getByTestId("resume-entry").first();
  await expect(education.getByTestId("resume-line")).toHaveCount(1);
  await expect(education.getByTestId("resume-bullet")).toHaveCount(0);
  await expect(box(page, "Education entry 1 line 1")).toHaveValue(/^Relevant coursework/);
  await expect(education.getByText("Plain rows under the heading, with no bullet")).toBeVisible();
  await expect(education.getByText(/Bullet points, up to 12\. Use \*\*double stars\*\* for bold/)).toBeVisible();

  const job = page.getByRole("region", { name: "Experience" }).getByTestId("resume-entry").first();
  await expect(job.getByTestId("resume-bullet")).toHaveCount(2);
  await expect(job.getByTestId("resume-line")).toHaveCount(0);

  // a line on the job, a bullet on the education entry
  await job.getByRole("button", { name: "Add line to Experience entry 1" }).click();
  await box(page, "Experience entry 1 line 1").fill("Python, Java");
  await education.getByRole("button", { name: "Add bullet to Education entry 1" }).click();
  await box(page, "Education entry 1 bullet 1").fill("Dean's List, four semesters");
  // an empty bullet left behind is dropped on save
  await job.getByRole("button", { name: "Add bullet to Experience entry 1" }).click();

  await page.getByTestId("save-base").click();
  await expect(page.getByTestId("base-status")).toHaveText("Saved.");
  const put = (await lastBody(page, "PUT /resume/base")) as { sections: { entries: { lines: string[]; bullets: string[] }[] }[] };
  expect(put.sections[0].entries[0].lines).toEqual([expect.stringMatching(/^Relevant coursework/)]);
  expect(put.sections[0].entries[0].bullets).toEqual(["Dean's List, four semesters"]);
  expect(put.sections[1].entries[0].lines).toEqual(["Python, Java"]);
  expect(put.sections[1].entries[0].bullets).toHaveLength(2);

  await page.reload();
  await expect(box(page, "Experience entry 1 line 1")).toHaveValue("Python, Java");
  await expect(box(page, "Education entry 1 bullet 1")).toHaveValue("Dean's List, four semesters");
});

test("bullets: a hint past 230 characters, a stop at 300, and at most 12", async ({ page }) => {
  await openBaseEditor(page);
  const job = page.getByRole("region", { name: "Experience" }).getByTestId("resume-entry").first();
  const first = box(page, "Experience entry 1 bullet 1");
  await first.fill("y".repeat(240));
  await expect(job.getByText("240 of about 230 characters. Long for a bullet; consider trimming.")).toBeVisible();
  await first.fill("y".repeat(320));
  await expect(first).toHaveValue("y".repeat(300));
  await expect(job.getByText("300 of 300 characters, the most a bullet can have.")).toBeVisible();

  const add = job.getByRole("button", { name: "Add bullet to Experience entry 1" });
  for (let n = 3; n <= 12; n++) await add.click();
  await expect(job.getByTestId("resume-bullet")).toHaveCount(12);
  await expect(add).toHaveCount(0);
  await expect(job.getByTestId("bullet-limit")).toHaveText("12 bullets is the most an entry can have.");
  await job.getByRole("button", { name: "Remove Experience entry 1 bullet 12" }).click();
  await expect(add).toBeVisible();
});

test("bullets reorder from the keyboard, and focus follows the bullet", async ({ page }) => {
  await openBaseEditor(page);
  const job = page.getByRole("region", { name: "Experience" }).getByTestId("resume-entry").first();
  await job.getByRole("button", { name: "Add bullet to Experience entry 1" }).click();
  await box(page, "Experience entry 1 bullet 3").fill("Ran review sessions before every midterm");

  // Tab from the third bullet's text to its "up" button, then Enter twice
  await box(page, "Experience entry 1 bullet 3").focus();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Move Experience entry 1 bullet 3 up" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(box(page, "Experience entry 1 bullet 2")).toHaveValue("Ran review sessions before every midterm");
  await expect(page.getByRole("button", { name: "Move Experience entry 1 bullet 2 up" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(box(page, "Experience entry 1 bullet 1")).toHaveValue("Ran review sessions before every midterm");
  await expect(page.getByRole("button", { name: "Move Experience entry 1 bullet 1 up" })).toBeFocused();
  // and back down with Space
  await page.keyboard.press("Tab");
  await page.keyboard.press(" ");
  await expect(box(page, "Experience entry 1 bullet 2")).toHaveValue("Ran review sessions before every midterm");
  await expect(page.getByRole("button", { name: "Move Experience entry 1 bullet 2 down" })).toBeFocused();
  await expect(box(page, "Experience entry 1 bullet 1")).toHaveValue(/^Tutor 15 students/);
});
