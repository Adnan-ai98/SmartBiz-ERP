import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { expect, it } from 'vitest'
import { routes } from '@/router'
import { sessionHandlers } from '@/test/fixtures'
import { renderRoutes } from '@/test/render'
import { server } from '@/test/server'

const page = <T,>(results: T[]) => ({ count: results.length, next: null, previous: null, results })
const as = (codes: string[]) => sessionHandlers({ permissions: { owner: false, codes } })

const section = (rows: { code: string; name: string; amount: number }[]) => ({
  rows: rows.map((r) => ({
    account_id: r.code,
    account_type: 'income',
    subtype: '',
    ...r,
  })),
  total: rows.reduce((t, r) => t + r.amount, 0),
})

// ------------------------------------------------------------------ Phase 5: finance
it('shows the profit and loss statement with gross and net profit', async () => {
  let query = ''
  server.use(
    ...as(['finance.view_reports']),
    http.get('*/api/v1/finance/reports/profit-and-loss/', ({ request }) => {
      query = new URL(request.url).search
      return HttpResponse.json({
        from: '2026-07-01',
        to: '2026-12-04',
        revenue: section([{ code: '4000', name: 'Sales revenue', amount: 1000 }]),
        cost_of_sales: section([{ code: '5000', name: 'Cost of goods sold', amount: 600 }]),
        gross_profit: 400,
        operating_expenses: section([{ code: '6000', name: 'Salaries', amount: 150 }]),
        net_profit: 250,
      })
    }),
  )
  renderRoutes(routes, '/finance/profit-and-loss')
  const table = await screen.findByRole('table', { name: 'Profit and loss' })
  expect(within(table).getByText('Sales revenue')).toBeInTheDocument()
  expect(within(table).getByText('Gross profit')).toBeInTheDocument()
  expect(within(table).getByText('Net profit')).toBeInTheDocument()
  // Defaults to the start of the July fiscal year of the demo organization.
  expect(query).toContain('from=20')
  expect(query).toMatch(/from=\d{4}-07-01/)
})

it('flags an out-of-balance balance sheet', async () => {
  server.use(
    ...as(['finance.view_reports']),
    http.get('*/api/v1/finance/reports/balance-sheet/', () =>
      HttpResponse.json({
        as_of: '2026-12-04',
        fiscal_year_start: '2026-07-01',
        assets: section([{ code: '1000', name: 'Cash', amount: 500 }]),
        liabilities: section([]),
        equity: {
          rows: [
            {
              account_id: null,
              code: '',
              name: 'Profit for the current year',
              account_type: 'equity',
              subtype: 'earnings',
              amount: 400,
            },
          ],
          total: 400,
        },
        total_assets: 500,
        total_liabilities_and_equity: 400,
        difference: 100,
        balanced: false,
      }),
    ),
  )
  renderRoutes(routes, '/finance/balance-sheet')
  expect(await screen.findByText('Out of balance')).toBeInTheDocument()
  expect(screen.getByText('Profit for the current year')).toBeInTheDocument()
})

it('groups open invoices into aging buckets and shows only allowed aging tabs', async () => {
  server.use(
    ...as(['finance.view_reports', 'finance.view_receivables']),
    http.get('*/api/v1/finance/reports/ar-aging/', () =>
      HttpResponse.json({
        as_of: '2026-12-04',
        buckets: ['current', '1_30', '31_60', '61_90', 'over_90'],
        totals: { current: 0, '1_30': 0, '31_60': 700, '61_90': 0, over_90: 0, total: 700 },
        overdue_total: 700,
        customers: [
          {
            id: 'c1',
            name: 'Lahore Traders',
            current: 0,
            '1_30': 0,
            '31_60': 700,
            '61_90': 0,
            over_90: 0,
            total: 700,
          },
        ],
        documents: [
          {
            id: 'i1',
            number: 'INV-2026-00007',
            partner_id: 'c1',
            partner_name: 'Lahore Traders',
            date: '2026-10-01',
            due_date: '2026-10-16',
            total: 700,
            open_amount: 700,
            days_overdue: 49,
            bucket: '31_60',
          },
        ],
      }),
    ),
  )
  renderRoutes(routes, '/finance/ar-aging')
  const table = await screen.findByRole('table', { name: 'Customer aging' })
  expect(within(table).getByText('Lahore Traders')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'INV-2026-00007' })).toHaveAttribute(
    'href',
    '/sales/invoices/i1',
  )
  expect(screen.getByText('49')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Receivables aging' })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Payables aging' })).not.toBeInTheDocument()
})

