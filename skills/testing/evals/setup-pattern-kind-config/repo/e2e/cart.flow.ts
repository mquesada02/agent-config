import { expect, test } from '@playwright/test'

test('the cart shows its heading', async ({ page }) => {
  await page.goto('/cart')
  await expect(page.getByRole('heading')).toHaveText('Cart')
})
