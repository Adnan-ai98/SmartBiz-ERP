import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { expect, it } from 'vitest'
import { routes } from '@/router'
import { sessionHandlers } from '@/test/fixtures'
import { renderRoutes } from '@/test/render'
import { server } from '@/test/server'

const page = <T,>(results: T[]) => ({ count: results.length, next: null, previous: null, results })

const ACCOUNTS = [
  {
    id: 'a-cash',
    code: '1000',
    name: 'Cash',
    account_type: 'asset',
    subtype: 'bank',
    parent: null,
    is_postable: true,
    is_active: true,
    description: '',
    balance: '1500.00',
  },
  {
    id: 'a-rent',
    code: '6100',
    name: 'Rent Expense',
    account_type: 'expense',
    subtype: '',
    parent: null,
    is_postable: true,
    is_active: true,
    description: '',
    balance: '0.00',
  },
]

const ALL = [
  'finance.view_accounts',
  'finance.view_journal',
  'finance.view_reports',
  'finance.create_journal_entry',
  'finance.post_journal_entry',
  'inventory.view_product',
  'inventory.view_stock',
  'inventory.manage_product',
  'inventory.adjust_stock',
  'crm.view_customer',
  'crm.view_lead',
  'crm.manage_lead',
  'crm.convert_lead',
  'crm.view_opportunity',
  'crm.view_activity',
  'crm.view_all_records',
]

it('chart of accounts groups by type and shows balances in PKR with 2 decimals', async () => {
  server.use(
    ...sessionHandlers({ permissions: { owner: false, codes: ALL } }),
    http.get('*/api/v1/finance/accounts/', () => HttpResponse.json(ACCOUNTS)),
  )
  renderRoutes(routes, '/finance/accounts')
  const assets = await screen.findByRole('heading', { name: 'Assets' })
  const table = assets.parentElement!.querySelector('table')!
  expect(within(table).getByText('Cash')).toBeInTheDocument()
  expect(within(table).getByText(/1,500\.00/)).toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'Expenses' })).toBeInTheDocument()
})

