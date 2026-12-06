import { useQuery } from '@tanstack/react-query'
import type {
  DocStatus,
  NumberRef,
  OrderStatus,
  PaymentStatus,
  ProductRef,
  Ref,
  SubledgerCheck,
} from '@/features/sales/api'
import { api, type Paginated } from '@/lib/api'

export interface Supplier {
  id: string
  code: string
  name: string
  email: string
  phone: string
  tax_id: string
  address: string
  contact_name: string
  payment_terms_days: number
  notes: string
  is_active: boolean
  created_at: string
}

export interface AccountRef {
  id: string
  code: string
  name: string
}

export interface PurchaseOrderLine {
  id: string
  line_no: number
  product: ProductRef | null
  description: string
  expense_account: AccountRef | null
  quantity: string
  unit_cost: string
  tax_rate: Ref | null
  tax_percent: string
  subtotal: string
  tax_amount: string
  total: string
  quantity_received: string
  quantity_billed: string
}

export interface ReceiptLine {
  id: string
  order_line: string
  product: ProductRef
  quantity: string
  unit_cost: string
  value: string
  quantity_billed: string
  value_billed: string
}

export interface GoodsReceipt {
  id: string
  number: string
  status: DocStatus
  purchase_order: { id: string; number: string; supplier: Ref }
  warehouse: Ref
  receipt_date: string
  supplier_delivery_note: string
  notes: string
  journal_entry: NumberRef | null
  posted_at: string | null
  lines: ReceiptLine[]
}

export interface PurchaseOrder {
  id: string
  number: string
  supplier: Ref
  status: OrderStatus
  order_date: string
  expected_date: string | null
  supplier_reference: string
  subtotal: string
  tax_total: string
  grand_total: string
  created_at: string
}

export interface PurchaseOrderDetail extends PurchaseOrder {
  warehouse: Ref
  notes: string
  lines: PurchaseOrderLine[]
  receipts: GoodsReceipt[]
  bills: {
    id: string
    number: string
    status: DocStatus
    grand_total: string
    payment_status: PaymentStatus
  }[]
}

export interface BillLine {
  id: string
  line_no: number
  receipt_line: string | null
  receipt: NumberRef | null
  receipt_unit_cost: string | null
  order_line: string | null
  product: ProductRef | null
  expense_account: AccountRef | null
  description: string
  quantity: string
  unit_cost: string
  tax_rate: Ref | null
  tax_percent: string
  subtotal: string
  tax_amount: string
  total: string
  /** D11: billed value minus receipt value of the billed quantity (receipt lines only). */
  variance_amount: string
  /** null when the receipt cost was 0. */
  variance_percent: string | null
  /** Set when posted: on-hand share (inventory) and sold/consumed share (PPV). */
  variance_to_inventory: string
  variance_to_ppv: string
  over_tolerance: boolean
}

export type VarianceStatus =
  'none' | 'within_tolerance' | 'pending_approval' | 'approved' | 'rejected'

export interface Bill {
  id: string
  number: string
  supplier: Ref
  purchase_order: NumberRef | null
  supplier_reference: string
  status: DocStatus
  bill_date: string
  due_date: string | null
  subtotal: string
  tax_total: string
  grand_total: string
  amount_paid: string
  amount_due: string
  payment_status: PaymentStatus
  variance_status: VarianceStatus
  price_variance_total: string
  created_at: string
}

export interface BillDetail extends Bill {
  notes: string
  journal_entry: NumberRef | null
  posted_at: string | null
  lines: BillLine[]
  payments: { id: string; number: string; payment_date: string; amount: string }[]
  variance_tolerance_percent: string
  variance_decided_by: { id: string; name: string } | null
  variance_decided_at: string | null
  variance_comment: string
  /** Separation of duties: neither of these users can decide the variance. */
  created_by: { id: string; name: string } | null
  updated_by: { id: string; name: string } | null
}

