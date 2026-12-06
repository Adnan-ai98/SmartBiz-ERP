import { useState, type FormEvent } from 'react'
import { PageToolbar } from '@/components/common/PageToolbar'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import {
  financeKeys,
  useAccounts,
  usePaymentMethods,
  useTaxRates,
  type PaymentMethod,
  type TaxRate,
} from '@/features/finance/api'
import { api } from '@/lib/api'
import { fieldError } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'

const PAYMENT_CATEGORIES = [
  ['cash', 'Cash'],
  ['bank_transfer', 'Bank transfer'],
  ['card', 'Card'],
  ['cheque', 'Cheque'],
  ['mobile_wallet', 'Mobile wallet'],
  ['other', 'Other'],
] as const

function AccountSelect({
  id,
  value,
  onChange,
  types,
  allowEmpty = true,
}: {
  id: string
  value: string
  onChange: (v: string) => void
  types: string[]
  allowEmpty?: boolean
}) {
  const accounts = useAccounts()
  return (
    <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
      {allowEmpty && <option value="">None</option>}
      {accounts.data
        ?.filter((a) => types.includes(a.account_type) && a.is_active)
        .map((a) => (
          <option key={a.id} value={a.id}>
            {a.code} · {a.name}
          </option>
        ))}
    </Select>
  )
}

