import { useState } from 'react'
import { Link } from 'react-router'
import { EmptyRow, PageToolbar } from '@/components/common/PageToolbar'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Card, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import {
  AGING_BUCKETS,
  AGING_LABELS,
  useAging,
  useBalanceSheet,
  useProfitAndLoss,
  type Amount,
  type StatementSection,
} from '@/features/finance/api'
import { useFormat } from '@/hooks/useFormat'
import { todayIn } from '@/lib/errors'

/** First day of the fiscal year containing `today` (YYYY-MM-DD strings). */
function fiscalYearStart(today: string, startMonth: number): string {
  const [y, m] = today.split('-').map(Number)
  const year = m >= startMonth ? y : y - 1
  return `${year}-${String(startMonth).padStart(2, '0')}-01`
}

function DateField({
  id,
  label,
  value,
  onChange,
}: {
  id: string
  label: string
  value: string
  onChange: (v: string) => void
}) {
  return (
    <Field label={label} htmlFor={id}>
      <Input id={id} type="date" value={value} onChange={(e) => onChange(e.target.value)} />
    </Field>
  )
}

function SectionRows({ title, section }: { title: string; section: StatementSection }) {
  const fmt = useFormat()
  return (
    <>
      <tr className="bg-muted/40">
        <Td colSpan={3} className="font-semibold">
          {title}
        </Td>
      </tr>
      {section.rows.map((r) => (
        <tr key={r.account_id ?? r.name}>
          <Td className="w-24 font-mono text-xs">{r.code}</Td>
          <Td>
            {r.account_id ? <Link to={`/finance/accounts/${r.account_id}`}>{r.name}</Link> : r.name}
          </Td>
          <Td className="text-right tabular-nums">{fmt.money(r.amount)}</Td>
        </tr>
      ))}
      {section.rows.length === 0 && (
        <tr>
          <Td />
          <Td className="text-sm text-muted-foreground">Nothing posted</Td>
          <Td />
        </tr>
      )}
      <tr className="font-medium">
        <Td />
        <Td>Total {title.toLowerCase()}</Td>
        <Td className="text-right tabular-nums">{fmt.money(section.total)}</Td>
      </tr>
    </>
  )
}

function TotalRow({ label, value }: { label: string; value: Amount }) {
  const fmt = useFormat()
  return (
    <tr className="border-t-2 border-border font-semibold">
      <Td />
      <Td>{label}</Td>
      <Td className="text-right tabular-nums">{fmt.money(value)}</Td>
    </tr>
  )
}

export function ProfitAndLossPage() {
  const { organization } = useAuth()
  const today = todayIn(organization?.timezone)
  const [from, setFrom] = useState(() =>
    fiscalYearStart(today, organization?.fiscal_year_start_month ?? 1),
  )
  const [to, setTo] = useState(today)
  const pl = useProfitAndLoss(from, to)
  const d = pl.data
  return (
    <div className="space-y-4">
      <PageToolbar>
        <DateField id="pl-from" label="From" value={from} onChange={setFrom} />
        <DateField id="pl-to" label="To" value={to} onChange={setTo} />
      </PageToolbar>
      <ErrorAlert error={pl.error} />
      {d && (
        <>
          <div className="grid gap-4 sm:grid-cols-3">
            <Stat label="Revenue" value={d.revenue.total} />
            <Stat label="Gross profit" value={d.gross_profit} />
            <Stat label="Net profit" value={d.net_profit} />
          </div>
          <Table aria-label="Profit and loss">
            <thead>
              <tr>
                <Th className="w-24">Code</Th>
                <Th>Account</Th>
                <Th className="text-right">Amount</Th>
              </tr>
            </thead>
            <tbody>
              <SectionRows title="Revenue" section={d.revenue} />
              <SectionRows title="Cost of sales" section={d.cost_of_sales} />
              <TotalRow label="Gross profit" value={d.gross_profit} />
              <SectionRows title="Operating expenses" section={d.operating_expenses} />
              <TotalRow label="Net profit" value={d.net_profit} />
            </tbody>
          </Table>
        </>
      )}
    </div>
  )
}

function Stat({ label, value }: { label: string; value: Amount }) {
  const fmt = useFormat()
  return (
    <Card>
      <CardHeader>
        <CardDescription>{label}</CardDescription>
        <CardTitle className="text-xl tabular-nums">{fmt.money(value)}</CardTitle>
      </CardHeader>
    </Card>
  )
}

