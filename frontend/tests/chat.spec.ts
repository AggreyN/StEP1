// The assistant's side panel, against the mock API (src/lib/mock/chat.json).
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { errorNote, expectNoHorizontalScroll, signInDemo } from "./helpers";

const panel = (page: Page) => page.getByTestId("chat-panel");

async function openPanel(page: Page) {
  await page.getByTestId("chat-open").click();
  await expect(panel(page)).toBeVisible();
}

async function ask(page: Page, question: string) {
  const replies = page.getByTestId("chat-reply");
  const before = await replies.count();
  await page.getByLabel("Message Pilot").fill(question);
  await page.getByLabel("Message Pilot").press("Enter");
  await expect(replies).toHaveCount(before + 1);
}

test("asks from any screen, shows what it looked at, and keeps the conversation", async ({ page }) => {
  await signInDemo(page);
  await expect(page.getByTestId("chat-open")).toHaveText("Ask Pilot");
  await openPanel(page);
  await expect(panel(page).getByRole("heading", { name: "Pilot" })).toBeVisible();
  await expect(page.getByLabel("Message Pilot")).toBeFocused();

  // Starters come from the student's own profile.
  const empty = page.getByTestId("chat-empty");
  await expect(empty).toContainText("Welcome. My name is Pilot. Ask me anything about StEP1.");
  await expect(empty).toContainText("Pilot can see your applications, your matches and your profile.");
  await expect(page.getByPlaceholder("Ask Pilot about your search")).toBeVisible();
  await expect(empty.getByRole("button")).toHaveCount(3);
  await expect(empty.getByRole("button", { name: "Any new Software Engineering roles for me?" })).toBeVisible();

  await empty.getByRole("button", { name: "Which applications have gone quiet?" }).click();
  await expect(page.getByTestId("chat-user")).toHaveText("Which applications have gone quiet?");
  await expect(page.getByTestId("chat-reply")).toContainText("Stripe");
  await expect(page.getByTestId("chat-looked-at")).toHaveText("Checked your applications.");

  // Moving to another screen keeps the panel open, conversation and all.
  // (On a phone the panel covers the screen, so there is nowhere to click.)
  if ((page.viewportSize()?.width ?? 0) >= 640) {
    await page.getByRole("banner").getByRole("link", { name: "Saved" }).click();
    await expect(page).toHaveURL(/\/saved$/);
    await expect(panel(page)).toBeVisible();
    await expect(page.getByTestId("chat-reply")).toContainText("Stripe");
  }

  // A reload closes it, and reopening brings the conversation back.
  await page.reload();
  await expect(panel(page)).toHaveCount(0);
  await openPanel(page);
  await expect(page.getByTestId("chat-reply")).toContainText("Stripe");
});

test("Enter sends, Shift+Enter is a new line, Escape closes and gives focus back", async ({ page }) => {
  await signInDemo(page);
  await openPanel(page);
  const box = page.getByLabel("Message Pilot");
  await box.fill("hello");
  await box.press("Shift+Enter");
  await box.pressSequentially("there");
  await expect(box).toHaveValue("hello\nthere");
  await box.press("Enter");
  await expect(page.getByTestId("chat-user")).toHaveText("hello\nthere");
  await expect(page.getByTestId("chat-reply")).toContainText("mock of Pilot");
  await expect(page.getByTestId("chat-looked-at")).toHaveCount(0); // it looked nothing up

  await page.keyboard.press("Escape");
  await expect(panel(page)).toHaveCount(0);
  await expect(page.getByTestId("chat-open")).toBeFocused();
});

test("history: start over, reopen an old conversation, delete one", async ({ page }) => {
  await signInDemo(page);
  await openPanel(page);
  await ask(page, "What should I follow up on this week?");
  await page.getByTestId("chat-new").click();
  await expect(page.getByTestId("chat-empty")).toBeVisible();
  await ask(page, "Which applications have gone quiet?");

  await panel(page).getByRole("button", { name: "History" }).click();
  const history = page.getByTestId("chat-history");
  await expect(history.getByRole("listitem")).toHaveCount(2);
  // Deleting the open one keeps you in History, to delete more if you like.
  await history.getByRole("button", { name: 'Delete "Which applications have gone quiet?"' }).click();
  await expect(history.getByRole("listitem")).toHaveCount(1);

  // The other still opens.
  await history.getByRole("button", { name: /^What should I follow up on this week\?/ }).click();
  await expect(page.getByTestId("chat-user")).toHaveText("What should I follow up on this week?");
  await expect(page.getByTestId("chat-reply")).toContainText("GEICO");

  // And the deleted one is gone from the server, not just the list.
  await panel(page).getByRole("button", { name: "History" }).click();
  await expect(page.getByTestId("chat-history").getByRole("listitem")).toHaveCount(1);
});

test("a refusal gives the question back to send again", async ({ page }) => {
  await signInDemo(page);
  await page.evaluate(() => localStorage.setItem("step1.mock.fail", "429 POST /chat"));
  await openPanel(page);
  await page.getByLabel("Message Pilot").fill("Which applications have gone quiet?");
  await page.getByLabel("Message Pilot").press("Enter");

  await expect(errorNote(page)).toContainText("You've used Pilot a lot today");
  await expect(page.getByLabel("Message Pilot")).toHaveValue("Which applications have gone quiet?");
  await expect(page.getByTestId("chat-user")).toHaveCount(0);
});

test("the Ask Pilot button covers none of the header's links", async ({ page }) => {
  await signInDemo(page);
  await page.goto("/review"); // a narrow page: the tightest header
  const links = page.getByRole("banner").getByRole("navigation", { name: "Main" }).getByRole("link");
  for (const width of [768, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await expect(links.last()).toHaveText("Admin"); // the owner's, and the longest the row gets
    await page.evaluate(() => document.fonts.ready);
    const last = (await links.last().boundingBox())!;
    const button = (await page.getByTestId("chat-open").boundingBox())!;
    expect(last.x + last.width, `at ${width}px`).toBeLessThanOrEqual(button.x);
  }
});

for (const scheme of ["light", "dark"] as const) {
  test(`the open panel is accessible and fits (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await signInDemo(page);
    await openPanel(page);
    await ask(page, "Which applications have gone quiet?");
    await page.evaluate(() => document.fonts.ready);
    const { violations } = await new AxeBuilder({ page }).include('[data-testid="chat-panel"]').analyze();
    expect(violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
    await expectNoHorizontalScroll(page);
  });
}