// ------------------------------------------------------------------ Phase 5: HR
const employee = {
  id: 'e1',
  employee_code: 'EMP-00001',
  first_name: 'Ayesha',
  last_name: 'Khan',
  full_name: 'Ayesha Khan',
  work_email: 'ayesha@indus.test',
  phone: '',
  department: 'd1',
  department_name: 'Sales',
  designation: null,
  designation_title: 'Sales executive',
  manager: null,
  manager_name: 'Omar Sheikh',
  user: 'u1',
  user_email: 'owner@indus.test',
  date_of_joining: '2025-01-01',
  date_of_exit: null,
  employment_type: 'full_time',
  status: 'active',
  created_at: '2026-01-01T00:00:00Z',
}

const leaveRequest = (over: Record<string, unknown> = {}) => ({
  id: 'lr1',
  employee: { id: 'e2', employee_code: 'EMP-00002', name: 'Bilal Ahmed' },
  leave_type: { id: 'lt1', name: 'Annual leave', is_paid: true },
  start_date: '2026-12-10',
  end_date: '2026-12-11',
  days: '2.00',
  reason: 'Family wedding',
  status: 'pending',
  approver: null,
  decided_at: null,
  decision_comment: '',
  created_at: '2026-12-04T05:00:00Z',
  ...over,
})

