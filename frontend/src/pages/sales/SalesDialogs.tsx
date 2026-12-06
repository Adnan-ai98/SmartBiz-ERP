import { useState, type FormEvent } from 'react'
import { QuantityPicker } from '@/components/documents/DocumentParts'
import { Field } from '@/components/forms/Field'
import { Alert, ErrorAlert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import { useCustomers } from '@/features/crm/api'
import { usePaymentMethods } from '@/features/finance/api'
import {
  SALES_CHANGED,
  useInvoices,
  type Delivery,
  type InvoiceDetail,
  type SalesOrderDetail,
} from '@/features/sales/api'
import { useFormat } from '@/hooks/useFormat'
import { api } from '@/lib/api'
import { centsToString, sumCents } from '@/lib/decimal'
import { lineErrors, useActionKey } from '@/lib/documents'
import { fieldError, todayIn } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'

const positive = (v: Record<string, string>) =>
  Object.entries(v).filter(([, q]) => q.trim() !== '' && Number(q) > 0)

/** Deliver some or all open stock lines. Posts stock out + COGS in one request. */
export function DeliverDialog({
  order,
  onClose,
}: {
  order: SalesOrderDetail
  onClose: () => void
}) {
  const { organization } = useAuth()
  const [key] = useActionKey()
  const open = order.lines.filter(
    (l) => l.is_stock && Number(l.quantity) - Number(l.quantity_delivered) > 0,
  )
  const [qty, setQty] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      open.map((l) => [l.id, String(Number(l.quantity) - Number(l.quantity_delivered))]),
    ),
  )
  const [date, setDate] = useState(todayIn(organization?.timezone))
  const deliver = useInvalidatingMutation(
    (body: unknown) => api.post(`sales/orders/${order.id}/deliver/`, body, { idempotencyKey: key }),
    SALES_CHANGED,
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    await deliver.mutateAsync({
      delivery_date: date,
      lines: positive(qty).map(([order_line, quantity]) => ({ order_line, quantity })),
    })
    onClose()
  }
  return (
    <Dialog open onClose={onClose} title={`Deliver ${order.number}`}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={deliver.error} />
        <p className="text-sm text-muted-foreground">
          Stock leaves {order.warehouse.name} at its current average cost, and the cost of goods
          sold is posted for exactly what you deliver now. The rest stays open.
        </p>
        <Field label="Delivery date" htmlFor="d-date">
          <Input id="d-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <QuantityPicker
          rows={open.map((l) => ({
            id: l.id,
            label: `${l.product?.sku} ${l.product?.name}`,
            open: String(Number(l.quantity) - Number(l.quantity_delivered)),
          }))}
          values={qty}
          onChange={setQty}
        />
        {lineErrors(deliver.error) && <Alert>{lineErrors(deliver.error)}</Alert>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={deliver.isPending || positive(qty).length === 0}>
            Complete delivery
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

/** Receive goods back from one delivery, at the cost they left at. */
export function ReturnDialog({ delivery, onClose }: { delivery: Delivery; onClose: () => void }) {
  const { organization } = useAuth()
  const [key] = useActionKey()
  const fmt = useFormat()
  const open = delivery.lines.filter((l) => Number(l.quantity) - Number(l.quantity_returned) > 0)
  const [qty, setQty] = useState<Record<string, string>>({})
  const [reason, setReason] = useState('')
  const [date, setDate] = useState(todayIn(organization?.timezone))
  const save = useInvalidatingMutation(
    (body: unknown) =>
      api.post(`sales/deliveries/${delivery.id}/return/`, body, { idempotencyKey: key }),
    SALES_CHANGED,
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    await save.mutateAsync({
      return_date: date,
      reason,
      lines: positive(qty).map(([delivery_line, quantity]) => ({ delivery_line, quantity })),
    })
    onClose()
  }
  return (
    <Dialog open onClose={onClose} title={`Return goods from ${delivery.number}`}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <p className="text-sm text-muted-foreground">
          Goods come back into stock at their original delivery cost and the cost of goods sold is
          reduced by the same amount. To refund the customer, issue a credit note on the invoice
          afterwards.
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Return date" htmlFor="r-date">
            <Input id="r-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label="Reason" htmlFor="r-reason" error={fieldError(save.error, 'reason')}>
            <Input
              id="r-reason"
              required
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </Field>
        </div>
        <QuantityPicker
          rows={open.map((l) => ({
            id: l.id,
            label: `${l.product.sku} ${l.product.name}`,
            open: String(Number(l.quantity) - Number(l.quantity_returned)),
            hint: `Delivered at ${fmt.money(l.unit_cost)} each`,
          }))}
          values={qty}
          onChange={setQty}
        />
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={save.isPending || positive(qty).length === 0}>
            Receive return
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

/** Credit some invoice lines (money only; returned goods come back via a return first). */
export function CreditNoteDialog({
  invoice,
  onClose,
}: {
  invoice: InvoiceDetail
  onClose: () => void
}) {
  const { organization } = useAuth()
  const [key] = useActionKey()
  const fmt = useFormat()
  const open = invoice.lines.filter((l) => Number(l.quantity) - Number(l.quantity_credited) > 0)
  const [qty, setQty] = useState<Record<string, string>>({})
  const [reason, setReason] = useState('')
  const [date, setDate] = useState(todayIn(organization?.timezone))
  const save = useInvalidatingMutation(
    (body: unknown) =>
      api.post(`sales/invoices/${invoice.id}/credit/`, body, { idempotencyKey: key }),
    SALES_CHANGED,
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    await save.mutateAsync({
      credit_date: date,
      reason,
      lines: positive(qty).map(([invoice_line, quantity]) => ({ invoice_line, quantity })),
    })
    onClose()
  }
  return (
    <Dialog open onClose={onClose} title={`Credit note for ${invoice.number}`}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <p className="text-sm text-muted-foreground">
          Reverses revenue and tax and reduces what the customer owes (open balance{' '}
          {fmt.money(invoice.amount_due)}). Stocked items can only be credited after the goods are
          received back.
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Credit date" htmlFor="c-date">
            <Input id="c-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label="Reason" htmlFor="c-reason" error={fieldError(save.error, 'reason')}>
            <Input
              id="c-reason"
              required
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </Field>
        </div>
        <QuantityPicker
          rows={open.map((l) => ({
            id: l.id,
            label: l.product ? `${l.product.sku} ${l.product.name}` : l.description,
            open: String(Number(l.quantity) - Number(l.quantity_credited)),
            hint: `${fmt.money(l.unit_price)} each`,
          }))}
          values={qty}
          onChange={setQty}
        />
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={save.isPending || positive(qty).length === 0}>
            Issue credit note
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

/**
 * Record a customer payment and allocate it to open invoices. The amount is the
 * exact sum of the allocations (no unallocated advances in this version).
 */
export function CustomerPaymentDialog({
  customerId,
  invoiceId,
  onClose,
}: {
  customerId?: string
  invoiceId?: string
  onClose: () => void
}) {
  const { organization } = useAuth()
  const fmt = useFormat()
  const [key] = useActionKey()
  const customers = useCustomers({ status: 'active', page_size: 100 }, !customerId)
  const methods = usePaymentMethods()
  const [customer, setCustomer] = useState(customerId ?? '')
  const invoices = useInvoices(
    { customer, status: 'posted', payment_status: 'unpaid,partial', page_size: 100 },
    !!customer,
  )
  const [alloc, setAlloc] = useState<Record<string, string>>({})
  const [method, setMethod] = useState('')
  const [date, setDate] = useState(todayIn(organization?.timezone))
  const [reference, setReference] = useState('')
  const rows = invoices.data?.results ?? []
  const values =
    invoiceId && Object.keys(alloc).length === 0 && rows.length
      ? { [invoiceId]: rows.find((r) => r.id === invoiceId)?.amount_due ?? '' }
      : alloc
  const entries = Object.entries(values).filter(([, a]) => a.trim() !== '' && Number(a) > 0)
  const total = centsToString(sumCents(entries.map(([, a]) => a)))
  const save = useInvalidatingMutation(
    (body: unknown) => api.post('sales/payments/', body, { idempotencyKey: key }),
    SALES_CHANGED,
  )
  const chosenMethod = method || methods.data?.find((m) => m.is_active)?.id || ''
  async function submit(e: FormEvent) {
    e.preventDefault()
    await save.mutateAsync({
      customer,
      payment_method: chosenMethod,
      payment_date: date,
      reference,
      amount: total,
      allocations: entries.map(([invoice, amount]) => ({ invoice, amount })),
    })
    onClose()
  }
  return (
    <Dialog open onClose={onClose} title="Record customer payment">
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <div className="grid gap-3 sm:grid-cols-2">
          {!customerId && (
            <Field label="Customer" htmlFor="p-cust">
              <Select
                id="p-cust"
                required
                value={customer}
                onChange={(e) => {
                  setCustomer(e.target.value)
                  setAlloc({})
                }}
              >
                <option value="">Choose…</option>
                {customers.data?.results.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Field label="Method" htmlFor="p-method" error={fieldError(save.error, 'payment_method')}>
            <Select id="p-method" value={chosenMethod} onChange={(e) => setMethod(e.target.value)}>
              {methods.data
                ?.filter((m) => m.is_active)
                .map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
            </Select>
          </Field>
          <Field label="Payment date" htmlFor="p-date">
            <Input id="p-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label="Reference" htmlFor="p-ref">
            <Input id="p-ref" value={reference} onChange={(e) => setReference(e.target.value)} />
          </Field>
        </div>
        {customer && (
          <Table>
            <thead>
              <tr>
                <Th>Invoice</Th>
                <Th>Due</Th>
                <Th className="text-right">Open</Th>
                <Th className="w-32">Pay</Th>
              </tr>
            </thead>
            <tbody>
              {rows.map((inv) => (
                <tr key={inv.id}>
                  <Td className="font-mono text-xs">{inv.number}</Td>
                  <Td>{fmt.date(inv.due_date)}</Td>
                  <Td className="text-right tabular-nums">{fmt.money(inv.amount_due)}</Td>
                  <Td>
                    <Input
                      aria-label={`Pay ${inv.number}`}
                      inputMode="decimal"
                      value={values[inv.id] ?? ''}
                      onChange={(e) => setAlloc({ ...values, [inv.id]: e.target.value })}
                    />
                  </Td>
                </tr>
              ))}
              {rows.length === 0 && (
                <tr>
                  <Td colSpan={4} className="text-center text-muted-foreground">
                    No open invoices for this customer.
                  </Td>
                </tr>
              )}
            </tbody>
          </Table>
        )}
        {fieldError(save.error, 'allocations') && (
          <Alert>{fieldError(save.error, 'allocations')}</Alert>
        )}
        <div className="flex items-center justify-between gap-2">
          <p className="text-sm">
            Total <span className="font-semibold tabular-nums">{fmt.money(total)}</span>
          </p>
          <div className="flex gap-2">
            <Button variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={save.isPending || entries.length === 0}>
              Record payment
            </Button>
          </div>
        </div>
      </form>
    </Dialog>
  )
}
