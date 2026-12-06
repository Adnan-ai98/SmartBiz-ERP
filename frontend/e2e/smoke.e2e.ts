import type { Page } from '@playwright/test'
import { expect, test } from './users.ts'

const unique = () => Date.now().toString(36)

function failOnPageErrors(page: Page) {
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(String(e)))
  return () => expect(errors, 'uncaught errors in the page').toEqual([])
}

test.describe('owner', () => {
  test('dashboard shows KPIs and charts, reports balance and download', async ({
    ownerPage: page,
  }) => {
    const noErrors = failOnPageErrors(page)
    await page.goto('/')
    await expect(page.getByText('Revenue').first()).toBeVisible()
    await expect(page.getByText('Receivables').first()).toBeVisible()
    await page.getByRole('link', { name: 'Reports' }).first().click()
    await page.getByRole('link', { name: 'Trial balance' }).click()
    await expect(page.getByRole('heading', { name: 'Trial balance' })).toBeVisible()
    await expect(page.getByRole('cell', { name: 'Total' })).toBeVisible()
    await expect(page.getByText("doesn't balance")).toHaveCount(0)
    const download = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Download CSV' }).click()
    expect((await download).suggestedFilename()).toMatch(/trial-balance.*\.csv$/)
    noErrors()
  })

  test('quotation is sent, accepted and becomes a draft sales order', async ({
    ownerPage: page,
  }) => {
    const noErrors = failOnPageErrors(page)
    await page.goto('/sales/quotations/new')
    const customer = page.locator('#qt-cust')
    await customer.selectOption({ index: 1 })
    const product = page.getByLabel('Line 1 product')
    await product.selectOption({ index: 1 })
    await page.getByLabel('Line 1 quantity').fill('2')
    const ref = `E2E-${unique()}`
    await page.locator('#qt-ref').fill(ref)
    await page.getByRole('button', { name: 'Save draft' }).click()
    await expect(page.getByRole('button', { name: 'Mark as sent' })).toBeVisible()
    await page.getByRole('button', { name: 'Mark as sent' }).click()
    await page.getByRole('button', { name: 'Accept and create order' }).click()
    await expect(page).toHaveURL(/\/sales\/orders\/[0-9a-f-]{36}/)
    await expect(page.getByText(/draft/i).first()).toBeVisible()
    noErrors()
  })

  test('project task is created and moved across the board', async ({ ownerPage: page }) => {
    const noErrors = failOnPageErrors(page)
    await page.goto('/projects/all')
    await page
      .getByRole('row', { name: /showroom/i })
      .getByRole('link')
      .first()
      .click()
    await expect(page.getByRole('region', { name: 'Task board' })).toBeVisible()
    const title = `E2E task ${unique()}`
    await page.getByRole('button', { name: 'New task' }).click()
    await page.locator('#tk-title').fill(title)
    await page.getByRole('button', { name: 'Add task' }).click()
    await expect(page.getByRole('list', { name: 'To do' }).getByText(title)).toBeVisible()
    await page.getByLabel(`Move ${title}`).selectOption('done')
    await expect(page.getByRole('list', { name: 'Done' }).getByText(title)).toBeVisible()
    noErrors()
  })

  test('assistant answers with sources', async ({ ownerPage: page }) => {
    const noErrors = failOnPageErrors(page)
    await page.goto('/assistant')
    const question = `What were total sales this month? (${unique()})`
    await page.getByLabel('Your question').fill(question)
    const before = await page.getByText(/^Sources:/).count()
    await page.getByRole('button', { name: 'Send' }).click()
    await expect(page.getByText(question)).toBeVisible()
    await expect
      .poll(() => page.getByText(/^Sources:/).count(), { timeout: 40_000 })
      .toBeGreaterThan(before)
    noErrors()
  })
})

test.describe('read-only viewer', () => {
  test('can read but has no create actions', async ({ viewerPage: page }) => {
    const noErrors = failOnPageErrors(page)
    await page.goto('/sales/quotations')
    await expect(page.getByLabel('Search quotations')).toBeVisible()
    await expect(page.getByRole('row').nth(1)).toBeVisible()
    await expect(page.getByRole('button', { name: 'New quotation' })).toHaveCount(0)
    await page.goto('/projects/all')
    await expect(page.getByRole('button', { name: 'New project' })).toHaveCount(0)
    noErrors()
  })
})
