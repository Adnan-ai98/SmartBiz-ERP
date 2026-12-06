import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { EmptyRow, PageToolbar, Pager } from '@/components/common/PageToolbar'
import { DocHeader, LineEditor, StatusBadge, Totals } from '@/components/documents/DocumentParts'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import { useCustomers } from '@/features/crm/api'
import {
  SALES_CHANGED,
  useCreditNotes,
  useCustomerPayments,
  useDeliveries,
  useInvoice,
  useInvoices,
  useSalesOrder,
  useSalesOrders,
  useSalesReturns,
  type Delivery,
  type InvoiceDetail,
  type SalesOrderDetail,
} from '@/features/sales/api'
import { useFormat } from '@/hooks/useFormat'
import { api } from '@/lib/api'
import { blankLine, lineErrors, linesPayload, type EditableLine } from '@/lib/documents'
import { fieldError, todayIn } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'
import {
  CreditNoteDialog,
  CustomerPaymentDialog,
  DeliverDialog,
  ReturnDialog,
} from './SalesDialogs'

const back = (to: string, label: string) => (
  <Link to={to} className="text-sm text-muted-foreground">
    ← {label}
  </Link>
)

function ListFilters({
  search,
  setSearch,
  status,
  setStatus,
  statuses,
  label,
}: {
  search: string
  setSearch: (v: string) => void
  status: string
  setStatus: (v: string) => void
  statuses: string[]
  label: string
}) {
  return (
    <>
      <Input
        aria-label={`Search ${label}`}
        placeholder="Number, customer or reference"
        className="w-64"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />
      <Select
        aria-label="Status"
        className="w-36"
        value={status}
        onChange={(e) => setStatus(e.target.value)}
      >
        <option value="">All statuses</option>
        {statuses.map((s) => (
          <option key={s} value={s}>
            {s}
          </option>
        ))}
      </Select>
    </>
  )
}

// ------------------------------------------------------------------ orders
export function SalesOrdersPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const orders = useSalesOrders({ search, status, page })
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('sales.create_order') && (
            <Button onClick={() => navigate('/sales/orders/new')}>New sales order</Button>
          )
        }
      >
        <ListFilters
          label="sales orders"
          search={search}
          setSearch={(v) => {
            setSearch(v)
            setPage(1)
          }}
          status={status}
          setStatus={setStatus}
          statuses={['draft', 'confirmed', 'closed', 'cancelled']}
        />
      </PageToolbar>
      <ErrorAlert error={orders.error} />
      <Table>
        <thead>
          <tr>
            <Th>Number</Th>
            <Th>Customer</Th>
            <Th>Date</Th>
            <Th>Status</Th>
            <Th className="text-right">Total</Th>
          </tr>
        </thead>
        <tbody>
          {orders.data?.results.map((o) => (
            <tr
              key={o.id}
              className="cursor-pointer hover:bg-muted/50"
              onClick={() => navigate(`/sales/orders/${o.id}`)}
            >
              <Td className="font-mono text-xs">
                <Link to={`/sales/orders/${o.id}`} onClick={(e) => e.stopPropagation()}>
                  {o.number || 'Draft'}
                </Link>
              </Td>
              <Td>{o.customer.name}</Td>
              <Td>{fmt.date(o.order_date)}</Td>
              <Td>
                <StatusBadge status={o.status} />
              </Td>
              <Td className="text-right tabular-nums">{fmt.money(o.grand_total)}</Td>
            </tr>
          ))}
          {orders.data?.results.length === 0 && <EmptyRow cols={5}>No sales orders yet.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={page} count={orders.data?.count ?? 0} pageSize={25} onPage={setPage} />
    </div>
  )
}

function toEditable(order: SalesOrderDetail | undefined): EditableLine[] {
  if (!order) return [blankLine()]
  return order.lines.map((l) => ({
    ...blankLine(),
    product: l.product?.id ?? '',
    description: l.product && l.description === l.product.name ? '' : l.description,
    quantity: l.quantity,
    price: l.unit_price,
    tax_rate: l.tax_rate?.id ?? '',
  }))
}

