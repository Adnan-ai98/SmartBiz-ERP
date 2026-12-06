import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { EmptyRow, PageToolbar, Pager } from '@/components/common/PageToolbar'
import { DocHeader, LineEditor, StatusBadge, Totals } from '@/components/documents/DocumentParts'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import {
  PROCUREMENT_CHANGED,
  useBill,
  useBills,
  usePurchaseOrder,
  usePurchaseOrders,
  useSupplierPayments,
  useSuppliers,
  type BillDetail,
  type PurchaseOrderDetail,
  type Supplier,
  type VarianceStatus,
} from '@/features/procurement/api'
import { useFormat } from '@/hooks/useFormat'
import { api } from '@/lib/api'
import { centsToString, sumCents } from '@/lib/decimal'
import { blankLine, lineErrors, linesPayload, type EditableLine } from '@/lib/documents'
import { fieldError, todayIn } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'
import { CommentDialog } from '@/pages/hr/HrDialogs'
import {
  EditBillDialog,
  ReceiveDialog,
  SupplierDialog,
  SupplierPaymentDialog,
} from './ProcurementDialogs'

const back = (to: string, label: string) => (
  <Link to={to} className="text-sm text-muted-foreground">
    ← {label}
  </Link>
)

// ------------------------------------------------------------------ suppliers
export function SuppliersPage() {
  const { can } = useAuth()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('active')
  const [page, setPage] = useState(1)
  const [editing, setEditing] = useState<Supplier | 'new' | null>(null)
  const suppliers = useSuppliers({ search, status, page })
  const toggle = useInvalidatingMutation(
    (s: Supplier) =>
      api.post(`procurement/suppliers/${s.id}/${s.is_active ? 'archive' : 'restore'}/`),
    [['procurement']],
  )
  const manage = can('procurement.manage_supplier')
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={manage && <Button onClick={() => setEditing('new')}>New supplier</Button>}
      >
        <Input
          aria-label="Search suppliers"
          placeholder="Name, code or email"
          className="w-64"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value)
            setPage(1)
          }}
        />
        <Select
          aria-label="Status"
          className="w-36"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="active">Active</option>
          <option value="archived">Archived</option>
          <option value="all">All</option>
        </Select>
      </PageToolbar>
      <ErrorAlert error={suppliers.error ?? toggle.error} />
      <Table>
        <thead>
          <tr>
            <Th>Code</Th>
            <Th>Name</Th>
            <Th>Contact</Th>
            <Th>Phone</Th>
            <Th className="text-right">Terms</Th>
            {manage && <Th />}
          </tr>
        </thead>
        <tbody>
          {suppliers.data?.results.map((s) => (
            <tr key={s.id}>
              <Td className="font-mono text-xs">{s.code}</Td>
              <Td className="font-medium">
                {s.name}
                {!s.is_active && (
                  <Badge className="ml-2" tone="neutral">
                    archived
                  </Badge>
                )}
              </Td>
              <Td className="text-sm">{[s.contact_name, s.email].filter(Boolean).join(' · ')}</Td>
              <Td className="text-sm">{s.phone}</Td>
              <Td className="text-right text-sm">{s.payment_terms_days} days</Td>
              {manage && (
                <Td className="text-right">
                  <Button variant="ghost" size="sm" onClick={() => setEditing(s)}>
                    Edit
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => toggle.mutate(s)}>
                    {s.is_active ? 'Archive' : 'Restore'}
                  </Button>
                </Td>
              )}
            </tr>
          ))}
          {suppliers.data?.results.length === 0 && <EmptyRow cols={6}>No suppliers yet.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={page} count={suppliers.data?.count ?? 0} pageSize={25} onPage={setPage} />
      {editing && (
        <SupplierDialog
          supplier={editing === 'new' ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  )
}

// ------------------------------------------------------------------ purchase orders
export function PurchaseOrdersPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const orders = usePurchaseOrders({ search, status, page })
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('procurement.create_order') && (
            <Button onClick={() => navigate('/procurement/orders/new')}>New purchase order</Button>
          )
        }
      >
        <Input
          aria-label="Search purchase orders"
          placeholder="Number, supplier or reference"
          className="w-64"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value)
            setPage(1)
          }}
        />
        <Select
          aria-label="Status"
          className="w-36"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="">All statuses</option>
          {['draft', 'confirmed', 'closed', 'cancelled'].map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
      </PageToolbar>
      <ErrorAlert error={orders.error} />
      <Table>
        <thead>
          <tr>
            <Th>Number</Th>
            <Th>Supplier</Th>
            <Th>Date</Th>
            <Th>Expected</Th>
            <Th>Status</Th>
            <Th className="text-right">Total</Th>
          </tr>
        </thead>
        <tbody>
          {orders.data?.results.map((o) => (
            <tr
              key={o.id}
              className="cursor-pointer hover:bg-muted/50"
              onClick={() => navigate(`/procurement/orders/${o.id}`)}
            >
              <Td className="font-mono text-xs">
                <Link to={`/procurement/orders/${o.id}`} onClick={(e) => e.stopPropagation()}>
                  {o.number || 'Draft'}
                </Link>
              </Td>
              <Td>{o.supplier.name}</Td>
              <Td>{fmt.date(o.order_date)}</Td>
              <Td>{fmt.date(o.expected_date)}</Td>
              <Td>
                <StatusBadge status={o.status} />
              </Td>
              <Td className="text-right tabular-nums">{fmt.money(o.grand_total)}</Td>
            </tr>
          ))}
          {orders.data?.results.length === 0 && (
            <EmptyRow cols={6}>No purchase orders yet.</EmptyRow>
          )}
        </tbody>
      </Table>
      <Pager page={page} count={orders.data?.count ?? 0} pageSize={25} onPage={setPage} />
    </div>
  )
}

