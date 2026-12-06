import type { ReactNode } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { Td, Th } from '@/components/ui/table'
import { useAccounts, useTaxRates } from '@/features/finance/api'
import { useProducts } from '@/features/inventory/api'
import { useFormat } from '@/hooks/useFormat'
import { blankLine, type EditableLine } from '@/lib/documents'

type Tone = 'neutral' | 'info' | 'success' | 'warning' | 'danger'

const STATUS_TONE: Record<string, Tone> = {
  draft: 'neutral',
  confirmed: 'info',
  posted: 'success',
  closed: 'success',
  cancelled: 'danger',
  unpaid: 'warning',
  partial: 'info',
  paid: 'success',
  sent: 'info',
  accepted: 'success',
  rejected: 'danger',
  expired: 'warning',
}

export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={STATUS_TONE[status] ?? 'neutral'}>{status}</Badge>
}

/** Subtotal / tax / total block shown under document lines. */
export function Totals({ rows }: { rows: { label: string; value: string; strong?: boolean }[] }) {
  const fmt = useFormat()
  return (
    <dl className="ml-auto grid w-full max-w-xs grid-cols-2 gap-y-1 text-sm">
      {rows.map((r) => (
        <div key={r.label} className="contents">
          <dt className={r.strong ? 'font-semibold' : 'text-muted-foreground'}>{r.label}</dt>
          <dd className={`text-right tabular-nums ${r.strong ? 'font-semibold' : ''}`}>
            {fmt.money(r.value)}
          </dd>
        </div>
      ))}
    </dl>
  )
}

export function DocHeader({
  back,
  title,
  status,
  subtitle,
  actions,
}: {
  back: ReactNode
  title: string
  status?: string
  subtitle?: ReactNode
  actions?: ReactNode
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div>
        {back}
        <h2 className="flex items-center gap-2 text-xl font-semibold">
          {title} {status && <StatusBadge status={status} />}
        </h2>
        {subtitle && <p className="text-sm text-muted-foreground">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  )
}

/**
 * Editable document lines (sales orders, purchase orders, direct invoices).
 * Amounts are calculated by the server when the document is saved; the editor
 * only collects input, so rounding rules live in one place.
 */
export function LineEditor({
  lines,
  onChange,
  priceLabel,
  withExpenseAccount = false,
  errors,
}: {
  lines: EditableLine[]
  onChange: (lines: EditableLine[]) => void
  priceLabel: string
  withExpenseAccount?: boolean
  errors?: string
}) {
  const products = useProducts({ status: 'active', page_size: 100 })
  const taxRates = useTaxRates()
  const accounts = useAccounts(withExpenseAccount)
  const expenseAccounts = (accounts.data ?? []).filter(
    (a) => a.is_postable && a.is_active && a.account_type === 'expense',
  )
  const update = (key: string, patch: Partial<EditableLine>) =>
    onChange(lines.map((l) => (l.key === key ? { ...l, ...patch } : l)))
  const productById = new Map((products.data?.results ?? []).map((p) => [p.id, p]))
  return (
    <div className="space-y-2">
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-sm">
          <thead>
            <tr>
              <Th className="min-w-48">Product / description</Th>
              {withExpenseAccount && <Th className="min-w-40">Expense account</Th>}
              <Th className="w-28">Quantity</Th>
              <Th className="w-32">{priceLabel}</Th>
              <Th className="w-36">Tax</Th>
              <Th className="w-10" />
            </tr>
          </thead>
          <tbody>
            {lines.map((l, i) => {
              const product = productById.get(l.product)
              const isStock = product?.product_type === 'stock'
              return (
                <tr key={l.key}>
                  <Td className="space-y-1">
                    <Select
                      aria-label={`Line ${i + 1} product`}
                      value={l.product}
                      onChange={(e) => {
                        const p = productById.get(e.target.value)
                        update(l.key, {
                          product: e.target.value,
                          price:
                            l.price ||
                            (withExpenseAccount ? p?.standard_cost : p?.sale_price) ||
                            '',
                          tax_rate: l.tax_rate || p?.default_tax_rate || '',
                        })
                      }}
                    >
                      <option value="">No product (free text)</option>
                      {products.data?.results.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.sku} · {p.name}
                        </option>
                      ))}
                    </Select>
                    <Input
                      aria-label={`Line ${i + 1} description`}
                      placeholder={product ? product.name : 'Description'}
                      value={l.description}
                      onChange={(e) => update(l.key, { description: e.target.value })}
                    />
                  </Td>
                  {withExpenseAccount && (
                    <Td>
                      {isStock ? (
                        <span className="text-xs text-muted-foreground">Inventory (stocked)</span>
                      ) : (
                        <Select
                          aria-label={`Line ${i + 1} expense account`}
                          value={l.expense_account}
                          onChange={(e) => update(l.key, { expense_account: e.target.value })}
                        >
                          <option value="">Choose…</option>
                          {expenseAccounts.map((a) => (
                            <option key={a.id} value={a.id}>
                              {a.code} · {a.name}
                            </option>
                          ))}
                        </Select>
                      )}
                    </Td>
                  )}
                  <Td>
                    <Input
                      aria-label={`Line ${i + 1} quantity`}
                      inputMode="decimal"
                      value={l.quantity}
                      onChange={(e) => update(l.key, { quantity: e.target.value })}
                    />
                  </Td>
                  <Td>
                    <Input
                      aria-label={`Line ${i + 1} ${priceLabel.toLowerCase()}`}
                      inputMode="decimal"
                      value={l.price}
                      onChange={(e) => update(l.key, { price: e.target.value })}
                    />
                  </Td>
                  <Td>
                    <Select
                      aria-label={`Line ${i + 1} tax`}
                      value={l.tax_rate}
                      onChange={(e) => update(l.key, { tax_rate: e.target.value })}
                    >
                      <option value="">None</option>
                      {taxRates.data
                        ?.filter((t) => t.is_active)
                        .map((t) => (
                          <option key={t.id} value={t.id}>
                            {t.name}
                          </option>
                        ))}
                    </Select>
                  </Td>
                  <Td>
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label={`Remove line ${i + 1}`}
                      disabled={lines.length === 1}
                      onClick={() => onChange(lines.filter((x) => x.key !== l.key))}
                    >
                      ✕
                    </Button>
                  </Td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {errors && <p className="text-sm text-destructive">{errors}</p>}
      <Button variant="outline" size="sm" onClick={() => onChange([...lines, blankLine()])}>
        Add line
      </Button>
    </div>
  )
}

/** One quantity input per open line, for receive / deliver / return / credit dialogs. */
export function QuantityPicker({
  rows,
  values,
  onChange,
}: {
  rows: { id: string; label: ReactNode; open: string; hint?: string }[]
  values: Record<string, string>
  onChange: (v: Record<string, string>) => void
}) {
  const fmt = useFormat()
  return (
    <table className="w-full text-sm">
      <thead>
        <tr>
          <Th>Item</Th>
          <Th className="text-right">Open</Th>
          <Th className="w-28">Quantity</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.id}>
            <Td>
              {r.label}
              {r.hint && <p className="text-xs text-muted-foreground">{r.hint}</p>}
            </Td>
            <Td className="text-right tabular-nums">{fmt.qty(r.open)}</Td>
            <Td>
              <Input
                aria-label={`Quantity for ${typeof r.label === 'string' ? r.label : r.id}`}
                inputMode="decimal"
                value={values[r.id] ?? ''}
                onChange={(e) => onChange({ ...values, [r.id]: e.target.value })}
              />
            </Td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
