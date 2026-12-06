import { useState, type FormEvent } from 'react'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { useAuth } from '@/features/auth/useAuth'
import { STOCK_CHANGED, useWarehouses, type Product } from '@/features/inventory/api'
import { api } from '@/lib/api'
import { fieldError, todayIn } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'

export type StockAction = 'opening' | 'adjust' | 'transfer'

const TITLES: Record<StockAction, string> = {
  opening: 'Record opening stock',
  adjust: 'Adjust stock',
  transfer: 'Transfer stock',
}

const ENDPOINTS: Record<StockAction, string> = {
  opening: 'inventory/opening-stock/',
  adjust: 'inventory/adjustments/',
  transfer: 'inventory/transfers/',
}

/**
 * One dialog for the three stock operations. Each posts to its own endpoint;
 * the server does the costing and the journal entry, the UI only collects input.
 */
export function StockActionDialog({
  action,
  product,
  onClose,
}: {
  action: StockAction
  product: Product
  onClose: () => void
}) {
  const { organization } = useAuth()
  const warehouses = useWarehouses()
  const active = warehouses.data?.filter((w) => w.is_active) ?? []
  const [form, setForm] = useState({
    warehouse: '',
    to_warehouse: '',
    quantity: '',
    direction: 'decrease',
    unit_cost: '',
    reason: '',
    movement_date: todayIn(organization?.timezone),
  })
  const save = useInvalidatingMutation(
    (body: Record<string, unknown>) => api.post(ENDPOINTS[action], body),
    STOCK_CHANGED,
  )
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm({ ...form, [k]: e.target.value })
  const from = form.warehouse || active[0]?.id || ''
  const to = form.to_warehouse || active.find((w) => w.id !== from)?.id || ''

  async function submit(e: FormEvent) {
    e.preventDefault()
    const base = { product: product.id, movement_date: form.movement_date }
    if (action === 'opening') {
      await save.mutateAsync({
        ...base,
        warehouse: from,
        quantity: form.quantity,
        unit_cost: form.unit_cost,
      })
    } else if (action === 'adjust') {
      const sign = form.direction === 'decrease' ? '-' : ''
      await save.mutateAsync({
        ...base,
        warehouse: from,
        quantity_change: `${sign}${form.quantity}`,
        unit_cost: form.direction === 'increase' && form.unit_cost ? form.unit_cost : null,
        reason: form.reason,
      })
    } else {
      await save.mutateAsync({
        ...base,
        from_warehouse: from,
        to_warehouse: to,
        quantity: form.quantity,
        reason: form.reason,
      })
    }
    onClose()
  }

  const err = (k: string) => fieldError(save.error, k)
  return (
    <Dialog open onClose={onClose} title={`${TITLES[action]} · ${product.sku}`}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            label={action === 'transfer' ? 'From warehouse' : 'Warehouse'}
            htmlFor="s-wh"
            error={err('warehouse') ?? err('from_warehouse')}
          >
            <Select id="s-wh" value={from} onChange={set('warehouse')}>
              {active.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.code} · {w.name}
                </option>
              ))}
            </Select>
          </Field>
          {action === 'transfer' && (
            <Field label="To warehouse" htmlFor="s-to" error={err('to_warehouse')}>
              <Select id="s-to" value={to} onChange={set('to_warehouse')}>
                {active
                  .filter((w) => w.id !== from)
                  .map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.code} · {w.name}
                    </option>
                  ))}
              </Select>
            </Field>
          )}
          {action === 'adjust' && (
            <Field label="Direction" htmlFor="s-dir">
              <Select id="s-dir" value={form.direction} onChange={set('direction')}>
                <option value="decrease">Decrease (loss, damage)</option>
                <option value="increase">Increase (found stock)</option>
              </Select>
            </Field>
          )}
          <Field
            label={`Quantity (${product.uom_code})`}
            htmlFor="s-qty"
            error={err('quantity') ?? err('quantity_change')}
          >
            <Input
              id="s-qty"
              required
              inputMode="decimal"
              value={form.quantity}
              onChange={set('quantity')}
            />
          </Field>
          {(action === 'opening' || (action === 'adjust' && form.direction === 'increase')) && (
            <Field
              label="Unit cost"
              htmlFor="s-cost"
              error={err('unit_cost')}
              hint={
                action === 'adjust' ? 'Leave empty to use the current average cost.' : undefined
              }
            >
              <Input
                id="s-cost"
                required={action === 'opening'}
                inputMode="decimal"
                value={form.unit_cost}
                onChange={set('unit_cost')}
              />
            </Field>
          )}
          <Field label="Date" htmlFor="s-date" error={err('movement_date')}>
            <Input
              id="s-date"
              type="date"
              value={form.movement_date}
              onChange={set('movement_date')}
            />
          </Field>
        </div>
        {action !== 'opening' && (
          <Field label="Reason" htmlFor="s-reason" error={err('reason')}>
            <Input
              id="s-reason"
              required={action === 'adjust'}
              value={form.reason}
              onChange={set('reason')}
            />
          </Field>
        )}
        <p className="text-xs text-muted-foreground">
          {action === 'transfer'
            ? 'Transfers move stock at its current average cost. No journal entry is needed.'
            : 'The value is posted to the ledger automatically (Inventory against ' +
              (action === 'opening' ? 'Opening Balance Equity).' : 'Inventory Adjustment).')}
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {TITLES[action]}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
