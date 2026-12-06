import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { EmptyRow, PageToolbar, Pager } from '@/components/common/PageToolbar'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import {
  MOVEMENT_LABELS,
  STOCK_CHANGED,
  inventoryKeys,
  useCategories,
  useMovements,
  useStockLevels,
  useValuation,
  useWarehouses,
  type Warehouse,
} from '@/features/inventory/api'
import { useFormat } from '@/hooks/useFormat'
import { api } from '@/lib/api'
import { fieldError, todayIn } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'

function WarehouseFilter({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const warehouses = useWarehouses()
  return (
    <Select
      aria-label="Warehouse"
      className="w-48"
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">All warehouses</option>
      {warehouses.data?.map((w) => (
        <option key={w.id} value={w.id}>
          {w.code} · {w.name}
        </option>
      ))}
    </Select>
  )
}

export function StockLevelsPage() {
  const fmt = useFormat()
  const [warehouse, setWarehouse] = useState('')
  const [low, setLow] = useState(false)
  const [page, setPage] = useState(1)
  const levels = useStockLevels({ warehouse, below_reorder: low ? 'true' : '', page })
  return (
    <div className="space-y-4">
      <PageToolbar>
        <WarehouseFilter value={warehouse} onChange={setWarehouse} />
        <label className="flex h-9 items-center gap-2 text-sm">
          <input type="checkbox" checked={low} onChange={(e) => setLow(e.target.checked)} />
          Only below reorder level
        </label>
      </PageToolbar>
      <ErrorAlert error={levels.error} />
      <Table>
        <thead>
          <tr>
            <Th>Product</Th>
            <Th>Warehouse</Th>
            <Th className="text-right">On hand</Th>
            <Th className="text-right">Reorder level</Th>
            <Th className="text-right">Average cost</Th>
            <Th className="text-right">Value</Th>
          </tr>
        </thead>
        <tbody>
          {levels.data?.results.map((l) => (
            <tr key={l.id}>
              <Td>
                <Link to={`/inventory/products/${l.product.id}`} className="font-medium">
                  {l.product.name}
                </Link>
                <div className="font-mono text-xs text-muted-foreground">{l.product.sku}</div>
              </Td>
              <Td>{l.warehouse.code}</Td>
              <Td className="whitespace-nowrap text-right tabular-nums">
                {fmt.qty(l.quantity_on_hand)} {l.product.uom}
                {l.below_reorder && (
                  <Badge className="ml-2" tone="warning">
                    reorder
                  </Badge>
                )}
              </Td>
              <Td className="text-right tabular-nums">
                {Number(l.product.reorder_level) > 0 ? fmt.qty(l.product.reorder_level) : '—'}
              </Td>
              <Td className="text-right tabular-nums">{fmt.money(l.average_cost)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(l.stock_value)}</Td>
            </tr>
          ))}
          {levels.data?.results.length === 0 && <EmptyRow cols={6}>No stock to show.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={page} count={levels.data?.count ?? 0} pageSize={25} onPage={setPage} />
    </div>
  )
}

export function MovementsPage() {
  const fmt = useFormat()
  const [warehouse, setWarehouse] = useState('')
  const [type, setType] = useState('')
  const [page, setPage] = useState(1)
  const movements = useMovements({ warehouse, movement_type: type, page })
  return (
    <div className="space-y-4">
      <PageToolbar>
        <WarehouseFilter value={warehouse} onChange={setWarehouse} />
        <Select
          aria-label="Movement type"
          className="w-48"
          value={type}
          onChange={(e) => setType(e.target.value)}
        >
          <option value="">All types</option>
          {Object.entries(MOVEMENT_LABELS).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </Select>
      </PageToolbar>
      <ErrorAlert error={movements.error} />
      <Table>
        <thead>
          <tr>
            <Th>Date</Th>
            <Th>Product</Th>
            <Th>Type</Th>
            <Th>Warehouse</Th>
            <Th className="text-right">Qty</Th>
            <Th className="text-right">Value</Th>
            <Th>Journal</Th>
            <Th>By</Th>
          </tr>
        </thead>
        <tbody>
          {movements.data?.results.map((m) => (
            <tr key={m.id}>
              <Td className="whitespace-nowrap">{fmt.date(m.movement_date)}</Td>
              <Td>
                <Link to={`/inventory/products/${m.product.id}`}>{m.product.name}</Link>
                <div className="font-mono text-xs text-muted-foreground">{m.product.sku}</div>
              </Td>
              <Td>
                {MOVEMENT_LABELS[m.movement_type] ?? m.movement_type}
                {m.reason && <div className="text-xs text-muted-foreground">{m.reason}</div>}
              </Td>
              <Td>{m.warehouse}</Td>
              <Td
                className={`text-right tabular-nums ${Number(m.quantity) < 0 ? 'text-destructive' : ''}`}
              >
                {fmt.qty(m.quantity)}
              </Td>
              <Td className="text-right tabular-nums">{fmt.money(m.total_cost)}</Td>
              <Td className="font-mono text-xs">
                {m.journal_entry ? (
                  <Link to={`/finance/journal/${m.journal_entry.id}`}>
                    {m.journal_entry.number}
                  </Link>
                ) : (
                  '—'
                )}
              </Td>
              <Td className="text-xs text-muted-foreground">{m.created_by ?? 'system'}</Td>
            </tr>
          ))}
          {movements.data?.results.length === 0 && <EmptyRow cols={8}>No movements.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={page} count={movements.data?.count ?? 0} pageSize={25} onPage={setPage} />
    </div>
  )
}

function WarehouseDialog({ warehouse, onClose }: { warehouse?: Warehouse; onClose: () => void }) {
  const [form, setForm] = useState({
    code: warehouse?.code ?? '',
    name: warehouse?.name ?? '',
    address: warehouse?.address ?? '',
    is_default: warehouse?.is_default ?? false,
  })
  const save = useInvalidatingMutation(
    (body: typeof form) =>
      warehouse
        ? api.patch(`inventory/warehouses/${warehouse.id}/`, body)
        : api.post('inventory/warehouses/', body),
    [inventoryKeys.all],
  )
  async function submit(e: FormEvent) {
    e.preventDefault()
    await save.mutateAsync(form)
    onClose()
  }
  return (
    <Dialog open onClose={onClose} title={warehouse ? `Edit ${warehouse.code}` : 'New warehouse'}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Code" htmlFor="w-code" error={fieldError(save.error, 'code')}>
            <Input
              id="w-code"
              required
              value={form.code}
              onChange={(e) => setForm({ ...form, code: e.target.value })}
            />
          </Field>
          <Field label="Name" htmlFor="w-name" error={fieldError(save.error, 'name')}>
            <Input
              id="w-name"
              required
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </Field>
        </div>
        <Field label="Address" htmlFor="w-addr">
          <Input
            id="w-addr"
            value={form.address}
            onChange={(e) => setForm({ ...form, address: e.target.value })}
          />
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={form.is_default}
            onChange={(e) => setForm({ ...form, is_default: e.target.checked })}
          />
          Default warehouse for new documents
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

export function WarehousesPage() {
  const { can } = useAuth()
  const warehouses = useWarehouses()
  const [editing, setEditing] = useState<Warehouse | 'new' | null>(null)
  const archive = useInvalidatingMutation(
    (w: Warehouse) => api.patch(`inventory/warehouses/${w.id}/`, { is_active: !w.is_active }),
    STOCK_CHANGED,
  )
  const manage = can('inventory.manage_warehouse')
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={manage && <Button onClick={() => setEditing('new')}>New warehouse</Button>}
      />
      <ErrorAlert error={warehouses.error ?? archive.error} />
      <Table>
        <thead>
          <tr>
            <Th>Code</Th>
            <Th>Name</Th>
            <Th>Address</Th>
            <Th>Status</Th>
            {manage && <Th />}
          </tr>
        </thead>
        <tbody>
          {warehouses.data?.map((w) => (
            <tr key={w.id}>
              <Td className="font-mono text-xs">{w.code}</Td>
              <Td>
                {w.name}
                {w.is_default && (
                  <Badge className="ml-2" tone="info">
                    default
                  </Badge>
                )}
              </Td>
              <Td className="text-sm text-muted-foreground">{w.address}</Td>
              <Td>
                <Badge tone={w.is_active ? 'success' : 'neutral'}>
                  {w.is_active ? 'active' : 'archived'}
                </Badge>
              </Td>
              {manage && (
                <Td className="whitespace-nowrap text-right">
                  <Button variant="ghost" size="sm" onClick={() => setEditing(w)}>
                    Edit
                  </Button>
                  {!w.is_default && (
                    <Button variant="ghost" size="sm" onClick={() => archive.mutate(w)}>
                      {w.is_active ? 'Archive' : 'Restore'}
                    </Button>
                  )}
                </Td>
              )}
            </tr>
          ))}
        </tbody>
      </Table>
      {editing && (
        <WarehouseDialog
          warehouse={editing === 'new' ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  )
}

export function CategoriesPage() {
  const { can } = useAuth()
  const categories = useCategories()
  const [name, setName] = useState('')
  const create = useInvalidatingMutation(
    (n: string) => api.post('inventory/categories/', { name: n }),
    [inventoryKeys.categories],
  )
  return (
    <div className="max-w-lg space-y-4">
      {can('inventory.manage_product') && (
        <form
          className="flex gap-2"
          onSubmit={keepOpenOnError(async (e) => {
            e.preventDefault()
            await create.mutateAsync(name)
            setName('')
          })}
        >
          <Input
            aria-label="New category"
            placeholder="New category name"
            value={name}
            required
            onChange={(e) => setName(e.target.value)}
          />
          <Button type="submit" disabled={create.isPending}>
            Add
          </Button>
        </form>
      )}
      <ErrorAlert error={create.error} />
      <Table>
        <thead>
          <tr>
            <Th>Category</Th>
          </tr>
        </thead>
        <tbody>
          {categories.data?.map((c) => (
            <tr key={c.id}>
              <Td>{c.name}</Td>
            </tr>
          ))}
          {categories.data?.length === 0 && <EmptyRow cols={1}>No categories yet.</EmptyRow>}
        </tbody>
      </Table>
    </div>
  )
}

export function ValuationPage() {
  const { organization } = useAuth()
  const fmt = useFormat()
  const [asOf, setAsOf] = useState(() => todayIn(organization?.timezone))
  const val = useValuation(asOf)
  return (
    <div className="space-y-4">
      <PageToolbar>
        <Field label="As of" htmlFor="v-asof">
          <Input id="v-asof" type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
        </Field>
      </PageToolbar>
      <ErrorAlert error={val.error} />
      <Table>
        <thead>
          <tr>
            <Th>Product</Th>
            <Th>Warehouse</Th>
            <Th className="text-right">Quantity</Th>
            <Th className="text-right">Value</Th>
          </tr>
        </thead>
        <tbody>
          {val.data?.rows.map((r) => (
            <tr key={`${r.product_id}-${r.warehouse_id}`}>
              <Td>
                <span className="font-mono text-xs">{r.product__sku}</span> {r.product__name}
              </Td>
              <Td>{r.warehouse__code}</Td>
              <Td className="text-right tabular-nums">{fmt.qty(r.quantity)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(r.value)}</Td>
            </tr>
          ))}
          {val.data?.rows.length === 0 && <EmptyRow cols={4}>No stock on this date.</EmptyRow>}
        </tbody>
        {val.data && (
          <tfoot>
            <tr className="font-semibold">
              <Td colSpan={3}>Total</Td>
              <Td className="text-right tabular-nums">{fmt.money(val.data.total_value)}</Td>
            </tr>
          </tfoot>
        )}
      </Table>
    </div>
  )
}
