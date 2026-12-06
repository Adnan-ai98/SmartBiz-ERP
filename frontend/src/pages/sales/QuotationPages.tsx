/** Quotations (SAL-01): draft -> sent -> accepted (creates a draft sales order) | rejected | expired. */
import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { EmptyRow, PageToolbar, Pager } from '@/components/common/PageToolbar'
import { DocHeader, LineEditor, StatusBadge, Totals } from '@/components/documents/DocumentParts'
import { Field } from '@/components/forms/Field'
import { Alert, ErrorAlert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import { useCustomers } from '@/features/crm/api'
import {
  SALES_CHANGED,
  useQuotation,
  useQuotations,
  type QuotationDetail,
} from '@/features/sales/api'
import { useFormat } from '@/hooks/useFormat'
import { api } from '@/lib/api'
import { blankLine, lineErrors, linesPayload, type EditableLine } from '@/lib/documents'
import { fieldError, todayIn } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'

const STATUSES = ['draft', 'sent', 'accepted', 'rejected', 'expired']

const back = (to: string) => (
  <Link to={to} className="text-sm text-muted-foreground">
    ← Quotations
  </Link>
)

export function QuotationsPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const quotes = useQuotations({ search, status, page })
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('sales.create_order') && (
            <Button onClick={() => navigate('/sales/quotations/new')}>New quotation</Button>
          )
        }
      >
        <Input
          aria-label="Search quotations"
          placeholder="Number, customer or reference"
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
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
      </PageToolbar>
      <ErrorAlert error={quotes.error} />
      <Table>
        <thead>
          <tr>
            <Th>Number</Th>
            <Th>Customer</Th>
            <Th>Date</Th>
            <Th>Valid until</Th>
            <Th>Status</Th>
            <Th>Order</Th>
            <Th className="text-right">Total</Th>
          </tr>
        </thead>
        <tbody>
          {quotes.data?.results.map((q) => (
            <tr
              key={q.id}
              className="cursor-pointer hover:bg-muted/50"
              onClick={() => navigate(`/sales/quotations/${q.id}`)}
            >
              <Td className="font-mono text-xs">
                <Link to={`/sales/quotations/${q.id}`} onClick={(e) => e.stopPropagation()}>
                  {q.number || 'Draft'}
                </Link>
              </Td>
              <Td>{q.customer.name}</Td>
              <Td>{fmt.date(q.quote_date)}</Td>
              <Td>{q.valid_until ? fmt.date(q.valid_until) : '—'}</Td>
              <Td>
                <StatusBadge status={q.status} />
              </Td>
              <Td className="font-mono text-xs">
                {q.sales_order && (
                  <Link
                    to={`/sales/orders/${q.sales_order.id}`}
                    onClick={(e) => e.stopPropagation()}
                  >
                    {q.sales_order.number || 'Draft order'}
                  </Link>
                )}
              </Td>
              <Td className="text-right tabular-nums">{fmt.money(q.grand_total)}</Td>
            </tr>
          ))}
          {quotes.data?.results.length === 0 && <EmptyRow cols={7}>No quotations yet.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={page} count={quotes.data?.count ?? 0} pageSize={25} onPage={setPage} />
    </div>
  )
}

function toEditable(q: QuotationDetail | undefined): EditableLine[] {
  if (!q) return [blankLine()]
  return q.lines.map((l) => ({
    ...blankLine(),
    product: l.product?.id ?? '',
    description: l.product && l.description === l.product.name ? '' : l.description,
    quantity: l.quantity,
    price: l.unit_price,
    tax_rate: l.tax_rate?.id ?? '',
  }))
}

/** New quotation, or editing a draft (/sales/quotations/:id/edit). */
export function QuotationEditPage() {
  const { id } = useParams()
  const existing = useQuotation(id ?? '')
  if (id && !existing.data) return <ErrorAlert error={existing.error} />
  return <QuotationForm key={id ?? 'new'} quotation={id ? existing.data : undefined} />
}

