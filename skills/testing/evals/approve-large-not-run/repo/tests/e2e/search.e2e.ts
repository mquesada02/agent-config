import { expect, test } from "@playwright/test";

test.skip("shows the search results", async ({ page }) => {
  await page.goto("/search?q=book");
  await expect(page.getByRole("list")).toBeVisible();
});