export function PurchaseOrderEditPage() {
  const { id } = useParams()
  const existing = usePurchaseOrder(id ?? '')
  if (id && !existing.data) return <ErrorAlert error={existing.error} />
  return <PurchaseOrderForm key={id ?? 'new'} order={id ? existing.data : undefined} />
}

function PurchaseOrderForm({ order }: { order?: PurchaseOrderDetail }) {
  const { organization } = useAuth()
  const navigate = useNavigate()
  const suppliers = useSuppliers({ status: 'active', page_size: 100 })
  const [supplier, setSupplier] = useState(order?.supplier.id ?? '')
  const [date, setDate] = useState(order?.order_date ?? todayIn(organization?.timezone))
  const [expected, setExpected] = useState(order?.expected_date ?? '')
  const [reference, setReference] = useState(order?.supplier_reference ?? '')
  const [lines, setLines] = useState<EditableLine[]>(() =>
    order
      ? order.lines.map((l) => ({
          ...blankLine(),
          product: l.product?.id ?? '',
          description: l.product && l.description === l.product.name ? '' : l.description,
          quantity: l.quantity,
          price: l.unit_cost,
          tax_rate: l.tax_rate?.id ?? '',
          expense_account: l.expense_account?.id ?? '',
        }))
      : [blankLine()],
  )
  const save = useInvalidatingMutation(
    (body: unknown) =>
      order
        ? api.put<PurchaseOrderDetail>(`procurement/orders/${order.id}/`, body)
        : api.post<PurchaseOrderDetail>('procurement/orders/', body),
    PROCUREMENT_CHANGED,
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    const saved = await save.mutateAsync({
      supplier,
      order_date: date,
      expected_date: expected || null,
      supplier_reference: reference,
      lines: linesPayload(lines, 'unit_cost'),
    })
    navigate(`/procurement/orders/${saved.id}`)
  }
  return (
    <form onSubmit={keepOpenOnError(submit)} className="space-y-5">
      <DocHeader
        back={back(
          order ? `/procurement/orders/${order.id}` : '/procurement/orders',
          'Purchase orders',
        )}
        title={order ? 'Edit draft purchase order' : 'New purchase order'}
      />
      <ErrorAlert error={save.error} />
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Supplier" htmlFor="po-sup" error={fieldError(save.error, 'supplier')}>
          <Select
            id="po-sup"
            required
            value={supplier}
            onChange={(e) => setSupplier(e.target.value)}
          >
            <option value="">Choose…</option>
            {suppliers.data?.results.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Order date" htmlFor="po-date">
          <Input id="po-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <Field label="Expected delivery" htmlFor="po-exp">
          <Input
            id="po-exp"
            type="date"
            value={expected}
            onChange={(e) => setExpected(e.target.value)}
          />
        </Field>
        <Field label="Supplier quote / reference" htmlFor="po-ref">
          <Input id="po-ref" value={reference} onChange={(e) => setReference(e.target.value)} />
        </Field>
      </div>
      <LineEditor
        lines={lines}
        onChange={setLines}
        priceLabel="Unit cost"
        withExpenseAccount
        errors={lineErrors(save.error)}
      />
      <p className="text-sm text-muted-foreground">
        Stocked products go to Inventory when received. Services and other purchases need an expense
        account and are expensed when the supplier bill is posted.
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

export function PurchaseOrderDetailPage() {
  const { id = '' } = useParams()
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const order = usePurchaseOrder(id)
  const [receiving, setReceiving] = useState(false)
  const act = useInvalidatingMutation(
    (action: 'confirm' | 'cancel') => api.post(`procurement/orders/${id}/${action}/`),
    PROCUREMENT_CHANGED,
  )
  const remove = useInvalidatingMutation(
    () => api.delete(`procurement/orders/${id}/`),
    PROCUREMENT_CHANGED,
  )
  const bill = useInvalidatingMutation(
    () => api.post<BillDetail>(`procurement/orders/${id}/create-bill/`, {}),
    PROCUREMENT_CHANGED,
  )
  const o = order.data
  if (order.error) return <ErrorAlert error={order.error} />
  if (!o) return <p className="text-sm text-muted-foreground">Loading…</p>
  const canReceive =
    o.status === 'confirmed' &&
    o.lines.some(
      (l) => l.product && !l.expense_account && Number(l.quantity) > Number(l.quantity_received),
    )
  const unbilled =
    o.receipts.some((r) => r.lines.some((l) => Number(l.quantity) > Number(l.quantity_billed))) ||
    o.lines.some((l) => l.expense_account && Number(l.quantity) > Number(l.quantity_billed))
  return (
    <div className="space-y-5">
      <DocHeader
        back={back('/procurement/orders', 'Purchase orders')}
        title={o.number || 'Draft purchase order'}
        status={o.status}
        subtitle={
          <>
            {o.supplier.name} · {fmt.date(o.order_date)} · Deliver to {o.warehouse.name}
            {o.supplier_reference && ` · Ref ${o.supplier_reference}`}
          </>
        }
        actions={
          <>
            {o.status === 'draft' && can('procurement.create_order') && (
              <>
                <Button
                  variant="outline"
                  onClick={() => navigate(`/procurement/orders/${id}/edit`)}
                >
                  Edit
                </Button>
                <Button
                  variant="outline"
                  onClick={() =>
                    remove.mutate(undefined, { onSuccess: () => navigate('/procurement/orders') })
                  }
                >
                  Delete
                </Button>
                <Button disabled={act.isPending} onClick={() => act.mutate('confirm')}>
                  Confirm order
                </Button>
              </>
            )}
            {canReceive && can('procurement.receive_goods') && (
              <Button onClick={() => setReceiving(true)}>Receive goods</Button>
            )}
            {o.status !== 'draft' && unbilled && can('procurement.manage_bill') && (
              <Button
                disabled={bill.isPending}
                onClick={() =>
                  bill.mutate(undefined, {
                    onSuccess: (b) => navigate(`/procurement/bills/${b.id}`),
                  })
                }
              >
                Create bill
              </Button>
            )}
            {(o.status === 'draft' || o.status === 'confirmed') &&
              can('procurement.cancel_order') && (
                <Button variant="ghost" onClick={() => act.mutate('cancel')}>
                  Cancel order
                </Button>
              )}
          </>
        }
      />
      <ErrorAlert error={act.error ?? bill.error ?? remove.error} />
      <Table>
        <thead>
          <tr>
            <Th>#</Th>
            <Th>Item</Th>
            <Th className="text-right">Qty</Th>
            <Th className="text-right">Unit cost</Th>
            <Th className="text-right">Tax</Th>
            <Th className="text-right">Total</Th>
            <Th className="text-right">Received</Th>
            <Th className="text-right">Billed</Th>
          </tr>
        </thead>
        <tbody>
          {o.lines.map((l) => (
            <tr key={l.id}>
              <Td>{l.line_no}</Td>
              <Td>
                {l.product && <span className="font-mono text-xs">{l.product.sku} </span>}
                {l.description}
                {l.expense_account && (
                  <span className="ml-1 text-xs text-muted-foreground">
                    ({l.expense_account.code} {l.expense_account.name})
                  </span>
                )}
              </Td>
              <Td className="text-right tabular-nums">{fmt.qty(l.quantity)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.unit_cost)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.tax_amount)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.total)}</Td>
              <Td className="text-right tabular-nums">
                {l.expense_account ? '—' : fmt.qty(l.quantity_received)}
              </Td>
              <Td className="text-right tabular-nums">{fmt.qty(l.quantity_billed)}</Td>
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
        <h3 className="font-semibold">Goods receipts</h3>
        <Table>
          <thead>
            <tr>
              <Th>Number</Th>
              <Th>Date</Th>
              <Th>Items</Th>
              <Th className="text-right">Value</Th>
              <Th>Journal</Th>
            </tr>
          </thead>
          <tbody>
            {o.receipts.map((r) => (
              <tr key={r.id}>
                <Td className="font-mono text-xs">{r.number}</Td>
                <Td>{fmt.date(r.receipt_date)}</Td>
                <Td className="text-sm">
                  {r.lines
                    .map(
                      (l) =>
                        `${fmt.qty(l.quantity)} × ${l.product.sku} (billed ${fmt.qty(l.quantity_billed)})`,
                    )
                    .join(', ')}
                </Td>
                <Td className="text-right tabular-nums">
                  {fmt.money(centsToString(sumCents(r.lines.map((l) => l.value))))}
                </Td>
                <Td className="font-mono text-xs">
                  {r.journal_entry && (
                    <Link to={`/finance/journal/${r.journal_entry.id}`}>
                      {r.journal_entry.number}
                    </Link>
                  )}
                </Td>
              </tr>
            ))}
            {o.receipts.length === 0 && <EmptyRow cols={5}>Nothing received yet.</EmptyRow>}
          </tbody>
        </Table>
      </section>
      <section className="space-y-2">
        <h3 className="font-semibold">Bills</h3>
        <Table>
          <tbody>
            {o.bills.map((b) => (
              <tr key={b.id}>
                <Td className="font-mono text-xs">
                  <Link to={`/procurement/bills/${b.id}`}>{b.number || 'Draft'}</Link>
                </Td>
                <Td>
                  <StatusBadge status={b.status === 'posted' ? b.payment_status : b.status} />
                </Td>
                <Td className="text-right tabular-nums">{fmt.money(b.grand_total)}</Td>
              </tr>
            ))}
            {o.bills.length === 0 && <EmptyRow cols={3}>No bills yet.</EmptyRow>}
          </tbody>
        </Table>
      </section>
      {receiving && <ReceiveDialog order={o} onClose={() => setReceiving(false)} />}
    </div>
  )
}

// ------------------------------------------------------------------ bills
export function BillsPage() {
  const fmt = useFormat()
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const bills = useBills({ search, status, page })
  return (
    <div className="space-y-4">
      <PageToolbar>
        <Input
          aria-label="Search bills"
          placeholder="Number, supplier or supplier invoice"
          className="w-64"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value)
            setPage(1)
          }}
        />
        <Select
          aria-label="Status"
          className="w-36"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="">All statuses</option>
          <option value="draft">draft</option>
          <option value="posted">posted</option>
        </Select>
      </PageToolbar>
      <p className="text-sm text-muted-foreground">
        Bills are created from a purchase order after goods are received (three-way match).
      </p>
      <ErrorAlert error={bills.error} />
      <Table>
        <thead>
          <tr>
            <Th>Number</Th>
            <Th>Supplier</Th>
            <Th>Supplier invoice</Th>
            <Th>Date</Th>
            <Th>Due</Th>
            <Th>Status</Th>
            <Th className="text-right">Total</Th>
            <Th className="text-right">Open</Th>
          </tr>
        </thead>
        <tbody>
          {bills.data?.results.map((b) => (
            <tr
              key={b.id}
              className="cursor-pointer hover:bg-muted/50"
              onClick={() => navigate(`/procurement/bills/${b.id}`)}
            >
              <Td className="font-mono text-xs">
                <Link to={`/procurement/bills/${b.id}`} onClick={(e) => e.stopPropagation()}>
                  {b.number || 'Draft'}
                </Link>
              </Td>
              <Td>{b.supplier.name}</Td>
              <Td className="text-sm">{b.supplier_reference}</Td>
              <Td>{fmt.date(b.bill_date)}</Td>
              <Td>{fmt.date(b.due_date)}</Td>
              <Td>
                <StatusBadge status={b.status === 'posted' ? b.payment_status : b.status} />
                {b.status === 'draft' && b.variance_status === 'pending_approval' && (
                  <Badge tone="warning" className="ml-1">
                    variance approval
                  </Badge>
                )}
                {b.status === 'draft' && b.variance_status === 'rejected' && (
                  <Badge tone="danger" className="ml-1">
                    variance rejected
                  </Badge>
                )}
              </Td>
              <Td className="text-right tabular-nums">{fmt.money(b.grand_total)}</Td>
              <Td className="text-right tabular-nums">
                {b.status === 'posted' ? fmt.money(b.amount_due) : ''}
              </Td>
            </tr>
          ))}
          {bills.data?.results.length === 0 && <EmptyRow cols={8}>No bills yet.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={page} count={bills.data?.count ?? 0} pageSize={25} onPage={setPage} />
    </div>
  )
}

const VARIANCE_LABEL: Record<VarianceStatus, string> = {
  none: 'No variance',
  within_tolerance: 'Within tolerance',
  pending_approval: 'Awaiting approval',
  approved: 'Approved',
  rejected: 'Rejected',
}

const VARIANCE_TONE: Record<VarianceStatus, 'success' | 'warning' | 'danger' | 'neutral'> = {
  none: 'neutral',
  within_tolerance: 'success',
  pending_approval: 'warning',
  approved: 'success',
  rejected: 'danger',
}

/** D11: price variance vs the goods receipt, its approval state and (once posted) its split. */
function VarianceNotice({ bill }: { bill: BillDetail }) {
  const fmt = useFormat()
  const posted = bill.status === 'posted'
  const tolerance = `${Number(bill.variance_tolerance_percent)}%`
  const lines = bill.lines.filter(
    (l) => l.receipt_unit_cost !== null && Number(l.receipt_unit_cost) !== Number(l.unit_cost),
  )
  const message: Record<VarianceStatus, string> = {
    none: '',
    within_tolerance: `Every price difference is within the ${tolerance} tolerance, so it posts automatically.`,
    pending_approval: `A price difference is above the ${tolerance} tolerance. An authorized manager must approve it before the bill can be posted.`,
    approved: 'The price variance was approved and posts with the bill.',
    rejected: 'The price variance was rejected. Edit the bill to correct it, then save it again.',
  }
  return (
    <section aria-label="Price variance" className="space-y-2 rounded-md border p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-semibold">Price variance</h3>
        <Badge tone={VARIANCE_TONE[bill.variance_status]}>
          {VARIANCE_LABEL[bill.variance_status]}
        </Badge>
        <span className="tabular-nums">{fmt.money(bill.price_variance_total)}</span>
      </div>
      {!posted && <p className="text-muted-foreground">{message[bill.variance_status]}</p>}
      {bill.variance_decided_by && (
        <p className="text-muted-foreground">
          {VARIANCE_LABEL[bill.variance_status]} by {bill.variance_decided_by.name}
          {bill.variance_decided_at && ` on ${fmt.date(bill.variance_decided_at.slice(0, 10))}`}
          {bill.variance_comment && `: ${bill.variance_comment}`}
        </p>
      )}
      <Table>
        <thead>
          <tr>
            <Th>#</Th>
            <Th className="text-right">Receipt cost</Th>
            <Th className="text-right">Billed cost</Th>
            <Th className="text-right">Variance</Th>
            {posted && <Th className="text-right">To inventory</Th>}
            {posted && <Th className="text-right">To price variance</Th>}
          </tr>
        </thead>
        <tbody>
          {lines.map((l) => (
            <tr key={l.id}>
              <Td>{l.line_no}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.receipt_unit_cost ?? '0')}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.unit_cost)}</Td>
              <Td className="text-right tabular-nums">
                {fmt.money(l.variance_amount)}
                {l.variance_percent !== null && (
                  <span className="ml-1 text-xs text-muted-foreground">
                    ({Number(l.variance_percent).toFixed(2)}%)
                  </span>
                )}
              </Td>
              {posted && (
                <Td className="text-right tabular-nums">{fmt.money(l.variance_to_inventory)}</Td>
              )}
              {posted && (
                <Td className="text-right tabular-nums">{fmt.money(l.variance_to_ppv)}</Td>
              )}
            </tr>
          ))}
        </tbody>
      </Table>
      {posted && (
        <p className="text-xs text-muted-foreground">
          The share still in stock adjusted the inventory value (weighted average); the share
          already sold or consumed went to Purchase Price Variance.
        </p>
      )}
    </section>
  )
}

