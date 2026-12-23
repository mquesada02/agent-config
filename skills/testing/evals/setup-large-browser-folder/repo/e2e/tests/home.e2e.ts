import { expect, test } from '@playwright/test'

test('shows the home page', async ({ page }) => {
  await page.goto(process.env.BASE_URL!)
  await expect(page.getByRole('heading')).toBeVisible()
})
