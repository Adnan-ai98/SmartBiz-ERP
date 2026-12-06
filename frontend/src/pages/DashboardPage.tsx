/**
 * Dashboard (DSH-01..04): KPI cards and four charts for a date range.
 * The API returns only the KPIs the member may see, and each chart is fetched
 * only with its module permission, so hidden widgets never load data.
 */
import { useState, type ReactNode } from 'react'
import { ArrowUpRight, Boxes, CreditCard, ShoppingCart, TrendingUp, Truck } from 'lucide-react'
import { Link } from 'react-router'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { DateRangeFilter } from '@/components/common/DateRangeFilter'
import { presetRange, type Preset } from '@/lib/dateRange'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { useAuth } from '@/features/auth/useAuth'
import { useChart, useKpis, type Range } from '@/features/reports/api'
import { usePendingDecisions } from '@/features/sales/api'
import { useReadiness } from '@/features/system/api'
import { useFormat } from '@/hooks/useFormat'
import { todayIn } from '@/lib/errors'

const SERIES = 'var(--color-primary)'
const GRID = 'var(--color-border)'
const AXIS = { fontSize: 11, fill: 'var(--color-muted-foreground)' }
const AGING_LABELS: Record<string, string> = {
  current: 'Not due',
  '1_30': '1-30 days',
  '31_60': '31-60',
  '61_90': '61-90',
  over_90: '90+',
}