it('tells a member without an employee profile how to get one', async () => {
  server.use(
    ...as([]),
    http.get('*/api/v1/hr/me/', () =>
      HttpResponse.json(
        {
          error: {
            code: 'not_found',
            message: 'No profile',
            details: {},
            field_errors: {},
            request_id: 'r1',
          },
        },
        { status: 404 },
      ),
    ),
    http.get('*/api/v1/hr/leave-requests/', () => HttpResponse.json(page([]))),
  )
  renderRoutes(routes, '/hr')
  expect(await screen.findByText(/don't have an employee profile/)).toBeInTheDocument()
  // Only the self-service tab is shown to a member with no HR permissions.
  expect(screen.getByRole('link', { name: 'My HR' })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Payroll' })).not.toBeInTheDocument()
})

it('lets an employee apply for leave from self-service', async () => {
  let body: Record<string, unknown> | null = null
  server.use(
    ...as([]),
    http.get('*/api/v1/hr/me/', () => HttpResponse.json(employee)),
    http.get('*/api/v1/hr/me/leave-balances/', () =>
      HttpResponse.json([
        {
          leave_type: { id: 'lt1', name: 'Annual leave', is_paid: true },
          year: 2026,
          allocation: 14,
          approved: 2,
          pending: 0,
          available: 12,
        },
      ]),
    ),
    http.get('*/api/v1/hr/me/leave-requests/', () => HttpResponse.json([])),
    http.get('*/api/v1/hr/me/payslips/', () => HttpResponse.json([])),
    http.get('*/api/v1/hr/leave-requests/', () => HttpResponse.json(page([]))),
    http.get('*/api/v1/hr/leave-types/', () =>
      HttpResponse.json([
        {
          id: 'lt1',
          name: 'Annual leave',
          annual_allocation: '14.00',
          is_paid: true,
          is_active: true,
        },
      ]),
    ),
    http.post('*/api/v1/hr/me/leave-requests/', async ({ request }) => {
      body = (await request.json()) as Record<string, unknown>
      return HttpResponse.json(leaveRequest(), { status: 201 })
    }),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/hr/me')
  const balances = await screen.findByRole('table', { name: 'Leave balances' })
  expect(within(balances).getByText('12')).toBeInTheDocument()
  await u.click(screen.getByRole('button', { name: 'Apply for leave' }))
  const dialog = await screen.findByRole('dialog')
  await within(dialog).findByRole('option', { name: 'Annual leave' })
  await u.selectOptions(within(dialog).getByLabelText('Leave type'), 'lt1')
  await u.type(within(dialog).getByLabelText('Reason'), 'Exam')
  await u.click(within(dialog).getByRole('button', { name: 'Submit request' }))
  await waitFor(() => expect(body).not.toBeNull())
  expect(body).toMatchObject({ leave_type: 'lt1', reason: 'Exam', days: null })
  expect(body).not.toHaveProperty('employee')
})

it('requires a reason when HR rejects a leave request', async () => {
  let body: Record<string, unknown> | null = null
  server.use(
    ...as(['hr.view_leave', 'hr.approve_leave']),
    http.get('*/api/v1/hr/me/', () => HttpResponse.json(employee)),
    http.get('*/api/v1/hr/leave-requests/', () => HttpResponse.json(page([leaveRequest()]))),
    http.post('*/api/v1/hr/leave-requests/lr1/reject/', async ({ request }) => {
      body = (await request.json()) as Record<string, unknown>
      return HttpResponse.json(leaveRequest({ status: 'rejected' }))
    }),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/hr/leave')
  await screen.findByText('Bilal Ahmed')
  await u.click(screen.getByRole('button', { name: 'Reject' }))
  const dialog = await screen.findByRole('dialog')
  expect(within(dialog).getByLabelText(/Reason/)).toBeRequired()
  await u.type(within(dialog).getByLabelText(/Reason/), 'Year-end stock count')
  await u.click(within(dialog).getByRole('button', { name: 'Reject' }))
  await waitFor(() => expect(body).toEqual({ comment: 'Year-end stock count' }))
})

const run = (over: Record<string, unknown> = {}) => ({
  id: 'run1',
  period_start: '2026-11-01',
  period_end: '2026-11-30',
  status: 'computed',
  total_gross: '200000.00',
  total_deductions: '15000.00',
  total_net: '185000.00',
  employee_count: 2,
  computed_at: '2026-12-01T00:00:00Z',
  approved_by: null,
  approved_at: null,
  posted_at: null,
  journal_entry: null,
  paid_at: null,
  payment_date: null,
  payment_entry: null,
  created_at: '2026-12-01T00:00:00Z',
  ...over,
})

const payslip = {
  id: 'ps1',
  payroll_run: 'run1',
  employee: { id: 'e1', employee_code: 'EMP-00001', name: 'Ayesha Khan' },
  period_start: '2026-11-01',
  period_end: '2026-11-30',
  run_status: 'computed',
  basic: '100000.00',
  gross: '140000.00',
  deductions: '11000.00',
  net: '129000.00',
  paid_days: '30.00',
  period_days: 30,
  breakdown: {
    earnings: [
      { component: 'Basic', type: 'earning', calc: 'fixed', rate: '100000', amount: '100000.00' },
      {
        component: 'House rent',
        type: 'earning',
        calc: 'percent_of_basic',
        rate: '40',
        amount: '40000.00',
      },
    ],
    deductions: [
      {
        component: 'Income tax',
        type: 'deduction',
        calc: 'percent_of_basic',
        rate: '5',
        amount: '5000.00',
      },
      {
        component: 'Provident fund',
        type: 'deduction',
        calc: 'percent_of_basic',
        rate: '6',
        amount: '6000.00',
      },
    ],
  },
}

it('separates computing payroll from approving it', async () => {
  server.use(
    ...as(['hr.view_salary', 'hr.manage_payroll']),
    http.get('*/api/v1/hr/payroll-runs/run1/', () => HttpResponse.json(run())),
    http.get('*/api/v1/hr/payslips/', () => HttpResponse.json(page([payslip]))),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/hr/payroll/run1')
  expect(await screen.findByRole('button', { name: 'Recompute' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
  // The payslip breaks gross pay down into components.
  await u.click(screen.getByRole('button', { name: 'View' }))
  const dialog = await screen.findByRole('dialog')
  expect(within(dialog).getByText('Less Provident fund')).toBeInTheDocument()
  expect(within(dialog).getByText('Net pay')).toBeInTheDocument()
})

it('posts an approved run with an idempotency key and then pays it', async () => {
  let status = 'approved'
  let postKey: string | null = null
  let payBody: Record<string, unknown> | null = null
  server.use(
    ...as(['hr.view_salary', 'hr.manage_payroll', 'hr.approve_payroll']),
    http.get('*/api/v1/hr/payroll-runs/run1/', () =>
      HttpResponse.json(
        run({
          status,
          ...(status === 'posted'
            ? { journal_entry: { id: 'je1', number: 'PAY-2026-00001' } }
            : {}),
        }),
      ),
    ),
    http.get('*/api/v1/hr/payslips/', () => HttpResponse.json(page([payslip]))),
    http.post('*/api/v1/hr/payroll-runs/run1/post/', ({ request }) => {
      postKey = request.headers.get('Idempotency-Key')
      status = 'posted'
      return HttpResponse.json(run({ status }))
    }),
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
    http.post('*/api/v1/hr/payroll-runs/run1/pay/', async ({ request }) => {
      payBody = (await request.json()) as Record<string, unknown>
      return HttpResponse.json(run({ status: 'posted', paid_at: '2026-12-04T00:00:00Z' }))
    }),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/hr/payroll/run1')
  await u.click(await screen.findByRole('button', { name: 'Post to ledger' }))
  await waitFor(() => expect(postKey).toMatch(/^post-/))
  expect(await screen.findByRole('link', { name: 'PAY-2026-00001' })).toBeInTheDocument()
  await u.click(screen.getByRole('button', { name: 'Pay salaries' }))
  const dialog = await screen.findByRole('dialog')
  await within(dialog).findByRole('option', { name: 'Bank transfer' })
  await u.selectOptions(within(dialog).getByLabelText('Paid from'), 'pm1')
  await u.click(within(dialog).getByRole('button', { name: 'Record salary payment' }))
  await waitFor(() => expect(payBody).toMatchObject({ payment_method: 'pm1' }))
})

it('lets an approver approve a submitted purchase request', async () => {
  let approved = false
  server.use(
    ...as(['procurement.view_order', 'procurement.approve_purchase_request']),
    http.get('*/api/v1/procurement/purchase-requests/', () =>
      HttpResponse.json(
        page([
          {
            id: 'pr1',
            number: 'PR-2026-00001',
            status: 'submitted',
            source: 'n8n',
            needed_by: null,
            justification: 'Low stock',
            requested_by: null,
            approved_by: null,
            decided_at: null,
            decision_comment: '',
            purchase_order: null,
            estimated_total: '2000.00',
            lines: [
              {
                id: 'l1',
                line_no: 1,
                product: { id: 'p1', sku: 'PR-A4-80', name: 'A4 paper' },
                description: '',
                quantity: '20.0000',
                estimated_unit_cost: '100.0000',
              },
            ],
            created_at: '2026-12-04T05:00:00Z',
          },
        ]),
      ),
    ),
    http.post('*/api/v1/procurement/purchase-requests/pr1/approve/', () => {
      approved = true
      return HttpResponse.json({})
    }),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/procurement/requests')
  expect(await screen.findByText('PR-2026-00001')).toBeInTheDocument()
  expect(screen.getByText('Automation')).toBeInTheDocument()
  await u.click(screen.getByRole('button', { name: 'Approve' }))
  await waitFor(() => expect(approved).toBe(true))
})

// ------------------------------------------------------------------ Phase 6: automation
it('shows a new webhook signing secret once', async () => {
  let body: Record<string, unknown> | null = null
  server.use(
    ...as(['automation.manage_webhooks']),
    http.get('*/api/v1/automation/webhooks/', () => HttpResponse.json([])),
    http.get('*/api/v1/automation/event-types/', () =>
      HttpResponse.json([{ event_type: 'sales.order_confirmed', description: 'Order confirmed' }]),
    ),
    http.post('*/api/v1/automation/webhooks/', async ({ request }) => {
      body = (await request.json()) as Record<string, unknown>
      return HttpResponse.json({ id: 'w1', ...body, secret: 'whsec_abc123' }, { status: 201 })
    }),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/automation/webhooks')
  await u.click(await screen.findByRole('button', { name: 'New webhook' }))
  const dialog = await screen.findByRole('dialog')
  await u.type(within(dialog).getByLabelText('Name'), 'n8n')
  await u.type(within(dialog).getByLabelText(/Endpoint URL/), 'https://n8n.example/webhook/x')
  await u.click(within(dialog).getByLabelText('All events'))
  await u.click(await within(dialog).findByRole('checkbox', { name: /sales.order_confirmed/ }))
  await u.click(within(dialog).getByRole('button', { name: 'Save webhook' }))
  await waitFor(() =>
    expect(body).toMatchObject({ name: 'n8n', event_types: ['sales.order_confirmed'] }),
  )
  const secret = await screen.findByRole('dialog', { name: 'Webhook signing secret' })
  expect(within(secret).getByDisplayValue('whsec_abc123')).toBeInTheDocument()
  expect(within(secret).getByText(/will not be shown again/)).toBeInTheDocument()
})

it('only offers API key permissions the creator holds', async () => {
  let body: Record<string, unknown> | null = null
  server.use(
    ...as(['automation.manage_api_keys', 'reports.view_daily_summary']),
    http.get('*/api/v1/automation/api-keys/', () => HttpResponse.json([])),
    http.get('*/api/v1/admin/permissions/', () =>
      HttpResponse.json([
        { code: 'reports.view_daily_summary', module: 'reports', description: 'Daily summary' },
        { code: 'finance.post_journal', module: 'finance', description: 'Post journals' },
      ]),
    ),
    http.post('*/api/v1/automation/api-keys/', async ({ request }) => {
      body = (await request.json()) as Record<string, unknown>
      return HttpResponse.json(
        {
          id: 'k1',
          name: 'n8n',
          prefix: 'ab12cd34',
          permission_codes: ['reports.view_daily_summary'],
          allowed_ips: [],
          status: 'active',
          last_used_at: null,
          expires_at: null,
          revoked_at: null,
          created_at: '2026-12-04T00:00:00Z',
          key: 'sbz_live_ab12cd34_secret',
          signing_secret: 'sbzsig_xyz',
        },
        { status: 201 },
      )
    }),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/automation/api-keys')
  await u.click(await screen.findByRole('button', { name: 'New API key' }))
  const dialog = await screen.findByRole('dialog')
  await u.click(await within(dialog).findByRole('checkbox', { name: /reports.view_daily_summary/ }))
  expect(within(dialog).queryByText('finance.post_journal')).not.toBeInTheDocument()
  await u.click(within(dialog).getByRole('button', { name: 'Create key' }))
  await waitFor(() =>
    expect(body).toMatchObject({ permission_codes: ['reports.view_daily_summary'] }),
  )
  const shown = await screen.findByRole('dialog', { name: 'API key: n8n' })
  expect(within(shown).getByDisplayValue('sbz_live_ab12cd34_secret')).toBeInTheDocument()
  expect(within(shown).getByDisplayValue('sbzsig_xyz')).toBeInTheDocument()
})

// ------------------------------------------------------------------ Phase 6: AI assistant
it('answers a question with the sources it used', async () => {
  const asked: unknown[] = []
  let messages: Record<string, unknown>[] = []
  server.use(
    ...as(['ai.use_assistant', 'sales.view_reports']),
    http.get('*/api/v1/ai/conversations/', () => HttpResponse.json(page([]))),
    http.get('*/api/v1/ai/tools/', () =>
      HttpResponse.json([{ name: 'get_sales_summary', description: '', permissions: [] }]),
    ),
    http.post('*/api/v1/ai/conversations/', () =>
      HttpResponse.json({ id: 'c1', title: 'x', provider: '', model: '' }, { status: 201 }),
    ),
    http.post('*/api/v1/ai/conversations/c1/messages/', async ({ request }) => {
      asked.push(await request.json())
      messages = [
        { id: 'm1', role: 'user', content: 'How were sales?', sources: [], tool_calls: [] },
        {
          id: 'm2',
          role: 'assistant',
          content: 'Revenue this month is PKR 1,200,000, up 12%.',
          sources: ['Sales summary (posted invoices)'],
          notice: 'The AI provider is unavailable, so this answer comes from the offline helper.',
          tool_calls: [
            {
              id: 't1',
              tool: 'get_sales_summary',
              arguments: { period: 'this_month' },
              status: 'ok',
              duration_ms: 12,
              result_summary: {},
            },
          ],
        },
      ]
      return HttpResponse.json(messages[1], { status: 201 })
    }),
    http.get('*/api/v1/ai/conversations/c1/', () =>
      HttpResponse.json({ id: 'c1', title: 'How were sales?', messages }),
    ),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/assistant')
  await u.type(await screen.findByLabelText('Your question'), 'How were sales?')
  await u.click(screen.getByRole('button', { name: 'Send' }))
  expect(await screen.findByText(/Revenue this month/)).toBeInTheDocument()
  expect(screen.getByText(/Sources: Sales summary/)).toBeInTheDocument()
  expect(screen.getByRole('note')).toHaveTextContent(/offline helper/)
  expect(screen.getByText('get_sales_summary')).toBeInTheDocument()
  expect(asked).toEqual([{ content: 'How were sales?' }])
})

it('shows the assistant only to members allowed to use it', async () => {
  server.use(
    ...as(['sales.view_order']),
    http.get('*/api/v1/sales/orders/', () => HttpResponse.json(page([]))),
  )
  renderRoutes(routes, '/sales/orders')
  await screen.findByRole('link', { name: 'Sales' })
  expect(screen.queryByRole('link', { name: 'AI Assistant' })).not.toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Automation' })).not.toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'HR & Payroll' })).toBeInTheDocument()
})