export function BalanceSheetPage() {
  const { organization } = useAuth()
  const [asOf, setAsOf] = useState(() => todayIn(organization?.timezone))
  const bs = useBalanceSheet(asOf)
  const d = bs.data
  return (
    <div className="space-y-4">
      <PageToolbar>
        <DateField id="bs-as-of" label="As of" value={asOf} onChange={setAsOf} />
        {d && (
          <Badge tone={d.balanced ? 'success' : 'danger'} className="mb-2">
            {d.balanced ? 'Assets equal liabilities plus equity' : 'Out of balance'}
          </Badge>
        )}
      </PageToolbar>
      <ErrorAlert error={bs.error} />
      {d && (
        <>
          <p className="max-w-3xl text-sm text-muted-foreground">
            Profit that has not been closed into retained earnings yet is shown under equity, split
            into this fiscal year (from {d.fiscal_year_start}) and earlier years.
          </p>
          <Table aria-label="Balance sheet">
            <thead>
              <tr>
                <Th className="w-24">Code</Th>
                <Th>Account</Th>
                <Th className="text-right">Amount</Th>
              </tr>
            </thead>
            <tbody>
              <SectionRows title="Assets" section={d.assets} />
              <SectionRows title="Liabilities" section={d.liabilities} />
              <SectionRows title="Equity" section={d.equity} />
              <TotalRow label="Liabilities and equity" value={d.total_liabilities_and_equity} />
            </tbody>
          </Table>
        </>
      )}
    </div>
  )
}

export function AgingPage({ kind }: { kind: 'ar' | 'ap' }) {
  const { organization } = useAuth()
  const fmt = useFormat()
  const [asOf, setAsOf] = useState(() => todayIn(organization?.timezone))
  const aging = useAging(kind, asOf)
  const d = aging.data
  const partners = (kind === 'ar' ? d?.customers : d?.suppliers) ?? []
  const docBase = kind === 'ar' ? '/sales/invoices' : '/procurement/bills'
  const who = kind === 'ar' ? 'Customer' : 'Supplier'
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-muted-foreground">
        {kind === 'ar'
          ? 'Open customer invoices grouped by how many days they are past their due date.'
          : 'Open supplier bills grouped by how many days they are past their due date.'}
      </p>
      <PageToolbar>
        <DateField id={`${kind}-as-of`} label="As of" value={asOf} onChange={setAsOf} />
      </PageToolbar>
      <ErrorAlert error={aging.error} />
      {d && (
        <>
          <div className="grid gap-4 sm:grid-cols-3">
            <Stat label="Total open" value={d.totals.total} />
            <Stat label="Overdue" value={d.overdue_total} />
            <Stat label="Over 90 days" value={d.totals.over_90} />
          </div>
          <Table aria-label={`${who} aging`}>
            <thead>
              <tr>
                <Th>{who}</Th>
                {AGING_BUCKETS.map((b) => (
                  <Th key={b} className="text-right">
                    {AGING_LABELS[b]}
                  </Th>
                ))}
                <Th className="text-right">Total</Th>
              </tr>
            </thead>
            <tbody>
              {partners.map((p) => (
                <tr key={p.id}>
                  <Td>{p.name}</Td>
                  {AGING_BUCKETS.map((b) => (
                    <Td key={b} className="text-right tabular-nums">
                      {Number(p[b]) ? fmt.money(p[b]) : ''}
                    </Td>
                  ))}
                  <Td className="text-right font-medium tabular-nums">{fmt.money(p.total)}</Td>
                </tr>
              ))}
              {partners.length === 0 && <EmptyRow cols={7}>Nothing open.</EmptyRow>}
            </tbody>
            {partners.length > 0 && (
              <tfoot>
                <tr className="font-semibold">
                  <Td>Total</Td>
                  {AGING_BUCKETS.map((b) => (
                    <Td key={b} className="text-right tabular-nums">
                      {fmt.money(d.totals[b])}
                    </Td>
                  ))}
                  <Td className="text-right tabular-nums">{fmt.money(d.totals.total)}</Td>
                </tr>
              </tfoot>
            )}
          </Table>
          {d.documents.length > 0 && (
            <section className="space-y-2">
              <h2 className="font-semibold">Documents</h2>
              <Table>
                <thead>
                  <tr>
                    <Th>Number</Th>
                    <Th>{who}</Th>
                    <Th>Due</Th>
                    <Th className="text-right">Days overdue</Th>
                    <Th className="text-right">Open amount</Th>
                  </tr>
                </thead>
                <tbody>
                  {d.documents.map((doc) => (
                    <tr key={doc.id}>
                      <Td className="font-mono text-xs">
                        <Link to={`${docBase}/${doc.id}`}>{doc.number}</Link>
                      </Td>
                      <Td>{doc.partner_name}</Td>
                      <Td>{fmt.date(doc.due_date ?? doc.date)}</Td>
                      <Td className="text-right tabular-nums">
                        {doc.days_overdue > 0 ? (
                          <Badge tone={doc.days_overdue > 60 ? 'danger' : 'warning'}>
                            {doc.days_overdue}
                          </Badge>
                        ) : (
                          ''
                        )}
                      </Td>
                      <Td className="text-right tabular-nums">{fmt.money(doc.open_amount)}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </section>
          )}
        </>
      )}
    </div>
  )
}

export const ReceivablesAgingPage = () => <AgingPage kind="ar" />
export const PayablesAgingPage = () => <AgingPage kind="ap" />