export function DashboardPage() {
  const { organization, membership, user, can } = useAuth()
  const fmt = useFormat()
  const today = todayIn(organization?.timezone)
  const fiscal = organization?.fiscal_year_start_month ?? 1
  const [preset, setPreset] = useState<Preset>('this_month')
  const [range, setRange] = useState<Range>(() => presetRange('this_month', today, fiscal))
  const kpis = useKpis(range)
  const decisions = usePendingDecisions()
  const ready = useReadiness()
  if (!organization) return null
  const k = kpis.data?.kpis ?? {}
  const pending = decisions.data?.results.filter((d) => d.status === 'pending') ?? []
  const compact = (v: number) =>
    new Intl.NumberFormat(organization.locale, { notation: 'compact' }).format(v)
  return (
    <div className="mx-auto max-w-[1440px] space-y-7">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.16em] text-blue-600">Overview</p>
          <h1 className="text-[27px] font-bold tracking-tight text-slate-900">
            Welcome{user?.full_name ? `, ${user.full_name.split(' ')[0]}` : ''}
          </h1>
          <p className="text-sm text-muted-foreground">
            {organization.name} ·{' '}
            {membership?.is_owner
              ? 'Owner'
              : membership?.roles.map((r) => r.name).join(', ') || 'Member'}{' '}
            · Amounts in {organization.base_currency}
          </p>
        </div>
        <DateRangeFilter
          preset={preset}
          range={range}
          today={today}
          fiscalStartMonth={fiscal}
          onChange={(p, r) => {
            setPreset(p)
            setRange(r)
          }}
        />
      </div>
      <ErrorAlert error={kpis.error} />
      <section aria-label="Key figures" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {k.revenue && (
          <Kpi
            label="Revenue (net)"
            value={fmt.money(k.revenue.value)}
            to="/reports/sales-by-period"
            icon={<TrendingUp className="size-5" />}
            note={
              k.revenue.change_percent === null
                ? `${k.revenue.invoices} invoices`
                : `${Number(k.revenue.change_percent) >= 0 ? '+' : ''}${k.revenue.change_percent}% vs previous period`
            }
          />
        )}
        {k.receivables && (
          <Kpi
            label="Customers owe you"
            value={fmt.money(k.receivables.value)}
            note={`${fmt.money(k.receivables.overdue)} overdue`}
            icon={<CreditCard className="size-5" />}
            to="/finance/ar-aging"
          />
        )}
        {k.payables && (
          <Kpi
            label="You owe suppliers"
            value={fmt.money(k.payables.value)}
            note={`${fmt.money(k.payables.overdue)} overdue`}
            icon={<Truck className="size-5" />}
            to="/finance/ap-aging"
          />
        )}
        {k.low_stock && (
          <Kpi
            label="Low-stock items"
            value={String(k.low_stock.value)}
            note="At or below reorder level"
            icon={<Boxes className="size-5" />}
            to="/inventory/stock"
          />
        )}
        {k.open_sales_orders && (
          <Kpi
            label="Open sales orders"
            value={String(k.open_sales_orders.value)}
            note={`${fmt.money(k.open_sales_orders.amount)} to deliver or invoice`}
            icon={<ShoppingCart className="size-5" />}
            to="/sales/orders"
          />
        )}
        {k.open_purchase_orders && (
          <Kpi
            label="Open purchase orders"
            value={String(k.open_purchase_orders.value)}
            note={`${fmt.money(k.open_purchase_orders.amount)} on order`}
            icon={<Truck className="size-5" />}
            to="/procurement/orders"
          />
        )}
        {kpis.data && Object.keys(k).length === 0 && (
          <p className="text-sm text-muted-foreground sm:col-span-3">
            Your role has no business figures on the dashboard. Use the sidebar to open your
            modules.
          </p>
        )}
      </section>
      <section aria-label="Charts" className="grid gap-4 lg:grid-cols-2">
        {can('sales.view_reports') && <SalesTrend range={range} compact={compact} />}
        {can('sales.view_reports') && <TopProducts range={range} compact={compact} />}
        {can('finance.view_receivables') && <AgingChart range={range} compact={compact} />}
        {can('finance.view_reports') && <ExpensesChart range={range} compact={compact} />}
      </section>
      {pending.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Pending business decisions</CardTitle>
            <CardDescription>
              These actions are blocked on purpose until the decision is made, so no policy is
              assumed.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            {pending.map((d) => (
              <div key={d.id}>
                <p className="font-medium">
                  {d.id}: {d.title} <Badge tone="warning">pending</Badge>
                </p>
                <p className="text-muted-foreground">{d.question}</p>
                <p className="text-muted-foreground">Blocked until then: {d.blocked}</p>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
      <p className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
        System status:
        {ready.data
          ? Object.entries(ready.data.checks).map(([name, v]) => (
              <span key={name} className="flex items-center gap-1 capitalize">
                {name} <Badge tone={v === 'ok' ? 'success' : 'danger'}>{v}</Badge>
              </span>
            ))
          : 'checking…'}
      </p>
    </div>
  )
}

function Kpi({
  label,
  value,
  note,
  to,
  icon,
}: {
  label: string
  value: string
  note: string
  to: string
  icon: ReactNode
}) {
  return (
    <Card className="group relative overflow-hidden rounded-2xl border-slate-200/80 shadow-[0_2px_12px_rgba(15,23,42,0.035)] transition-all duration-200 hover:-translate-y-0.5 hover:border-blue-200 hover:shadow-[0_12px_28px_rgba(15,23,42,0.07)]">
      <div className="absolute inset-x-0 top-0 h-[3px] bg-gradient-to-r from-blue-600 to-sky-400 opacity-0 transition-opacity group-hover:opacity-100" />
      <CardHeader className="flex-row items-start justify-between gap-3 p-5 pb-2">
        <div className="space-y-2">
          <CardDescription className="text-[12px] font-medium text-slate-500">{label}</CardDescription>
          <CardTitle className="text-[26px] font-bold tracking-tight text-slate-900 tabular-nums">
            <Link to={to} className="transition-colors hover:text-blue-600">
              {value}
            </Link>
          </CardTitle>
        </div>
        <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-600 ring-1 ring-blue-100/80">
          {icon}
        </span>
      </CardHeader>
      <CardContent className="flex items-center gap-2 px-5 pb-5 pt-1 text-xs text-slate-500">
        <ArrowUpRight className="size-3.5 text-emerald-600" />
        {note}
      </CardContent>
    </Card>
  )
}

function ChartCard({
  title,
  description,
  error,
  empty,
  children,
}: {
  title: string
  description: string
  error: unknown
  empty: boolean
  children: ReactNode
}) {
  return (
    <Card className="rounded-2xl border-slate-200/80 shadow-[0_2px_12px_rgba(15,23,42,0.035)]">
      <CardHeader className="px-5 pb-2 pt-5">
        <CardTitle className="text-[15px] font-semibold tracking-tight text-slate-900">{title}</CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent className="px-5 pb-5">
        <ErrorAlert error={error} />
        {empty ? (
          <p className="py-10 text-center text-sm text-muted-foreground">
            No data for this period.
          </p>
        ) : (
          <div className="h-56 w-full">{children}</div>
        )}
      </CardContent>
    </Card>
  )
}

type ChartProps = { range: Range; compact: (v: number) => string }

function MoneyTooltip({ label }: { label?: string }) {
  const fmt = useFormat()
  return (
    <Tooltip
      cursor={{ fill: 'var(--color-muted)', stroke: GRID }}
      formatter={(v) => [fmt.money(String(v)), label ?? 'Amount']}
      contentStyle={{
        background: 'var(--color-card)',
        border: '1px solid var(--color-border)',
        borderRadius: 6,
        fontSize: 12,
      }}
    />
  )
}

function SalesTrend({ range, compact }: ChartProps) {
  const fmt = useFormat()
  const q = useChart<{ grain: string; points: { period: string; revenue: string }[] }>(
    'sales-trend',
    range,
    true,
  )
  const data = (q.data?.points ?? []).map((p) => ({ ...p, value: Number(p.revenue) }))
  return (
    <ChartCard
      title="Sales trend"
      description={`Net revenue per ${q.data?.grain ?? 'period'}`}
      error={q.error}
      empty={!!q.data && data.every((d) => d.value === 0)}
    >
      <ResponsiveContainer>
        <AreaChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid stroke={GRID} vertical={false} />
          <XAxis dataKey="period" tick={AXIS} tickFormatter={(d) => fmt.date(d)} minTickGap={24} />
          <YAxis tick={AXIS} tickFormatter={compact} width={56} />
          {MoneyTooltip({ label: 'Revenue' })}
          <Area
            type="monotone"
            dataKey="value"
            stroke={SERIES}
            strokeWidth={2}
            fill={SERIES}
            fillOpacity={0.12}
            activeDot={{ r: 4 }}
          />
        </AreaChart>
      </ResponsiveContainer>
    </ChartCard>
  )
}

function HBar({
  data,
  compact,
  label,
}: {
  data: { name: string; value: number }[]
  compact: (v: number) => string
  label: string
}) {
  return (
    <ResponsiveContainer>
      <BarChart data={data} layout="vertical" margin={{ top: 0, right: 12, left: 0, bottom: 0 }}>
        <CartesianGrid stroke={GRID} horizontal={false} />
        <XAxis type="number" tick={AXIS} tickFormatter={compact} />
        <YAxis type="category" dataKey="name" tick={AXIS} width={110} />
        {MoneyTooltip({ label })}
        <Bar dataKey="value" fill={SERIES} radius={[0, 4, 4, 0]} barSize={14} />
      </BarChart>
    </ResponsiveContainer>
  )
}

function TopProducts({ range, compact }: ChartProps) {
  const q = useChart<{ products: { name: string; revenue: string }[] }>('top-products', range, true)
  const data = (q.data?.products ?? []).map((p) => ({ name: p.name, value: Number(p.revenue) }))
  return (
    <ChartCard
      title="Top products"
      description="By net revenue"
      error={q.error}
      empty={!!q.data && data.length === 0}
    >
      <HBar data={data} compact={compact} label="Revenue" />
    </ChartCard>
  )
}

function AgingChart({ range, compact }: ChartProps) {
  const q = useChart<{ buckets: { bucket: string; amount: string }[] }>(
    'receivables-aging',
    range,
    true,
  )
  const data = (q.data?.buckets ?? []).map((b) => ({
    name: AGING_LABELS[b.bucket] ?? b.bucket,
    value: Number(b.amount),
  }))
  return (
    <ChartCard
      title="Receivables aging"
      description={`Open invoices by days past due, on ${range.to}`}
      error={q.error}
      empty={!!q.data && data.every((d) => d.value === 0)}
    >
      <ResponsiveContainer>
        <BarChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid stroke={GRID} vertical={false} />
          <XAxis dataKey="name" tick={AXIS} />
          <YAxis tick={AXIS} tickFormatter={compact} width={56} />
          {MoneyTooltip({ label: 'Open' })}
          <Bar dataKey="value" fill={SERIES} radius={[4, 4, 0, 0]} barSize={28} />
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  )
}

function ExpensesChart({ range, compact }: ChartProps) {
  const q = useChart<{ categories: { name: string; amount: string }[] }>(
    'expenses-by-category',
    range,
    true,
  )
  const data = (q.data?.categories ?? []).map((c) => ({ name: c.name, value: Number(c.amount) }))
  return (
    <ChartCard
      title="Expenses by category"
      description="Cost of sales and operating expenses, from the ledger"
      error={q.error}
      empty={!!q.data && data.length === 0}
    >
      <HBar data={data} compact={compact} label="Spent" />
    </ChartCard>
  )
}