/** New sales order, or editing a draft one (/sales/orders/:id/edit). */
export function SalesOrderEditPage() {
  const { id } = useParams()
  const existing = useSalesOrder(id ?? '')
  if (id && !existing.data) return <ErrorAlert error={existing.error} />
  return <SalesOrderForm key={id ?? 'new'} order={id ? existing.data : undefined} />
}

function SalesOrderForm({ order }: { order?: SalesOrderDetail }) {
  const { organization } = useAuth()
  const navigate = useNavigate()
  const customers = useCustomers({ status: 'active', page_size: 100 })
  const [customer, setCustomer] = useState(order?.customer.id ?? '')
  const [date, setDate] = useState(order?.order_date ?? todayIn(organization?.timezone))
  const [reference, setReference] = useState(order?.customer_reference ?? '')
  const [notes, setNotes] = useState(order?.notes ?? '')
  const [lines, setLines] = useState<EditableLine[]>(() => toEditable(order))
  const save = useInvalidatingMutation(
    (body: unknown) =>
      order
        ? api.put<SalesOrderDetail>(`sales/orders/${order.id}/`, body)
        : api.post<SalesOrderDetail>('sales/orders/', body),
    SALES_CHANGED,
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    const saved = await save.mutateAsync({
      customer,
      order_date: date,
      customer_reference: reference,
      notes,
      lines: linesPayload(lines, 'unit_price'),
    })
    navigate(`/sales/orders/${saved.id}`)
  }
  return (
    <form onSubmit={keepOpenOnError(submit)} className="space-y-5">
      <DocHeader
        back={back(order ? `/sales/orders/${order.id}` : '/sales/orders', 'Sales orders')}
        title={order ? 'Edit draft order' : 'New sales order'}
      />
      <ErrorAlert error={save.error} />
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Customer" htmlFor="so-cust" error={fieldError(save.error, 'customer')}>
          <Select
            id="so-cust"
            required
            value={customer}
            onChange={(e) => setCustomer(e.target.value)}
          >
            <option value="">Choose…</option>
            {customers.data?.results.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Order date" htmlFor="so-date">
          <Input id="so-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <Field label="Customer reference" htmlFor="so-ref">
          <Input id="so-ref" value={reference} onChange={(e) => setReference(e.target.value)} />
        </Field>
        <Field label="Notes" htmlFor="so-notes">
          <Input id="so-notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
      </div>
      <LineEditor
        lines={lines}
        onChange={setLines}
        priceLabel="Unit price"
        errors={lineErrors(save.error)}
      />
      <p className="text-sm text-muted-foreground">
        Prices default to the product's sale price and its default tax rate. Totals are calculated
        when you save (rounded per line, half up).
      </p>
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={() => navigate(-1)}>
          Cancel
        </Button>
        <Button type="submit" disabled={save.isPending}>
          Save draft
        </Button>
      </div>
    </form>
  )
}

export function SalesOrderDetailPage() {
  const { id = '' } = useParams()
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const order = useSalesOrder(id)
  const [dialog, setDialog] = useState<'deliver' | Delivery | null>(null)
  const act = useInvalidatingMutation(
    (action: 'confirm' | 'cancel') => api.post(`sales/orders/${id}/${action}/`),
    SALES_CHANGED,
  )
  const remove = useInvalidatingMutation(() => api.delete(`sales/orders/${id}/`), SALES_CHANGED)
  const invoice = useInvalidatingMutation(
    () => api.post<InvoiceDetail>(`sales/orders/${id}/create-invoice/`, {}),
    SALES_CHANGED,
  )
  const o = order.data
  if (order.error) return <ErrorAlert error={order.error} />
  if (!o) return <p className="text-sm text-muted-foreground">Loading…</p>
  const live = o.status === 'confirmed' || o.status === 'closed'
  const canDeliver =
    o.status === 'confirmed' &&
    o.lines.some((l) => l.is_stock && Number(l.quantity) > Number(l.quantity_delivered))
  const canInvoice = live && o.lines.some((l) => Number(l.quantity_invoiceable) > 0)
  return (
    <div className="space-y-5">
      <DocHeader
        back={back('/sales/orders', 'Sales orders')}
        title={o.number || 'Draft sales order'}
        status={o.status}
        subtitle={
          <>
            {o.customer.name} · {fmt.date(o.order_date)}
            {o.customer_reference && ` · Ref ${o.customer_reference}`} · Ships from{' '}
            {o.warehouse.name}
            {o.source_quotation && (
              <>
                {' · From quotation '}
                <Link to={`/sales/quotations/${o.source_quotation.id}`}>
                  {o.source_quotation.number}
                </Link>
              </>
            )}
          </>
        }
        actions={
          <>
            {o.status === 'draft' && can('sales.create_order') && (
              <>
                <Button variant="outline" onClick={() => navigate(`/sales/orders/${id}/edit`)}>
                  Edit
                </Button>
                <Button
                  variant="outline"
                  onClick={() =>
                    remove.mutate(undefined, { onSuccess: () => navigate('/sales/orders') })
                  }
                >
                  Delete
                </Button>
                <Button disabled={act.isPending} onClick={() => act.mutate('confirm')}>
                  Confirm order
                </Button>
              </>
            )}
            {canDeliver && can('sales.deliver_order') && (
              <Button onClick={() => setDialog('deliver')}>Deliver</Button>
            )}
            {canInvoice && can('sales.manage_invoice') && (
              <Button
                disabled={invoice.isPending}
                onClick={() =>
                  invoice.mutate(undefined, {
                    onSuccess: (inv) => navigate(`/sales/invoices/${inv.id}`),
                  })
                }
              >
                Create invoice
              </Button>
            )}
            {(o.status === 'draft' || o.status === 'confirmed') && can('sales.cancel_order') && (
              <Button variant="ghost" onClick={() => act.mutate('cancel')}>
                Cancel order
              </Button>
            )}
          </>
        }
      />
      <ErrorAlert error={act.error ?? invoice.error ?? remove.error} />
      <Table>
        <thead>
          <tr>
            <Th>#</Th>
            <Th>Item</Th>
            <Th className="text-right">Qty</Th>
            <Th className="text-right">Price</Th>
            <Th className="text-right">Tax</Th>
            <Th className="text-right">Total</Th>
            <Th className="text-right">Delivered</Th>
            <Th className="text-right">Returned</Th>
            <Th className="text-right">Invoiced</Th>
            <Th className="text-right" title="Stock: delivered minus invoiced (policy D12)">
              Can invoice
            </Th>
          </tr>
        </thead>
        <tbody>
          {o.lines.map((l) => (
            <tr key={l.id}>
              <Td>{l.line_no}</Td>
              <Td>
                {l.product && <span className="font-mono text-xs">{l.product.sku} </span>}
                {l.description}
                {!l.is_stock && (
                  <span className="ml-1 text-xs text-muted-foreground">(service)</span>
                )}
              </Td>
              <Td className="text-right tabular-nums">{fmt.qty(l.quantity)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.unit_price)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.tax_amount)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.total)}</Td>
              <Td className="text-right tabular-nums">
                {l.is_stock ? fmt.qty(l.quantity_delivered) : '—'}
              </Td>
              <Td className="text-right tabular-nums">
                {l.is_stock ? fmt.qty(l.quantity_returned) : '—'}
              </Td>
              <Td className="text-right tabular-nums">{fmt.qty(l.quantity_invoiced)}</Td>
              <Td className="text-right tabular-nums">{fmt.qty(l.quantity_invoiceable)}</Td>
            </tr>
          ))}
        </tbody>
      </Table>
      <Totals
        rows={[
          { label: 'Subtotal', value: o.subtotal },
          { label: 'Tax', value: o.tax_total },
          { label: 'Total', value: o.grand_total, strong: true },
        ]}
      />
      <section className="space-y-2">
        <h3 className="font-semibold">Deliveries</h3>
        <Table>
          <thead>
            <tr>
              <Th>Number</Th>
              <Th>Date</Th>
              <Th>Items</Th>
              <Th className="text-right">Cost (COGS)</Th>
              <Th>Journal</Th>
              <Th />
            </tr>
          </thead>
          <tbody>
            {o.deliveries.map((d) => (
              <tr key={d.id}>
                <Td className="font-mono text-xs">{d.number}</Td>
                <Td>{fmt.date(d.delivery_date)}</Td>
                <Td className="text-sm">
                  {d.lines.map((l) => `${fmt.qty(l.quantity)} × ${l.product.sku}`).join(', ')}
                </Td>
                <Td className="text-right tabular-nums">{fmt.money(d.cost_total)}</Td>
                <Td className="font-mono text-xs">
                  {d.journal_entry && (
                    <Link to={`/finance/journal/${d.journal_entry.id}`}>
                      {d.journal_entry.number}
                    </Link>
                  )}
                </Td>
                <Td className="text-right">
                  {can('sales.manage_return') &&
                    d.lines.some((l) => Number(l.quantity) > Number(l.quantity_returned)) && (
                      <Button variant="ghost" size="sm" onClick={() => setDialog(d)}>
                        Return goods
                      </Button>
                    )}
                </Td>
              </tr>
            ))}
            {o.deliveries.length === 0 && <EmptyRow cols={6}>Nothing delivered yet.</EmptyRow>}
          </tbody>
        </Table>
      </section>
      <section className="grid gap-5 lg:grid-cols-2">
        <div className="space-y-2">
          <h3 className="font-semibold">Invoices</h3>
          <Table>
            <tbody>
              {o.invoices.map((i) => (
                <tr key={i.id}>
                  <Td className="font-mono text-xs">
                    <Link to={`/sales/invoices/${i.id}`}>{i.number || 'Draft'}</Link>
                  </Td>
                  <Td>
                    <StatusBadge status={i.status === 'posted' ? i.payment_status : i.status} />
                  </Td>
                  <Td className="text-right tabular-nums">{fmt.money(i.grand_total)}</Td>
                </tr>
              ))}
              {o.invoices.length === 0 && <EmptyRow cols={3}>No invoices yet.</EmptyRow>}
            </tbody>
          </Table>
        </div>
        <div className="space-y-2">
          <h3 className="font-semibold">Returns</h3>
          <Table>
            <tbody>
              {o.returns.map((r) => (
                <tr key={r.id}>
                  <Td className="font-mono text-xs">{r.number}</Td>
                  <Td>{fmt.date(r.return_date)}</Td>
                  <Td className="text-right tabular-nums">{fmt.money(r.value_total)}</Td>
                </tr>
              ))}
              {o.returns.length === 0 && <EmptyRow cols={3}>No returns.</EmptyRow>}
            </tbody>
          </Table>
        </div>
      </section>
      {dialog === 'deliver' && <DeliverDialog order={o} onClose={() => setDialog(null)} />}
      {dialog && dialog !== 'deliver' && (
        <ReturnDialog delivery={dialog} onClose={() => setDialog(null)} />
      )}
    </div>
  )
}

