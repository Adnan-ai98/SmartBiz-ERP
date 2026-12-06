import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { expect, it } from 'vitest'
import { routes } from '@/router'
import { sessionHandlers } from '@/test/fixtures'
import { renderRoutes } from '@/test/render'
import { server } from '@/test/server'

const page = <T,>(results: T[]) => ({ count: results.length, next: null, previous: null, results })
const as = (codes: string[]) => sessionHandlers({ permissions: { owner: false, codes } })

// ------------------------------------------------------------------ quotations
const quote = (over: Record<string, unknown> = {}) => ({
  id: 'q1',
  number: 'QT-2026-00001',
  customer: { id: 'c1', name: 'Karachi Mart' },
  status: 'sent',
  quote_date: '2026-12-01',
  valid_until: '2026-12-31',
  customer_reference: '',
  subtotal: '600.00',
  tax_total: '60.00',
  grand_total: '660.00',
  sales_order: null,
  created_at: '',
  warehouse: null,
  salesperson: null,
  notes: '',
  sent_at: null,
  decided_at: null,
  lines: [
    {
      id: 'l1',
      line_no: 1,
      product: { id: 'p1', sku: 'CHAIR', name: 'Chair' },
      description: 'Chair',
      quantity: '3',
      unit_price: '200',
      tax_rate: null,
      tax_percent: '10',
      subtotal: '600.00',
      tax_amount: '60.00',
      total: '660.00',
    },
  ],
  ...over,
})

