import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { expect, it } from 'vitest'
import { ApiError } from '@/lib/api'
import { lineErrors, linesPayload, blankLine } from '@/lib/documents'
import { routes } from '@/router'
import { sessionHandlers } from '@/test/fixtures'
import { renderRoutes } from '@/test/render'
import { server } from '@/test/server'

const page = <T,>(results: T[]) => ({ count: results.length, next: null, previous: null, results })

const SALES = [
  'sales.view_order',
  'sales.create_order',
  'sales.cancel_order',
  'sales.view_delivery',
  'sales.deliver_order',
  'sales.view_invoice',
  'sales.manage_invoice',
  'sales.post_invoice',
  'sales.view_payment',
  'sales.record_payment',
  'sales.manage_return',
  'sales.manage_credit_note',
]
const PROCUREMENT = [
  'procurement.view_order',
  'procurement.view_bill',
  'procurement.manage_bill',
  'procurement.post_bill',
  'procurement.view_payment',
  'procurement.record_payment',
  'procurement.view_supplier',
]

const policyError = (code: string, message: string, details: Record<string, unknown> = {}) =>
  HttpResponse.json(
    { error: { code, message, details, field_errors: {}, request_id: 'r2' } },
    { status: 409 },
  )

const customer = { id: 'c1', name: 'Lahore Traders' }
const chair = { id: 'p1', sku: 'CHAIR', name: 'Chair' }

function order(over: Record<string, unknown> = {}) {
  return {
    id: 'so1',
    number: 'SO-2026-00001',
    customer,
    status: 'confirmed',
    order_date: '2026-12-03',
    expected_delivery_date: null,
    customer_reference: '',
    subtotal: '1600.00',
    tax_total: '160.00',
    grand_total: '1760.00',
    created_at: '2026-12-03T10:00:00Z',
    warehouse: { id: 'w1', name: 'Main warehouse' },
    salesperson: null,
    notes: '',
    lines: [
      {
        id: 'sol1',
        line_no: 1,
        product: chair,
        description: 'Chair',
        quantity: '8.0000',
        unit_price: '200.0000',
        tax_rate: { id: 't1', name: 'Tax 10%' },
        tax_percent: '10.0000',
        subtotal: '1600.00',
        tax_amount: '160.00',
        total: '1760.00',
        is_stock: true,
        quantity_delivered: '3.0000',
        quantity_returned: '0.0000',
        quantity_invoiced: '0.0000',
        quantity_invoiceable: '3.0000',
      },
    ],
    deliveries: [],
    invoices: [],
    returns: [],
    ...over,
  }
}

function invoice(over: Record<string, unknown> = {}) {
  return {
    id: 'inv1',
    number: '',
    customer,
    sales_order: { id: 'so1', number: 'SO-2026-00001' },
    status: 'draft',
    invoice_date: '2026-12-03',
    due_date: '2026-12-18',
    customer_reference: '',
    subtotal: '1000.00',
    tax_total: '100.00',
    grand_total: '1100.00',
    amount_paid: '0.00',
    amount_credited: '0.00',
    amount_due: '1100.00',
    payment_status: 'unpaid',
    created_at: '2026-12-03T10:00:00Z',
    notes: '',
    journal_entry: null,
    posted_at: null,
    lines: [
      {
        id: 'il1',
        line_no: 1,
        order_line: 'sol1',
        product: chair,
        description: 'Chair',
        quantity: '5.0000',
        unit_price: '200.0000',
        tax_rate: null,
        tax_percent: '10.0000',
        subtotal: '1000.00',
        tax_amount: '100.00',
        total: '1100.00',
        quantity_credited: '0.0000',
      },
    ],
    payments: [],
    credit_notes: [],
    ...over,
  }
}

