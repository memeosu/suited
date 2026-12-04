import { expect, test, type Page } from "@playwright/test";

async function startGame(page: Page) {
  await page.goto("/play");
  await page.getByRole("button", { name: "Start playing" }).click();
  await expect(page.getByRole("region", { name: "Your seat" })).toBeVisible();
}

/** Check or call until the hand ends. Waits for the server's reply after every click. */
async function playOutHand(page: Page) {
  const result = page.getByTestId("result");
  const passive = page.getByRole("button", { name: /^(Check$|Call )/ });
  for (let i = 0; i < 20; i++) {
    await expect(result.or(passive).first()).toBeVisible();
    if (await result.isVisible()) return;
    const reply = page.waitForResponse((r) => r.url().includes("/actions") && r.request().method() === "POST");
    await passive.click();
    expect((await reply).status()).toBe(200);
  }
  throw new Error("the hand did not finish");
}

test("plays a hand, then deals the next one", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));

  await startGame(page);
  await playOutHand(page);
  await expect(page.getByTestId("result")).toContainText(/win|fold|Split/);

  await page.getByRole("button", { name: "Deal next hand" }).click();
  await expect(page.getByText(/^Hand 2\./)).toBeVisible();
  expect(errors).toEqual([]);
});

test("reviews a finished hand without using the computer's cards", async ({ page }) => {
  await startGame(page);
  const open = page.getByRole("button", { name: "Review this hand" });
  await playOutHand(page);

  const reply = page.waitForResponse((r) => r.url().endsWith("/hands/1/review"));
  await open.click();
  expect((await reply).status()).toBe(200);
  const panel = page.getByRole("region", { name: "Hand review" });
  await expect(panel.getByRole("heading", { name: "preflop" })).toBeVisible();
  await expect(panel.getByText("Against any two cards").first()).toBeVisible();
  await expect(panel.getByText(/cannot tell you the best move/)).toBeVisible();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);

  await page.getByRole("button", { name: "Hide review" }).click();
  await expect(panel).toHaveCount(0);

  // The next hand starts without the old review.
  await open.click();
  await page.getByRole("button", { name: "Deal next hand" }).click();
  await expect(page.getByText(/^Hand 2\./)).toBeVisible();
  await expect(panel).toHaveCount(0);
});

test("keeps the same game after a reload", async ({ page }) => {
  await startGame(page);
  await playOutHand(page);
  const before = await page.getByRole("region", { name: "Your seat" }).innerHTML();
  const result = await page.getByTestId("result").innerText();

  await page.reload();
  await expect(page.getByTestId("result")).toHaveText(result);
  expect(await page.getByRole("region", { name: "Your seat" }).innerHTML()).toBe(before);
});

test("does not show or send the computer's cards during a hand", async ({ page }) => {
  // A hand can end before your first decision, so try until one is waiting for you.
  for (let attempt = 0; attempt < 10; attempt++) {
    await page.goto("/play");
    await page.evaluate(() => localStorage.clear());
    await page.reload();
    const reply = page.waitForResponse((r) => r.url().endsWith("/games") && r.request().method() === "POST");
    await page.getByRole("button", { name: "Start playing" }).click();
    const { game } = await (await reply).json();
    if (game.result) continue;
    expect(game.opponent_hole).toBeNull();
    const seat = page.getByRole("region", { name: "Computer's seat" });
    await expect(seat.getByRole("img", { name: "Face-down card" })).toHaveCount(2);
    return;
  }
  throw new Error("no hand waited for the player");
});

test("offers to start again when the saved game no longer exists", async ({ page }) => {
  await page.goto("/play");
  await page.evaluate(() => localStorage.setItem("poker-play-session", JSON.stringify({ id: "gone", token: "x" })));
  await page.reload();
  await expect(page.getByRole("alert").filter({ hasText: "no longer on the server" })).toBeVisible();
  await page.getByRole("button", { name: "Start a new game" }).click();
  await expect(page.getByRole("button", { name: "Start playing" })).toBeVisible();
});

test("recovers when a second tab has already acted", async ({ page, context }) => {
  for (let attempt = 0; attempt < 10; attempt++) {
    await page.goto("/play");
    await page.evaluate(() => localStorage.clear());
    await startGame(page);
    if (await page.getByTestId("result").isVisible()) continue;

    const second = await context.newPage();
    await second.goto("/play");
    const passive = /^(Check$|Call )/;
    await expect(second.getByRole("button", { name: passive })).toBeVisible();
    const reply = second.waitForResponse((r) => r.url().includes("/actions"));
    await second.getByRole("button", { name: passive }).click();
    expect((await reply).status()).toBe(200);

    // Headless pages do not fire a focus refresh here, so the first tab is out of date.
    const stale = page.waitForResponse((r) => r.url().includes("/actions"));
    await page.getByRole("button", { name: passive }).click();
    expect((await stale).status()).toBe(409);
    await expect(page.getByRole("alert").filter({ hasText: "already moved on" })).toBeVisible();
    return;
  }
  throw new Error("no hand waited for the player");
});

test("the pages fit the screen and the odds calculator still works", async ({ page }) => {
  const overflow = () =>
    page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

  await startGame(page);
  expect(await overflow()).toBeLessThanOrEqual(0);
  await playOutHand(page);
  expect(await overflow()).toBeLessThanOrEqual(0);

  await page.goto("/odds");
  await page.getByRole("button", { name: /Aces vs kings/ }).click();
  await expect(page.locator("#results")).toContainText("%");
  expect(await overflow()).toBeLessThanOrEqual(0);
});
