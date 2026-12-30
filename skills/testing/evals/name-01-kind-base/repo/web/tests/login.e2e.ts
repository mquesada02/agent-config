import { test, expect } from '@playwright/test'

test('login shows its heading', async ({ page }) => {
  await page.goto('/login')
  await expect(page.getByRole('heading')).toHaveText('login')
})
