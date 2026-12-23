import { expect, test } from '@playwright/test'

test('shows the total', async ({ page }) => {
  await page.goto(process.env.BASE_URL!)
  await expect(page.getByRole('status')).toHaveText('5')
})
