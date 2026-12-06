import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { EmptyRow, Pager } from '@/components/common/PageToolbar'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import {
  MOVEMENT_LABELS,
  PRODUCT_TYPES,
  STOCK_CHANGED,
  useProduct,
  useProductMovements,
  useProductStock,
} from '@/features/inventory/api'
import { useFormat } from '@/hooks/useFormat'
import { api } from '@/lib/api'
import { useInvalidatingMutation } from '@/lib/mutation'
import { ProductDialog } from './ProductDialog'
import { StockActionDialog, type StockAction } from './StockDialogs'

export function ProductDetailPage() {
  const { id = '' } = useParams()
  const { can } = useAuth()
  const fmt = useFormat()
  const product = useProduct(id)
  const stock = useProductStock(id)
  const [page, setPage] = useState(1)
  const movements = useProductMovements(id, page)
  const [editing, setEditing] = useState(false)
  const [action, setAction] = useState<StockAction | null>(null)
  const toggle = useInvalidatingMutation(
    (active: boolean) => api.post(`inventory/products/${id}/${active ? 'restore' : 'archive'}/`),
    STOCK_CHANGED,
  )

  const p = product.data
  if (product.error) return <ErrorAlert error={product.error} />
  if (!p) return <p className="text-sm text-muted-foreground">Loading…</p>
  const tracked = p.product_type === 'stock'

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to="/inventory/products" className="text-sm text-muted-foreground">
            ← Products
          </Link>
          <h2 className="text-xl font-semibold">
            {p.name}{' '}
            <span className="font-mono text-sm font-normal text-muted-foreground">{p.sku}</span>
          </h2>
          <div className="mt-1 flex gap-2">
            <Badge>{PRODUCT_TYPES.find((t) => t.value === p.product_type)?.label}</Badge>
            {!p.is_active && <Badge tone="neutral">archived</Badge>}
            {p.category_name && <Badge tone="info">{p.category_name}</Badge>}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {tracked && p.is_active && can('inventory.record_opening_stock') && (
            <Button variant="outline" onClick={() => setAction('opening')}>
              Opening stock
            </Button>
          )}
          {tracked && p.is_active && can('inventory.adjust_stock') && (
            <Button variant="outline" onClick={() => setAction('adjust')}>
              Adjust
            </Button>
          )}
          {tracked && p.is_active && can('inventory.transfer_stock') && (
            <Button variant="outline" onClick={() => setAction('transfer')}>
              Transfer
            </Button>
          )}
          {can('inventory.manage_product') && (
            <>
              <Button variant="outline" onClick={() => setEditing(true)}>
                Edit
              </Button>
              <Button variant="ghost" onClick={() => toggle.mutate(!p.is_active)}>
                {p.is_active ? 'Archive' : 'Restore'}
              </Button>
            </>
          )}
        </div>
      </div>
      <ErrorAlert error={toggle.error} />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader>
            <CardDescription>On hand</CardDescription>
            <CardTitle className="text-xl tabular-nums">
              {tracked ? `${fmt.qty(p.on_hand ?? '0')} ${p.uom_code}` : 'Not tracked'}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader>
            <CardDescription>Stock value</CardDescription>
            <CardTitle className="text-xl tabular-nums">{fmt.money(p.value ?? '0')}</CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader>
            <CardDescription>Sale price</CardDescription>
            <CardTitle className="text-xl tabular-nums">{fmt.money(p.sale_price)}</CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader>
            <CardDescription>Reorder at</CardDescription>
            <CardTitle className="text-xl tabular-nums">
              {Number(p.reorder_level) > 0 ? fmt.qty(p.reorder_level) : 'Off'}
            </CardTitle>
          </CardHeader>
        </Card>
      </div>

      {tracked && can('inventory.view_stock') && (
        <>
          <Card>
            <CardHeader>
              <CardTitle>Stock by warehouse</CardTitle>
            </CardHeader>
            <CardContent>
              <Table>
                <thead>
                  <tr>
                    <Th>Warehouse</Th>
                    <Th className="text-right">On hand</Th>
                    <Th className="text-right">Average cost</Th>
                    <Th className="text-right">Value</Th>
                  </tr>
                </thead>
                <tbody>
                  {stock.data?.map((s) => (
                    <tr key={s.id}>
                      <Td>
                        {s.warehouse.code} · {s.warehouse.name}
                      </Td>
                      <Td className="text-right tabular-nums">{fmt.qty(s.quantity_on_hand)}</Td>
                      <Td className="text-right tabular-nums">{fmt.money(s.average_cost)}</Td>
                      <Td className="text-right tabular-nums">{fmt.money(s.stock_value)}</Td>
                    </tr>
                  ))}
                  {stock.data?.length === 0 && <EmptyRow cols={4}>No stock yet.</EmptyRow>}
                </tbody>
              </Table>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Stock ledger</CardTitle>
              <CardDescription>
                Every movement, newest first. Rows are never edited; corrections are new rows.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <Table>
                <thead>
                  <tr>
                    <Th>Date</Th>
                    <Th>Type</Th>
                    <Th>Warehouse</Th>
                    <Th className="text-right">Qty</Th>
                    <Th className="text-right">Unit cost</Th>
                    <Th className="text-right">Value</Th>
                    <Th className="text-right">Balance</Th>
                    <Th>Journal</Th>
                  </tr>
                </thead>
                <tbody>
                  {movements.data?.results.map((m) => (
                    <tr key={m.id}>
                      <Td className="whitespace-nowrap">{fmt.date(m.movement_date)}</Td>
                      <Td>
                        {MOVEMENT_LABELS[m.movement_type] ?? m.movement_type}
                        {m.reason && (
                          <div className="text-xs text-muted-foreground">{m.reason}</div>
                        )}
                      </Td>
                      <Td>{m.warehouse}</Td>
                      <Td
                        className={`text-right tabular-nums ${Number(m.quantity) < 0 ? 'text-destructive' : ''}`}
                      >
                        {fmt.qty(m.quantity)}
                      </Td>
                      <Td className="text-right tabular-nums">{fmt.money(m.unit_cost)}</Td>
                      <Td className="text-right tabular-nums">{fmt.money(m.total_cost)}</Td>
                      <Td className="text-right tabular-nums">{fmt.qty(m.balance_after)}</Td>
                      <Td className="font-mono text-xs">
                        {m.journal_entry ? (
                          <Link to={`/finance/journal/${m.journal_entry.id}`}>
                            {m.journal_entry.number}
                          </Link>
                        ) : (
                          '—'
                        )}
                      </Td>
                    </tr>
                  ))}
                  {movements.data?.results.length === 0 && (
                    <EmptyRow cols={8}>No movements yet.</EmptyRow>
                  )}
                </tbody>
              </Table>
              <Pager
                page={page}
                count={movements.data?.count ?? 0}
                pageSize={25}
                onPage={setPage}
              />
            </CardContent>
          </Card>
        </>
      )}

      {editing && <ProductDialog product={p} onClose={() => setEditing(false)} />}
      {action && <StockActionDialog action={action} product={p} onClose={() => setAction(null)} />}
    </div>
  )
}