export interface SupplierPayment {
  id: string
  number: string
  supplier: Ref
  payment_date: string
  payment_method: Ref
  amount: string
  reference: string
  journal_entry: NumberRef | null
  allocations: { id: string; bill: NumberRef; amount: string }[]
}

export interface PayablesCheck {
  payables: SubledgerCheck
  grni: SubledgerCheck
}

type Filters = Record<string, string | number>

export const procurementKeys = {
  all: ['procurement'] as const,
  suppliers: (f: Filters) => ['procurement', 'suppliers', f] as const,
  orders: (f: Filters) => ['procurement', 'orders', f] as const,
  order: (id: string) => ['procurement', 'order', id] as const,
  bills: (f: Filters) => ['procurement', 'bills', f] as const,
  bill: (id: string) => ['procurement', 'bill', id] as const,
  receipts: (f: Filters) => ['procurement', 'receipts', f] as const,
  payments: (f: Filters) => ['procurement', 'payments', f] as const,
  payables: ['procurement', 'payables-reconciliation'] as const,
}

export const PROCUREMENT_CHANGED = [['procurement'], ['inventory'], ['finance']] as const

export const useSuppliers = (f: Filters, enabled = true) =>
  useQuery({
    queryKey: procurementKeys.suppliers(f),
    queryFn: () => api.get<Paginated<Supplier>>('procurement/suppliers/', { query: f }),
    enabled,
  })

export const usePurchaseOrders = (f: Filters) =>
  useQuery({
    queryKey: procurementKeys.orders(f),
    queryFn: () => api.get<Paginated<PurchaseOrder>>('procurement/orders/', { query: f }),
  })

export const usePurchaseOrder = (id: string) =>
  useQuery({
    queryKey: procurementKeys.order(id),
    queryFn: () => api.get<PurchaseOrderDetail>(`procurement/orders/${id}/`),
    enabled: !!id,
  })

export const useBills = (f: Filters, enabled = true) =>
  useQuery({
    queryKey: procurementKeys.bills(f),
    queryFn: () => api.get<Paginated<Bill>>('procurement/bills/', { query: f }),
    enabled,
  })

export const useBill = (id: string) =>
  useQuery({
    queryKey: procurementKeys.bill(id),
    queryFn: () => api.get<BillDetail>(`procurement/bills/${id}/`),
  })

export const useReceipts = (f: Filters) =>
  useQuery({
    queryKey: procurementKeys.receipts(f),
    queryFn: () => api.get<Paginated<GoodsReceipt>>('procurement/receipts/', { query: f }),
  })

export const useSupplierPayments = (f: Filters) =>
  useQuery({
    queryKey: procurementKeys.payments(f),
    queryFn: () => api.get<Paginated<SupplierPayment>>('procurement/payments/', { query: f }),
  })

export const usePayablesCheck = (enabled = true) =>
  useQuery({
    queryKey: procurementKeys.payables,
    queryFn: () => api.get<PayablesCheck>('procurement/reports/payables-reconciliation/'),
    enabled,
  })

// ------------------------------------------------------------------ purchase requests
export type PRStatus = 'draft' | 'submitted' | 'approved' | 'rejected' | 'ordered'

export interface PurchaseRequest {
  id: string
  number: string
  status: PRStatus
  source: string
  needed_by: string | null
  justification: string
  requested_by: { id: string; name: string } | null
  approved_by: { id: string; name: string } | null
  decided_at: string | null
  decision_comment: string
  purchase_order: { id: string; number: string } | null
  estimated_total: string | number
  lines: {
    id: string
    line_no: number
    product: ProductRef | null
    description: string
    quantity: string
    estimated_unit_cost: string
  }[]
  created_at: string
}

export const usePurchaseRequests = (f: Filters) =>
  useQuery({
    queryKey: ['procurement', 'requests', f],
    queryFn: () =>
      api.get<Paginated<PurchaseRequest>>('procurement/purchase-requests/', { query: f }),
  })