// ------------------------------------------------------------------ invoices
export function InvoicesPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const invoices = useInvoices({ search, status, page })
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('sales.manage_invoice') && (
            <Button variant="outline" onClick={() => navigate('/sales/invoices/new')}>
              New service invoice
            </Button>
          )
        }
      >
        <ListFilters
          label="invoices"
          search={search}
          setSearch={(v) => {
            setSearch(v)
            setPage(1)
          }}
          status={status}
          setStatus={setStatus}
          statuses={['draft', 'posted']}
        />
      </PageToolbar>
      <ErrorAlert error={invoices.error} />
      <Table>
        <thead>
          <tr>
            <Th>Number</Th>
            <Th>Customer</Th>
            <Th>Date</Th>
            <Th>Due</Th>
            <Th>Status</Th>
            <Th className="text-right">Total</Th>
            <Th className="text-right">Open</Th>
          </tr>
        </thead>
        <tbody>
          {invoices.data?.results.map((i) => (
            <tr
              key={i.id}
              className="cursor-pointer hover:bg-muted/50"
              onClick={() => navigate(`/sales/invoices/${i.id}`)}
            >
              <Td className="font-mono text-xs">
                <Link to={`/sales/invoices/${i.id}`} onClick={(e) => e.stopPropagation()}>
                  {i.number || 'Draft'}
                </Link>
              </Td>
              <Td>{i.customer.name}</Td>
              <Td>{fmt.date(i.invoice_date)}</Td>
              <Td>{fmt.date(i.due_date)}</Td>
              <Td>
                <StatusBadge status={i.status === 'posted' ? i.payment_status : i.status} />
              </Td>
              <Td className="text-right tabular-nums">{fmt.money(i.grand_total)}</Td>
              <Td className="text-right tabular-nums">
                {i.status === 'posted' ? fmt.money(i.amount_due) : ''}
              </Td>
            </tr>
          ))}
          {invoices.data?.results.length === 0 && <EmptyRow cols={7}>No invoices yet.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={page} count={invoices.data?.count ?? 0} pageSize={25} onPage={setPage} />
    </div>
  )
}

