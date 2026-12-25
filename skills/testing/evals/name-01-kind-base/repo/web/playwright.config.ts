import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: '.',
  testMatch: ['flows/**/*.flow.ts', 'tests/**/*.e2e.ts'],
})
