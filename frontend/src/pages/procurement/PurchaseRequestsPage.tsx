import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { EmptyRow, PageToolbar, Pager } from '@/components/common/PageToolbar'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import { useProducts } from '@/features/inventory/api'
import {
  usePurchaseRequests,
  useSuppliers,
  type PRStatus,
  type PurchaseRequest,
} from '@/features/procurement/api'
import { useFormat } from '@/hooks/useFormat'
import { api } from '@/lib/api'
import { lineErrors, useActionKey } from '@/lib/documents'
import { fieldError } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'
import { CommentDialog } from '@/pages/hr/HrDialogs'

const TONE: Record<PRStatus, 'neutral' | 'info' | 'success' | 'danger' | 'warning'> = {
  draft: 'neutral',
  submitted: 'warning',
  approved: 'info',
  rejected: 'danger',
  ordered: 'success',
}

const CHANGED = [['procurement']] as const

interface DraftLine {
  product: string
  quantity: string
  estimated_unit_cost: string
}

function RequestDialog({ onClose }: { onClose: () => void }) {
  const products = useProducts({ page_size: 200 })
  const [neededBy, setNeededBy] = useState('')
  const [justification, setJustification] = useState('')
  const [lines, setLines] = useState<DraftLine[]>([
    { product: '', quantity: '1', estimated_unit_cost: '' },
  ])
  const save = useInvalidatingMutation(
    (v: { body: unknown; submit: boolean }) =>
      api
        .post<PurchaseRequest>('procurement/purchase-requests/', v.body)
        .then((pr) => (v.submit ? api.post(`procurement/purchase-requests/${pr.id}/submit/`) : pr)),
    CHANGED,
  )
  const [submitNow, setSubmitNow] = useState(true)
  async function submit(e: FormEvent) {
    e.preventDefault()
    await save.mutateAsync({
      submit: submitNow,
      body: {
        needed_by: neededBy || null,
        justification,
        lines: lines
          .filter((l) => l.product)
          .map((l) => ({
            product: l.product,
            quantity: l.quantity,
            estimated_unit_cost: l.estimated_unit_cost || null,
          })),
      },
    })
    onClose()
  }
  const setLine = (i: number, k: keyof DraftLine, v: string) =>
    setLines(lines.map((l, j) => (j === i ? { ...l, [k]: v } : l)))
  return (
    <Dialog open onClose={onClose} title="New purchase request">
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Needed by" htmlFor="pr-needed">
            <Input
              id="pr-needed"
              type="date"
              value={neededBy}
              onChange={(e) => setNeededBy(e.target.value)}
            />
          </Field>
          <Field
            label="Why is this needed?"
            htmlFor="pr-why"
            error={fieldError(save.error, 'justification')}
          >
            <Input
              id="pr-why"
              value={justification}
              onChange={(e) => setJustification(e.target.value)}
            />
          </Field>
        </div>
        <Table>
          <thead>
            <tr>
              <Th>Product</Th>
              <Th className="w-24">Quantity</Th>
              <Th className="w-32">Est. unit cost</Th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l, i) => (
              <tr key={i}>
                <Td>
                  <Select
                    aria-label={`Product ${i + 1}`}
                    value={l.product}
                    onChange={(e) => setLine(i, 'product', e.target.value)}
                  >
                    <option value="">Choose a product</option>
                    {products.data?.results.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.sku} {p.name}
                      </option>
                    ))}
                  </Select>
                </Td>
                <Td>
                  <Input
                    aria-label={`Quantity ${i + 1}`}
                    inputMode="decimal"
                    value={l.quantity}
                    onChange={(e) => setLine(i, 'quantity', e.target.value)}
                  />
                </Td>
                <Td>
                  <Input
                    aria-label={`Estimated cost ${i + 1}`}
                    inputMode="decimal"
                    placeholder="Standard cost"
                    value={l.estimated_unit_cost}
                    onChange={(e) => setLine(i, 'estimated_unit_cost', e.target.value)}
                  />
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
        {lineErrors(save.error) && (
          <p className="text-sm text-destructive">{lineErrors(save.error)}</p>
        )}
        <Button
          variant="outline"
          size="sm"
          onClick={() =>
            setLines([...lines, { product: '', quantity: '1', estimated_unit_cost: '' }])
          }
        >
          Add line
        </Button>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={submitNow}
            onChange={(e) => setSubmitNow(e.target.checked)}
          />
          Send for approval now
        </label>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={save.isPending}>
            Save request
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

