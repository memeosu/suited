import { expect, test, type Browser, type Page } from "@playwright/test";

const overflow = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

const FACE = /of (spades|hearts|diamonds|clubs)/;

async function signIn(page: Page, name: string) {
  await page.getByLabel("Your name").fill(name);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Playing as")).toBeVisible();
}

/** Guest A creates a table and returns the invite link. */
async function createTable(page: Page, name: string) {
  await page.goto("/tables");
  await signIn(page, name);
  await page.getByLabel("Table name (optional)").fill("Friday night");
  await page.getByRole("button", { name: "Create table" }).click();
  await expect(page.getByRole("heading", { name: "Friday night" })).toBeVisible();
  const link = await page.getByLabel("Invite link").inputValue();
  expect(link).toMatch(/\/tables\?join=/);
  return link;
}

async function joinByLink(browser: Browser, link: string, name: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto(link);
  await signIn(page, name);
  await expect(page.getByRole("heading", { name: /You are invited to Friday night/ })).toBeVisible();
  await expect(page.getByText(/Seated now: Alice/)).toBeVisible();
  await page.getByRole("button", { name: "Take a seat" }).click();
  await expect(page.getByRole("heading", { name: "Friday night" })).toBeVisible();
  return { context, page };
}

test("two friends play a hand at a private table", async ({ page, browser }, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));

  const link = await createTable(page, "Alice");
  const guest = await joinByLink(browser, link, "Bob");
  const bob = guest.page;
  bob.on("pageerror", (e) => errors.push(e.message));

  // The hand is dealt by itself a moment after the second player sits down.
  for (const p of [page, bob]) {
    await expect(p.getByTestId("hand-info")).toContainText("Hand 1");
    await expect(p.getByRole("region", { name: "Your seat" }).getByRole("img", { name: FACE })).toHaveCount(2);
  }

  // Each player sees their own cards and only face-down cards for the other.
  const aliceSeatForBob = bob.getByRole("region", { name: "Alice's seat" });
  await expect(aliceSeatForBob.getByRole("img", { name: "Face-down card" })).toHaveCount(2);
  await expect(aliceSeatForBob.getByRole("img", { name: FACE })).toHaveCount(0);
  const bobSeatForAlice = page.getByRole("region", { name: "Bob's seat" });
  await expect(bobSeatForAlice.getByRole("img", { name: "Face-down card" })).toHaveCount(2);
  await expect(bobSeatForAlice.getByRole("img", { name: FACE })).toHaveCount(0);

  // Neither browser is ever sent the other's cards.
  const poll = await page.waitForResponse((r) => /\/tables\/[^/]+$/.test(r.url()) && r.request().method() === "GET");
  const body = await poll.json();
  expect(body.hand.players[1].hole).toBeNull();
  expect(JSON.stringify(body)).not.toContain('"deck"');

  if (testInfo.project.name === "phone") {
    expect(await overflow(page)).toBeLessThanOrEqual(0);
    expect(await overflow(bob)).toBeLessThanOrEqual(0);
  }

  // Whoever is first to act folds, which ends the hand for both.
  const fold = (p: Page) => p.getByRole("button", { name: "Fold" });
  await expect.poll(async () => (await fold(page).isVisible()) || (await fold(bob).isVisible())).toBe(true);
  const mover = (await fold(page).isVisible()) ? page : bob;
  const reply = mover.waitForResponse((r) => r.url().endsWith("/actions") && r.request().method() === "POST");
  await fold(mover).click();
  expect((await reply).status()).toBe(200);
  for (const p of [page, bob]) {
    await expect(p.getByTestId("result")).toContainText(/wins|win /);
    await expect(p.getByTestId("result")).toContainText("because everyone else folded");
  }

  // The next hand is dealt automatically after a short pause.
  for (const p of [page, bob]) {
    await expect(p.getByTestId("hand-info")).toContainText("Hand 2");
    await expect(p.getByTestId("result")).toHaveCount(0);
  }
  expect(await overflow(page)).toBeLessThanOrEqual(0);

  await guest.context.close();
  expect(errors).toEqual([]);
});

