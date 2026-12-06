import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { EmptyRow, PageToolbar, Pager } from '@/components/common/PageToolbar'
import { ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import { PRODUCT_TYPES, useProducts } from '@/features/inventory/api'
import { useFormat } from '@/hooks/useFormat'
import { ProductDialog } from './ProductDialog'

export function ProductsPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('active')
  const [type, setType] = useState('')
  const [page, setPage] = useState(1)
  const [creating, setCreating] = useState(false)
  const products = useProducts({ search, status, product_type: type, page })

  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('inventory.manage_product') && (
            <Button onClick={() => setCreating(true)}>New product</Button>
          )
        }
      >
        <Input
          aria-label="Search products"
          placeholder="Search SKU, name or barcode"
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
        <Select
          aria-label="Type"
          className="w-48"
          value={type}
          onChange={(e) => setType(e.target.value)}
        >
          <option value="">All types</option>
          {PRODUCT_TYPES.map((t) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </Select>
      </PageToolbar>
      <ErrorAlert error={products.error} />
      <Table>
        <thead>
          <tr>
            <Th>SKU</Th>
            <Th>Name</Th>
            <Th>Type</Th>
            <Th className="text-right">On hand</Th>
            <Th className="text-right">Stock value</Th>
            <Th className="text-right">Sale price</Th>
          </tr>
        </thead>
        <tbody>
          {products.data?.results.map((p) => {
            const low =
              p.product_type === 'stock' &&
              Number(p.reorder_level) > 0 &&
              Number(p.on_hand ?? 0) <= Number(p.reorder_level)
            return (
              <tr
                key={p.id}
                className="cursor-pointer hover:bg-muted/50"
                onClick={() => navigate(`/inventory/products/${p.id}`)}
              >
                <Td className="font-mono text-xs">
                  <Link to={`/inventory/products/${p.id}`} onClick={(e) => e.stopPropagation()}>
                    {p.sku}
                  </Link>
                </Td>
                <Td>
                  <span className="font-medium">{p.name}</span>
                  {!p.is_active && (
                    <Badge className="ml-2" tone="neutral">
                      archived
                    </Badge>
                  )}
                  {p.category_name && (
                    <div className="text-xs text-muted-foreground">{p.category_name}</div>
                  )}
                </Td>
                <Td className="text-xs">
                  {PRODUCT_TYPES.find((t) => t.value === p.product_type)?.label}
                </Td>
                <Td className="whitespace-nowrap text-right tabular-nums">
                  {p.product_type === 'stock' ? (
                    <>
                      {fmt.qty(p.on_hand ?? '0')} {p.uom_code}
                      {low && (
                        <Badge className="ml-2" tone="warning">
                          low
                        </Badge>
                      )}
                    </>
                  ) : (
                    '—'
                  )}
                </Td>
                <Td className="whitespace-nowrap text-right tabular-nums">
                  {p.product_type === 'stock' ? fmt.money(p.value ?? '0') : '—'}
                </Td>
                <Td className="whitespace-nowrap text-right tabular-nums">
                  {fmt.money(p.sale_price)}
                </Td>
              </tr>
            )
          })}
          {products.data?.results.length === 0 && <EmptyRow cols={6}>No products found.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={page} count={products.data?.count ?? 0} pageSize={25} onPage={setPage} />
      {creating && (
        <ProductDialog
          onClose={() => setCreating(false)}
          onSaved={(p) => navigate(`/inventory/products/${p.id}`)}
        />
      )}
    </div>
  )
}