it('journal editor only posts when debits equal credits', async () => {
  let posted: unknown = null
  server.use(
    ...sessionHandlers({ permissions: { owner: false, codes: ALL } }),
    http.get('*/api/v1/finance/accounts/', () => HttpResponse.json(ACCOUNTS)),
    http.get('*/api/v1/finance/journal-entries/', () => HttpResponse.json(page([]))),
    http.post('*/api/v1/finance/journal-entries/', async ({ request }) => {
      posted = await request.json()
      return HttpResponse.json({ id: 'je1', status: 'draft' }, { status: 201 })
    }),
    http.post('*/api/v1/finance/journal-entries/je1/post/', () =>
      HttpResponse.json({ id: 'je1', status: 'posted' }),
    ),
    http.get('*/api/v1/finance/journal-entries/je1/', () =>
      HttpResponse.json({
        id: 'je1',
        journal: 'GEN',
        number: 'GEN-2026-00001',
        entry_date: '2026-12-03',
        period: 'Dec 2026',
        status: 'posted',
        memo: 'Rent',
        source_type: '',
        source_id: null,
        reverses_entry: null,
        reversed_by_entry: null,
        posted_at: '2026-12-03T10:00:00Z',
        posted_by: 'owner@indus.test',
        total: '250.00',
        lines: [],
        created_at: '2026-12-03T10:00:00Z',
      }),
    ),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/finance/journal')
  await u.click(await screen.findByRole('button', { name: 'New entry' }))
  const dialog = await screen.findByRole('dialog')
  await within(dialog).findAllByRole('option', { name: /Rent Expense/ })
  await u.selectOptions(within(dialog).getByLabelText('Line 1 account'), 'a-rent')
  await u.type(within(dialog).getByLabelText('Line 1 debit'), '250')
  await u.selectOptions(within(dialog).getByLabelText('Line 2 account'), 'a-cash')
  await u.type(within(dialog).getByLabelText('Line 2 credit'), '200')
  expect(within(dialog).getByText(/Off by/)).toBeInTheDocument()
  expect(within(dialog).getByRole('button', { name: 'Post entry' })).toBeDisabled()
  await u.clear(within(dialog).getByLabelText('Line 2 credit'))
  await u.type(within(dialog).getByLabelText('Line 2 credit'), '250')
  expect(within(dialog).getByText('Balanced')).toBeInTheDocument()
  await u.click(within(dialog).getByRole('button', { name: 'Post entry' }))
  expect(await screen.findByRole('heading', { name: /GEN-2026-00001/ })).toBeInTheDocument()
  expect(posted).toMatchObject({
    journal: 'GEN',
    lines: [
      { account: 'a-rent', debit: '250', credit: '0' },
      { account: 'a-cash', debit: '0', credit: '250' },
    ],
  })
})

it('shows an insufficient stock error from the server on adjustment', async () => {
  const product = {
    id: 'p1',
    sku: 'CH-01',
    name: 'Office chair',
    description: '',
    category: null,
    category_name: null,
    uom: 'u1',
    uom_code: 'pcs',
    product_type: 'stock',
    sale_price: '15000.0000',
    standard_cost: '0',
    reorder_level: '3',
    reorder_quantity: '0',
    default_tax_rate: null,
    barcode: '',
    is_active: true,
    on_hand: '2.0000',
    value: '18000.00',
    created_at: '2026-12-03T00:00:00Z',
  }
  server.use(
    ...sessionHandlers({ permissions: { owner: false, codes: ALL } }),
    http.get('*/api/v1/inventory/products/p1/', () => HttpResponse.json(product)),
    http.get('*/api/v1/inventory/products/p1/stock/', () => HttpResponse.json([])),
    http.get('*/api/v1/inventory/products/p1/movements/', () => HttpResponse.json(page([]))),
    http.get('*/api/v1/inventory/warehouses/', () =>
      HttpResponse.json([
        { id: 'w1', code: 'MAIN', name: 'Main', address: '', is_default: true, is_active: true },
      ]),
    ),
    http.post('*/api/v1/inventory/adjustments/', () =>
      HttpResponse.json(
        {
          error: {
            code: 'insufficient_stock',
            message: 'Only 2 of CH-01 available in Main.',
            details: {},
            field_errors: {},
            request_id: 'r9',
          },
        },
        { status: 409 },
      ),
    ),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/inventory/products/p1')
  expect(await screen.findByText(/2 pcs/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Transfer' })).not.toBeInTheDocument() // no permission
  await u.click(screen.getByRole('button', { name: 'Adjust' }))
  const dialog = await screen.findByRole('dialog')
  await within(dialog).findByRole('option', { name: /MAIN/ })
  await u.type(within(dialog).getByLabelText(/Quantity/), '5')
  await u.type(within(dialog).getByLabelText('Reason'), 'Damaged')
  await u.click(within(dialog).getByRole('button', { name: 'Adjust stock' }))
  expect(await within(dialog).findByText(/Only 2 of CH-01 available/)).toBeInTheDocument()
})

it('converts a lead and opens the new customer', async () => {
  let convertBody: unknown = null
  const lead = {
    id: 'l1',
    title: '50 chairs',
    company_name: 'Karachi Office Co',
    contact_name: 'Ayesha Khan',
    email: '',
    phone: '',
    source: 'Website',
    status: 'qualified',
    estimated_value: '120000.00',
    notes: '',
    lost_reason: '',
    owner: 'u1',
    owner_detail: { id: 'u1', full_name: 'Demo Owner', email: 'owner@indus.test' },
    converted_customer: null,
    converted_at: null,
    created_at: '2026-12-03T00:00:00Z',
  }
  const customer = {
    id: 'c1',
    code: 'CUST-00001',
    customer_type: 'company',
    name: 'Karachi Office Co',
    email: '',
    phone: '',
    tax_id: '',
    billing_address: '',
    shipping_address: '',
    payment_terms_days: 0,
    credit_limit: '0.00',
    owner: 'u1',
    owner_detail: null,
    notes: '',
    is_active: true,
    created_at: '2026-12-03T00:00:00Z',
  }
  server.use(
    ...sessionHandlers({ permissions: { owner: false, codes: ALL } }),
    http.get('*/api/v1/crm/leads/', () => HttpResponse.json(page([lead]))),
    http.post('*/api/v1/crm/leads/l1/convert/', async ({ request }) => {
      convertBody = await request.json()
      return HttpResponse.json({ lead, customer, opportunity: null }, { status: 201 })
    }),
    http.get('*/api/v1/crm/customers/c1/summary/', () =>
      HttpResponse.json({
        customer,
        contacts: [],
        open_pipeline: { count: 1, value: '120000.00' },
        won: { count: 0, value: '0.00' },
        opportunities: [],
        activities: [],
      }),
    ),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/crm/leads')
  await u.click(await screen.findByRole('button', { name: 'Convert' }))
  const dialog = await screen.findByRole('dialog')
  await u.click(within(dialog).getByRole('button', { name: 'Convert with opportunity' }))
  expect(await screen.findByRole('heading', { name: /Karachi Office Co/ })).toBeInTheDocument()
  expect(convertBody).toEqual({ create_opportunity: true })
  expect(screen.getByText(/120,000\.00/)).toBeInTheDocument()
})

it('hides module tabs the role cannot use and blocks direct URLs', async () => {
  server.use(
    ...sessionHandlers({
      permissions: { owner: false, codes: ['crm.view_customer', 'crm.view_lead'] },
    }),
    http.get('*/api/v1/crm/customers/', () => HttpResponse.json(page([]))),
  )
  renderRoutes(routes, '/crm')
  expect(await screen.findByRole('link', { name: 'Customers' })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Pipeline' })).not.toBeInTheDocument()
  const nav = screen.getByRole('navigation', { name: 'CRM' })
  expect(within(nav).getAllByRole('link')).toHaveLength(2)
})

it('shows no-access for a finance URL without permission', async () => {
  server.use(...sessionHandlers({ permissions: { owner: false, codes: ['crm.view_customer'] } }))
  renderRoutes(routes, '/finance/trial-balance')
  expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
})