function OrderDialog({ ids, onClose }: { ids: string[]; onClose: () => void }) {
  const navigate = useNavigate()
  const suppliers = useSuppliers({ page_size: 200 })
  const [supplier, setSupplier] = useState('')
  const [key] = useActionKey()
  const create = useInvalidatingMutation(
    (body: unknown) =>
      api.post<{ id: string }>('procurement/purchase-requests/create-order/', body, {
        idempotencyKey: key,
      }),
    CHANGED,
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    const po = await create.mutateAsync({ request_ids: ids, supplier })
    onClose()
    void navigate(`/procurement/orders/${po.id}`)
  }
  return (
    <Dialog open onClose={onClose} title="Create purchase order">
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={create.error} />
        <p className="text-sm text-muted-foreground">
          The {ids.length} selected request{ids.length > 1 ? 's become' : ' becomes'} one draft
          purchase order you can review before confirming.
        </p>
        <Field label="Supplier" htmlFor="po-supplier" error={fieldError(create.error, 'supplier')}>
          <Select
            id="po-supplier"
            required
            value={supplier}
            onChange={(e) => setSupplier(e.target.value)}
          >
            <option value="">Choose a supplier</option>
            {suppliers.data?.results.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Select>
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={create.isPending}>
            Create draft PO
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

export function PurchaseRequestsPage() {
  const { can, user } = useAuth()
  const fmt = useFormat()
  const [status, setStatus] = useState('')
  const [pageNo, setPageNo] = useState(1)
  const [creating, setCreating] = useState(false)
  const [selected, setSelected] = useState<string[]>([])
  const [ordering, setOrdering] = useState(false)
  const [rejecting, setRejecting] = useState<PurchaseRequest | null>(null)
  const list = usePurchaseRequests({ status, page: pageNo })
  const action = useInvalidatingMutation(
    (v: { id: string; action: 'submit' | 'approve' | 'reject'; comment?: string }) =>
      api.post(`procurement/purchase-requests/${v.id}/${v.action}/`, { comment: v.comment ?? '' }),
    CHANGED,
  )
  const remove = useInvalidatingMutation(
    (id: string) => api.delete(`procurement/purchase-requests/${id}/`),
    CHANGED,
  )
  const approver = can('procurement.approve_purchase_request')
  const canOrder = approver && can('procurement.create_order')
  const toggle = (id: string) =>
    setSelected(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id])
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          <>
            {canOrder && selected.length > 0 && (
              <Button variant="outline" onClick={() => setOrdering(true)}>
                Create purchase order ({selected.length})
              </Button>
            )}
            {can('procurement.create_purchase_request') && (
              <Button onClick={() => setCreating(true)}>New request</Button>
            )}
          </>
        }
      >
        <Field label="Status" htmlFor="pr-status">
          <Select
            id="pr-status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value)
              setPageNo(1)
            }}
          >
            <option value="">All</option>
            <option value="draft">Draft</option>
            <option value="submitted">Waiting for approval</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
            <option value="ordered">Ordered</option>
          </Select>
        </Field>
      </PageToolbar>
      <ErrorAlert error={rejecting ? null : (list.error ?? action.error ?? remove.error)} />
      <Table>
        <thead>
          <tr>
            {canOrder && <Th className="w-8" />}
            <Th>Number</Th>
            <Th>Items</Th>
            <Th>Requested by</Th>
            <Th>Needed by</Th>
            <Th className="text-right">Estimate</Th>
            <Th>Status</Th>
            <Th />
          </tr>
        </thead>
        <tbody>
          {list.data?.results.map((r) => {
            const own = r.requested_by?.id === user?.id
            return (
              <tr key={r.id}>
                {canOrder && (
                  <Td>
                    {r.status === 'approved' && (
                      <input
                        type="checkbox"
                        aria-label={`Select ${r.number}`}
                        checked={selected.includes(r.id)}
                        onChange={() => toggle(r.id)}
                      />
                    )}
                  </Td>
                )}
                <Td className="font-mono text-xs">{r.number}</Td>
                <Td className="text-sm">
                  {r.lines
                    .map((l) => `${fmt.qty(l.quantity)} × ${l.product?.name ?? l.description}`)
                    .join(', ')}
                  {r.justification && (
                    <span className="block text-xs text-muted-foreground">{r.justification}</span>
                  )}
                  {r.decision_comment && (
                    <span className="block text-xs text-muted-foreground">
                      {r.approved_by?.name}: {r.decision_comment}
                    </span>
                  )}
                </Td>
                <Td>{r.requested_by?.name ?? (r.source === 'n8n' ? 'Automation' : r.source)}</Td>
                <Td>{r.needed_by ? fmt.date(r.needed_by) : ''}</Td>
                <Td className="text-right tabular-nums">{fmt.money(r.estimated_total)}</Td>
                <Td>
                  <Badge tone={TONE[r.status]}>{r.status}</Badge>
                  {r.purchase_order && (
                    <Link
                      to={`/procurement/orders/${r.purchase_order.id}`}
                      className="ml-2 text-xs"
                    >
                      {r.purchase_order.number}
                    </Link>
                  )}
                </Td>
                <Td className="whitespace-nowrap text-right">
                  {own && r.status === 'draft' && (
                    <>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => action.mutate({ id: r.id, action: 'submit' })}
                      >
                        Submit
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => remove.mutate(r.id)}>
                        Delete
                      </Button>
                    </>
                  )}
                  {approver && r.status === 'submitted' && (
                    <>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={action.isPending}
                        onClick={() => action.mutate({ id: r.id, action: 'approve' })}
                      >
                        Approve
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => setRejecting(r)}>
                        Reject
                      </Button>
                    </>
                  )}
                </Td>
              </tr>
            )
          })}
          {list.data?.results.length === 0 && <EmptyRow cols={8}>No purchase requests.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={pageNo} count={list.data?.count ?? 0} pageSize={25} onPage={setPageNo} />
      {creating && <RequestDialog onClose={() => setCreating(false)} />}
      {ordering && (
        <OrderDialog
          ids={selected}
          onClose={() => {
            setOrdering(false)
            setSelected([])
          }}
        />
      )}
      {rejecting && (
        <CommentDialog
          title={`Reject ${rejecting.number}`}
          label="Reason (shown to the requester)"
          required
          submitLabel="Reject"
          error={action.error}
          pending={action.isPending}
          onSubmit={(comment) =>
            action.mutateAsync({ id: rejecting.id, action: 'reject', comment })
          }
          onClose={() => {
            action.reset()
            setRejecting(null)
          }}
        />
      )}
    </div>
  )
}
