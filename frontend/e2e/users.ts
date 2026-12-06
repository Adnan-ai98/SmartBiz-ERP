import { expect, test as base, type Browser, type Page } from '@playwright/test'

export const PASSWORD = process.env.E2E_PASSWORD ?? 'Demo-pass-2026'

/** Refresh tokens rotate and the old one is revoked, so each user keeps one browser
 * context for the whole run (one login each; the login endpoint allows 5 per minute). */
async function signIn(browser: Browser, baseURL: string, email: string): Promise<Page> {
  const context = await browser.newContext({ baseURL })
  const page = await context.newPage()
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).not.toHaveURL(/\/login/)
  await expect(page.getByRole('navigation').first()).toBeVisible()
  return page
}

export const test = base.extend<
  { ownerPage: Page; viewerPage: Page },
  { owner: Page; viewer: Page }
>({
  owner: [
    async ({ browser }, provide, info) => {
      const page = await signIn(browser, String(info.project.use.baseURL), 'owner@indus.test')
      await provide(page)
      await page.context().close()
    },
    { scope: 'worker' },
  ],
  viewer: [
    async ({ browser }, provide, info) => {
      const page = await signIn(browser, String(info.project.use.baseURL), 'viewer@indus.test')
      await provide(page)
      await page.context().close()
    },
    { scope: 'worker' },
  ],
  ownerPage: async ({ owner }, provide) => provide(owner),
  viewerPage: async ({ viewer }, provide) => provide(viewer),
})

export { expect }
