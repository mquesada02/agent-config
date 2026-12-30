import { test, expect } from '@playwright/test'

test('cart shows its heading', async ({ page }) => {
  await page.goto('/cart')
  await expect(page.getByRole('heading')).toHaveText('cart')
})