/** Direct invoice without an order (services; stock products need D12). */
export function InvoiceNewPage() {
  const { organization } = useAuth()
  const navigate = useNavigate()
  const customers = useCustomers({ status: 'active', page_size: 100 })
  const [customer, setCustomer] = useState('')
  const [date, setDate] = useState(todayIn(organization?.timezone))
  const [lines, setLines] = useState<EditableLine[]>(() => [blankLine()])
  const save = useInvalidatingMutation(
    (body: unknown) => api.post<InvoiceDetail>('sales/invoices/', body),
    SALES_CHANGED,
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    const inv = await save.mutateAsync({
      customer,
      invoice_date: date,
      lines: linesPayload(lines, 'unit_price'),
    })
    navigate(`/sales/invoices/${inv.id}`)
  }
  return (
    <form onSubmit={keepOpenOnError(submit)} className="space-y-5">
      <DocHeader back={back('/sales/invoices', 'Invoices')} title="New service invoice" />
      <p className="max-w-3xl text-sm text-muted-foreground">
        Use this for services and other non-stock items. Stocked goods are invoiced from their sales
        order, and only up to the quantity delivered and not yet invoiced (policy D12).
      </p>
      <ErrorAlert error={save.error} />
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Customer" htmlFor="inv-cust" error={fieldError(save.error, 'customer')}>
          <Select
            id="inv-cust"
            required
            value={customer}
            onChange={(e) => setCustomer(e.target.value)}
          >
            <option value="">Choose…</option>
            {customers.data?.results.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Invoice date" htmlFor="inv-date">
          <Input id="inv-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
      </div>
      <LineEditor
        lines={lines}
        onChange={setLines}
        priceLabel="Unit price"
        errors={lineErrors(save.error)}
      />
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={() => navigate(-1)}>
          Cancel
        </Button>
        <Button type="submit" disabled={save.isPending}>
          Save draft
        </Button>
      </div>
    </form>
  )
}

export function InvoiceDetailPage() {
  const { id = '' } = useParams()
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const invoice = useInvoice(id)
  const [dialog, setDialog] = useState<'credit' | 'pay' | null>(null)
  // A fixed key per invoice: a retried or double-clicked "Post" replays, never posts twice.
  const post = useInvalidatingMutation(
    () =>
      api.post(`sales/invoices/${id}/post/`, undefined, { idempotencyKey: `post-invoice-${id}` }),
    SALES_CHANGED,
  )
  const remove = useInvalidatingMutation(() => api.delete(`sales/invoices/${id}/`), SALES_CHANGED)
  const inv = invoice.data
  if (invoice.error) return <ErrorAlert error={invoice.error} />
  if (!inv) return <p className="text-sm text-muted-foreground">Loading…</p>
  const posted = inv.status === 'posted'
  return (
    <div className="space-y-5">
      <DocHeader
        back={back('/sales/invoices', 'Invoices')}
        title={inv.number || 'Draft invoice'}
        status={posted ? inv.payment_status : inv.status}
        subtitle={
          <>
            {inv.customer.name} · {fmt.date(inv.invoice_date)} · due {fmt.date(inv.due_date)}
            {inv.sales_order && (
              <>
                {' · '}
                <Link to={`/sales/orders/${inv.sales_order.id}`}>{inv.sales_order.number}</Link>
              </>
            )}
          </>
        }
        actions={
          <>
            {!posted && can('sales.manage_invoice') && (
              <Button
                variant="outline"
                onClick={() =>
                  remove.mutate(undefined, { onSuccess: () => navigate('/sales/invoices') })
                }
              >
                Delete draft
              </Button>
            )}
            {!posted && can('sales.post_invoice') && (
              <Button disabled={post.isPending} onClick={() => post.mutate()}>
                Post invoice
              </Button>
            )}
            {posted && Number(inv.amount_due) > 0 && can('sales.record_payment') && (
              <Button onClick={() => setDialog('pay')}>Record payment</Button>
            )}
            {posted && Number(inv.amount_due) > 0 && can('sales.manage_credit_note') && (
              <Button variant="outline" onClick={() => setDialog('credit')}>
                Credit note
              </Button>
            )}
          </>
        }
      />
      <ErrorAlert error={post.error ?? remove.error} />
      {posted && (
        <p className="text-sm text-muted-foreground">
          Posted to the ledger as{' '}
          {inv.journal_entry && (
            <Link className="font-mono" to={`/finance/journal/${inv.journal_entry.id}`}>
              {inv.journal_entry.number}
            </Link>
          )}{' '}
          (receivable, revenue and tax only; stock and cost were posted at delivery).
        </p>
      )}
      <Table>
        <thead>
          <tr>
            <Th>#</Th>
            <Th>Item</Th>
            <Th className="text-right">Qty</Th>
            <Th className="text-right">Price</Th>
            <Th className="text-right">Tax %</Th>
            <Th className="text-right">Tax</Th>
            <Th className="text-right">Total</Th>
            <Th className="text-right">Credited</Th>
          </tr>
        </thead>
        <tbody>
          {inv.lines.map((l) => (
            <tr key={l.id}>
              <Td>{l.line_no}</Td>
              <Td>
                {l.product && <span className="font-mono text-xs">{l.product.sku} </span>}
                {l.description}
              </Td>
              <Td className="text-right tabular-nums">{fmt.qty(l.quantity)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.unit_price)}</Td>
              <Td className="text-right tabular-nums">{fmt.qty(l.tax_percent)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.tax_amount)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.total)}</Td>
              <Td className="text-right tabular-nums">{fmt.qty(l.quantity_credited)}</Td>
            </tr>
          ))}
        </tbody>
      </Table>
      <Totals
        rows={[
          { label: 'Subtotal', value: inv.subtotal },
          { label: 'Tax', value: inv.tax_total },
          { label: 'Total', value: inv.grand_total, strong: true },
          ...(posted
            ? [
                { label: 'Paid', value: inv.amount_paid },
                { label: 'Credited', value: inv.amount_credited },
                { label: 'Open balance', value: inv.amount_due, strong: true },
              ]
            : []),
        ]}
      />
      {(inv.payments.length > 0 || inv.credit_notes.length > 0) && (
        <section className="space-y-2">
          <h3 className="font-semibold">Payments and credits</h3>
          <Table>
            <tbody>
              {inv.payments.map((p) => (
                <tr key={p.id}>
                  <Td className="font-mono text-xs">{p.number}</Td>
                  <Td>Payment</Td>
                  <Td>{fmt.date(p.payment_date)}</Td>
                  <Td className="text-right tabular-nums">{fmt.money(p.amount)}</Td>
                </tr>
              ))}
              {inv.credit_notes.map((c) => (
                <tr key={c.id}>
                  <Td className="font-mono text-xs">{c.number}</Td>
                  <Td>Credit note: {c.reason}</Td>
                  <Td>{fmt.date(c.credit_date)}</Td>
                  <Td className="text-right tabular-nums">{fmt.money(c.grand_total)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </section>
      )}
      {dialog === 'credit' && <CreditNoteDialog invoice={inv} onClose={() => setDialog(null)} />}
      {dialog === 'pay' && (
        <CustomerPaymentDialog
          customerId={inv.customer.id}
          invoiceId={inv.id}
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  )
}

// ------------------------------------------------------------------ payments, deliveries, returns
export function CustomerPaymentsPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [open, setOpen] = useState(false)
  const payments = useCustomerPayments({ page, search })
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('sales.record_payment') && (
            <Button onClick={() => setOpen(true)}>Record payment</Button>
          )
        }
      >
        <Input
          aria-label="Search payments"
          placeholder="Number, customer or reference"
          className="w-64"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </PageToolbar>
      <ErrorAlert error={payments.error} />
      <Table>
        <thead>
          <tr>
            <Th>Number</Th>
            <Th>Customer</Th>
            <Th>Date</Th>
            <Th>Method</Th>
            <Th>Invoices</Th>
            <Th className="text-right">Amount</Th>
          </tr>
        </thead>
        <tbody>
          {payments.data?.results.map((p) => (
            <tr key={p.id}>
              <Td className="font-mono text-xs">{p.number}</Td>
              <Td>{p.customer.name}</Td>
              <Td>{fmt.date(p.payment_date)}</Td>
              <Td>{p.payment_method.name}</Td>
              <Td className="text-sm">
                {p.allocations.map((a) => (
                  <Link
                    key={a.id}
                    to={`/sales/invoices/${a.invoice.id}`}
                    className="mr-2 font-mono text-xs"
                  >
                    {a.invoice.number}
                  </Link>
                ))}
              </Td>
              <Td className="text-right tabular-nums">{fmt.money(p.amount)}</Td>
            </tr>
          ))}
          {payments.data?.results.length === 0 && <EmptyRow cols={6}>No payments yet.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={page} count={payments.data?.count ?? 0} pageSize={25} onPage={setPage} />
      {open && <CustomerPaymentDialog onClose={() => setOpen(false)} />}
    </div>
  )
}

export function DeliveriesPage() {
  const fmt = useFormat()
  const [page, setPage] = useState(1)
  const deliveries = useDeliveries({ page })
  const returns = useSalesReturns({ page_size: 10 })
  const credits = useCreditNotes({ page_size: 10 })
  return (
    <div className="space-y-6">
      <section className="space-y-2">
        <h3 className="font-semibold">Deliveries</h3>
        <ErrorAlert error={deliveries.error} />
        <Table>
          <thead>
            <tr>
              <Th>Number</Th>
              <Th>Order</Th>
              <Th>Customer</Th>
              <Th>Date</Th>
              <Th className="text-right">Cost (COGS)</Th>
            </tr>
          </thead>
          <tbody>
            {deliveries.data?.results.map((d) => (
              <tr key={d.id}>
                <Td className="font-mono text-xs">{d.number}</Td>
                <Td className="font-mono text-xs">
                  <Link to={`/sales/orders/${d.sales_order.id}`}>{d.sales_order.number}</Link>
                </Td>
                <Td>{d.sales_order.customer.name}</Td>
                <Td>{fmt.date(d.delivery_date)}</Td>
                <Td className="text-right tabular-nums">{fmt.money(d.cost_total)}</Td>
              </tr>
            ))}
            {deliveries.data?.results.length === 0 && (
              <EmptyRow cols={5}>No deliveries yet.</EmptyRow>
            )}
          </tbody>
        </Table>
        <Pager page={page} count={deliveries.data?.count ?? 0} pageSize={25} onPage={setPage} />
      </section>
      <section className="grid gap-5 lg:grid-cols-2">
        <div className="space-y-2">
          <h3 className="font-semibold">Recent returns</h3>
          <Table>
            <tbody>
              {returns.data?.results.map((r) => (
                <tr key={r.id}>
                  <Td className="font-mono text-xs">{r.number}</Td>
                  <Td>{r.sales_order.customer.name}</Td>
                  <Td className="text-sm">{r.reason}</Td>
                  <Td className="text-right tabular-nums">{fmt.money(r.value_total)}</Td>
                </tr>
              ))}
              {returns.data?.results.length === 0 && <EmptyRow cols={4}>No returns.</EmptyRow>}
            </tbody>
          </Table>
        </div>
        <div className="space-y-2">
          <h3 className="font-semibold">Recent credit notes</h3>
          <Table>
            <tbody>
              {credits.data?.results.map((c) => (
                <tr key={c.id}>
                  <Td className="font-mono text-xs">{c.number}</Td>
                  <Td className="font-mono text-xs">
                    <Link to={`/sales/invoices/${c.invoice.id}`}>{c.invoice.number}</Link>
                  </Td>
                  <Td className="text-sm">{c.reason}</Td>
                  <Td className="text-right tabular-nums">{fmt.money(c.grand_total)}</Td>
                </tr>
              ))}
              {credits.data?.results.length === 0 && <EmptyRow cols={4}>No credit notes.</EmptyRow>}
            </tbody>
          </Table>
        </div>
      </section>
    </div>
  )
}
