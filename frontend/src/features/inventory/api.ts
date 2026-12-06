import { useQuery } from '@tanstack/react-query'
import { api, type Paginated } from '@/lib/api'

export type ProductType = 'stock' | 'service' | 'consumable'

export interface Product {
  id: string
  sku: string
  name: string
  description: string
  category: string | null
  category_name: string | null
  uom: string
  uom_code: string
  product_type: ProductType
  sale_price: string
  standard_cost: string
  reorder_level: string
  reorder_quantity: string
  default_tax_rate: string | null
  barcode: string
  is_active: boolean
  on_hand: string | null
  value: string | null
  created_at: string
}

export interface Category {
  id: string
  name: string
  parent: string | null
}

export interface Unit {
  id: string
  code: string
  name: string
}

export interface Warehouse {
  id: string
  code: string
  name: string
  address: string
  is_default: boolean
  is_active: boolean
}

export interface StockLevel {
  id: string
  product: { id: string; sku: string; name: string; uom: string; reorder_level: string }
  warehouse: { id: string; code: string; name: string }
  quantity_on_hand: string
  quantity_reserved: string
  average_cost: string
  stock_value: string
  below_reorder: boolean
}

export interface Movement {
  id: string
  movement_date: string
  movement_type: string
  product: { id: string; sku: string; name: string }
  warehouse: string
  quantity: string
  unit_cost: string
  total_cost: string
  balance_after: string
  value_after: string
  source_type: string
  source_id: string | null
  reason: string
  journal_entry: { id: string; number: string } | null
  transfer_group_id: string | null
  created_by: string | null
  created_at: string
}

export interface Valuation {
  as_of: string | null
  rows: {
    product_id: string
    product__sku: string
    product__name: string
    warehouse_id: string
    warehouse__code: string
    quantity: string
    value: string
  }[]
  total_value: string
}

export const MOVEMENT_LABELS: Record<string, string> = {
  receipt: 'Receipt',
  issue: 'Issue',
  transfer_out: 'Transfer out',
  transfer_in: 'Transfer in',
  adjustment_in: 'Adjustment in',
  adjustment_out: 'Adjustment out',
  return_in: 'Return in',
  return_out: 'Return out',
  opening: 'Opening balance',
  revaluation: 'Revaluation',
}

export const PRODUCT_TYPES: { value: ProductType; label: string }[] = [
  { value: 'stock', label: 'Stocked item' },
  { value: 'service', label: 'Service' },
  { value: 'consumable', label: 'Consumable (not tracked)' },
]

export const inventoryKeys = {
  all: ['inventory'] as const,
  products: (f: Record<string, string | number>) => ['inventory', 'products', f] as const,
  product: (id: string) => ['inventory', 'product', id] as const,
  productStock: (id: string) => ['inventory', 'product', id, 'stock'] as const,
  productMovements: (id: string, page: number) =>
    ['inventory', 'product', id, 'movements', page] as const,
  categories: ['inventory', 'categories'] as const,
  units: ['inventory', 'units'] as const,
  warehouses: ['inventory', 'warehouses'] as const,
  levels: (f: Record<string, string | number>) => ['inventory', 'levels', f] as const,
  movements: (f: Record<string, string | number>) => ['inventory', 'movements', f] as const,
  valuation: (asOf: string) => ['inventory', 'valuation', asOf] as const,
}

/** Stock changes ripple into finance reports and balances. */
export const STOCK_CHANGED = [inventoryKeys.all, ['finance']] as const

export const useProducts = (f: Record<string, string | number>) =>
  useQuery({
    queryKey: inventoryKeys.products(f),
    queryFn: () => api.get<Paginated<Product>>('inventory/products/', { query: f }),
  })

export const useProduct = (id: string) =>
  useQuery({
    queryKey: inventoryKeys.product(id),
    queryFn: () => api.get<Product>(`inventory/products/${id}/`),
  })

export const useProductStock = (id: string) =>
  useQuery({
    queryKey: inventoryKeys.productStock(id),
    queryFn: () => api.get<StockLevel[]>(`inventory/products/${id}/stock/`),
  })

export const useProductMovements = (id: string, page: number) =>
  useQuery({
    queryKey: inventoryKeys.productMovements(id, page),
    queryFn: () =>
      api.get<Paginated<Movement>>(`inventory/products/${id}/movements/`, { query: { page } }),
  })

export const useCategories = () =>
  useQuery({
    queryKey: inventoryKeys.categories,
    queryFn: () => api.get<Category[]>('inventory/categories/'),
  })

export const useUnits = () =>
  useQuery({ queryKey: inventoryKeys.units, queryFn: () => api.get<Unit[]>('inventory/units/') })

export const useWarehouses = () =>
  useQuery({
    queryKey: inventoryKeys.warehouses,
    queryFn: () => api.get<Warehouse[]>('inventory/warehouses/'),
  })

export const useStockLevels = (f: Record<string, string | number>) =>
  useQuery({
    queryKey: inventoryKeys.levels(f),
    queryFn: () => api.get<Paginated<StockLevel>>('inventory/stock-levels/', { query: f }),
  })

export const useMovements = (f: Record<string, string | number>) =>
  useQuery({
    queryKey: inventoryKeys.movements(f),
    queryFn: () => api.get<Paginated<Movement>>('inventory/movements/', { query: f }),
  })

export const useValuation = (asOf: string) =>
  useQuery({
    queryKey: inventoryKeys.valuation(asOf),
    queryFn: () => api.get<Valuation>('inventory/reports/valuation/', { query: { as_of: asOf } }),
  })
