import { useState, type FormEvent } from 'react'
import { QuantityPicker } from '@/components/documents/DocumentParts'
import { Field } from '@/components/forms/Field'
import { Alert, ErrorAlert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import { usePaymentMethods } from '@/features/finance/api'
import {
  PROCUREMENT_CHANGED,
  useBills,
  useSuppliers,
  type BillDetail,
  type PurchaseOrderDetail,
  type Supplier,
} from '@/features/procurement/api'
import { useFormat } from '@/hooks/useFormat'
import { api } from '@/lib/api'
import { centsToString, sumCents } from '@/lib/decimal'
import { lineErrors, useActionKey } from '@/lib/documents'
import { fieldError, todayIn } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'

export function SupplierDialog({
  supplier,
  onClose,
}: {
  supplier?: Supplier
  onClose: () => void
}) {
  const [form, setForm] = useState({
    name: supplier?.name ?? '',
    contact_name: supplier?.contact_name ?? '',
    email: supplier?.email ?? '',
    phone: supplier?.phone ?? '',
    tax_id: supplier?.tax_id ?? '',
    payment_terms_days: String(supplier?.payment_terms_days ?? 30),
    address: supplier?.address ?? '',
  })
  const save = useInvalidatingMutation(
    (body: unknown) =>
      supplier
        ? api.put(`procurement/suppliers/${supplier.id}/`, body)
        : api.post('procurement/suppliers/', body),
    [['procurement']],
  )
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm({ ...form, [k]: e.target.value })
  async function submit(e: FormEvent) {
    e.preventDefault()
    await save.mutateAsync({ ...form, code: supplier?.code ?? '' })
    onClose()
  }
  const err = (k: string) => fieldError(save.error, k)
  return (
    <Dialog open onClose={onClose} title={supplier ? `Edit ${supplier.name}` : 'New supplier'}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name" htmlFor="sup-name" error={err('name')}>
            <Input id="sup-name" required value={form.name} onChange={set('name')} />
          </Field>
          <Field label="Contact person" htmlFor="sup-contact">
            <Input id="sup-contact" value={form.contact_name} onChange={set('contact_name')} />
          </Field>
          <Field label="Email" htmlFor="sup-email" error={err('email')}>
            <Input id="sup-email" type="email" value={form.email} onChange={set('email')} />
          </Field>
          <Field label="Phone" htmlFor="sup-phone">
            <Input id="sup-phone" value={form.phone} onChange={set('phone')} />
          </Field>
          <Field label="Tax ID" htmlFor="sup-tax">
            <Input id="sup-tax" value={form.tax_id} onChange={set('tax_id')} />
          </Field>
          <Field label="Payment terms (days)" htmlFor="sup-terms" error={err('payment_terms_days')}>
            <Input
              id="sup-terms"
              inputMode="numeric"
              value={form.payment_terms_days}
              onChange={set('payment_terms_days')}
            />
          </Field>
        </div>
        <Field label="Address" htmlFor="sup-address">
          <Input id="sup-address" value={form.address} onChange={set('address')} />
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={save.isPending}>
            Save supplier
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

const positive = (v: Record<string, string>) =>
  Object.entries(v).filter(([, q]) => q.trim() !== '' && Number(q) > 0)

/** Receive some or all open stock lines of a PO (partial receipts are normal). */
export function ReceiveDialog({
  order,
  onClose,
}: {
  order: PurchaseOrderDetail
  onClose: () => void
}) {
  const { organization } = useAuth()
  const fmt = useFormat()
  const [key] = useActionKey()
  const open = order.lines.filter(
    (l) => l.product && !l.expense_account && Number(l.quantity) > Number(l.quantity_received),
  )
  const [qty, setQty] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      open.map((l) => [l.id, String(Number(l.quantity) - Number(l.quantity_received))]),
    ),
  )
  const [date, setDate] = useState(todayIn(organization?.timezone))
  const [note, setNote] = useState('')
  const receive = useInvalidatingMutation(
    (body: unknown) =>
      api.post(`procurement/orders/${order.id}/receive/`, body, { idempotencyKey: key }),
    PROCUREMENT_CHANGED,
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    await receive.mutateAsync({
      receipt_date: date,
      supplier_delivery_note: note,
      lines: positive(qty).map(([order_line, quantity]) => ({ order_line, quantity })),
    })
    onClose()
  }
  return (
    <Dialog open onClose={onClose} title={`Receive goods for ${order.number}`}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={receive.error} />
        <p className="text-sm text-muted-foreground">
          Stock comes in at the order's unit cost (Dr Inventory, Cr Goods Received Not Invoiced) and
          the product's average cost is updated.
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Receipt date" htmlFor="g-date">
            <Input id="g-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label="Supplier delivery note" htmlFor="g-note">
            <Input id="g-note" value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
        </div>
        <QuantityPicker
          rows={open.map((l) => ({
            id: l.id,
            label: `${l.product?.sku} ${l.product?.name}`,
            open: String(Number(l.quantity) - Number(l.quantity_received)),
            hint: `${fmt.money(l.unit_cost)} each`,
          }))}
          values={qty}
          onChange={setQty}
        />
        {lineErrors(receive.error) && <Alert>{lineErrors(receive.error)}</Alert>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={receive.isPending || positive(qty).length === 0}>
            Receive goods
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

/** Change quantities and prices on a draft bill (e.g. the supplier invoiced a different price). */
export function EditBillDialog({ bill, onClose }: { bill: BillDetail; onClose: () => void }) {
  const fmt = useFormat()
  const [lines, setLines] = useState(() =>
    bill.lines.map((l) => ({ id: l.id, quantity: l.quantity, unit_cost: l.unit_cost })),
  )
  const [reference, setReference] = useState(bill.supplier_reference)
  const save = useInvalidatingMutation(
    (body: unknown) => api.put(`procurement/bills/${bill.id}/`, body),
    PROCUREMENT_CHANGED,
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    await save.mutateAsync({
      supplier: bill.supplier.id,
      purchase_order: bill.purchase_order?.id ?? null,
      supplier_reference: reference,
      bill_date: bill.bill_date,
      due_date: bill.due_date,
      notes: bill.notes,
      lines: bill.lines.map((l, i) => ({
        receipt_line: l.receipt_line,
        order_line: l.receipt_line ? null : l.order_line,
        expense_account: l.receipt_line || l.order_line ? null : l.expense_account?.id,
        tax_rate: l.tax_rate?.id ?? null,
        description: l.description,
        quantity: lines[i].quantity,
        unit_cost: lines[i].unit_cost,
      })),
    })
    onClose()
  }
  return (
    <Dialog open onClose={onClose} title={`Edit draft bill`}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <Field label="Supplier invoice number" htmlFor="b-ref">
          <Input id="b-ref" value={reference} onChange={(e) => setReference(e.target.value)} />
        </Field>
        <table className="w-full text-sm">
          <thead>
            <tr>
              <Th>Item</Th>
              <Th className="w-24">Qty</Th>
              <Th className="w-32">Unit cost</Th>
            </tr>
          </thead>
          <tbody>
            {bill.lines.map((l, i) => (
              <tr key={l.id}>
                <Td>
                  {l.product ? `${l.product.sku} ${l.product.name}` : l.description}
                  {l.receipt_unit_cost && (
                    <p className="text-xs text-muted-foreground">
                      Received at {fmt.money(l.receipt_unit_cost)}
                    </p>
                  )}
                </Td>
                <Td>
                  <Input
                    aria-label={`Quantity line ${i + 1}`}
                    inputMode="decimal"
                    value={lines[i].quantity}
                    onChange={(e) =>
                      setLines(
                        lines.map((x, j) => (j === i ? { ...x, quantity: e.target.value } : x)),
                      )
                    }
                  />
                </Td>
                <Td>
                  <Input
                    aria-label={`Unit cost line ${i + 1}`}
                    inputMode="decimal"
                    value={lines[i].unit_cost}
                    onChange={(e) =>
                      setLines(
                        lines.map((x, j) => (j === i ? { ...x, unit_cost: e.target.value } : x)),
                      )
                    }
                  />
                </Td>
              </tr>
            ))}
          </tbody>
        </table>
        {lineErrors(save.error) && <Alert>{lineErrors(save.error)}</Alert>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={save.isPending}>
            Save draft
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

/** Pay a supplier, allocating the amount across open bills. */
export function SupplierPaymentDialog({
  supplierId,
  billId,
  onClose,
}: {
  supplierId?: string
  billId?: string
  onClose: () => void
}) {
  const { organization } = useAuth()
  const fmt = useFormat()
  const [key] = useActionKey()
  const suppliers = useSuppliers({ status: 'active', page_size: 100 }, !supplierId)
  const methods = usePaymentMethods()
  const [supplier, setSupplier] = useState(supplierId ?? '')
  const bills = useBills(
    { supplier, status: 'posted', payment_status: 'unpaid,partial', page_size: 100 },
    !!supplier,
  )
  const [alloc, setAlloc] = useState<Record<string, string>>({})
  const [method, setMethod] = useState('')
  const [date, setDate] = useState(todayIn(organization?.timezone))
  const [reference, setReference] = useState('')
  const rows = bills.data?.results ?? []
  const values =
    billId && Object.keys(alloc).length === 0 && rows.length
      ? { [billId]: rows.find((r) => r.id === billId)?.amount_due ?? '' }
      : alloc
  const entries = Object.entries(values).filter(([, a]) => a.trim() !== '' && Number(a) > 0)
  const total = centsToString(sumCents(entries.map(([, a]) => a)))
  const chosenMethod = method || methods.data?.find((m) => m.is_active)?.id || ''
  const save = useInvalidatingMutation(
    (body: unknown) => api.post('procurement/payments/', body, { idempotencyKey: key }),
    PROCUREMENT_CHANGED,
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    await save.mutateAsync({
      supplier,
      payment_method: chosenMethod,
      payment_date: date,
      reference,
      amount: total,
      allocations: entries.map(([bill, amount]) => ({ bill, amount })),
    })
    onClose()
  }
  return (
    <Dialog open onClose={onClose} title="Pay supplier">
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <div className="grid gap-3 sm:grid-cols-2">
          {!supplierId && (
            <Field label="Supplier" htmlFor="sp-sup">
              <Select
                id="sp-sup"
                required
                value={supplier}
                onChange={(e) => {
                  setSupplier(e.target.value)
                  setAlloc({})
                }}
              >
                <option value="">Choose…</option>
                {suppliers.data?.results.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Field label="Method" htmlFor="sp-method">
            <Select id="sp-method" value={chosenMethod} onChange={(e) => setMethod(e.target.value)}>
              {methods.data
                ?.filter((m) => m.is_active)
                .map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
            </Select>
          </Field>
          <Field label="Payment date" htmlFor="sp-date">
            <Input
              id="sp-date"
              type="date"
              value={date}
              onChange={(e) => setDate(e.target.value)}
            />
          </Field>
          <Field label="Reference" htmlFor="sp-ref">
            <Input id="sp-ref" value={reference} onChange={(e) => setReference(e.target.value)} />
          </Field>
        </div>
        {supplier && (
          <Table>
            <thead>
              <tr>
                <Th>Bill</Th>
                <Th>Due</Th>
                <Th className="text-right">Open</Th>
                <Th className="w-32">Pay</Th>
              </tr>
            </thead>
            <tbody>
              {rows.map((b) => (
                <tr key={b.id}>
                  <Td className="font-mono text-xs">
                    {b.number}
                    {b.supplier_reference && (
                      <span className="ml-1 text-muted-foreground">({b.supplier_reference})</span>
                    )}
                  </Td>
                  <Td>{fmt.date(b.due_date)}</Td>
                  <Td className="text-right tabular-nums">{fmt.money(b.amount_due)}</Td>
                  <Td>
                    <Input
                      aria-label={`Pay ${b.number}`}
                      inputMode="decimal"
                      value={values[b.id] ?? ''}
                      onChange={(e) => setAlloc({ ...values, [b.id]: e.target.value })}
                    />
                  </Td>
                </tr>
              ))}
              {rows.length === 0 && (
                <tr>
                  <Td colSpan={4} className="text-center text-muted-foreground">
                    No open bills for this supplier.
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
