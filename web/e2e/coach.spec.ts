import { expect, test } from "@playwright/test";

test("the coach page explains the coach and searches its sources", async ({ page }) => {
  await page.goto("/coach");
  await expect(page.getByRole("heading", { name: /A coach that shows its/ })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Coach" })).toHaveAttribute("aria-current", "page");

  await page.getByLabel("Search the coach’s sources").fill("short all-in");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  const hits = page.getByRole("list", { name: /Passages for/ });
  await expect(hits.getByRole("listitem").first()).toContainText("Short all-in");
});