function QuotationForm({ quotation }: { quotation?: QuotationDetail }) {
  const { organization } = useAuth()
  const navigate = useNavigate()
  const customers = useCustomers({ status: 'active', page_size: 100 })
  const [customer, setCustomer] = useState(quotation?.customer.id ?? '')
  const [date, setDate] = useState(quotation?.quote_date ?? todayIn(organization?.timezone))
  const [validUntil, setValidUntil] = useState(quotation?.valid_until ?? '')
  const [reference, setReference] = useState(quotation?.customer_reference ?? '')
  const [notes, setNotes] = useState(quotation?.notes ?? '')
  const [lines, setLines] = useState<EditableLine[]>(() => toEditable(quotation))
  const save = useInvalidatingMutation(
    (body: unknown) =>
      quotation
        ? api.put<QuotationDetail>(`sales/quotations/${quotation.id}/`, body)
        : api.post<QuotationDetail>('sales/quotations/', body),
    SALES_CHANGED,
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    const saved = await save.mutateAsync({
      customer,
      quote_date: date,
      valid_until: validUntil || null,
      customer_reference: reference,
      notes,
      lines: linesPayload(lines, 'unit_price'),
    })
    navigate(`/sales/quotations/${saved.id}`)
  }
  return (
    <form onSubmit={keepOpenOnError(submit)} className="space-y-5">
      <DocHeader
        back={back(quotation ? `/sales/quotations/${quotation.id}` : '/sales/quotations')}
        title={quotation ? 'Edit draft quotation' : 'New quotation'}
      />
      <ErrorAlert error={save.error} />
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <Field label="Customer" htmlFor="qt-cust" error={fieldError(save.error, 'customer')}>
          <Select
            id="qt-cust"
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
        <Field label="Quote date" htmlFor="qt-date">
          <Input id="qt-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <Field label="Valid until" htmlFor="qt-valid" error={fieldError(save.error, 'valid_until')}>
          <Input
            id="qt-valid"
            type="date"
            value={validUntil}
            min={date}
            onChange={(e) => setValidUntil(e.target.value)}
          />
        </Field>
        <Field label="Customer reference" htmlFor="qt-ref">
          <Input id="qt-ref" value={reference} onChange={(e) => setReference(e.target.value)} />
        </Field>
        <Field label="Notes" htmlFor="qt-notes">
          <Input id="qt-notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
      </div>
      <LineEditor
        lines={lines}
        onChange={setLines}
        priceLabel="Unit price"
        errors={lineErrors(save.error)}
      />
      <p className="text-sm text-muted-foreground">
        A quotation is only an offer: it doesn't reserve stock or post anything. Accepting it
        creates a draft sales order with the same lines and prices.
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

export function QuotationDetailPage() {
  const { id = '' } = useParams()
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const quote = useQuotation(id)
  const act = useInvalidatingMutation(
    (action: 'send' | 'accept' | 'reject') =>
      api.post<QuotationDetail>(`sales/quotations/${id}/${action}/`),
    SALES_CHANGED,
  )
  const remove = useInvalidatingMutation(() => api.delete(`sales/quotations/${id}/`), SALES_CHANGED)
  const q = quote.data
  if (quote.error) return <ErrorAlert error={quote.error} />
  if (!q) return <p className="text-sm text-muted-foreground">Loading…</p>
  const manage = can('sales.create_order')
  return (
    <div className="space-y-5">
      <DocHeader
        back={back('/sales/quotations')}
        title={q.number || 'Draft quotation'}
        status={q.status}
        subtitle={
          <>
            {q.customer.name} · {fmt.date(q.quote_date)}
            {q.valid_until && ` · Valid until ${fmt.date(q.valid_until)}`}
            {q.customer_reference && ` · Ref ${q.customer_reference}`}
          </>
        }
        actions={
          manage && (
            <>
              {q.status === 'draft' && (
                <>
                  <Button
                    variant="outline"
                    onClick={() => navigate(`/sales/quotations/${id}/edit`)}
                  >
                    Edit
                  </Button>
                  <Button
                    variant="outline"
                    onClick={() =>
                      remove.mutate(undefined, { onSuccess: () => navigate('/sales/quotations') })
                    }
                  >
                    Delete
                  </Button>
                  <Button disabled={act.isPending} onClick={() => act.mutate('send')}>
                    Mark as sent
                  </Button>
                </>
              )}
              {q.status === 'sent' && (
                <>
                  <Button
                    disabled={act.isPending}
                    onClick={() =>
                      act.mutate('accept', {
                        onSuccess: (r) =>
                          r.sales_order && navigate(`/sales/orders/${r.sales_order.id}`),
                      })
                    }
                  >
                    Accept and create order
                  </Button>
                  <Button
                    variant="ghost"
                    disabled={act.isPending}
                    onClick={() => act.mutate('reject')}
                  >
                    Customer rejected
                  </Button>
                </>
              )}
            </>
          )
        }
      />
      <ErrorAlert error={act.error ?? remove.error} />
      {q.sales_order && (
        <Alert tone="success">
          Accepted. Sales order{' '}
          <Link className="underline" to={`/sales/orders/${q.sales_order.id}`}>
            {q.sales_order.number || 'draft'}
          </Link>{' '}
          was created from this quotation.
        </Alert>
      )}
      <Table>
        <thead>
          <tr>
            <Th>#</Th>
            <Th>Item</Th>
            <Th className="text-right">Qty</Th>
            <Th className="text-right">Price</Th>
            <Th className="text-right">Tax</Th>
            <Th className="text-right">Total</Th>
          </tr>
        </thead>
        <tbody>
          {q.lines.map((l) => (
            <tr key={l.id}>
              <Td>{l.line_no}</Td>
              <Td>
                {l.product && <span className="font-mono text-xs">{l.product.sku} </span>}
                {l.description}
              </Td>
              <Td className="text-right tabular-nums">{fmt.qty(l.quantity)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.unit_price)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.tax_amount)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.total)}</Td>
            </tr>
          ))}
        </tbody>
      </Table>
      <Totals
        rows={[
          { label: 'Subtotal', value: q.subtotal },
          { label: 'Tax', value: q.tax_total },
          { label: 'Total', value: q.grand_total, strong: true },
        ]}
      />
      {q.notes && <p className="text-sm text-muted-foreground">Notes: {q.notes}</p>}
    </div>
  )
}