export function BillDetailPage() {
  const { id = '' } = useParams()
  const { can, user } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const bill = useBill(id)
  const [dialog, setDialog] = useState<'edit' | 'pay' | 'reject-variance' | null>(null)
  const post = useInvalidatingMutation(
    () =>
      api.post(`procurement/bills/${id}/post/`, undefined, { idempotencyKey: `post-bill-${id}` }),
    PROCUREMENT_CHANGED,
  )
  const decideVariance = useInvalidatingMutation(
    (v: { approve: boolean; comment: string }) =>
      api.post(`procurement/bills/${id}/${v.approve ? 'approve' : 'reject'}-variance/`, {
        comment: v.comment,
      }),
    PROCUREMENT_CHANGED,
  )
  const remove = useInvalidatingMutation(
    () => api.delete(`procurement/bills/${id}/`),
    PROCUREMENT_CHANGED,
  )
  const b = bill.data
  if (bill.error) return <ErrorAlert error={bill.error} />
  if (!b) return <p className="text-sm text-muted-foreground">Loading…</p>
  const posted = b.status === 'posted'
  const variance = b.lines.some(
    (l) => l.receipt_unit_cost !== null && Number(l.receipt_unit_cost) !== Number(l.unit_cost),
  )
  const awaiting = b.variance_status === 'pending_approval'
  // Separation of duties (enforced by the API too): whoever created or last edited the
  // bill can't decide its price variance.
  const ownBill = !!user && [b.created_by?.id, b.updated_by?.id].includes(user.id)
  const canDecide = !posted && can('procurement.approve_price_variance') && !ownBill
  return (
    <div className="space-y-5">
      <DocHeader
        back={back('/procurement/bills', 'Bills')}
        title={b.number || 'Draft bill'}
        status={posted ? b.payment_status : b.status}
        subtitle={
          <>
            {b.supplier.name}
            {b.supplier_reference && ` · Supplier invoice ${b.supplier_reference}`} ·{' '}
            {fmt.date(b.bill_date)} · due {fmt.date(b.due_date)}
            {b.purchase_order && (
              <>
                {' · '}
                <Link to={`/procurement/orders/${b.purchase_order.id}`}>
                  {b.purchase_order.number}
                </Link>
              </>
            )}
          </>
        }
        actions={
          <>
            {!posted && can('procurement.manage_bill') && (
              <>
                <Button variant="outline" onClick={() => setDialog('edit')}>
                  Edit
                </Button>
                <Button
                  variant="outline"
                  onClick={() =>
                    remove.mutate(undefined, { onSuccess: () => navigate('/procurement/bills') })
                  }
                >
                  Delete draft
                </Button>
              </>
            )}
            {canDecide && awaiting && (
              <>
                <Button
                  variant="outline"
                  disabled={decideVariance.isPending}
                  onClick={() => setDialog('reject-variance')}
                >
                  Reject variance
                </Button>
                <Button
                  variant="outline"
                  disabled={decideVariance.isPending}
                  onClick={() => decideVariance.mutate({ approve: true, comment: '' })}
                >
                  Approve variance
                </Button>
              </>
            )}
            {!posted && can('procurement.post_bill') && (
              <Button
                disabled={post.isPending || awaiting || b.variance_status === 'rejected'}
                onClick={() => post.mutate()}
              >
                Post bill
              </Button>
            )}
            {posted && Number(b.amount_due) > 0 && can('procurement.record_payment') && (
              <Button onClick={() => setDialog('pay')}>Pay bill</Button>
            )}
          </>
        }
      />
      <ErrorAlert
        error={
          dialog === 'reject-variance' ? null : (post.error ?? remove.error ?? decideVariance.error)
        }
      />
      {variance && <VarianceNotice bill={b} />}
      {awaiting && ownBill && can('procurement.approve_price_variance') && (
        <p className="text-sm text-muted-foreground">
          You created or last edited this bill, so another authorized user must approve or reject
          its price variance.
        </p>
      )}
      {posted && b.journal_entry && (
        <p className="text-sm text-muted-foreground">
          Posted as{' '}
          <Link className="font-mono" to={`/finance/journal/${b.journal_entry.id}`}>
            {b.journal_entry.number}
          </Link>{' '}
          (clears Goods Received Not Invoiced at the receipt cost, adds input tax, credits Accounts
          Payable
          {variance && '; price differences go to Inventory and Purchase Price Variance'}).
        </p>
      )}
      <Table>
        <thead>
          <tr>
            <Th>#</Th>
            <Th>Item</Th>
            <Th>Receipt</Th>
            <Th className="text-right">Qty</Th>
            <Th className="text-right">Unit cost</Th>
            <Th className="text-right">Tax</Th>
            <Th className="text-right">Total</Th>
          </tr>
        </thead>
        <tbody>
          {b.lines.map((l) => (
            <tr key={l.id}>
              <Td>{l.line_no}</Td>
              <Td>
                {l.product && <span className="font-mono text-xs">{l.product.sku} </span>}
                {l.description}
                {l.expense_account && (
                  <span className="ml-1 text-xs text-muted-foreground">
                    ({l.expense_account.code} {l.expense_account.name})
                  </span>
                )}
              </Td>
              <Td className="font-mono text-xs">{l.receipt?.number}</Td>
              <Td className="text-right tabular-nums">{fmt.qty(l.quantity)}</Td>
              <Td className="text-right tabular-nums">
                {fmt.money(l.unit_cost)}
                {l.receipt_unit_cost !== null &&
                  Number(l.receipt_unit_cost) !== Number(l.unit_cost) && (
                    <span
                      className={`block text-xs ${l.over_tolerance ? 'text-destructive' : 'text-muted-foreground'}`}
                    >
                      received at {fmt.money(l.receipt_unit_cost)}
                      {l.variance_percent !== null &&
                        ` (${Number(l.variance_percent) > 0 ? '+' : ''}${Number(l.variance_percent).toFixed(2)}%)`}
                    </span>
                  )}
              </Td>
              <Td className="text-right tabular-nums">{fmt.money(l.tax_amount)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.total)}</Td>
            </tr>
          ))}
        </tbody>
      </Table>
      <Totals
        rows={[
          { label: 'Subtotal', value: b.subtotal },
          { label: 'Tax', value: b.tax_total },
          { label: 'Total', value: b.grand_total, strong: true },
          ...(posted
            ? [
                { label: 'Paid', value: b.amount_paid },
                { label: 'Open balance', value: b.amount_due, strong: true },
              ]
            : []),
        ]}
      />
      {b.payments.length > 0 && (
        <section className="space-y-2">
          <h3 className="font-semibold">Payments</h3>
          <Table>
            <tbody>
              {b.payments.map((p) => (
                <tr key={p.id}>
                  <Td className="font-mono text-xs">{p.number}</Td>
                  <Td>{fmt.date(p.payment_date)}</Td>
                  <Td className="text-right tabular-nums">{fmt.money(p.amount)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </section>
      )}
      {dialog === 'edit' && <EditBillDialog bill={b} onClose={() => setDialog(null)} />}
      {dialog === 'reject-variance' && (
        <CommentDialog
          title="Reject price variance"
          label="Reason (the bill must be corrected before it can be posted)"
          required
          submitLabel="Reject variance"
          error={decideVariance.error}
          pending={decideVariance.isPending}
          onSubmit={(comment) => decideVariance.mutateAsync({ approve: false, comment })}
          onClose={() => {
            decideVariance.reset()
            setDialog(null)
          }}
        />
      )}
      {dialog === 'pay' && (
        <SupplierPaymentDialog
          supplierId={b.supplier.id}
          billId={b.id}
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  )
}

// ------------------------------------------------------------------ payments
export function SupplierPaymentsPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [open, setOpen] = useState(false)
  const payments = useSupplierPayments({ page, search })
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('procurement.record_payment') && (
            <Button onClick={() => setOpen(true)}>Pay supplier</Button>
          )
        }
      >
        <Input
          aria-label="Search payments"
          placeholder="Number, supplier or reference"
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
            <Th>Supplier</Th>
            <Th>Date</Th>
            <Th>Method</Th>
            <Th>Bills</Th>
            <Th className="text-right">Amount</Th>
          </tr>
        </thead>
        <tbody>
          {payments.data?.results.map((p) => (
            <tr key={p.id}>
              <Td className="font-mono text-xs">{p.number}</Td>
              <Td>{p.supplier.name}</Td>
              <Td>{fmt.date(p.payment_date)}</Td>
              <Td>{p.payment_method.name}</Td>
              <Td className="text-sm">
                {p.allocations.map((a) => (
                  <Link
                    key={a.id}
                    to={`/procurement/bills/${a.bill.id}`}
                    className="mr-2 font-mono text-xs"
                  >
                    {a.bill.number}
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
      {open && <SupplierPaymentDialog onClose={() => setOpen(false)} />}
    </div>
  )
}
