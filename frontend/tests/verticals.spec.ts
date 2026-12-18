// Tech and business: the feed choice on the profile, the Feed filter, the
// business note, and the labels a business posting carries.
import { expect, test, type Page } from "@playwright/test";
import { signInDemo } from "./helpers";

const lastProfilePut = (page: Page) =>
  page.evaluate(() => {
    const w = window as unknown as { __step1Requests?: string[]; __step1Bodies?: Record<string, unknown>[] };
    const i = (w.__step1Requests ?? []).lastIndexOf("PUT /profile");
    return i === -1 ? null : (w.__step1Bodies ?? [])[i];
  });

async function chooseFeeds(page: Page, names: ("Tech" | "Business and finance")[]) {
  await page.goto("/onboarding");
  const group = page.getByTestId("verticals");
  await expect(group.getByRole("button", { name: /^Tech/ })).toBeVisible();
  for (const name of ["Tech", "Business and finance"] as const) {
    const button = group.getByRole("button", { name: new RegExp(`^${name}`) });
    const on = (await button.getAttribute("aria-pressed")) === "true";
    if (on !== names.includes(name)) await button.click();
  }
  await page.getByTestId("submit-profile").click();
  await expect(page).toHaveURL(/\/$/, { timeout: 15_000 });
}

test("a tech-only profile sees the switch, no business note and no business-only postings", async ({ page }) => {
  await signInDemo(page);
  await page.goto("/");
  await expect(page.getByTestId("posting-card").first()).toBeVisible();
  await expect(page.getByTestId("business-limits")).toHaveCount(0);
  await expect(page.getByTestId("vertical-filter")).toBeVisible();
  await expect(page.getByText("Sophomore Summer Analyst Program")).toHaveCount(0);
  // Business-only roles are not offered as filters to a tech-only profile.
  await expect(page.getByRole("checkbox", { name: "Investment Banking & M&A" })).toHaveCount(0);
});

test("choosing a feed the profile leaves out says how to turn it on", async ({ page }) => {
  await signInDemo(page);
  await page.goto("/");
  await page.getByTestId("vertical-filter").getByRole("radio", { name: "Business and finance" }).click();
  const off = page.getByTestId("off-feed");
  await expect(off).toContainText("Your profile doesn't include business and finance listings.");
  await expect(off).not.toContainText("\u2014");
  await expect(page.getByTestId("posting-card")).toHaveCount(0);
  await off.getByRole("link", { name: "Open your profile" }).click();
  await expect(page).toHaveURL(/\/onboarding$/);
});

test("choosing both feeds is saved, offers business fields, and shows the three limits", async ({ page }) => {
  await signInDemo(page);
  await page.goto("/onboarding");
  await expect(page.getByRole("button", { name: "+ Investment Banking & M&A" })).toHaveCount(0);
  await expect(page.getByTestId("unranked-feed")).toHaveCount(0);
  // Data & Business Analytics is in both feeds, so it alone would satisfy the
  // business side. Without it, nothing ranked is a business field.
  await page.getByRole("button", { name: "Remove Data & Business Analytics" }).click();
  await page.getByTestId("verticals").getByRole("button", { name: /^Business and finance/ }).click();
  await expect(page.getByRole("button", { name: "+ Investment Banking & M&A" })).toBeVisible();
  // The business fields arrive as their own group, and the page says why it matters.
  await expect(page.getByTestId("field-group").filter({ hasText: "Business and finance" })).toContainText("Investment Banking & M&A");
  await expect(page.getByTestId("unranked-feed")).toContainText("None of your ranked fields is in business and finance");
  await page.getByRole("button", { name: "+ Investment Banking & M&A" }).click();
  await expect(page.getByTestId("unranked-feed")).toHaveCount(0);
  await page.getByRole("button", { name: "Remove Investment Banking & M&A" }).click();
  await page.getByRole("button", { name: "+ Data & Business Analytics" }).click();

  await chooseFeeds(page, ["Tech", "Business and finance"]);
  expect((await lastProfilePut(page))?.verticals).toEqual(["tech", "business"]);

  const note = page.getByTestId("business-limits");
  await expect(note).toBeVisible();
  await note.getByText("What the business listings can't show").click();
  await expect(note).toContainText("McKinsey, Bain, BCG and the Big Four");
  await expect(note).toContainText("conversations with people at the firm");
  await expect(note).toContainText("Classes can fill months before the listed deadline");
  await expect(note).not.toContainText("—");

  await expect(page.getByTestId("vertical-filter")).toBeVisible();
});

test("the Feed filter narrows to one feed, and a posting in both says so", async ({ page }) => {
  await signInDemo(page);
  await chooseFeeds(page, ["Tech", "Business and finance"]);

  await page.getByTestId("vertical-filter").getByRole("radio", { name: "Business and finance" }).click();
  await expect(page).toHaveURL(/vertical=business/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Business and finance matches");
  const early = page.getByTestId("posting-card").filter({ hasText: "Sophomore Summer Analyst Program" });
  await expect(early).toBeVisible();
  await expect(early.getByTestId("early-tag")).toHaveText("Early program");
  await expect(early.getByTestId("class-of")).toHaveText("Class of 2029");
  await expect(early.getByTestId("apply-by")).toContainText("Apply by Jan 15");

  // A data role at a bank is in both feeds.
  const both = page.getByTestId("posting-card").filter({ hasText: "Business Analyst Intern" });
  await expect(both.getByTestId("both-tag")).toHaveText("Tech and business");

  await page.getByTestId("vertical-filter").getByRole("radio", { name: "Tech" }).click();
  await expect(page.getByText("Sophomore Summer Analyst Program")).toHaveCount(0);
  await expect(page.getByTestId("business-limits")).toHaveCount(0);

  await chooseFeeds(page, ["Tech"]);
});

test("a posting reached through Jobright says so on its link", async ({ page }) => {
  await signInDemo(page);
  await chooseFeeds(page, ["Business and finance"]);
  const card = page.getByTestId("posting-card").filter({ hasText: "Audit Intern, Summer 2027" });
  await expect(card.getByTestId("posting-source")).toHaveText("via Jobright");
  await expect(card.getByRole("link", { name: "Open on Jobright" })).toBeVisible();
  await chooseFeeds(page, ["Tech"]);
});