it('delivers part of an order with an idempotency key and only the open quantity', async () => {
  let body: unknown = null
  let key: string | null = null
  server.use(
    ...sessionHandlers({ permissions: { owner: false, codes: SALES } }),
    http.get('*/api/v1/sales/orders/so1/', () => HttpResponse.json(order())),
    http.post('*/api/v1/sales/orders/so1/deliver/', async ({ request }) => {
      body = await request.json()
      key = request.headers.get('Idempotency-Key')
      return HttpResponse.json({ id: 'd1' }, { status: 201 })
    }),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/sales/orders/so1')
  expect(await screen.findByRole('heading', { name: /SO-2026-00001/ })).toBeInTheDocument()
  await u.click(screen.getByRole('button', { name: 'Deliver' }))
  const dialog = await screen.findByRole('dialog')
  const qty = within(dialog).getByLabelText(/Quantity for CHAIR/)
  expect(qty).toHaveValue('5') // 8 ordered - 3 delivered
  await u.clear(qty)
  await u.type(qty, '2')
  await u.click(within(dialog).getByRole('button', { name: 'Complete delivery' }))
  await waitFor(() => expect(body).not.toBeNull())
  expect(body).toMatchObject({ lines: [{ order_line: 'sol1', quantity: '2' }] })
  expect(key).toMatch(/[0-9a-f-]{36}/)
})

it('hides stock and invoice actions from a sales rep without those permissions', async () => {
  server.use(
    ...sessionHandlers({
      permissions: { owner: false, codes: ['sales.view_order', 'sales.create_order'] },
    }),
    http.get('*/api/v1/sales/orders/so1/', () => HttpResponse.json(order())),
  )
  renderRoutes(routes, '/sales/orders/so1')
  await screen.findByRole('heading', { name: /SO-2026-00001/ })
  expect(screen.queryByRole('button', { name: 'Deliver' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Create invoice' })).not.toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Sales' })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Procurement' })).not.toBeInTheDocument()
})

it('explains the D12 delivery rule when an invoice exceeds what was delivered', async () => {
  let key: string | null = null
  server.use(
    ...sessionHandlers({ permissions: { owner: false, codes: SALES } }),
    http.get('*/api/v1/sales/invoices/inv1/', () => HttpResponse.json(invoice())),
    http.post('*/api/v1/sales/invoices/inv1/post/', ({ request }) => {
      key = request.headers.get('Idempotency-Key')
      return policyError(
        'invoice_exceeds_delivery',
        'Line 1: only 3 delivered and not yet invoiced. Stock items can be invoiced only after delivery.',
        { invoiceable: '3.0000' },
      )
    }),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/sales/invoices/inv1')
  await u.click(await screen.findByRole('button', { name: 'Post invoice' }))
  expect(await screen.findByText(/only 3 delivered and not yet invoiced/)).toBeInTheDocument()
  expect(screen.getByText(/policy D12/)).toBeInTheDocument()
  expect(key).toBe('post-invoice-inv1')
})

it('records a customer payment whose amount is the exact sum of allocations', async () => {
  let body: Record<string, unknown> | null = null
  const open = [
    invoice({ id: 'i1', number: 'INV-2026-00001', status: 'posted', amount_due: '0.10' }),
    invoice({ id: 'i2', number: 'INV-2026-00002', status: 'posted', amount_due: '0.20' }),
  ]
  server.use(
    ...sessionHandlers({ permissions: { owner: false, codes: SALES } }),
    http.get('*/api/v1/sales/payments/', () => HttpResponse.json(page([]))),
    http.get('*/api/v1/crm/customers/', () => HttpResponse.json(page([customer]))),
    http.get('*/api/v1/finance/payment-methods/', () =>
      HttpResponse.json([
        {
          id: 'pm1',
          name: 'Bank transfer',
          category: 'bank_transfer',
          default_account: 'a1',
          is_active: true,
        },
      ]),
    ),
    http.get('*/api/v1/sales/invoices/', () => HttpResponse.json(page(open))),
    http.post('*/api/v1/sales/payments/', async ({ request }) => {
      body = (await request.json()) as Record<string, unknown>
      return HttpResponse.json({ id: 'rct1' }, { status: 201 })
    }),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/sales/payments')
  await u.click(await screen.findByRole('button', { name: 'Record payment' }))
  const dialog = await screen.findByRole('dialog')
  await within(dialog).findByRole('option', { name: 'Lahore Traders' })
  await u.selectOptions(within(dialog).getByLabelText('Customer'), 'c1')
  await u.type(await within(dialog).findByLabelText('Pay INV-2026-00001'), '0.10')
  await u.type(within(dialog).getByLabelText('Pay INV-2026-00002'), '0.20')
  expect(within(dialog).getByText(/0\.30/)).toBeInTheDocument()
  await u.click(within(dialog).getByRole('button', { name: 'Record payment' }))
  await waitFor(() => expect(body).not.toBeNull())
  expect(body).toMatchObject({
    customer: 'c1',
    payment_method: 'pm1',
    amount: '0.30',
    allocations: [
      { invoice: 'i1', amount: '0.10' },
      { invoice: 'i2', amount: '0.20' },
    ],
  })
})

function varianceBill(over: Record<string, unknown> = {}, line: Record<string, unknown> = {}) {
  return {
    id: 'b1',
    number: '',
    supplier: { id: 's1', name: 'Karachi Steel' },
    purchase_order: { id: 'po1', number: 'PO-2026-00001' },
    supplier_reference: 'KS-9',
    status: 'draft',
    bill_date: '2026-12-03',
    due_date: '2027-01-02',
    subtotal: '1060.00',
    tax_total: '0.00',
    grand_total: '1060.00',
    amount_paid: '0.00',
    amount_due: '1060.00',
    payment_status: 'unpaid',
    variance_status: 'pending_approval',
    price_variance_total: '60.00',
    variance_tolerance_percent: '5.0000',
    variance_decided_by: null,
    variance_decided_at: null,
    variance_comment: '',
    created_by: { id: 'u2', name: 'Bilal Ahmed' },
    updated_by: { id: 'u2', name: 'Bilal Ahmed' },
    created_at: '2026-12-03T10:00:00Z',
    notes: '',
    journal_entry: null,
    posted_at: null,
    lines: [
      {
        id: 'bl1',
        line_no: 1,
        receipt_line: 'rl1',
        receipt: { id: 'grn1', number: 'GRN-2026-00001' },
        receipt_unit_cost: '100.0000',
        order_line: 'pol1',
        product: { id: 'p2', sku: 'BOLT', name: 'Bolt' },
        expense_account: null,
        description: 'Bolt',
        quantity: '10.0000',
        unit_cost: '106.0000',
        tax_rate: null,
        tax_percent: '0.0000',
        subtotal: '1060.00',
        tax_amount: '0.00',
        total: '1060.00',
        variance_amount: '60.00',
        variance_percent: '6.0000',
        variance_to_inventory: '0.00',
        variance_to_ppv: '0.00',
        over_tolerance: true,
        ...line,
      },
    ],
    payments: [],
    ...over,
  }
}

it('blocks posting a bill whose price variance awaits approval (D11)', async () => {
  server.use(
    ...sessionHandlers({ permissions: { owner: false, codes: PROCUREMENT } }),
    http.get('*/api/v1/procurement/bills/b1/', () => HttpResponse.json(varianceBill())),
  )
  renderRoutes(routes, '/procurement/bills/b1')
  expect(await screen.findByText('Awaiting approval')).toBeInTheDocument()
  expect(screen.getByText(/above the 5% tolerance/)).toBeInTheDocument()
  expect(screen.getByText(/received at/)).toHaveTextContent('+6.00%')
  expect(screen.getByRole('button', { name: 'Post bill' })).toBeDisabled()
  // Without procurement.approve_price_variance there is nothing to approve with.
  expect(screen.queryByRole('button', { name: 'Approve variance' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Reject variance' })).not.toBeInTheDocument()
})

it('lets an authorized manager approve or reject a price variance', async () => {
  const calls: { url: string; body: unknown }[] = []
  const record = async ({ request }: { request: Request }) => {
    calls.push({ url: new URL(request.url).pathname, body: await request.json() })
    return HttpResponse.json(varianceBill({ variance_status: 'approved' }))
  }
  server.use(
    ...sessionHandlers({
      permissions: { owner: false, codes: [...PROCUREMENT, 'procurement.approve_price_variance'] },
    }),
    http.get('*/api/v1/procurement/bills/b1/', () => HttpResponse.json(varianceBill())),
    http.post('*/api/v1/procurement/bills/b1/approve-variance/', record),
    http.post('*/api/v1/procurement/bills/b1/reject-variance/', record),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/procurement/bills/b1')
  await u.click(await screen.findByRole('button', { name: 'Approve variance' }))
  await waitFor(() => expect(calls).toHaveLength(1))
  expect(calls[0]).toEqual({
    url: '/api/v1/procurement/bills/b1/approve-variance/',
    body: { comment: '' },
  })
  await u.click(screen.getByRole('button', { name: 'Reject variance' }))
  const dialog = await screen.findByRole('dialog')
  await u.type(within(dialog).getByLabelText(/Reason/), 'Price not agreed')
  await u.click(within(dialog).getByRole('button', { name: 'Reject variance' }))
  await waitFor(() => expect(calls).toHaveLength(2))
  expect(calls[1]).toEqual({
    url: '/api/v1/procurement/bills/b1/reject-variance/',
    body: { comment: 'Price not agreed' },
  })
})

it('hides approve and reject from the user who raised or last edited the bill', async () => {
  server.use(
    ...sessionHandlers({
      permissions: { owner: true, codes: [...PROCUREMENT, 'procurement.approve_price_variance'] },
    }),
    http.get('*/api/v1/procurement/bills/b1/', () =>
      HttpResponse.json(
        varianceBill({
          created_by: { id: 'u2', name: 'Bilal Ahmed' },
          updated_by: { id: 'u1', name: 'Signed-in user' },
        }),
      ),
    ),
  )
  renderRoutes(routes, '/procurement/bills/b1')
  expect(await screen.findByText(/another authorized user must approve/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Approve variance' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Reject variance' })).not.toBeInTheDocument()
})

it('explains a D11 posting refusal and shows the posted variance split', async () => {
  let posted = false
  server.use(
    ...sessionHandlers({ permissions: { owner: false, codes: PROCUREMENT } }),
    http.get('*/api/v1/procurement/bills/b1/', () =>
      HttpResponse.json(
        posted
          ? varianceBill(
              {
                status: 'posted',
                number: 'BILL-2026-00001',
                variance_status: 'approved',
                variance_decided_by: { id: 'u1', name: 'Ayesha Khan' },
                variance_decided_at: '2026-12-04T10:00:00Z',
                variance_comment: 'Fuel surcharge',
                journal_entry: { id: 'je1', number: 'JE-2026-00009' },
              },
              { variance_to_inventory: '36.00', variance_to_ppv: '24.00' },
            )
          : varianceBill({ variance_status: 'within_tolerance' }, { over_tolerance: false }),
      ),
    ),
    http.post('*/api/v1/procurement/bills/b1/post/', () =>
      policyError(
        'price_variance_requires_approval',
        "The bill's price differs from the goods receipt by more than the tolerance and needs approval before posting.",
      ),
    ),
  )
  const u = userEvent.setup()
  const view = renderRoutes(routes, '/procurement/bills/b1')
  expect(await screen.findByText(/within the 5% tolerance/)).toBeInTheDocument()
  await u.click(screen.getByRole('button', { name: 'Post bill' }))
  expect(await screen.findByText(/approve price variance/)).toBeInTheDocument()
  view.unmount()
  posted = true
  renderRoutes(routes, '/procurement/bills/b1')
  expect(await screen.findByText(/Approved by Ayesha Khan/)).toBeInTheDocument()
  expect(screen.getByText(/Fuel surcharge/)).toBeInTheDocument()
  const split = screen.getByRole('region', { name: 'Price variance' })
  expect(within(split).getByText('To inventory')).toBeInTheDocument()
  expect(within(split).getByText(/36\.00/)).toBeInTheDocument()
  expect(within(split).getByText(/24\.00/)).toBeInTheDocument()
})

it('shows receivables, payables and GRNI checks', async () => {
  const check = (code: string, name: string, ok: boolean) => ({
    account: { id: code, code, name },
    ledger_balance: '100.00',
    subledger_balance: ok ? '100.00' : '90.00',
    difference: ok ? '0.00' : '10.00',
    reconciled: ok,
  })
  server.use(
    ...sessionHandlers({ permissions: { owner: false, codes: ['finance.view_reports'] } }),
    http.get('*/api/v1/sales/reports/receivables-reconciliation/', () =>
      HttpResponse.json(check('1200', 'Accounts Receivable', true)),
    ),
    http.get('*/api/v1/procurement/reports/payables-reconciliation/', () =>
      HttpResponse.json({
        payables: check('2000', 'Accounts Payable', true),
        grni: check('2050', 'GRNI', false),
      }),
    ),
  )
  renderRoutes(routes, '/finance/subledgers')
  expect(await screen.findByText(/1200 Accounts Receivable/)).toBeInTheDocument()
  expect(await screen.findByText(/2050 GRNI/)).toBeInTheDocument()
  expect(screen.getAllByText('Reconciled')).toHaveLength(2)
  expect(screen.getByText('Needs attention')).toBeInTheDocument()
})

it('turns nested line errors into readable messages and payloads', () => {
  const err = new ApiError(400, {
    code: 'validation_error',
    message: 'Invalid',
    details: {},
    field_errors: { 'lines[1].quantity': ['A valid number is required.'], customer: ['x'] },
    request_id: null,
  })
  expect(lineErrors(err)).toBe('Line 2 quantity: A valid number is required.')
  expect(lineErrors(new Error('x'))).toBeUndefined()
  const line = { ...blankLine(), product: 'p1', quantity: '2', price: '' }
  expect(linesPayload([line], 'unit_price')).toEqual([
    { product: 'p1', description: '', quantity: '2', unit_price: null, tax_rate: null },
  ])
  expect(linesPayload([{ ...line, price: '5' }], 'unit_cost')[0]).toMatchObject({
    unit_cost: '5',
    expense_account: null,
  })
})
