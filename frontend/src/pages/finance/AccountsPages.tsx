import { useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router'
import { EmptyRow, PageToolbar } from '@/components/common/PageToolbar'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import {
  ACCOUNT_TYPES,
  financeKeys,
  useAccounts,
  useLedger,
  type Account,
  type AccountType,
} from '@/features/finance/api'
import { useFormat } from '@/hooks/useFormat'
import { api } from '@/lib/api'
import { fieldError } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'

function AccountDialog({ account, onClose }: { account?: Account; onClose: () => void }) {
  const [form, setForm] = useState({
    code: account?.code ?? '',
    name: account?.name ?? '',
    account_type: account?.account_type ?? ('expense' as AccountType),
    description: account?.description ?? '',
    is_active: account?.is_active ?? true,
  })
  const save = useInvalidatingMutation(
    (body: typeof form) =>
      account
        ? api.patch(`finance/accounts/${account.id}/`, body)
        : api.post('finance/accounts/', body),
    [financeKeys.all],
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    await save.mutateAsync(form)
    onClose()
  }
  const err = (k: string) => fieldError(save.error, k)
  return (
    <Dialog open onClose={onClose} title={account ? `Edit ${account.code}` : 'New account'}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Code" htmlFor="a-code" error={err('code')}>
            <Input
              id="a-code"
              required
              value={form.code}
              onChange={(e) => setForm({ ...form, code: e.target.value })}
            />
          </Field>
          <Field
            label="Type"
            htmlFor="a-type"
            error={err('account_type')}
            hint={account ? 'Fixed once the account has postings.' : undefined}
          >
            <Select
              id="a-type"
              value={form.account_type}
              onChange={(e) => setForm({ ...form, account_type: e.target.value as AccountType })}
            >
              {ACCOUNT_TYPES.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <Field label="Name" htmlFor="a-name" error={err('name')}>
          <Input
            id="a-name"
            required
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
          />
        </Field>
        <Field label="Description" htmlFor="a-desc">
          <Input
            id="a-desc"
            value={form.description}
            onChange={(e) => setForm({ ...form, description: e.target.value })}
          />
        </Field>
        {account && (
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={form.is_active}
              onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
            />
            Active (inactive accounts can't receive new postings)
          </label>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={save.isPending}>
            Save
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

export function AccountsPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const accounts = useAccounts()
  const [editing, setEditing] = useState<Account | 'new' | null>(null)
  const manage = can('finance.manage_accounts')
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={manage && <Button onClick={() => setEditing('new')}>New account</Button>}
      >
        <p className="text-sm text-muted-foreground">
          Balances include posted entries only, shown in each account's normal direction.
        </p>
      </PageToolbar>
      <ErrorAlert error={accounts.error} />
      {ACCOUNT_TYPES.map((t) => {
        const rows = accounts.data?.filter((a) => a.account_type === t.value) ?? []
        if (rows.length === 0) return null
        return (
          <section key={t.value} className="space-y-1">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
              {t.label}
            </h2>
            <Table>
              <thead>
                <tr>
                  <Th className="w-24">Code</Th>
                  <Th>Name</Th>
                  <Th className="text-right">Balance</Th>
                  {manage && <Th className="w-20" />}
                </tr>
              </thead>
              <tbody>
                {rows.map((a) => (
                  <tr key={a.id} className={a.is_active ? '' : 'opacity-60'}>
                    <Td className="font-mono text-xs">{a.code}</Td>
                    <Td>
                      {can('finance.view_reports') ? (
                        <Link to={`/finance/accounts/${a.id}`}>{a.name}</Link>
                      ) : (
                        a.name
                      )}
                      {!a.is_active && (
                        <Badge className="ml-2" tone="neutral">
                          inactive
                        </Badge>
                      )}
                    </Td>
                    <Td className="text-right tabular-nums">{fmt.money(a.balance ?? '0')}</Td>
                    {manage && (
                      <Td className="text-right">
                        <Button variant="ghost" size="sm" onClick={() => setEditing(a)}>
                          Edit
                        </Button>
                      </Td>
                    )}
                  </tr>
                ))}
              </tbody>
            </Table>
          </section>
        )
      })}
      {editing && (
        <AccountDialog
          account={editing === 'new' ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  )
}

export function AccountLedgerPage() {
  const { id = '' } = useParams()
  const fmt = useFormat()
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const ledger = useLedger(id, { date_from: from, date_to: to })
  const d = ledger.data
  return (
    <div className="space-y-4">
      <Link to="/finance/accounts" className="text-sm text-muted-foreground">
        ← Chart of accounts
      </Link>
      <h2 className="text-xl font-semibold">
        {d ? `${d.account.code} · ${d.account.name}` : 'Account ledger'}
      </h2>
      <PageToolbar>
        <Field label="From" htmlFor="l-from">
          <Input id="l-from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
        </Field>
        <Field label="To" htmlFor="l-to">
          <Input id="l-to" type="date" value={to} onChange={(e) => setTo(e.target.value)} />
        </Field>
      </PageToolbar>
      <ErrorAlert error={ledger.error} />
      {d && (
        <Table>
          <thead>
            <tr>
              <Th>Date</Th>
              <Th>Entry</Th>
              <Th>Memo</Th>
              <Th className="text-right">Debit</Th>
              <Th className="text-right">Credit</Th>
              <Th className="text-right">Balance</Th>
            </tr>
          </thead>
          <tbody>
            <tr className="bg-muted/40">
              <Td colSpan={5}>Opening balance</Td>
              <Td className="text-right tabular-nums">{fmt.money(d.opening_balance)}</Td>
            </tr>
            {d.lines.map((l, i) => (
              <tr key={`${l.entry_id}-${i}`}>
                <Td className="whitespace-nowrap">{fmt.date(l.date)}</Td>
                <Td className="font-mono text-xs">
                  <Link to={`/finance/journal/${l.entry_id}`}>{l.number}</Link>
                </Td>
                <Td>
                  {l.memo}
                  {l.description && l.description !== l.memo && (
                    <div className="text-xs text-muted-foreground">{l.description}</div>
                  )}
                </Td>
                <Td className="text-right tabular-nums">
                  {Number(l.debit) ? fmt.money(l.debit) : ''}
                </Td>
                <Td className="text-right tabular-nums">
                  {Number(l.credit) ? fmt.money(l.credit) : ''}
                </Td>
                <Td className="text-right tabular-nums">{fmt.money(l.balance)}</Td>
              </tr>
            ))}
            {d.lines.length === 0 && <EmptyRow cols={6}>No postings in this range.</EmptyRow>}
          </tbody>
          <tfoot>
            <tr className="font-semibold">
              <Td colSpan={5}>Closing balance</Td>
              <Td className="text-right tabular-nums">{fmt.money(d.closing_balance)}</Td>
            </tr>
          </tfoot>
        </Table>
      )}
    </div>
  )
}