test("an unknown invite code says so, and a table can be left", async ({ page }) => {
  await page.goto("/tables?join=nosuchcode1");
  await signIn(page, "Carol");
  await expect(page.getByRole("alert").filter({ hasText: "No table has that invite code" })).toBeVisible();
  await page.getByRole("button", { name: "Back" }).click();

  await page.getByRole("button", { name: "Create table" }).click();
  await expect(page.getByLabel("Invite link")).toBeVisible();
  await page.getByRole("button", { name: /^Leave table/ }).click();
  await expect(page.getByRole("heading", { name: "Play with friends" })).toBeVisible();
  await expect(page.getByText("You are not seated at any table yet.")).toBeVisible();
});

test("opens an invite from the Telegram launch parameter", async ({ page, browser }) => {
  const link = await createTable(page, "Alice");
  const code = new URL(link).searchParams.get("join")!;

  const context = await browser.newContext();
  const guest = await context.newPage();
  // Stand in for Telegram's script: no signed data (so no automatic sign-in), but a start parameter.
  await guest.route("https://telegram.org/js/telegram-web-app.js", (route) =>
    route.fulfill({
      contentType: "application/javascript",
      body: `window.Telegram = { WebApp: { initData: "", initDataUnsafe: { start_param: ${JSON.stringify(code)} }, ready() {}, expand() {} } };`,
    }),
  );
  await guest.goto("/tables");
  await signIn(guest, "Dan");
  await expect(guest.getByRole("heading", { name: /You are invited to Friday night/ })).toBeVisible();
  await context.close();
});

test("the invite panel offers Share in Telegram only inside Telegram", async ({ page }) => {
  await createTable(page, "Alice");
  await expect(page.getByRole("button", { name: "Copy link" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Share in Telegram" })).toHaveCount(0);
});

test("the host removes a player and closes the table", async ({ page, browser }) => {
  page.on("dialog", (d) => void d.accept());
  const link = await createTable(page, "Alice");
  const bob = await joinByLink(browser, link, "Bob");
  const carol = await joinByLink(browser, link, "Carol");

  // Only the host sees Remove, and not on their own seat.
  await expect(page.getByRole("button", { name: "Remove Carol from the table" })).toBeVisible();
  await expect(bob.page.getByRole("button", { name: /^Remove / })).toHaveCount(0);
  await expect(bob.page.getByRole("button", { name: "Close table" })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Alice's seat" }).or(page.getByRole("region", { name: "Your seat" })).getByText("Host")).toBeVisible();

  await page.getByRole("button", { name: "Remove Carol from the table" }).click();
  // Removed during a hand: Carol is folded and her seat is freed when the hand ends.
  const carolSeat = page.getByRole("region", { name: "Carol's seat" });
  const fold = (p: Page) => p.getByRole("button", { name: "Fold" });
  for (let i = 0; i < 20 && (await carolSeat.count()) > 0; i++) {
    for (const p of [page, bob.page]) {
      if (await fold(p).isVisible()) await fold(p).click().catch(() => undefined);
    }
    await page.waitForTimeout(500);
  }
  await expect(carolSeat).toHaveCount(0);
  await expect(carol.page.getByText(/no longer seated|not seated at this table/)).toBeVisible();

  // The invite no longer works for Carol.
  await carol.page.goto(link);
  await carol.page.getByRole("button", { name: "Take a seat" }).click();
  await expect(carol.page.getByRole("alert").filter({ hasText: "The host removed you" })).toBeVisible();

  await page.getByRole("button", { name: "Close table" }).click();
  for (const p of [page, bob.page]) {
    await expect(p.getByTestId("status")).toContainText("The host closed this table");
  }
  await expect(page.getByRole("button", { name: "Close table" })).toHaveCount(0);

  await bob.context.close();
  await carol.context.close();
});
