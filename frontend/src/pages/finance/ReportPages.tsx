import { useState } from 'react'
import { Link } from 'react-router'
import { EmptyRow, PageToolbar } from '@/components/common/PageToolbar'
import { Field } from '@/components/forms/Field'
import { Alert, ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import {
  financeKeys,
  useFiscalYears,
  useReconciliation,
  useTrialBalance,
} from '@/features/finance/api'
import { MOVEMENT_LABELS } from '@/features/inventory/api'
import { usePayablesCheck } from '@/features/procurement/api'
import { useReceivablesCheck, type SubledgerCheck } from '@/features/sales/api'
import { useFormat } from '@/hooks/useFormat'
import { api } from '@/lib/api'
import { todayIn } from '@/lib/errors'
import { useInvalidatingMutation } from '@/lib/mutation'

function AsOf({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <Field label="As of" htmlFor="as-of">
      <Input id="as-of" type="date" value={value} onChange={(e) => onChange(e.target.value)} />
    </Field>
  )
}

export function TrialBalancePage() {
  const { organization } = useAuth()
  const fmt = useFormat()
  const [asOf, setAsOf] = useState(() => todayIn(organization?.timezone))
  const tb = useTrialBalance(asOf)
  const d = tb.data
  return (
    <div className="space-y-4">
      <PageToolbar>
        <AsOf value={asOf} onChange={setAsOf} />
        {d && (
          <Badge tone={d.balanced ? 'success' : 'danger'} className="mb-2">
            {d.balanced ? 'Debits equal credits' : 'Out of balance'}
          </Badge>
        )}
      </PageToolbar>
      <ErrorAlert error={tb.error} />
      <Table>
        <thead>
          <tr>
            <Th className="w-24">Code</Th>
            <Th>Account</Th>
            <Th className="text-right">Debit</Th>
            <Th className="text-right">Credit</Th>
          </tr>
        </thead>
        <tbody>
          {d?.rows.map((r) => (
            <tr key={r.account_id}>
              <Td className="font-mono text-xs">{r.code}</Td>
              <Td>
                <Link to={`/finance/accounts/${r.account_id}`}>{r.name}</Link>
              </Td>
              <Td className="text-right tabular-nums">
                {Number(r.debit) ? fmt.money(r.debit) : ''}
              </Td>
              <Td className="text-right tabular-nums">
                {Number(r.credit) ? fmt.money(r.credit) : ''}
              </Td>
            </tr>
          ))}
          {d?.rows.length === 0 && <EmptyRow cols={4}>Nothing posted yet.</EmptyRow>}
        </tbody>
        {d && (
          <tfoot>
            <tr className="font-semibold">
              <Td colSpan={2}>Total</Td>
              <Td className="text-right tabular-nums">{fmt.money(d.total_debit)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(d.total_credit)}</Td>
            </tr>
          </tfoot>
        )}
      </Table>
    </div>
  )
}

export function ReconciliationPage() {
  const { organization } = useAuth()
  const fmt = useFormat()
  const [asOf, setAsOf] = useState(() => todayIn(organization?.timezone))
  const rec = useReconciliation(asOf)
  const d = rec.data
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-muted-foreground">
        The Inventory account in the ledger must always equal the value of stock in the stock
        ledger. Any difference is listed below so it can be traced to its cause.
      </p>
      <PageToolbar>
        <AsOf value={asOf} onChange={setAsOf} />
      </PageToolbar>
      <ErrorAlert error={rec.error} />
      {d && (
        <>
          <div className="grid gap-4 sm:grid-cols-3">
            <Card>
              <CardHeader>
                <CardDescription>
                  Ledger: {d.inventory_account.code} {d.inventory_account.name}
                </CardDescription>
                <CardTitle className="text-xl tabular-nums">
                  {fmt.money(d.ledger_balance)}
                </CardTitle>
              </CardHeader>
            </Card>
            <Card>
              <CardHeader>
                <CardDescription>Stock valuation</CardDescription>
                <CardTitle className="text-xl tabular-nums">
                  {fmt.money(d.stock_valuation)}
                </CardTitle>
              </CardHeader>
            </Card>
            <Card>
              <CardHeader>
                <CardDescription>Difference</CardDescription>
                <CardTitle className="text-xl tabular-nums">{fmt.money(d.difference)}</CardTitle>
              </CardHeader>
              <CardContent>
                <Badge tone={d.reconciled ? 'success' : 'danger'}>
                  {d.reconciled ? 'Reconciled' : 'Needs attention'}
                </Badge>
              </CardContent>
            </Card>
          </div>
          {d.unposted_movements.length > 0 && (
            <section className="space-y-2">
              <h2 className="font-semibold">Stock movements without a journal entry</h2>
              <Alert tone="info">
                Every receipt, delivery and return posts its own journal entry. A movement listed
                here was recorded without one and needs to be traced.
              </Alert>
              <Table>
                <thead>
                  <tr>
                    <Th>Date</Th>
                    <Th>Product</Th>
                    <Th>Type</Th>
                    <Th className="text-right">Value</Th>
                  </tr>
                </thead>
                <tbody>
                  {d.unposted_movements.map((m) => (
                    <tr key={m.id}>
                      <Td>{fmt.date(m.movement_date)}</Td>
                      <Td className="font-mono text-xs">{m.product__sku}</Td>
                      <Td>{MOVEMENT_LABELS[m.movement_type] ?? m.movement_type}</Td>
                      <Td className="text-right tabular-nums">{fmt.money(m.total_cost)}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </section>
          )}
          {d.entries_without_movements.length > 0 && (
            <section className="space-y-2">
              <h2 className="font-semibold">Manual postings to the Inventory account</h2>
              <Table>
                <thead>
                  <tr>
                    <Th>Date</Th>
                    <Th>Entry</Th>
                    <Th className="text-right">Debit</Th>
                    <Th className="text-right">Credit</Th>
                  </tr>
                </thead>
                <tbody>
                  {d.entries_without_movements.map((m) => (
                    <tr key={`${m.entry_id}-${m.debit}-${m.credit}`}>
                      <Td>{fmt.date(m.entry__entry_date)}</Td>
                      <Td className="font-mono text-xs">
                        <Link to={`/finance/journal/${m.entry_id}`}>{m.entry__number}</Link>
                      </Td>
                      <Td className="text-right tabular-nums">{fmt.money(m.debit)}</Td>
                      <Td className="text-right tabular-nums">{fmt.money(m.credit)}</Td>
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

export function PeriodsPage() {
  const { can, organization } = useAuth()
  const fmt = useFormat()
  const years = useFiscalYears()
  const manage = can('finance.manage_periods')
  const toggle = useInvalidatingMutation(
    (v: { id: string; action: 'close' | 'reopen' }) =>
      api.post(`finance/periods/${v.id}/${v.action}/`),
    [financeKeys.fiscalYears],
  )
  const ensureNext = useInvalidatingMutation(
    (date: string) => api.post('finance/fiscal-years/ensure/', undefined, { query: { date } }),
    [financeKeys.fiscalYears],
  )
  const last = years.data?.at(-1)
  const nextStart = last
    ? new Date(Date.parse(`${last.end_date}T00:00:00Z`) + 86_400_000).toISOString().slice(0, 10)
    : todayIn(organization?.timezone)
  return (
    <div className="space-y-5">
      <PageToolbar
        actions={
          manage && (
            <Button
              variant="outline"
              disabled={ensureNext.isPending}
              onClick={() => ensureNext.mutate(nextStart)}
            >
              Open next fiscal year
            </Button>
          )
        }
      >
        <p className="max-w-2xl text-sm text-muted-foreground">
          A closed period accepts no postings, so finished months can't change behind your back.
          Reopening is recorded in the audit log.
        </p>
      </PageToolbar>
      <ErrorAlert error={years.error ?? toggle.error ?? ensureNext.error} />
      {years.data?.map((fy) => (
        <section key={fy.id} className="space-y-2">
          <h2 className="font-semibold">
            {fy.name}{' '}
            <span className="text-sm font-normal text-muted-foreground">
              {fmt.date(fy.start_date)} – {fmt.date(fy.end_date)}
            </span>
          </h2>
          <Table>
            <thead>
              <tr>
                <Th>Period</Th>
                <Th>Dates</Th>
                <Th>Status</Th>
                {manage && <Th />}
              </tr>
            </thead>
            <tbody>
              {fy.periods.map((p) => (
                <tr key={p.id}>
                  <Td>{p.name}</Td>
                  <Td className="text-sm text-muted-foreground">
                    {fmt.date(p.start_date)} – {fmt.date(p.end_date)}
                  </Td>
                  <Td>
                    <Badge tone={p.status === 'open' ? 'success' : 'neutral'}>{p.status}</Badge>
                  </Td>
                  {manage && (
                    <Td className="text-right">
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() =>
                          toggle.mutate({
                            id: p.id,
                            action: p.status === 'open' ? 'close' : 'reopen',
                          })
                        }
                      >
                        {p.status === 'open' ? 'Close' : 'Reopen'}
                      </Button>
                    </Td>
                  )}
                </tr>
              ))}
            </tbody>
          </Table>
        </section>
      ))}
    </div>
  )
}

function CheckCard({ title, check }: { title: string; check: SubledgerCheck }) {
  const fmt = useFormat()
  return (
    <Card>
      <CardHeader>
        <CardDescription>
          {title} · {check.account.code} {check.account.name}
        </CardDescription>
        <CardTitle className="text-xl tabular-nums">{fmt.money(check.ledger_balance)}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-1 text-sm">
        <p className="flex justify-between">
          <span className="text-muted-foreground">Open documents</span>
          <span className="tabular-nums">{fmt.money(check.subledger_balance)}</span>
        </p>
        <p className="flex justify-between">
          <span className="text-muted-foreground">Difference</span>
          <span className="tabular-nums">{fmt.money(check.difference)}</span>
        </p>
        <Badge tone={check.reconciled ? 'success' : 'danger'}>
          {check.reconciled ? 'Reconciled' : 'Needs attention'}
        </Badge>
      </CardContent>
    </Card>
  )
}

/** AR, AP and GRNI ledger balances checked against the documents behind them. */
export function SubledgersPage() {
  const ar = useReceivablesCheck()
  const ap = usePayablesCheck()
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-muted-foreground">
        Each control account must equal its documents: receivables = open customer invoices,
        payables = open supplier bills, and Goods Received Not Invoiced = goods received but not yet
        billed. A difference usually means a manual journal entry hit a control account.
      </p>
      <ErrorAlert error={ar.error ?? ap.error} />
      <div className="grid gap-4 md:grid-cols-3">
        {ar.data && <CheckCard title="Receivables" check={ar.data} />}
        {ap.data && <CheckCard title="Payables" check={ap.data.payables} />}
        {ap.data && <CheckCard title="Received, not billed" check={ap.data.grni} />}
      </div>
      <p className="text-sm text-muted-foreground">
        Inventory has its own check:{' '}
        <Link to="/finance/inventory-reconciliation">Inventory check</Link>.
      </p>
    </div>
  )
}