it('lists quotations and accepts one into a sales order', async () => {
  let accepted = false
  server.use(
    ...as(['sales.view_order', 'sales.create_order']),
    http.get('*/api/v1/sales/quotations/', () => HttpResponse.json(page([quote()]))),
    http.get('*/api/v1/sales/quotations/q1/', () => HttpResponse.json(quote())),
    http.post('*/api/v1/sales/quotations/q1/accept/', () => {
      accepted = true
      return HttpResponse.json(
        quote({ status: 'accepted', sales_order: { id: 'so1', number: '', status: 'draft' } }),
      )
    }),
    http.get('*/api/v1/sales/orders/so1/', () => HttpResponse.json({})),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/sales/quotations')
  await u.click(await screen.findByRole('link', { name: 'QT-2026-00001' }))
  expect(await screen.findByText(/Valid until/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Mark as sent' })).not.toBeInTheDocument()
  await u.click(screen.getByRole('button', { name: 'Accept and create order' }))
  await waitFor(() => expect(accepted).toBe(true))
})

it('hides quotation actions from read-only members', async () => {
  server.use(
    ...as(['sales.view_order']),
    http.get('*/api/v1/sales/quotations/q1/', () => HttpResponse.json(quote({ status: 'draft' }))),
  )
  renderRoutes(routes, '/sales/quotations/q1')
  expect(await screen.findByRole('heading', { name: /QT-2026-00001/ })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Mark as sent' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument()
})

// ------------------------------------------------------------------ projects
const project = {
  id: 'p1',
  code: 'PRJ-2026-0001',
  name: 'Website',
  description: '',
  customer: null,
  manager: { id: 'u1', full_name: 'Ayesha' },
  status: 'active',
  visibility: 'members',
  start_date: null,
  end_date: null,
  budget: '50000.00',
  created_at: '',
  summary: { tasks_by_status: { todo: 1 }, tasks_total: 1, hours_logged: '2.00' },
  can_edit_tasks: true,
  is_member: true,
}
const task = {
  id: 't1',
  project: { id: 'p1', code: 'PRJ-2026-0001', name: 'Website' },
  parent_task: null,
  title: 'Design homepage',
  description: '',
  assignee: null,
  status: 'todo',
  priority: 'high',
  due_date: null,
  position: 0,
  completed_at: null,
  hours_logged: '2.00',
  created_at: '',
}

it('shows the Kanban board and moves a task to another column', async () => {
  let moved: unknown = null
  server.use(
    ...as(['projects.view_project', 'projects.log_time']),
    http.get('*/api/v1/projects/projects/p1/', () => HttpResponse.json(project)),
    http.get('*/api/v1/projects/projects/p1/tasks/', () => HttpResponse.json([task])),
    http.post('*/api/v1/projects/tasks/t1/move/', async ({ request }) => {
      moved = await request.json()
      return HttpResponse.json({ ...task, status: 'in_progress' })
    }),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/projects/all/p1')
  expect(await screen.findByText('Design homepage')).toBeInTheDocument()
  expect(screen.getByRole('list', { name: 'To do' })).toHaveTextContent('Design homepage')
  expect(screen.getByRole('list', { name: 'Done' })).toBeInTheDocument()
  expect(screen.getByText(/Private to members/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument()
  await u.selectOptions(screen.getByLabelText('Move Design homepage'), 'in_progress')
  await waitFor(() => expect(moved).toEqual({ status: 'in_progress' }))
})

it('keeps the board read-only for non-members', async () => {
  server.use(
    ...as(['projects.view_project']),
    http.get('*/api/v1/projects/projects/p1/', () =>
      HttpResponse.json({ ...project, can_edit_tasks: false, is_member: false }),
    ),
    http.get('*/api/v1/projects/projects/p1/tasks/', () => HttpResponse.json([task])),
  )
  renderRoutes(routes, '/projects/all/p1')
  expect(await screen.findByText('Design homepage')).toBeInTheDocument()
  expect(screen.queryByLabelText('Move Design homepage')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'New task' })).not.toBeInTheDocument()
})

it('logs time on a task of my project', async () => {
  let body: unknown = null
  server.use(
    ...as(['projects.view_project', 'projects.log_time']),
    http.get('*/api/v1/projects/time-entries/', () => HttpResponse.json(page([]))),
    http.get('*/api/v1/projects/projects/', () => HttpResponse.json(page([project]))),
    http.get('*/api/v1/projects/projects/p1/tasks/', () => HttpResponse.json([task])),
    http.post('*/api/v1/projects/time-entries/', async ({ request }) => {
      body = await request.json()
      return HttpResponse.json({}, { status: 201 })
    }),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/projects/time')
  expect(await screen.findByText('No time logged yet.')).toBeInTheDocument()
  expect(screen.queryByLabelText('Whose time')).not.toBeInTheDocument()
  await u.click(screen.getByRole('button', { name: 'Log time' }))
  await u.selectOptions(await screen.findByLabelText('Project'), 'p1')
  await waitFor(() =>
    expect(screen.getByRole('option', { name: 'Design homepage' })).toBeInTheDocument(),
  )
  await u.selectOptions(screen.getByLabelText('Task'), 't1')
  await u.type(screen.getByLabelText('Hours'), '1.5')
  const buttons = screen.getAllByRole('button', { name: 'Log time' })
  await u.click(buttons[buttons.length - 1])
  await waitFor(() => expect(body).toMatchObject({ task: 't1', hours: '1.5' }))
})

// ------------------------------------------------------------------ dashboard and reports
it('shows only the dashboard widgets the member may see', async () => {
  const charts: string[] = []
  server.use(
    ...as(['sales.view_order', 'sales.view_reports']),
    http.get('*/api/v1/reports/dashboard/kpis/', () =>
      HttpResponse.json({
        from: '2026-12-01',
        to: '2026-12-04',
        kpis: {
          revenue: { value: '1200000', previous: '1000000', change_percent: '20.0', invoices: 9 },
          open_sales_orders: { value: 3, amount: '45000' },
        },
      }),
    ),
    http.get('*/api/v1/reports/dashboard/charts/:name/', ({ params }) => {
      charts.push(String(params.name))
      return HttpResponse.json(
        params.name === 'sales-trend'
          ? { grain: 'day', points: [{ period: '2026-12-01', revenue: '1200000' }] }
          : { products: [{ name: 'Chair', revenue: '1200000' }] },
      )
    }),
  )
  renderRoutes(routes, '/')
  expect(await screen.findByText('Revenue (net)')).toBeInTheDocument()
  expect(screen.getByText('+20.0% vs previous period')).toBeInTheDocument()
  expect(screen.getByText('Open sales orders')).toBeInTheDocument()
  expect(screen.queryByText('You owe suppliers')).not.toBeInTheDocument()
  expect(screen.getByText('Sales trend')).toBeInTheDocument()
  expect(screen.queryByText('Expenses by category')).not.toBeInTheDocument()
  await waitFor(() => expect(charts.sort()).toEqual(['sales-trend', 'top-products']))
})

it('changes the dashboard period', async () => {
  const asked: string[] = []
  server.use(
    ...as([]),
    http.get('*/api/v1/reports/dashboard/kpis/', ({ request }) => {
      asked.push(new URL(request.url).searchParams.get('from') ?? '')
      return HttpResponse.json({ from: '', to: '', kpis: {} })
    }),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/')
  expect(await screen.findByText(/no business figures/)).toBeInTheDocument()
  await u.selectOptions(screen.getByLabelText('Period'), 'custom')
  const from = screen.getByLabelText('From')
  await u.clear(from)
  await u.type(from, '2026-01-01')
  await waitFor(() => expect(asked).toContain('2026-01-01'))
})

it('shows only decisions that are still pending on the dashboard', async () => {
  const decision = (id: string, status: string) => ({
    id,
    title: `Policy ${id}`,
    question: `Question ${id}?`,
    blocked: `Blocked by ${id}`,
    status,
    resolution: status === 'approved' ? 'Approved rule' : '',
  })
  let results = [decision('D11', 'approved'), decision('D12', 'approved')]
  server.use(
    ...as([]),
    http.get('*/api/v1/reports/dashboard/kpis/', () =>
      HttpResponse.json({ from: '', to: '', kpis: {} }),
    ),
    http.get('*/api/v1/meta/decisions/', () => HttpResponse.json({ results })),
  )
  const first = renderRoutes(routes, '/')
  expect(await screen.findByText(/no business figures/)).toBeInTheDocument()
  expect(screen.queryByText('Pending business decisions')).not.toBeInTheDocument()
  first.unmount()
  results = [decision('D11', 'approved'), decision('D99', 'pending')]
  renderRoutes(routes, '/')
  expect(await screen.findByText('Pending business decisions')).toBeInTheDocument()
  expect(screen.getByText(/D99: Policy D99/)).toBeInTheDocument()
  expect(screen.queryByText(/D11: Policy D11/)).not.toBeInTheDocument()
})

it('lists permitted reports and shows one as a table', async () => {
  server.use(
    ...as(['sales.view_reports']),
    http.get('*/api/v1/reports/', () =>
      HttpResponse.json({
        reports: [
          {
            key: 'sales_by_customer',
            slug: 'sales-by-customer',
            title: 'Sales by customer',
            module: 'Sales',
            description: 'Invoices and net revenue per customer.',
            params: ['from', 'to'],
          },
        ],
        can_export_all_data: false,
        can_export: false,
      }),
    ),
    http.get('*/api/v1/reports/exports/', () => HttpResponse.json(page([]))),
    http.get('*/api/v1/reports/sales-by-customer/', () =>
      HttpResponse.json({
        key: 'sales_by_customer',
        title: 'Sales by customer',
        params: {},
        columns: [
          { key: 'name', label: 'Customer', type: 'text' },
          { key: 'revenue', label: 'Revenue (net)', type: 'money' },
        ],
        rows: [{ name: 'Karachi Mart', revenue: '1500.00' }],
        totals: { revenue: '1500.00' },
        meta: {},
      }),
    ),
  )
  const u = userEvent.setup()
  renderRoutes(routes, '/reports')
  expect(screen.queryByText('Export all organization data')).not.toBeInTheDocument()
  await u.click(await screen.findByRole('link', { name: 'Sales by customer' }))
  expect(await screen.findByText('Karachi Mart')).toBeInTheDocument()
  expect(screen.getByText('Total')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Download CSV' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Export in background' })).not.toBeInTheDocument()
})