function TaxRateDialog({ rate, onClose }: { rate?: TaxRate; onClose: () => void }) {
  const [form, setForm] = useState({
    name: rate?.name ?? '',
    rate: rate?.rate ?? '',
    sales_tax_account: rate?.sales_tax_account ?? '',
    purchase_tax_account: rate?.purchase_tax_account ?? '',
    is_active: rate?.is_active ?? true,
  })
  const save = useInvalidatingMutation(
    (body: typeof form) => {
      const payload = {
        ...body,
        sales_tax_account: body.sales_tax_account || null,
        purchase_tax_account: body.purchase_tax_account || null,
      }
      return rate
        ? api.patch(`finance/tax-rates/${rate.id}/`, payload)
        : api.post('finance/tax-rates/', payload)
    },
    [financeKeys.taxRates],
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    await save.mutateAsync(form)
    onClose()
  }
  return (
    <Dialog open onClose={onClose} title={rate ? `Edit ${rate.name}` : 'New tax rate'}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name" htmlFor="t-name" error={fieldError(save.error, 'name')}>
            <Input
              id="t-name"
              required
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </Field>
          <Field label="Rate (%)" htmlFor="t-rate" error={fieldError(save.error, 'rate')}>
            <Input
              id="t-rate"
              required
              inputMode="decimal"
              value={form.rate}
              onChange={(e) => setForm({ ...form, rate: e.target.value })}
            />
          </Field>
          <Field label="Sales tax account" htmlFor="t-sales">
            <AccountSelect
              id="t-sales"
              types={['liability']}
              value={form.sales_tax_account}
              onChange={(v) => setForm({ ...form, sales_tax_account: v })}
            />
          </Field>
          <Field label="Purchase tax account" htmlFor="t-purch">
            <AccountSelect
              id="t-purch"
              types={['asset']}
              value={form.purchase_tax_account}
              onChange={(v) => setForm({ ...form, purchase_tax_account: v })}
            />
          </Field>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={form.is_active}
            onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
          />
          Active
        </label>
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

export function TaxRatesPage() {
  const { can } = useAuth()
  const rates = useTaxRates()
  const [editing, setEditing] = useState<TaxRate | 'new' | null>(null)
  const manage = can('finance.manage_tax')
  return (
    <div className="space-y-4">
      <PageToolbar actions={manage && <Button onClick={() => setEditing('new')}>New rate</Button>}>
        <p className="text-sm text-muted-foreground">
          Rates are per organization; nothing country-specific is built in.
        </p>
      </PageToolbar>
      <ErrorAlert error={rates.error} />
      <Table>
        <thead>
          <tr>
            <Th>Name</Th>
            <Th className="text-right">Rate</Th>
            <Th>Status</Th>
            {manage && <Th />}
          </tr>
        </thead>
        <tbody>
          {rates.data?.map((r) => (
            <tr key={r.id}>
              <Td>{r.name}</Td>
              <Td className="text-right tabular-nums">{Number(r.rate)}%</Td>
              <Td>
                <Badge tone={r.is_active ? 'success' : 'neutral'}>
                  {r.is_active ? 'active' : 'inactive'}
                </Badge>
              </Td>
              {manage && (
                <Td className="text-right">
                  <Button variant="ghost" size="sm" onClick={() => setEditing(r)}>
                    Edit
                  </Button>
                </Td>
              )}
            </tr>
          ))}
        </tbody>
      </Table>
      {editing && (
        <TaxRateDialog
          rate={editing === 'new' ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  )
}

function PaymentMethodDialog({ method, onClose }: { method?: PaymentMethod; onClose: () => void }) {
  const accounts = useAccounts()
  const [form, setForm] = useState({
    name: method?.name ?? '',
    category: method?.category ?? 'cash',
    default_account: method?.default_account ?? '',
    is_active: method?.is_active ?? true,
  })
  const save = useInvalidatingMutation(
    (body: typeof form) =>
      method
        ? api.patch(`finance/payment-methods/${method.id}/`, body)
        : api.post('finance/payment-methods/', body),
    [financeKeys.paymentMethods],
  )
  const fallback = accounts.data?.find((a) => a.subtype === 'bank')?.id ?? ''
  async function submit(e: FormEvent) {
    e.preventDefault()
    await save.mutateAsync({ ...form, default_account: form.default_account || fallback })
    onClose()
  }
  return (
    <Dialog open onClose={onClose} title={method ? `Edit ${method.name}` : 'New payment method'}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <Field label="Name" htmlFor="pm-name" error={fieldError(save.error, 'name')}>
          <Input
            id="pm-name"
            required
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
          />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Category" htmlFor="pm-cat">
            <Select
              id="pm-cat"
              value={form.category}
              onChange={(e) => setForm({ ...form, category: e.target.value })}
            >
              {PAYMENT_CATEGORIES.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </Select>
          </Field>
          <Field
            label="Money goes to"
            htmlFor="pm-acc"
            error={fieldError(save.error, 'default_account')}
          >
            <AccountSelect
              id="pm-acc"
              types={['asset']}
              allowEmpty={false}
              value={form.default_account || fallback}
              onChange={(v) => setForm({ ...form, default_account: v })}
            />
          </Field>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={form.is_active}
            onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
          />
          Active
        </label>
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

export function PaymentMethodsPage() {
  const { can } = useAuth()
  const methods = usePaymentMethods()
  const accounts = useAccounts()
  const [editing, setEditing] = useState<PaymentMethod | 'new' | null>(null)
  const manage = can('finance.manage_payment_methods')
  const accountName = (id: string) => {
    const a = accounts.data?.find((x) => x.id === id)
    return a ? `${a.code} · ${a.name}` : ''
  }
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={manage && <Button onClick={() => setEditing('new')}>New method</Button>}
      />
      <ErrorAlert error={methods.error} />
      <Table>
        <thead>
          <tr>
            <Th>Name</Th>
            <Th>Category</Th>
            <Th>Account</Th>
            <Th>Status</Th>
            {manage && <Th />}
          </tr>
        </thead>
        <tbody>
          {methods.data?.map((m) => (
            <tr key={m.id}>
              <Td>{m.name}</Td>
              <Td className="text-sm">
                {PAYMENT_CATEGORIES.find(([v]) => v === m.category)?.[1] ?? m.category}
              </Td>
              <Td className="text-sm text-muted-foreground">{accountName(m.default_account)}</Td>
              <Td>
                <Badge tone={m.is_active ? 'success' : 'neutral'}>
                  {m.is_active ? 'active' : 'inactive'}
                </Badge>
              </Td>
              {manage && (
                <Td className="text-right">
                  <Button variant="ghost" size="sm" onClick={() => setEditing(m)}>
                    Edit
                  </Button>
                </Td>
              )}
            </tr>
          ))}
        </tbody>
      </Table>
      {editing && (
        <PaymentMethodDialog
          method={editing === 'new' ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  )
}
