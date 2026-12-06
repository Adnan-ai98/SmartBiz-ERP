/**
 * Approved business policies against the running stack:
 * D11 (price variance above tolerance needs approval, then posts with its split) and
 * D12 (stock lines are invoiceable only up to delivered minus invoiced).
 * Documents are set up through the API as the demo owner; the decisions happen in the UI.
 */
import { request as pwRequest, type APIRequestContext, type Page } from '@playwright/test'
import { expect, test } from './users.ts'

const unique = () => Date.now().toString(36)

type Json = Record<string, any> // eslint-disable-line @typescript-eslint/no-explicit-any

/** An API client that reuses the signed-in owner's session (no extra login: the login
 * endpoint allows 5 attempts a minute and refresh tokens rotate). */
async function apiFrom(page: Page, baseURL: string): Promise<APIRequestContext> {
  const seen = page.waitForRequest(
    (r) => r.url().includes('/api/v1/') && !!r.headers()['x-organization-id'],
  )
  await page.goto('/')
  const headers = (await seen).headers()
  return pwRequest.newContext({
    baseURL: `${baseURL}/api/v1/`,
    extraHTTPHeaders: {
      Authorization: headers['authorization'],
      'X-Organization-ID': headers['x-organization-id'],
    },
  })
}

async function ok(res: Promise<import('@playwright/test').APIResponse>): Promise<Json> {
  const r = await res
  expect(r.ok(), `${r.url()} -> ${r.status()} ${await r.text()}`).toBeTruthy()
  return (await r.json()) as Json
}

let api: APIRequestContext
let stockProduct: Json

test.beforeAll(async ({ owner }, info) => {
  api = await apiFrom(owner, String(info.project.use.baseURL))
  const products = await ok(api.get('inventory/products/', { params: { page_size: 100 } }))
  stockProduct = products.results.find((p: Json) => p.product_type === 'stock')
})

test.afterAll(async () => api?.dispose())

test('D11: a bill 10% over the receipt cost awaits another approver, not its creator', async ({
  ownerPage: page,
}) => {
  const supplier = (await ok(api.get('procurement/suppliers/'))).results[0]
  let po = await ok(
    api.post('procurement/orders/', {
      data: {
        supplier: supplier.id,
        lines: [{ product: stockProduct.id, quantity: '10', unit_cost: '100' }],
      },
    }),
  )
  po = await ok(api.post(`procurement/orders/${po.id}/confirm/`))
  const receipt = await ok(
    api.post(`procurement/orders/${po.id}/receive/`, {
      data: { lines: [{ order_line: po.lines[0].id, quantity: '10' }] },
    }),
  )
  const bill = await ok(
    api.post('procurement/bills/', {
      data: {
        supplier: supplier.id,
        supplier_reference: `E2E-${unique()}`,
        lines: [{ receipt_line: receipt.lines[0].id, quantity: '10', unit_cost: '110' }],
      },
    }),
  )
  expect(bill.variance_status).toBe('pending_approval')

  // Separation of duties: the owner raised this bill, so the owner can't decide it.
  await page.goto(`/procurement/bills/${bill.id}`)
  const panel = page.getByRole('region', { name: 'Price variance' })
  await expect(panel.getByText('Awaiting approval')).toBeVisible()
  await expect(page.getByText(/another authorized user must approve/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Approve variance' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Post bill' })).toBeDisabled()
  await page.screenshot({ path: 'test-results/d11-own-bill.png', fullPage: true })
  const self = await api.post(`procurement/bills/${bill.id}/approve-variance/`, {
    data: { comment: 'self' },
  })
  expect(self.status()).toBe(403)
  expect(((await self.json()) as Json).error.code).toBe('price_variance_self_approval')
  const after = await ok(api.get(`procurement/bills/${bill.id}/`))
  expect(after.variance_status).toBe('pending_approval')
  // Leave no stray draft in the demo data.
  expect((await api.delete(`procurement/bills/${bill.id}/`)).status()).toBe(204)
})

test('D12: stock is invoiceable only up to what was delivered', async ({ ownerPage: page }) => {
  const customer = (await ok(api.get('crm/customers/'))).results[0]
  let so = await ok(
    api.post('sales/orders/', {
      data: {
        customer: customer.id,
        lines: [{ product: stockProduct.id, quantity: '3', unit_price: '150' }],
      },
    }),
  )
  so = await ok(api.post(`sales/orders/${so.id}/confirm/`))
  await ok(
    api.post(`sales/orders/${so.id}/deliver/`, {
      data: { lines: [{ order_line: so.lines[0].id, quantity: '1' }] },
    }),
  )
  const tooMuch = await api.post('sales/invoices/', {
    data: {
      customer: customer.id,
      sales_order: so.id,
      lines: [{ order_line: so.lines[0].id, quantity: '2' }],
    },
  })
  expect(tooMuch.status()).toBe(400)
  expect(((await tooMuch.json()) as Json).error.code).toBe('invoice_exceeds_delivery')

  await page.goto(`/sales/orders/${so.id}`)
  await expect(page.getByRole('columnheader', { name: 'Can invoice' })).toBeVisible()
  await page.getByRole('button', { name: 'Create invoice' }).click()
  await expect(page).toHaveURL(/\/sales\/invoices\/[0-9a-f-]{36}/)
  await page.getByRole('button', { name: 'Post invoice' }).click()
  await expect(page.getByRole('heading', { name: /INV-/ })).toBeVisible()
  const order = await ok(api.get(`sales/orders/${so.id}/`))
  expect(order.lines[0].quantity_invoiced).toBe('1.0000')
  expect(order.lines[0].quantity_invoiceable).toBe('0.0000')
})
